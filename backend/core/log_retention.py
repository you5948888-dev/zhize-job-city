# -*- coding: utf-8 -*-
"""日志保留与清理：文件按「天数 + 总量」双上限，数据库按类型分档。

为什么必须有：改造前 `logs/` 有 21 个文件 / 19.3 MB 且只增不减
（`backupCount=0` 的语义是「永不删除」），`log_entries` 攒到 20400 行也没有任何自动清理。

两条不同的口径：
  - **文件日志**只在出事那几天有用 → 14 天或 500 MB，先到先删；
  - **数据库审计**要能追责 → `request` 流水 30 天，其余（改权限/删号/采集/对话）180 天。

实现方式：`lifespan` 起一个 daemon 线程，首次延迟 60 秒（别和建表、僵尸任务回收抢资源），
之后每 `LOG_RETENTION_INTERVAL_H` 小时跑一次。不引 APScheduler —— 一个每天跑一次的
清理任务，不值得多一个依赖和一整套调度语义。
"""
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from core.config import settings
from core.logger import get_logger, struct_log

logger = get_logger("core.log_retention")

FIRST_DELAY_S = 60
_thread: Optional[threading.Thread] = None
_stop = threading.Event()


def prune_log_files(
    keep_days: int = None,
    max_mb: int = None,
    log_dir: Optional[Path] = None,
) -> dict:
    """清理轮转出来的历史日志文件（`app.log.YYYY-MM-DD`）。

    只动轮转文件，**绝不动正在写的 `app.log`**：Windows 上删掉打开中的文件会直接报
    PermissionError，而且那会把当前正在写的日志弄丢。
    先按天数删，再按总量删最旧的，直到不超上限。
    """
    from core.logger import LOG_DIR

    keep_days = settings.LOG_FILE_KEEP_DAYS if keep_days is None else keep_days
    max_mb = settings.LOG_FILE_MAX_MB if max_mb is None else max_mb
    directory = Path(log_dir or LOG_DIR)

    if not directory.exists():
        return {"deleted": 0, "freed_mb": 0.0, "remaining_mb": 0.0}

    candidates = [
        p for p in directory.glob("app.log.*")
        if p.is_file() and not p.name.endswith(".lock")
    ]
    # 按修改时间从旧到新，删的时候天然先删最旧的。
    # stat 失败（并发被删/权限）按 0 处理，不能让一个坏文件把整轮清理打断
    def _mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    candidates.sort(key=_mtime)

    deleted = 0
    freed = 0
    cutoff = datetime.now() - timedelta(days=max(keep_days, 0))
    for path in list(candidates):
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime)
            if mtime >= cutoff:
                continue
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            freed += size
            candidates.remove(path)
        except OSError as e:
            # 被占用/权限不足：跳过，下次再试，不影响其它文件
            logger.warning(f"清理日志文件失败 path={path.name} err={type(e).__name__}")

    # 总量上限：还超就继续从最旧的删
    total = sum(p.stat().st_size for p in candidates if p.exists())
    limit_bytes = max(max_mb, 1) * 1024 * 1024
    for path in candidates:
        if total <= limit_bytes:
            break
        try:
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            freed += size
            total -= size
        except OSError:
            continue

    return {
        "deleted": deleted,
        "freed_mb": round(freed / 1024 / 1024, 2),
        "remaining_mb": round(total / 1024 / 1024, 2),
    }


def run_once() -> dict:
    """跑一轮清理：先收拾数据库，再收拾文件。"""
    stats = {"db_request": 0, "db_other": 0, "files_deleted": 0, "freed_mb": 0.0}

    if settings.LOG_RETENTION_ENABLED:
        try:
            from database.session import SessionLocal
            from services import log_service

            with SessionLocal() as db:
                db_stats = log_service.delete_logs_by_retention(db)
            stats["db_request"] = db_stats.get("request", 0)
            stats["db_other"] = db_stats.get("other", 0)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"日志表清理失败（下次再试）: {type(e).__name__}: {e}")

    try:
        file_stats = prune_log_files()
        stats["files_deleted"] = file_stats["deleted"]
        stats["freed_mb"] = file_stats["freed_mb"]
        stats["remaining_mb"] = file_stats["remaining_mb"]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"日志文件清理失败（下次再试）: {type(e).__name__}: {e}")

    # 有实际删除才打 INFO，否则每天一条「删了 0 条」纯属噪音
    if any(stats.get(k) for k in ("db_request", "db_other", "files_deleted")):
        struct_log(
            logger, "info", "log.retention",
            db_request=stats["db_request"],
            db_other=stats["db_other"],
            files=stats["files_deleted"],
            freed_mb=stats["freed_mb"],
        )
    return stats


def _run_loop() -> None:
    if _stop.wait(FIRST_DELAY_S):
        return
    while True:
        try:
            run_once()
        except Exception as e:  # noqa: BLE001  清理线程绝不能把进程带崩
            logger.warning(f"日志清理异常: {type(e).__name__}: {e}")
        interval_s = max(int(settings.LOG_RETENTION_INTERVAL_H), 1) * 3600
        if _stop.wait(interval_s):
            return


def start() -> Optional[threading.Thread]:
    """启动后台清理线程（幂等：已在跑就直接返回）。"""
    global _thread
    if not settings.LOG_RETENTION_ENABLED:
        logger.info("日志清理已关闭（LOG_RETENTION_ENABLED=false）")
        return None
    if _thread is not None and _thread.is_alive():
        return _thread
    _stop.clear()
    _thread = threading.Thread(target=_run_loop, name="log-retention", daemon=True)
    _thread.start()
    return _thread


def stop() -> None:
    """通知线程退出（进程退出时用，daemon 线程不阻塞关闭）。"""
    _stop.set()
