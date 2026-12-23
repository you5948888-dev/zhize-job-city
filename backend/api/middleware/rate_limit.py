# -*- coding: utf-8 -*-
"""
接口限流中间件（滑动窗口）。

保护的接口按成本排序：
  1. 登录 / 注册：防止密码暴力破解
  2. 对话、简历解析、简历分析：每次请求都会调用 LLM，防止被刷爆 token 配额

命中时直接返回统一错误响应（429）而不是抛异常：
中间件里抛出的异常不会经过 FastAPI 的 exception_handler，
抛出去只会变成 500，拿不到项目统一格式。
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from core.config import settings
from core.exceptions import ExceptionFactory
from core.logger import get_logger
from core.rate_limit import SlidingWindowLimiter

logger = get_logger("middleware.rate_limit")

# (路径前缀, 窗口内允许次数)：按从上往下顺序匹配第一个命中项
_PATH_RULES = (
    ("/api/auth/login", 10),
    ("/api/auth/register", 5),
    ("/api/chat/conversations", 40),
    # 文件上传单次上限 50MB，且落盘后**没有删除接口**：不限额等于给任何注册用户
    # 一把刷盘扳手（脚本循环 POST 即可写满磁盘），这里按 10 次/分钟兜住
    ("/api/upload", 10),
    ("/api/resume-analysis", 20),
    ("/api/resume", 20),
    # 多智能体研究的**探针**接口：只读、不调 LLM、不花搜索额度，和「发起研究」不是一个成本。
    # v2.9 起页面会按 3 秒一次轮询 status（断流兜底），20 次/分钟撞上原来 10 次/分钟的
    # 全前缀额度 —— 实测 429 连成一片，把 /health、/reports、甚至 POST /research 一起锁死，
    # 表现为「研究还在后台跑，但页面接不回来、点开始也没反应」。
    # 规则按顺序匹配第一个命中项，所以具体路径必须排在 /api/advisor 之前。
    ("/api/advisor/research/status", 120),
    # 订阅是长连接：一次研究通常只有一两条，断线重连会有几次，给 30 次/分钟足够。
    # 注意写成完整路径：如果写成 "/api/advisor/research"，会连 POST 发起研究一起放宽到 30
    ("/api/advisor/research/stream", 30),
    ("/api/advisor/health", 30),
    ("/api/advisor/reports", 60),
    # 其余（发起研究 / 反解测算）：一次请求要跑多轮搜索 + 多次 LLM 调用，成本最高的接口
    ("/api/advisor", 10),
)

# 不参与限流的路径（健康检查 / 文档 / 静态资源）
_EXEMPT_PREFIXES = ("/health", "/docs", "/redoc", "/openapi.json", "/uploads", "/static")


def _match_rule(path: str):
    for prefix, limit in _PATH_RULES:
        if path.startswith(prefix):
            return prefix, limit
    return None, None


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, window_seconds: int = 60):
        super().__init__(app)
        self.window_seconds = window_seconds
        # 每条规则一个限流器，各规则的计数互不干扰
        self._limiters = {
            prefix: SlidingWindowLimiter(limit, window_seconds)
            for prefix, limit in _PATH_RULES
        }

    @staticmethod
    def _client_ip(request: Request) -> str:
        """
        取客户端 IP。

        这里刻意不解析 X-Forwarded-For：该头可被客户端伪造，
        一旦信任就等于给限流开了后门。部署在反向代理后面时，
        应在代理层做限流，或改为读取由代理写入的可信头。
        """
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request: Request, call_next):
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        path = request.url.path
        if path.startswith(_EXEMPT_PREFIXES):
            return await call_next(request)

        prefix, limit = _match_rule(path)
        if limit is None:
            return await call_next(request)

        allowed, _ = self._limiters[prefix].check(self._client_ip(request))
        if not allowed:
            exc = ExceptionFactory.rate_limited(
                details={
                    "limit": limit,
                    "window_seconds": self.window_seconds,
                    "path": path,
                },
            )
            logger.warning(
                f"限流拦截: ip={self._client_ip(request)} path={path} "
                f"limit={limit}/{self.window_seconds}s"
            )
            return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

        return await call_next(request)
