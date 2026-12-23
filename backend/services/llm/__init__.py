# -*- coding: utf-8 -*-
"""
LLM Provider 抽象层
参考 LobeChat 的多模型 Provider 设计，解耦 chat_service.py 对 MiMo 的硬编码。

设计原则：
  - 基类 BaseLLMProvider 定义统一接口
  - MiMoProvider 实现 MiMo 具体调用
  - QwenProvider 实现通义千问系列（Qwen3 文本 + Qwen2.5-VL 多模态）
  - 未来新增 DeepSeek / Qwen 只需新增 provider 文件 + 注册
  - chat_service 只依赖抽象接口，不感知具体平台
"""
import httpx
import json
from typing import AsyncGenerator, Generator, Optional, Tuple
from core.config import settings
from core.exceptions import ModelCallException
from core.logger import get_logger

logger = get_logger("llm.provider")


class BaseLLMProvider:
    """LLM Provider 基类：定义统一接口"""

    platform_name: str = "base"
    supports_stream: bool = True
    supports_vision: bool = False

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model_name: str,
        supports_vision: bool = False,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model_name = model_name
        self.supports_vision = supports_vision

    def chat_stream(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        """流式调用，逐 token 返回内容"""
        raise NotImplementedError

    async def chat_stream_async(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """
        异步流式调用（OpenAI 兼容协议）。

        为什么需要它：同步 `chat_stream` 用 `httpx.Client` 阻塞等待，
        在 SSE 生成器里会**长期占用一个线程池线程**（一个用户聊天就锁一个线程）。
        换成 `AsyncClient` 后，等待 token 的时间不再占线程，并发能力由事件循环决定。

        子类只需保证 base_url / api_key / model_name 正确；
        协议差异（如推理模型的 reasoning_content）由子类覆盖本方法。
        """
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        try:
            async with httpx.AsyncClient(timeout=180) as client:
                async with client.stream("POST", self.base_url, json=payload, headers=headers) as response:
                    if response.status_code != 200:
                        body = await response.aread()
                        raise ModelCallException(
                            f"LLM 调用失败: HTTP {response.status_code}, "
                            f"响应: {body.decode('utf-8', errors='ignore')[:500]}"
                        )
                    # 官方格式是 "data: {...}"，不假设冒号后一定有空格
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            data = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = data.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        delta = choices[0].get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        content = delta.get("content") or ""
                        if content:
                            yield content
        except httpx.TimeoutException:
            raise ModelCallException("LLM 调用超时")
        except httpx.ConnectError:
            raise ModelCallException("无法连接 LLM 服务，请检查 API 配置")
        except ModelCallException:
            raise
        except Exception as e:  # noqa: BLE001
            raise ModelCallException(f"LLM 调用异常: {e}")

    def chat(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """非流式调用，返回完整响应"""
        raise NotImplementedError


class MiMoProvider(BaseLLMProvider):
    """
    MiMo Provider
    API URL: https://token-plan-cn.xiaomimimo.com/v1/chat/completions
    模型名全小写: mimo-v2.5 / mimo-v2.5-pro
    流式响应可能含空 choices chunk（推理阶段），解析时务必先判空
    """
    platform_name = "mimo"

    # 推理型模型的思考过程同样计入 max_tokens：配额给小了，chunk 全花在推理上，
    # 正文一个字都出不来（Agent 工具判定传 800 时，返回就可能是空串）。
    # 这里统一设下限，调用方不必知道模型是不是推理型。
    MIN_MAX_TOKENS = 1024

    def chat_stream(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "max_tokens": max(max_tokens, self.MIN_MAX_TOKENS),
        }

        try:
            with httpx.Client(timeout=90) as client:
                with client.stream("POST", self.base_url, json=payload, headers=headers) as response:
                    if response.status_code != 200:
                        error_body = response.read().decode("utf-8", errors="ignore")
                        raise ModelCallException(
                            f"LLM 调用失败: HTTP {response.status_code}, 响应: {error_body[:500]}"
                        )
                    for line in response.iter_lines():
                        # 官方格式是 "data: {...}"，不假设冒号后一定有空格。
                        # 写死 "data: " + line[6:] 时，网关若吐 "data:{...}"，
                        # 所有 chunk 会被静默 continue 掉（不进 except、不报错）
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            data = json.loads(data_str)
                            choices = data.get("choices") or []
                            # MiMo 推理阶段可能返回空 choices / delta=null，必须判空跳过，
                            # 不能把整条流打断成 ModelCallException
                            if not choices or not isinstance(choices[0], dict):
                                continue
                            delta = choices[0].get("delta")
                            if not isinstance(delta, dict):
                                continue
                            content = delta.get("content") or ""
                            if content:
                                yield content
                        except json.JSONDecodeError:
                            continue
        except httpx.TimeoutException:
            raise ModelCallException("LLM 调用超时")
        except httpx.ConnectError:
            raise ModelCallException("无法连接 LLM 服务，请检查 API 配置")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"LLM 调用异常: {str(e)}")

    def chat(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max(max_tokens, self.MIN_MAX_TOKENS),
        }

        try:
            with httpx.Client(timeout=90) as client:
                response = client.post(self.base_url, json=payload, headers=headers)
            if response.status_code != 200:
                error_body = response.text[:500]
                raise ModelCallException(
                    f"LLM 调用失败: HTTP {response.status_code}, 响应: {error_body}"
                )
            data = response.json()
            choices = data.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                raise ModelCallException(f"LLM 返回空 choices: {response.text[:300]}")
            # 推理阶段耗尽配额时 content / message 可能是 null：统一给空串，
            # 让调用方走「空响应」分支，而不是抛 KeyError、或把 None 拼进字符串变成 "None"
            message = choices[0].get("message")
            if not isinstance(message, dict):
                return ""
            return message.get("content") or ""
        except httpx.TimeoutException:
            raise ModelCallException("LLM 调用超时")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"LLM 调用异常: {str(e)}")


class DeepSeekProvider(MiMoProvider):
    """
    DeepSeek 官方 API Provider（OpenAI 兼容）。

    与 MiMo 的协议完全一致，因此直接继承复用流式/非流式解析，
    只额外处理一个差异：**base_url 的写法**。

    官方文档里 base_url 可以只写到域名（https://api.deepseek.com），
    但内部是按完整的 chat/completions 地址 POST 的，所以构造时统一补全。
    """
    platform_name = "deepseek"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model_name: str,
        supports_vision: bool = False,
    ):
        super().__init__(
            api_key=api_key,
            base_url=self._normalize_url(base_url),
            model_name=model_name,
            supports_vision=supports_vision,
        )

    # 推理型模型（deepseek-flash / deepseek-reasoner）会先流出一大段 reasoning_content。
    # 这段思考同样计入 max_tokens：实测 max_tokens=100 时 60 个 chunk 全是思考，
    # 正文一个字都没机会输出，所以给一个下限。
    MIN_MAX_TOKENS = 1024

    def chat_stream(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        """
        覆盖父类实现，差异只有一处：**丢弃 reasoning_content**。

        思考过程不是用户要的答案，直接 yield 会让聊天界面变成半屏思维链，
        而且它会把 max_tokens 挤占掉，导致正文缺失。
        """
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "max_tokens": max(max_tokens, self.MIN_MAX_TOKENS),
        }

        try:
            with httpx.Client(timeout=180) as client:
                with client.stream("POST", self.base_url, json=payload, headers=headers) as response:
                    if response.status_code != 200:
                        error_body = response.read().decode("utf-8", errors="ignore")
                        raise ModelCallException(
                            f"LLM 调用失败: HTTP {response.status_code}, 响应: {error_body[:500]}"
                        )
                    for line in response.iter_lines():
                        # 官方格式是 "data: {...}"，这里不假设冒号后一定有空格
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            data = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = data.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        delta = choices[0].get("delta")
                        if not isinstance(delta, dict):
                            continue
                        # 只取 content；reasoning_content 是思考过程，丢弃
                        content = delta.get("content") or ""
                        if content:
                            yield content
        except httpx.TimeoutException:
            raise ModelCallException("LLM 调用超时")
        except httpx.ConnectError:
            raise ModelCallException("无法连接 DeepSeek 服务，请检查网络与 API 配置")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"LLM 调用异常: {str(e)}")

    def chat(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """非流式：同样给足 max_tokens，避免思考把正文挤掉"""
        return super().chat(
            messages,
            temperature=temperature,
            max_tokens=max(max_tokens, self.MIN_MAX_TOKENS),
        )

    async def chat_stream_async(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """
        异步流式：基类已只取 `delta.content`，reasoning_content 自动被丢弃；
        这里只需保证 max_tokens 不低于下限（思考过程也计入配额）。
        """
        async for chunk in super().chat_stream_async(
            messages, temperature, max(max_tokens, self.MIN_MAX_TOKENS)
        ):
            yield chunk

    @staticmethod
    def _normalize_url(base_url: str) -> str:
        """把 https://api.deepseek.com[/v1] 补成 https://api.deepseek.com/v1/chat/completions"""
        url = (base_url or "").strip().rstrip("/")
        if not url:
            return url
        if url.endswith("/chat/completions"):
            return url
        if not url.endswith("/v1"):
            url += "/v1"
        return url + "/chat/completions"


# 导入 Qwen Provider
from .qwen_provider import QwenProvider, QwenVLProvider


# ===== Provider 注册表 =====
# 未来新增 Provider 只需在此注册
_PROVIDERS = {
    "mimo": MiMoProvider,
    "qwen": QwenProvider,
    "qwen_vl": QwenVLProvider,
    "deepseek": DeepSeekProvider,
}


def get_provider(model_name: str) -> BaseLLMProvider:
    """
    根据模型名获取对应 Provider 实例。
    使用 settings.get_model_by_name() 解析配置，再映射到具体 Provider 类。
    """
    platform, base_url, api_key, mname, supports_vision = settings.get_model_by_name(model_name)
    provider_cls = _PROVIDERS.get(platform)
    if not provider_cls:
        # 未知平台降级到 MiMo（兼容）
        logger.warning(f"未知平台 {platform}，降级使用 MiMo Provider")
        provider_cls = MiMoProvider
    return provider_cls(
        api_key=api_key,
        base_url=base_url,
        model_name=mname,
        supports_vision=supports_vision,
    )


def get_provider_by_type(model_type: str = "standard") -> BaseLLMProvider:
    """根据模型类型获取 Provider（standard / pro / vision / qwen / qwen_vl）"""
    platform, base_url, api_key, mname = settings.get_model_config(model_type)
    supports_vision = model_type in ("pro", "vision", "qwen_vl")
    provider_cls = _PROVIDERS.get(platform, MiMoProvider)
    return provider_cls(
        api_key=api_key,
        base_url=base_url,
        model_name=mname,
        supports_vision=supports_vision,
    )


def list_available_providers() -> list:
    """列出所有可用的 Provider 平台"""
    return list(_PROVIDERS.keys())
