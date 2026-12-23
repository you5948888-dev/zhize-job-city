# -*- coding: utf-8 -*-
"""ERROR 告警通道：把「没人主动看的日志文件」变成「进系统就能看见的告警」。

问题：改造前 ERROR 只写 `app.log`，不主动去看就等于不存在。真出事时，
唯一的发现方式是「用户先说页面坏了」。

做法（刻意做得很轻）：
  - `AlertHandler` 挂在根 logger，只接 ERROR 及以上；
  - 同一个 `(logger, 消息前 120 字)` 在窗口内**聚合成一条**，带 `count`，
    防止「一个循环里的错误」把表刷满 —— 告警的价值在「有多少类问题」，
    不在「重复了多少次」；
  - 落库复用 `log_entries`（`operation_type='alert'`），不新建表、不做未读/认领状态机。
    等真出现「谁在处理这条告警」的需求，再升级成独立告警工单表。

三条自我约束（否则告警系统会自己制造故障）：
  1. **防递归**：`log_service` / `core.alerting` 自己的 ERROR 不再进告警
     （否则「写告警失败」会触发新告警，形成死循环）；
  2. **防阻塞业务**：落库在后台线程做，`emit()` 只往内存桶里塞一个计数；
  3. **防刷屏**：窗口内同类只落一条，窗口结束才写。
"""
import logging
import threading
import time
from typing import Dict, List, Tuple

from core.config import settings
from core.logger import struct_log

logger = logging.getLogger("core.alerting")

# 这两类 logger 的 ERROR 不能再变成告警：写库失败 → 告警 → 又写库失败
_SELF_LOGGERS = ("log_service", "core.alerting")


class AlertHandler(logging.Handler):
    """ERROR+ 聚合器：窗口内同类消息合并，窗口结束后落库为一条 alert。"""

    def __init__(self, window_s: int = 300):
        super().__init__(level=logging.ERROR)
        self.window_s = max(int(window_s), 1)
        self._lock = threading.Lock()
        # key=(logger, msg前120字) -> {count, first, last, logger, msg}
        self._buckets: Dict[Tuple[str, str], dict] = {}
        self._local = threading.local()

    # ---------------------------------------------------------- logging 接口

    def emit(self, record: logging.LogRecord) -> None:
        # 级别自查：`Handler.handle()` 不校验 level（那是 Logger 的活），
        # 而 emit 也可能被直接调用 —— 门槛放在这里最稳
        if record.levelno < self.level:
            return
        # 落库过程中产生的日志不再进桶（否则一条告警会套出一条新告警）
        if getattr(self._local, "busy", False):
            return
        if any(record.name.startswith(p) for p in _SELF_LOGGERS):
            return

        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001  格式化失败的日志也要能聚合
            message = str(record.msg)

        key = (record.name, message[:120])
        now = time.time()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                self._buckets[key] = {
                    "count": 1,
                    "first": now,
                    "last": now,
                    "logger": record.name,
                    "msg": message[:200],
                }
            else:
                bucket["count"] += 1
                bucket["last"] = now

    # ---------------------------------------------------------- 对外

    def flush_due(self, force: bool = False) -> List[dict]:
        """把窗口已结束（或强制）的桶取出来，落库。返回本次落库的桶。"""
        now = time.time()
        due: List[dict] = []
        with self._lock:
            for key, bucket in list(self._buckets.items()):
                if force or now - bucket["last"] >= self.window_s:
                    due.append(bucket)
                    self._buckets.pop(key, None)

        persisted = []
        for bucket in due:
            if self._persist(bucket):
                persisted.append(bucket)
        return persisted

    def pending(self) -> int:
        """还在窗口里的桶数量（测试与自检用）。"""
        with self._lock:
            return len(self._buckets)

    def _persist(self, bucket: dict) -> bool:
        """写一条 alert 到 log_entries。失败只能打到 stderr —— 不能再走 logger。"""
        self._local.busy = True
        try:
            from database.session import SessionLocal
            from services import log_service

            message = (
                f"alert logger={bucket['logger']} count={bucket['count']} "
                f"window={self.window_s}s msg={bucket['msg']}"
            )
            with SessionLocal() as db:
                log_service.add_log(
                    db,
                    "alert",
                    message=message,
                    level="error",
                    error_detail=bucket["msg"],
                )
            return True
        except Exception as exc:  # noqa: BLE001
            # 这里绝对不能再 logger.error：那会重新进入 AlertHandler
            import sys

            print(f"[alerting] 告警落库失败: {type(exc).__name__}: {exc}", file=sys.stderr)
            return False
        finally:
            self._local.busy = False


# ============================================================ 单例与线程

_handler: AlertHandler = None
_thread: threading.Thread = None
_stop = threading.Event()
FLUSH_INTERVAL_S = 30


def get_handler() -> AlertHandler:
    """根 logger 上挂的那一个 handler（幂等）。"""
    global _handler
    if _handler is None:
        _handler = AlertHandler(window_s=getattr(settings, "ALERT_WINDOW_S", 300))
    return _handler


def install() -> AlertHandler:
    """把 handler 挂到根 logger（幂等；`core.logger` 初始化时也会调一次）。"""
    handler = get_handler()
    root = logging.getLogger()
    if handler not in root.handlers:
        root.addHandler(handler)
    return handler


def _run_loop() -> None:
    """每 30 秒把窗口结束的告警落库一次。

    间隔刻意小于窗口（300s）：否则一条告警最长要等 5 分钟才出现在界面上，
    「刚出的错」在那 5 分钟里仍然是不可见的。
    """
    while True:
        try:
            persisted = get_handler().flush_due()
            if persisted:
                struct_log(
                    logger, "warning", "alert.flushed",
                    groups=len(persisted),
                    events=sum(b["count"] for b in persisted),
                )
        except Exception as exc:  # noqa: BLE001  告警线程不能把进程带崩
            import sys

            print(f"[alerting] flush 异常: {type(exc).__name__}: {exc}", file=sys.stderr)
        if _stop.wait(FLUSH_INTERVAL_S):
            return


def start(background: bool = True) -> None:
    global _thread
    if not getattr(settings, "ALERT_ENABLED", True):
        return
    install()
    if not background:
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run_loop, name="alert-flush", daemon=True)
    _thread.start()


def stop() -> None:
    """停机前把待落库的桶全部写出去，别把最后一批告警丢了。"""
    _stop.set()
    try:
        get_handler().flush_due(force=True)
    except Exception:  # noqa: BLE001
        logger.debug("stop 处忽略异常", exc_info=True)
