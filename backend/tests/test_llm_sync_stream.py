# -*- coding: utf-8 -*-
"""同步流式链路的守卫测试（SSE 帧解析 + 推理模型配额）。

背景：同步 `chat_stream` 与异步 `chat_stream_async` 是两份独立实现，
异步那份早就改成 `line.startswith("data:") + line[5:].strip()`，
同步那两份（MiMo / Qwen）却还停在 `startswith("data: ") + line[6:]`。

后果很难查：网关若吐 `data:{...}`（不带空格），所有 chunk 会被静默
`continue` 掉 —— 不进 except、不报错、一个字都 yield 不出来。
而且异步路径是好的，症状就变成「网页聊天正常，Agent 模式和 CLI 空白」。
"""
import asyncio

import httpx
import pytest

from core.config import settings
from core.exceptions import AppException, ConfigException, ExceptionFactory
from services.llm import DeepSeekProvider, MiMoProvider, QwenProvider, QwenVLProvider


def _install_fake_stream(monkeypatch, lines, status_code=200):
    """把 httpx.Client 换成返回固定 SSE 行的替身。"""

    class _Response:
        def __init__(self):
            self.status_code = status_code

        def iter_lines(self):
            yield from lines

        def read(self):
            return b""

    class _Stream:
        def __enter__(self):
            return _Response()

        def __exit__(self, *args):
            return False

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            return _Stream()

    monkeypatch.setattr(httpx, "Client", _Client)


def _provider(cls):
    return cls(api_key="test-key", base_url="http://127.0.0.1:1/v1/chat/completions",
               model_name="test-model")


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, QwenVLProvider, DeepSeekProvider])
@pytest.mark.parametrize(
    "lines",
    [
        # 标准写法（冒号后一个空格）
        [
            'data: {"choices": [{"delta": {"content": "你"}}]}',
            'data: {"choices": [{"delta": {"content": "好"}}]}',
            "data: [DONE]",
        ],
        # 无空格写法：老实现会把这两行全部 continue 掉
        [
            'data:{"choices":[{"delta":{"content":"你"}}]}',
            'data:{"choices":[{"delta":{"content":"好"}}]}',
            "data:[DONE]",
        ],
    ],
    ids=["with-space", "without-space"],
)
def test_sync_stream_parses_both_sse_formats(monkeypatch, cls, lines):
    """同步流式必须同时吃下 `data: {…}` 和 `data:{…}` 两种帧格式。"""
    _install_fake_stream(monkeypatch, lines)

    assert "".join(_provider(cls).chat_stream([{"role": "user", "content": "hi"}])) == "你好"


def test_sync_stream_skips_empty_choices_and_reasoning(monkeypatch):
    """推理阶段的空 choices / 只有 reasoning_content 的 chunk 不能变成正文。"""
    _install_fake_stream(monkeypatch, [
        'data:{"choices":[]}',
        'data:{"choices":[{"delta":{"reasoning_content":"思考中"}}]}',
        'data:{"choices":[{"delta":{"content":"答案"}}]}',
        "data:[DONE]",
    ])

    assert "".join(_provider(QwenProvider).chat_stream([{"role": "user", "content": "hi"}])) == "答案"


# ==================== 非流式的 null content ====================

def _install_fake_post(monkeypatch, payload_obj, status_code=200):
    class _Response:
        def __init__(self):
            self.status_code = status_code
            self.text = ""

        def json(self):
            return payload_obj

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return _Response()

    monkeypatch.setattr(httpx, "Client", _Client)


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, DeepSeekProvider])
def test_chat_null_content_becomes_empty_string(monkeypatch, cls):
    """
    推理耗尽配额时 content 是 null：必须给空串，而不是抛 KeyError。

    抛 KeyError 会被最外层 `except Exception` 包成「调用异常: 'content'」，
    错误信息完全指不回根因；返回 None 则会被拼进字符串变成 "None"。
    """
    _install_fake_post(monkeypatch, {"choices": [{"message": {"content": None}}]})

    assert _provider(cls).chat([{"role": "user", "content": "hi"}]) == ""


# ==================== 推理模型的配额下限 ====================

@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, DeepSeekProvider])
def test_max_tokens_has_reasoning_floor(cls):
    """思考过程也计入 max_tokens：传 100 时必须被抬到下限，否则正文一个字都出不来。"""
    assert getattr(cls, "MIN_MAX_TOKENS", 0) >= 1024, (
        f"{cls.__name__} 缺少推理配额下限：Agent 工具判定传 800 时会返回空串"
    )


