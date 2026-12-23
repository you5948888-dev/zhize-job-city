# -*- coding: utf-8 -*-
"""
统一日志模块
替代 print，支持级别过滤和按天分文件输出。

按天轮转策略（TimedRotatingFileHandler）：
  - 当天日志写入 app.log
  - 每天午夜自动轮转，旧文件重命名为 app.log.YYYY-MM-DD（如 app.log.2026-07-30）
  - 不自动删除历史日志（backupCount=0），由管理员手动归档/清理
  - 一天一个文件，便于按日期归档与排查
"""
import json
import logging
import logging.handlers
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from core.config import settings
from core.trace import TraceIdFilter

# 日志目录
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

# 根 logger 只配置一次（避免每个子 logger 各建一个文件 handler 造成轮转竞争）
_root_configured = False

# 历史日志保留份数：0 表示不自动删除，由管理员手动归档/清理
LOG_BACKUP_COUNT = 0


class JsonFormatter(logging.Formatter):
    """一行一个 JSON 对象（`LOG_FORMAT=json` 时启用）。

    为什么现在就要有：接 Loki/ELK 时它们只认结构化流，等到那时再改格式，
    所有下游的清洗规则都要重写一遍。平时默认仍是 text —— 没有采集端时 JSON 只会更难读。

    字段对齐 OpenTelemetry Logs 的常用语义（ts/level/logger/msg/trace_id/exc），
    将来加 `service.name`、`host.name` 只是多两个键。
    """

    def format(self, record: logging.LogRecord) -> str:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001  格式化失败的日志不能把 handler 打挂
            message = str(record.msg)
        payload = {
            "ts": datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "trace_id": getattr(record, "trace_id", "-"),
            "msg": message,
        }
        if record.exc_info:
            # 堆栈截断：一条日志撑到几 MB 会拖垮采集端，也会把日志文件迅速写满
            payload["exc"] = self.formatException(record.exc_info)[:4000]
        return json.dumps(payload, ensure_ascii=False)


def _use_json() -> bool:
    return str(getattr(settings, "LOG_FORMAT", "text")).lower() == "json"


