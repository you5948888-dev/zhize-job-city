# -*- coding: utf-8 -*-
"""链路追踪 ID：让「响应里的 trace_id」「日志里的 trace_id」「审计行里的 trace_id」是同一个值。

之前三处各生成各的：
  - `AppException` 里 `uuid4()[:12]` 现造一个，只出现在错误响应里；
  - 文件日志里**根本没有**这个字段；
  - `log_entries` 表也没有。
结果就是出事时只能靠时间点猜「响应里那个 trace 对应哪几行日志」。

现在的形状：
    HTTP 入口（LoggingMiddleware）→ adopt_or_new(请求头 X-Trace-Id)
        ├─ 注入 contextvar → 该请求内所有日志自动带 trace_id（logging.Filter 补字段）
        ├─ 回填响应头 X-Trace-Id → 前端报错时能把这个 id 报回来
        └─ 异常处理器读 current_trace_id() → 响应体 trace_id 与日志一致

**跨线程**：contextvar 不跨线程。采集线程、城市研究线程这类后台任务，
必须在入口显式 `with trace_scope():`（不给 id 就自动生成一个），否则线程内的日志是 "-"，
整条链路就断在那一跳。
"""
import logging
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Optional

# 对外暴露的请求/响应头名字，前端在报错信息里带上它即可定位
TRACE_HEADER = "X-Trace-Id"

# 只接受 8~64 位的十六进制与短横线：
# 外部塞进来的超长串会污染日志行与表字段（`log_entries.trace_id` 是 VARCHAR(32)）
_TRACE_RE = re.compile(r"^[0-9a-fA-F-]{8,32}$")

_trace_id: ContextVar[str] = ContextVar("trace_id", default="-")

# 没有上下文时的占位符。用 "-" 而不是空串：日志行里字段位不会塌掉，grep 也方便
EMPTY_TRACE = "-"


def new_trace_id() -> str:
    """16 位十六进制，够用且短（一天的请求量下碰撞概率可忽略）。"""
    return uuid.uuid4().hex[:16]


def current_trace_id() -> str:
    return _trace_id.get()


def adopt_or_new(raw: Optional[str]) -> str:
    """请求头带了合法 id 就复用，否则新生成。

    复用是为了「前端把 id 报回来」这条链路成立：用户截图里只有响应头那个 id，
    我们得能在日志里用它精确定位，而不是按分钟猜。
    """
    if raw and _TRACE_RE.match(raw.strip()):
        return raw.strip()
    return new_trace_id()


def set_trace_id(trace_id: str) -> Token:
    return _trace_id.set(trace_id or EMPTY_TRACE)


def reset_trace_id(token: Token) -> None:
    try:
        _trace_id.reset(token)
    except ValueError:
        # 跨上下文重置会抛 ValueError，收尾路径里不值得再炸一次
        pass


@contextmanager
def trace_scope(trace_id: str = ""):
    """给一段代码（通常是线程入口）套一层 trace 上下文。"""
    token = set_trace_id(trace_id or new_trace_id())
    try:
        yield _trace_id.get()
    finally:
        reset_trace_id(token)


class TraceIdFilter(logging.Filter):
    """给每条日志记录补 `trace_id` 字段。

    挂在 handler 上（而不是 logger 上）：handler 是最终出口，
    子 logger 通过 propagate 冒泡过来也能被补上，不会漏。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # 已有值就不覆盖（例如调用方手动 `extra={"trace_id": ...}`）
        if not getattr(record, "trace_id", None):
            record.trace_id = current_trace_id()
        return True
