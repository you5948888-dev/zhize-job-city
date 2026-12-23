# -*- coding: utf-8 -*-
"""
LLM 并发闸门（asyncio 信号量）

为什么需要它：`api/middleware/rate_limit.py` 是**每分钟**窗口的 IP 限流，
管不住「同一瞬间 20 个用户一起发问」。每个网页聊天都是一个 SSE 长连接，
也就是一个在途的 LLM 请求 —— 内网 vLLM 的并发槽位有限，超发只会让所有人一起变慢。

为什么不是线程池限制：异步链路等 token 时不占线程（见 provider.chat_stream_async），
线程池不是瓶颈；真正需要保护的是下游模型服务。

为什么是信号量而不是队列：超限时应该**尽早失败**、让用户稍后重试，
把请求堆在内存里排队只会把超时从「几秒」拖成「几十秒后一起失败」。
"""
import asyncio
import threading
from contextlib import asynccontextmanager, contextmanager

from core.config import settings
from core.exceptions import ExceptionFactory

_sem: asyncio.Semaphore | None = None
_sem_loop: asyncio.AbstractEventLoop | None = None
_sem_limit: int = -1

# 同步闸门（线程内 provider.chat）用的是独立的计数器，不用 asyncio 原语：
# 简历解析跑在 anyio 线程池、简历分析跑在 asyncio 默认执行器，两者都拿不到运行中的循环。
_sync_sem: threading.BoundedSemaphore | None = None
_sync_limit: int = -1


def _semaphore() -> asyncio.Semaphore | None:
    """
    惰性获取信号量；阈值或事件循环变化时重建。

    重建是必须的：asyncio 原语会绑定首次使用它的循环，测试里 `asyncio.run`
    每次新建循环，沿用旧信号量会抛 "bound to a different event loop"，
    表现为「单跑通过、连跑崩」。
    """
    global _sem, _sem_loop, _sem_limit

    limit = int(getattr(settings, "LLM_MAX_CONCURRENCY", 0) or 0)
    if limit <= 0:
        return None

    loop = asyncio.get_running_loop()
    if _sem is None or _sem_loop is not loop or _sem_limit != limit:
        _sem = asyncio.Semaphore(limit)
        _sem_loop = loop
        _sem_limit = limit
    return _sem


@asynccontextmanager
async def llm_slot():
    """
    占用一个 LLM 并发槽位，退出时释放。

    等待超过 `LLM_QUEUE_TIMEOUT` 秒抛 429 业务异常：宁可明确告诉用户
    「稍后重试」，也不要让他对着转圈的界面等两分钟。
    """
    sem = _semaphore()
    if sem is None:
        yield
        return

    timeout = float(getattr(settings, "LLM_QUEUE_TIMEOUT", 0) or 0)
    try:
        await asyncio.wait_for(sem.acquire(), timeout=timeout if timeout > 0 else None)
    except (asyncio.TimeoutError, TimeoutError):
        # from None：TimeoutError 的原始堆栈对用户没有意义，只会淹没业务错误码
        raise ExceptionFactory.rate_limited("当前对话请求较多，请稍后重试") from None

    try:
        yield
    finally:
        sem.release()


def _sync_semaphore() -> threading.BoundedSemaphore | None:
    """
    惰性获取同步闸门的信号量；阈值变化时重建。

    与 async 版不同，这里**不需要**关心事件循环：threading 原语本来就不绑循环。
    """
    global _sync_sem, _sync_limit

    limit = int(getattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 0) or 0)
    if limit <= 0:
        return None

    if _sync_sem is None or _sync_limit != limit:
        _sync_sem = threading.BoundedSemaphore(limit)
        _sync_limit = limit
    return _sync_sem


@contextmanager
def llm_slot_sync():
    """
    同步版的 LLM 并发槽位：给**工作线程里**的 `provider.chat` 用。

    为什么必须有这一条：`llm_slot()` 是 `asyncio.Semaphore`，只能在协程里 acquire。
    简历解析（`run_in_threadpool`）与简历分析（`asyncio.to_thread`）都在线程里同步调模型，
    没有闸门时「同时几个模型调用在跑」只取决于线程池大小（`THREAD_POOL_SIZE` 默认 120）。

    超时语义与异步版一致：等不到就抛 429 业务异常，让调用方尽早失败（简历链路会把它
    降级成规则解析并在 `degraded_reason` 里说明），而不是无限期挂住一个线程。
    """
    sem = _sync_semaphore()
    if sem is None:
        yield
        return

    timeout = float(getattr(settings, "LLM_QUEUE_TIMEOUT", 0) or 0)
    acquired = sem.acquire(timeout=timeout if timeout > 0 else -1)
    if not acquired:
        raise ExceptionFactory.rate_limited("当前模型请求较多，请稍后重试") from None

    try:
        yield
    finally:
        sem.release()