def test_qwen_payload_raises_max_tokens_to_floor():
    provider = _provider(QwenProvider)

    payload = provider._build_payload([], max_tokens=100)

    assert payload["max_tokens"] == QwenProvider.MIN_MAX_TOKENS
    assert payload["max_tokens"] > 100


def test_qwen_payload_keeps_larger_max_tokens():
    """下限只做兜底，不能把调用方给的大配额压小。"""
    payload = _provider(QwenProvider)._build_payload([], max_tokens=8192)

    assert payload["max_tokens"] == 8192


def test_qwen_timeout_is_unified():
    """
    同步 / 异步 / 非流式必须用同一个超时。

    曾同步 120s、异步 180s：推理模型在网页聊天里能跑完、在 Agent 的同步链路里超时，
    表现成「同一个模型换个入口就失败」，排查时会先怀疑服务端。
    """
    import inspect

    assert QwenProvider.TIMEOUT >= 180

    src = inspect.getsource(QwenProvider)
    assert "timeout=120" not in src, "还有调用没用统一超时"
    assert src.count("timeout=self.TIMEOUT") == 3, "流式 / 异步流式 / 非流式三处都要改"


def test_tool_decision_budget_exceeds_provider_floor():
    """
    Agent 工具判定的配额必须**严格大于** provider 下限。

    曾两者都是 1024：下限套上去还是 1024，这道「第二道保险」在思考型模型上
    等于没加 —— 思考吃掉 600 token 时正文照样是空串。
    """
    from services import agent_service

    assert agent_service.TOOL_DECISION_MAX_TOKENS > QwenProvider.MIN_MAX_TOKENS


# ==================== QWEN_EXTRA_BODY 注入 ====================

def test_qwen_extra_body_injected(monkeypatch):
    """
    enable_thinking 的字段位置随部署方式不同，所以留了 JSON 注入口子。

    DashScope 用顶层字段，vLLM 用 chat_template_kwargs —— 写死任一种，
    在另一种部署上要么被忽略、要么 400。
    """
    monkeypatch.setattr(
        settings, "QWEN_EXTRA_BODY",
        '{"chat_template_kwargs": {"enable_thinking": false}}',
    )

    payload = _provider(QwenProvider)._build_payload([])

    assert payload["chat_template_kwargs"] == {"enable_thinking": False}


def test_qwen_extra_body_ignored_when_empty(monkeypatch):
    """
    留空 = 完全跟随服务端默认，不能往 payload 里塞空字段。

    必须显式 monkeypatch：.env 里现在**确实配了** QWEN_EXTRA_BODY（关闭思考），
    依赖真实配置会让这条用例随环境飘。
    """
    monkeypatch.setattr(settings, "QWEN_EXTRA_BODY", "")

    payload = _provider(QwenProvider)._build_payload([])

    assert "enable_thinking" not in payload
    assert "chat_template_kwargs" not in payload


def test_qwen_extra_body_invalid_json_does_not_crash(monkeypatch):
    """配置写错不能把聊天打挂，忽略并继续用默认行为。"""
    monkeypatch.setattr(settings, "QWEN_EXTRA_BODY", "{not json")

    payload = _provider(QwenProvider)._build_payload([])

    assert payload["model"] == "test-model"


# ==================== 异步流式必须和同步同一份 payload ====================

def _install_fake_async_stream(monkeypatch, lines, captured, status_code=200):
    """把 httpx.AsyncClient 换成返回固定 SSE 行的替身，并记录请求体。"""

    class _Response:
        def __init__(self):
            self.status_code = status_code

        async def aread(self):
            return b""

        async def aiter_lines(self):
            for line in lines:
                yield line

    class _Stream:
        async def __aenter__(self):
            return _Response()

        async def __aexit__(self, *args):
            return False

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, json=None, headers=None):
            captured.append(json)
            return _Stream()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


def _collect(async_gen):
    async def _run():
        return [chunk async for chunk in async_gen]

    return asyncio.run(_run())


