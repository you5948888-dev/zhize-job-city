# -*- coding: utf-8 -*-
"""异步流式链路的守卫测试。

背景：SSE 若用同步生成器，一个聊天请求就会**长期占用一个线程池线程**，
池子上限（默认 40）很容易被打满，届时连登录请求都要排队。
现在聊天主路径走 `AsyncClient`，等待 token 期间不占线程。
"""
import inspect

import pytest

from services.llm import BaseLLMProvider, DeepSeekProvider, MiMoProvider, QwenProvider, QwenVLProvider
from services import chat_service


def test_provider_base_has_async_stream():
    assert hasattr(BaseLLMProvider, "chat_stream_async")
    assert inspect.isasyncgenfunction(BaseLLMProvider.chat_stream_async)


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, QwenVLProvider, DeepSeekProvider])
def test_all_providers_support_async_stream(cls):
    """
    每个 Provider 都必须能异步流式。

    漏一个就会在切换模型时静默回退到同步实现 —— 表现为「换个模型并发就掉」，
    而且不会报错，很难查。
    """
    assert inspect.isasyncgenfunction(cls.chat_stream_async)


def test_chat_service_exposes_async_stream():
    assert inspect.isasyncgenfunction(chat_service.call_llm_stream_async)


def test_chat_route_generator_is_async():
    """
    守卫：聊天接口的 SSE 生成器必须是 async def。

    退回同步生成器会重新占线程，线程池上限调得再大也只是延后问题。
    """
    from api.routes import chat as chat_mod

    src = inspect.getsource(chat_mod)
    assert "async def generate()" in src, "SSE 生成器退回了同步实现"
    assert "call_llm_stream_async" in src, "主路径未使用异步流式"


def test_chat_route_saves_with_independent_session():
    """
    守卫：生成器内不得再使用请求级 Session。

    async 生成器跑在事件循环线程上，而请求级 Session 属于线程池线程，
    SQLAlchemy 不允许跨线程使用（会出现随机的连接错误）。
    """
    from api.routes import chat as chat_mod

    src = inspect.getsource(chat_mod)
    assert "db.add(ai_msg)" not in src, "生成器内仍在直接用请求级 Session 落库"
    assert "_persist_reply" in src, "落库未走独立 Session 的辅助函数"


def test_thread_pool_config_exists():
    """线程池上限必须可配置（SSE 长连接与并发聊天都受它约束）。"""
    from core.config import settings

    assert isinstance(settings.THREAD_POOL_SIZE, int)
    assert settings.THREAD_POOL_SIZE >= 40


def test_agent_bridge_keeps_session_in_one_thread():
    """
    守卫：Agent 桥接必须用「专用线程 + 队列」。

    若改成 asyncio.to_thread 逐次调用，同一 Session 会在不同线程间流转，
    属于未定义行为；用专用线程能保证 Session 全程只在一个线程里被访问。
    """
    from api.routes import chat as chat_mod

    src = inspect.getsource(chat_mod._stream_agent)
    assert "threading.Thread" in src
    assert "call_soon_threadsafe" in src
