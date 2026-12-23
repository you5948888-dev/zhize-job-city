# -*- coding: utf-8 -*-
"""请求日志中间件 - 写文件 + 按口径写数据库（log_entries）。

v2.9.2 改造（依据 `docs/日志规范.md`）：

1. **逐个请求不再无脑入库**。改造前 `log_entries` 里 79.9%（16294/20400）是 `request` 行，
   真正的操作审计（`user_role` 228 条、`crawl_start` 143 条）被埋在流水里；
   同时每个请求要跑两条 SQL，日志系统在拖业务的响应时间。
   现在 `request` 类只留三类：**出错（4xx/5xx）、慢请求、采样**；审计类（op != request）全留。
2. **一个请求一个 trace_id**：入口领取（可复用请求头 `X-Trace-Id`）→ 注入日志上下文 →
   回填响应头 → 写进 `log_entries.trace_id`。响应体里的 trace_id 与日志行是同一个值。
3. **落库前脱敏**：键名命中 + 正则掩码（手机号/邮箱/身份证/Bearer）。
   此前「登录密码没进日志」是碰巧（只记 GET query），不是设计安全。
"""
import random
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from core.config import settings
from core.logger import get_logger
from core.redact import redact_dict, redact_text
from core.trace import TRACE_HEADER, adopt_or_new, set_trace_id

logger = get_logger("middleware.logging")


def _is_excluded(path: str) -> bool:
    if not path:
        return True
    for p in settings.LOG_OPERATIONS_EXCLUDE:
        if path.startswith(p):
            return True
    if path.startswith("/uploads/"):
        return True
    return False


def _infer_op_type(method: str, path: str) -> str:
    p = path or ""
    if p.startswith("/api/auth/login"):
        return "login"
    if p.startswith("/api/auth/logout"):
        return "logout"
    if p.startswith("/api/auth/register"):
        return "register"
    if p.startswith("/api/upload/image"):
        return "upload_image"
    if p.startswith("/api/upload/file"):
        return "upload_file"
    if p.startswith("/api/chat/rag/sync"):
        return "rag_sync"
    if p.startswith("/api/chat/conversations") and method == "POST" and "/messages" not in p:
        return "create_conv"
    if p.startswith("/api/chat/conversations") and method == "DELETE":
        return "delete_conv"
    if p.startswith("/api/chat/conversations") and "/messages" in p:
        return "chat"
    if p.startswith("/api/jobs") and method == "POST" and "crawl" in p:
        return "crawl_start"
    if p.startswith("/api/logs"):
        return "log_query"
    return "request"


def _should_persist(op_type: str, status_code: int, duration_ms: int, level: str) -> bool:
    """是否值得写进 `log_entries`。

    审计类（op != request）一律留 —— 那是「谁改了什么」，删了就没法追责。
    请求流水只留：5xx（要人处理）、4xx（401 爆破/403 越权/429 刷接口，是安全信号）、
    慢请求（排障入口）、以及一小撮采样（用来算常规耗时分布）。
    """
    if op_type != "request":
        return True
    if level == "error" or status_code >= 500:
        return True
    if 400 <= status_code < 500:
        return True
    if duration_ms >= int(settings.LOG_SLOW_REQUEST_MS):
        return True
    return random.random() < float(settings.LOG_SAMPLE_RATE)


class LoggingMiddleware(BaseHTTPMiddleware):
    """记录每个请求的方法、路径、状态码、耗时 → 文件必写，数据库按口径写"""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        # 健康检查/文档这类噪音连 trace 都不用生成
        if _is_excluded(path):
            return await call_next(request)

        # 入口领取 trace_id：合法的请求头直接复用，方便「用户报 id → 我们定位」
        trace_id = adopt_or_new(request.headers.get(TRACE_HEADER))
        # 刻意**不在 finally 里 reset**：SSE 的响应体是在 dispatch 返回之后才流式产出的，
        # 提前清掉会让「订阅/采集」这条链路的日志全部丢掉 trace_id。
        # 每个请求是独立 asyncio task（context 各自复制），不复位也不会串到下一个请求。
        set_trace_id(trace_id)

        start = time.time()
        status_code = 500
        err = None

        try:
            response = await call_next(request)
            status_code = response.status_code
            # 回填响应头：前端报错时把这个 id 带上，日志里就能精确捞出来
            response.headers[TRACE_HEADER] = trace_id
            return response
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            status_code = 500
            raise
        finally:
            elapsed = int((time.time() - start) * 1000)
            method = request.method
            op = _infer_op_type(method, path)

            level = "info"
            if status_code >= 500:
                level = "error"
            elif status_code >= 400:
                level = "warn"

            # 文件日志：每个请求都留（这是排障用的原始流水，便宜）
            log_fn = logger.error if level == "error" else (
                logger.warning if level == "warn" else logger.info
            )
            log_fn(
                f"[{method}] {path} {status_code} {elapsed}ms"
                + (f" op={op}" if op != "request" else "")
                + (f" err={err[:200]}" if err else "")
            )

            # 数据库日志：按口径过滤，并脱敏后才落库
            if settings.LOG_DB_ENABLED and _should_persist(op, status_code, elapsed, level):
                self._persist(request, op, level, status_code, elapsed, err)

    @staticmethod
    def _persist(request: Request, op: str, level: str, status_code: int, elapsed: int, err) -> None:
        """写一条审计/流水到 MySQL。

        username 只在真的要写库时才查 —— 改造前每个请求都查一次 users 表，
        等于给日志多付一倍 SQL 成本。
        """
        try:
            from database.session import SessionLocal
            from models.user import User
            from services import log_service

            user_id = None
            username = None
            auth = request.headers.get("authorization", "")
            if auth.startswith("Bearer "):
                try:
                    from core.security import decode_token

                    user_id = decode_token(auth.split(" ", 1)[1])
                except Exception:
                    user_id = None

            db = SessionLocal()
            try:
                if user_id:
                    u = db.query(User).filter(User.id == user_id).first()
                    username = u.username if u else None

                # 只记 GET query：POST body 不落库（里面可能有密码/简历全文）。
                # 即便将来有人加上 body，也必须先过 redact_dict 白名单。
                params = redact_dict(dict(request.query_params)) if request.method == "GET" else None

                log_service.add_log(
                    db,
                    op,
                    user_id=user_id,
                    username=username,
                    level=level,
                    request_method=request.method,
                    request_path=request.url.path,
                    request_params=params,
                    status_code=status_code,
                    duration_ms=elapsed,
                    ip_address=request.client.host if request.client else None,
                    user_agent=request.headers.get("user-agent"),
                    error_detail=redact_text(err) if err else None,
                )
            finally:
                db.close()
        except Exception as e:  # noqa: BLE001
            # 日志写失败不能影响请求（请求已经返回了）
            logger.error(f"中间件写DB日志失败: {type(e).__name__}: {e}")