def test_qwen_async_stream_shares_payload_with_sync(monkeypatch):
    """
    守卫：异步流式的请求体必须和同步链路一致（配额下限 + 思考开关）。

    基类 chat_stream_async 自己拼 payload，两样都没有。而**网页聊天的 SSE 主链路
    走的正是异步路径**（chat_service.call_llm_stream_async），症状就成了
    「网页关不掉 thinking、Agent 的同步链路反而关得掉」—— 同一 provider 两种行为。
    """
    monkeypatch.setattr(
        settings, "QWEN_EXTRA_BODY",
        '{"chat_template_kwargs": {"enable_thinking": false}}',
    )
    captured = []
    _install_fake_async_stream(
        monkeypatch,
        ['data:{"choices":[{"delta":{"content":"你"}}]}', "data:[DONE]"],
        captured,
    )

    chunks = _collect(
        _provider(QwenProvider).chat_stream_async(
            [{"role": "user", "content": "hi"}], max_tokens=100
        )
    )

    assert "".join(chunks) == "你"
    payload = captured[0]
    assert payload["max_tokens"] == QwenProvider.MIN_MAX_TOKENS
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["stream"] is True


def test_qwen_async_stream_parses_both_sse_formats(monkeypatch):
    """异步链路同样要能吃下 `data:{…}`（不带空格）的帧。"""
    _install_fake_async_stream(monkeypatch, [
        'data:{"choices":[{"delta":{"content":"你"}}]}',
        'data:{"choices":[]}',
        'data:{"choices":[{"delta":{"content":"好"}}]}',
        "data:[DONE]",
    ], [])

    chunks = _collect(
        _provider(QwenProvider).chat_stream_async([{"role": "user", "content": "hi"}])
    )

    assert "".join(chunks) == "你好"


# ==================== 文本端 / 视觉端的额外字段必须隔离 ====================

def test_vl_does_not_inherit_text_thinking_switch(monkeypatch):
    """
    文本端的 chat_template_kwargs 不能顺带打到视觉端点。

    Qwen2.5-VL 的 chat template 不认 enable_thinking，vLLM 大概率直接 400 ——
    也就是说「修好文本聊天」不应该把多模态链路弄挂。
    """
    monkeypatch.setattr(
        settings, "QWEN_EXTRA_BODY",
        '{"chat_template_kwargs": {"enable_thinking": false}}',
    )
    monkeypatch.setattr(settings, "QWEN_VL_EXTRA_BODY", "")

    payload = _provider(QwenVLProvider)._build_payload([])

    assert "chat_template_kwargs" not in payload
    assert "enable_thinking" not in payload


def test_vl_extra_body_reads_its_own_variable(monkeypatch):
    """视觉端要能独立配置，不被文本端覆盖。"""
    monkeypatch.setattr(settings, "QWEN_EXTRA_BODY", '{"enable_thinking": false}')
    monkeypatch.setattr(settings, "QWEN_VL_EXTRA_BODY", '{"top_k": 20}')

    assert _provider(QwenVLProvider)._build_payload([])["top_k"] == 20


def test_vision_model_name_single_source():
    """
    守卫：按名字解析（get_model_by_name）与按类型解析（get_model_config）必须
    给出**同一个模型名**。曾经前者用注册表里的小写名、后者用 .env 的大写名，
    同一台 vLLM 收到两个不同 id，排查时根本想不到是路由问题。
    """
    platform, _url, _key, by_name, vision = settings.get_model_by_name(settings.VISION_MODEL)
    by_type = settings.get_model_config("qwen_vl")

    assert platform == "qwen_vl", f"视觉模型解析到了 {platform} 平台"
    assert vision is True
    assert by_name == by_type[3], (
        f"两个入口解析出不同模型名：by_name={by_name!r} by_type={by_type[3]!r}"
    )
    assert by_name == settings.QWEN_VL_MODEL


def test_vision_model_not_advertised_until_gateway_ready():
    """
    视觉模型不能凭「配了 QWEN_API_KEY」就对前端宣称可用。

    50179 实测：带这把 key / 不带鉴权头都是 401 Unauthorized（网关层未开通）。
    若 available 仍为 True，前端让用户选中它，一点「简历截图分析」就是 401。
    开关是 QWEN_VL_ENABLED，网关开通后改 .env 即可，不用改代码。
    """
    entry = next(m for m in settings.AVAILABLE_MODELS if m["platform"] == "qwen_vl")

    assert settings.QWEN_VL_ENABLED is False, "本地 .env 未开通视觉端点，不应默认打开"
    assert entry["available"] is False


# ==================== 模型解析兜底 ====================

