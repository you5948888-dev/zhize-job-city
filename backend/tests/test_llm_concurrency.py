# -*- coding: utf-8 -*-
"""LLM 并发闸门守卫。

背景：API 限流是「每分钟多少次」的滑动窗口，管不住**同一瞬间**几十个 SSE 长连接
一起打内网模型。每个网页聊天都是在途的 LLM 请求，超发只会让所有人一起变慢。

这里锁定的几条容易回归的点：
  - 上限必须真的限住（不能把并发压成 1，也不能完全不限）
  - 等不到槽位要**尽早** 429，不能无限期挂住
  - 调用方抛异常也必须释放槽位
  - 换事件循环要重建信号量（否则「单跑绿、连跑红」）
"""
import asyncio
import inspect

import pytest

from core.config import settings
from core.exceptions import RateLimitException
from services import chat_service
from services.llm import concurrency


@pytest.fixture(autouse=True)
def _reset_semaphore():
    """每个用例前后都清缓存：asyncio 原语绑定事件循环，不能跨用例复用。"""

    def _clear():
        concurrency._sem = None
        concurrency._sem_loop = None
        concurrency._sem_limit = -1

    _clear()
    yield
    _clear()


def test_disabled_when_limit_is_zero(monkeypatch):
    """0 = 关闭闸门（断网演练或本地开发不想被 429 打断）。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 0)

    entered = []

    async def run():
        async with concurrency.llm_slot():
            entered.append(True)

    asyncio.run(run())

    assert entered == [True]
    assert concurrency._sem is None, "关闭时不应创建信号量"


def test_limit_serializes_concurrent_calls(monkeypatch):
    """上限 1 时第二个调用必须等第一个退出。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    trace = []

    async def worker(tag, hold):
        async with concurrency.llm_slot():
            trace.append(f"{tag}-enter")
            await asyncio.sleep(hold)
            trace.append(f"{tag}-exit")

    async def run():
        await asyncio.gather(worker("a", 0.05), worker("b", 0))

    asyncio.run(run())

    assert trace == ["a-enter", "a-exit", "b-enter", "b-exit"]


def test_allows_up_to_limit(monkeypatch):
    """上限 2 时两个必须能并行 —— 限流写错成串行，吞吐会掉一半还查不出来。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    active = 0
    peak = 0

    async def worker():
        nonlocal active, peak
        async with concurrency.llm_slot():
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            active -= 1

    async def run():
        await asyncio.gather(worker(), worker())

    asyncio.run(run())

    assert peak == 2


def test_queue_timeout_raises_rate_limit(monkeypatch):
    """等槽位超时抛 429 业务异常：宁可明确拒绝，也不让用户干等两分钟。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 0.1)

    async def run():
        async with concurrency.llm_slot():
            with pytest.raises(RateLimitException):
                async with concurrency.llm_slot():
                    pass

    asyncio.run(run())


def test_slot_released_after_exception(monkeypatch):
    """调用方抛异常也必须释放槽位，否则一次失败就永久少一个并发位。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    async def run():
        with pytest.raises(RuntimeError):
            async with concurrency.llm_slot():
                raise RuntimeError("boom")
        async with concurrency.llm_slot():
            return True

    assert asyncio.run(run()) is True


def test_rebuilds_when_event_loop_changes(monkeypatch):
    """换事件循环必须重建信号量：测试/多线程下每次 asyncio.run 都是新循环。"""
    monkeypatch.setattr(settings, "LLM_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    async def run():
        async with concurrency.llm_slot():
            return True

    assert asyncio.run(run()) is True
    assert asyncio.run(run()) is True


def test_chat_service_async_stream_goes_through_gate():
    """守卫：网页 SSE 主链路必须真的套上闸门，否则这个功能等于没接。"""
    src = inspect.getsource(chat_service.call_llm_stream_async)

    assert "llm_slot" in src
    assert "chat_stream_async" in src


def test_agent_branch_reserves_a_slot():
    """
    守卫：Agent 分支必须**自己**预约槽位。

    Agent 不走 `call_llm_stream_async`（它整段在专用线程里跑同步调用），
    一次请求内部有 2~N 次模型调用。只把闸门放在 RAG 链路里，
    等于「最费 token 的模式完全不限流」，正是这个闸门要防的事。

    必须在事件循环里持有：Agent 线程里 acquire asyncio.Semaphore 会炸。
    """
    from api.routes import chat as chat_mod

    src = inspect.getsource(chat_mod.send_message)

    assert "async with llm_slot()" in src, "Agent 分支没有预约槽位"
    assert src.index("llm_slot") < src.index("_stream_agent"), (
        "闸门必须包住整段 Agent 调用，而不是写在别的分支里"
    )