def _ensure_root_configured():
    """配置根 logger：控制台 + 按天轮转文件。只执行一次。"""
    global _root_configured
    if _root_configured:
        return

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # 静默第三方库的 DEBUG/INFO 噪音日志，只保留 WARNING 及以上。
    # 这些库在 DEBUG 级别会输出大量内部细节（如 passlib 懒加载、httpx 请求体），
    # 对业务排查无帮助，反而淹没关键日志。
    for noisy in (
        "sqlalchemy.engine",      # SQL 语句（已通过 echo=False 关闭，这里双保险）
        "passlib",                # bcrypt 懒加载属性
        "playwright",             # 内部协议通信
        "httpx",                  # HTTP 请求详情
        "httpcore",               # httpx 底层
        "urllib3",                # 连接池
        "asyncio",                # 事件循环细节
        "watchfiles",             # uvicorn 热重载
        "chromadb",               # 向量库遥测
        "sentence_transformers",  # 模型加载日志
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # 控制台输出（INFO 及以上）
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    if _use_json():
        console_handler.setFormatter(JsonFormatter())
    else:
        console_fmt = logging.Formatter(
            "[%(asctime)s] %(name)s %(levelname)s: %(message)s",
            datefmt="%H:%M:%S",
        )
        console_handler.setFormatter(console_fmt)
    console_handler.addFilter(TraceIdFilter())
    root.addHandler(console_handler)

    # 文件输出（DEBUG 及以上），按天轮转：当天 app.log，历史 app.log.YYYY-MM-DD
    file_handler = logging.handlers.TimedRotatingFileHandler(
        LOG_DIR / "app.log",
        when="midnight",
        interval=1,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.setLevel(logging.DEBUG)
    if _use_json():
        file_handler.setFormatter(JsonFormatter())
    else:
        file_fmt = logging.Formatter(
            # trace_id 放在级别之后、logger 名之前：先扫一眼就能拿到「这条属于哪次请求」
            "%(asctime)s %(levelname)s [%(trace_id)s] %(name)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(file_fmt)
    # filter 挂 handler：子 logger 冒泡上来也能补上 trace_id，不会漏
    file_handler.addFilter(TraceIdFilter())
    root.addHandler(file_handler)

    # ERROR 告警通道挂在这里而不是 main.py：脚本、测试、后台线程都走同一套 logger，
    # 挂根 logger 才能保证「不论从哪里抛出的 ERROR」都能进告警桶。
    try:
        from core import alerting

        alerting.install()
    except Exception as exc:  # noqa: BLE001  告警组件坏了也不能让日志系统起不来
        print(f"[logger] 告警通道挂载失败（日志仍可用）: {type(exc).__name__}: {exc}", file=sys.stderr)

    # 启动时归档隔夜日志：
    # 若 app.log 存在且最后修改时间不是今天，则按其修改日期归档为 app.log.YYYY-MM-DD，
    # 再让 handler 重新打开一个全新的 app.log，避免"几天没运行后新旧日志混在一个文件"。
    _archive_overnight_log(file_handler)

    _root_configured = True


def _archive_overnight_log(handler: logging.handlers.TimedRotatingFileHandler):
    """启动时检测 app.log 是否跨天，跨天则立即归档。"""
    base_path = LOG_DIR / "app.log"
    if not base_path.exists():
        return
    mtime = os.path.getmtime(base_path)
    mtime_date = datetime.fromtimestamp(mtime).date()
    today = datetime.now().date()
    if mtime_date == today:
        return  # 当天日志，无需归档

    # 归档文件名用"日志内容的最后修改日期"，语义更准
    archive_name = LOG_DIR / f"app.log.{mtime_date.strftime('%Y-%m-%d')}"
    # 先关闭 handler 持有的文件流，避免重命名失败
    if handler.stream:
        handler.stream.close()
        handler.stream = None
    # 若归档目标已存在（极端情况：同一天有过多次启停），加时间戳后缀避免覆盖
    if archive_name.exists():
        archive_name = LOG_DIR / f"app.log.{mtime_date.strftime('%Y-%m-%d')}_{int(time.time())}"
    try:
        os.rename(base_path, archive_name)
    except OSError:
        # 重命名失败（Windows 文件被占用/权限不足等）必须把原文件流重新打开：
        # 上面已经 close 并置 None，直接 return 会让之后所有文件日志写入静默失败。
        try:
            handler.stream = open(base_path, "a", encoding="utf-8")
        except OSError as exc:
            print(
                f"[logger] 隔夜日志归档失败且无法重新打开 {base_path}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
        return
    # 重新打开空白的 app.log
    handler.stream = open(base_path, "a", encoding="utf-8")


def get_logger(name: str) -> logging.Logger:
    """
    获取指定名称的 logger。

    所有子 logger 共享根 logger 的 handler（控制台 + 按天文件），
    不再各自创建文件 handler，避免同一文件被多实例同时轮转。

    用法：
        from core.logger import get_logger
        logger = get_logger("crawler.boss")
        logger.info("开始采集")
        logger.error("采集失败")
    """
    _ensure_root_configured()
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    return logger


_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


def struct_log(logger: logging.Logger, level: str, event: str, **fields: Any) -> None:
    """结构化日志单行：`事件 key=value key=value`。

    为什么不用 JSON：现在没有采集端（Loki/ELK），JSON 行只会让人更难直接读。
    `key=value` 已经能 grep、能按字段筛，将来接采集端时也有明确的结构可转。

    用法：
        struct_log(logger, "warn", "crawl.retry", platform="boss", attempt="2/3", err="反爬")
        → 2026-11-04 09:12:03 WARNING [a1b2c3] crawler.boss crawl.retry platform=boss attempt=2/3 err=反爬

    约定：
      - `event` 用「域.动作」的短名（crawl.retry / rag.sync / advisor.task.done），便于聚合；
      - 值里不要塞换行（会破坏一行一事件的约定），需要多行就拆成多条；
      - 敏感字段先过 `core.redact.redact_text`，别把原文直接拼进来。
    """
    parts = [f"{k}={v}" for k, v in fields.items() if v is not None and v != ""]
    message = event if not parts else f"{event} {' '.join(parts)}"
    logger.log(_LEVELS.get(str(level).lower(), logging.INFO), message)