def test_missing_default_model_uses_available_not_hardcoded_qwen(monkeypatch):
    """
    模型名解析不出时必须挑「有凭证的平台」，不能硬编码 qwen。

    硬编码会导致 `.env` 指着 MiMo、实际在跑 Qwen 这种静默错配 ——
    排查时会先怀疑模型本身，而不是路由。
    """
    monkeypatch.setattr(settings, "AVAILABLE_MODELS", [
        {"name": "fake-mimo", "platform": "mimo", "available": True, "supports_vision": False},
    ])
    monkeypatch.setattr(settings, "DEFAULT_MODEL", "ghost-model")

    platform, _url, _key, name, _vision = settings.get_model_by_name("ghost-model")

    assert platform == "mimo"
    assert name == "fake-mimo"


def test_no_available_model_raises_config_error(monkeypatch):
    """
    一个凭证都没配：抛配置异常，比返回一个注定 401 的通道更早暴露问题。

    必须是 AppException 子类：裸 ValueError 不经过 AppException 处理器，
    会被全局兜底包成 500「服务器内部错误」，用户看不出只是 .env 少了一行 key。
    """
    monkeypatch.setattr(settings, "AVAILABLE_MODELS", [
        {"name": "gone", "platform": "mimo", "available": False, "supports_vision": False},
    ])
    monkeypatch.setattr(settings, "DEFAULT_MODEL", "ghost-model")

    with pytest.raises(ConfigException, match="没有任何可用的 LLM 凭证"):
        settings.get_model_by_name("ghost-model")


def test_config_missing_is_business_exception():
    """配置缺失走 ExceptionFactory，HTTP 503 而不是 500。"""
    exc = ExceptionFactory.config_missing("没有任何可用的 LLM 凭证")

    assert isinstance(exc, AppException)
    assert exc.status_code == 503
    assert exc.error_code == "CONFIG_001"


# ==================== 推理期空值（delta: null / message: null） ====================


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, QwenVLProvider, DeepSeekProvider])
def test_sync_stream_skips_null_delta_and_malformed_choices(monkeypatch, cls):
    """
    推理阶段偶发的 `delta: null` / 畸形 choices 必须跳过，不能打断整条流。

    实测：MiMo 与 Qwen 的同步 `chat_stream` 写成 `delta = ...get("delta", {})`，
    服务端返回 `"delta": null` 时得到 None，随后 `None.get` 触发 AttributeError，
    被外层包成 ModelCallException —— 已经收到的正文也无法继续，Agent 同步链路直接失败。
    异步路径早就写了 `or {}`，所以这是两条流式实现的口径漂移。
    """
    _install_fake_stream(monkeypatch, [
        'data:{"choices":[{"delta":null}]}',
        'data:{"choices":[null]}',
        'data:{"choices":[{"delta":"oops"}]}',
        'data:{"choices":[{"delta":{"content":"答"}}]}',
        'data:{"choices":[{"delta":{"content":"案"}}]}',
        "data:[DONE]",
    ])

    assert "".join(_provider(cls).chat_stream([{"role": "user", "content": "hi"}])) == "答案"


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, DeepSeekProvider])
def test_chat_null_message_becomes_empty_string(monkeypatch, cls):
    """
    非流式响应里 `message` 为 null 同样给空串，不能抛 `'NoneType' has no attribute get`。

    推理模型耗尽配额时 `content` 可能为 null（已有守卫），`message` 整个为 null
    属同类空值变体；返回空串让调用方走「空响应」分支，而不是中断成调用异常。
    """
    _install_fake_post(monkeypatch, {"choices": [{"message": None}]})

    assert _provider(cls).chat([{"role": "user", "content": "hi"}]) == ""


@pytest.mark.parametrize("cls", [MiMoProvider, QwenProvider, DeepSeekProvider])
def test_async_stream_skips_null_delta(monkeypatch, cls):
    """异步主链路同样要跳过 `delta: null` 与畸形 choices。"""
    _install_fake_async_stream(monkeypatch, [
        'data:{"choices":[{"delta":null}]}',
        'data:{"choices":[null]}',
        'data:{"choices":[{"delta":{"content":"好"}}]}',
        "data:[DONE]",
    ], [])

    chunks = _collect(_provider(cls).chat_stream_async([{"role": "user", "content": "hi"}]))

    assert "".join(chunks) == "好"
