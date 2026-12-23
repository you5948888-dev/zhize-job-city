# -*- coding: utf-8 -*-
"""
Qwen Provider - 通义千问系列（内网 vLLM 部署，OpenAI Chat Completions 协议）

模型名**以服务端 /v1/models 返回的 id 为准**，不要在这个文件里写死型号：
  - 文本模型：settings.QWEN_MODEL（默认 Qwen3.8-27B-FP8）
  - 多模态模型：settings.QWEN_VL_MODEL（默认 Qwen2.5-VL-32B-Instruct）

历史教训：docstring 曾写 Qwen3-32B-FP8，与实际部署的 27B 对不上，
排障时会先怀疑模型名，白走一圈。
"""
import httpx
import json
from typing import AsyncGenerator, Generator, Optional, List, Dict, Any
from . import BaseLLMProvider, logger
from core.config import settings
from core.exceptions import ModelCallException


class QwenProvider(BaseLLMProvider):
    """
    通义千问 Provider

    模型名由 settings 决定（见模块 docstring），本类不假设型号。

    API 格式：OpenAI Chat Completions 兼容（vLLM / DashScope 均可）
    """
    platform_name = "qwen"

    # 推理型模型的思考过程同样计入 max_tokens：Qwen3 默认 enable_thinking=True，
    # 配额给小了正文一个字都出不来（MiMo / DeepSeek 两个 provider 踩过同一个坑，
    # Agent 工具判定传 800 时返回空串）。这里给统一下限，调用方不必知道模型是否推理型。
    MIN_MAX_TOKENS = 1024

    # 单次调用超时（秒）。推理模型动辄几十秒，此前同步 120s、异步 180s，
    # 同一个模型「换条链路就超时」，排查时会先怀疑服务端。统一成一个值。
    TIMEOUT = 180

    # 额外请求字段的来源环境变量名。子类（VL）改成自己的变量，
    # 避免文本端的思考开关被无差别打到视觉端点上。
    EXTRA_BODY_ENV = "QWEN_EXTRA_BODY"

    def _build_headers(self) -> dict:
        """构建请求头"""
        headers = {
            "Content-Type": "application/json",
        }
        # Qwen API 可能需要 API Key
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _build_payload(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        stream: bool = False,
    ) -> dict:
        """构建请求体（统一在这里套配额下限 + 注入额外字段，两个调用方不必各自记得）"""
        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": stream,
            "temperature": temperature,
            "max_tokens": max(max_tokens, self.MIN_MAX_TOKENS),
        }
        payload.update(self._extra_body())
        return payload

    def _extra_body(self) -> dict:
        """
        从 settings.QWEN_EXTRA_BODY 注入额外请求字段（JSON 字符串）。

        为什么留这个口子：Qwen3 默认 enable_thinking=True，思考过程也算进
        max_tokens，既慢又贵；但「关掉思考会不会掉效果」不能拍脑袋决定，而且
        字段位置取决于部署方式 —— DashScope 用顶层 enable_thinking，vLLM 用
        chat_template_kwargs.enable_thinking。写死任何一种，在另一种部署上
        要么被忽略、要么直接 400。

        所以做成环境变量，实测后再定：
            QWEN_EXTRA_BODY={"enable_thinking": false}
            QWEN_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}

        实测（内网 50178 vLLM + Qwen3.8-27B-FP8）：
          - chat_template_kwargs 生效：reasoning_tokens 43 → 0，正文不再被思考挤掉
          - 顶层 enable_thinking 被**静默忽略**（响应与基线逐字一致，不报错）
        """
        return self._parse_extra_body(getattr(settings, self.EXTRA_BODY_ENV, ""))

    def _parse_extra_body(self, raw: str) -> dict:
        """把 JSON 字符串解析成 dict；非法值一律忽略（配置写错不能把聊天打挂）"""
        raw = raw or ""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            logger.warning(f"[qwen] {self.EXTRA_BODY_ENV} 不是合法 JSON，已忽略: {e}")
            return {}
        if not isinstance(data, dict):
            logger.warning(f"[qwen] {self.EXTRA_BODY_ENV} 必须是 JSON 对象，已忽略")
            return {}
        return data

    def _build_multimodal_content(
        self,
        text: str,
        images: Optional[List[Dict[str, str]]] = None,
    ) -> Any:
        """
        构建多模态内容
        
        Args:
            text: 文本内容
            images: 图片列表，每个元素包含 {"url": "..."} 或 {"base64": "...", "mime_type": "image/jpeg"}
        
        Returns:
            纯文本返回字符串，多模态返回列表
        """
        if not images:
            return text
        
        content = []
        
        # 添加文本部分
        if text:
            content.append({
                "type": "text",
                "text": text,
            })
        
        # 添加图片部分
        for img in images:
            if "url" in img:
                # URL 图片
                content.append({
                    "type": "image_url",
                    "image_url": {"url": img["url"]},
                })
            elif "base64" in img:
                # Base64 图片
                mime_type = img.get("mime_type", "image/jpeg")
                data_url = f"data:{mime_type};base64,{img['base64']}"
                content.append({
                    "type": "image_url",
                    "image_url": {"url": data_url},
                })
        
        return content

    def chat_stream(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        """流式调用 Qwen API"""
        headers = self._build_headers()
        payload = self._build_payload(messages, temperature, max_tokens, stream=True)

        try:
            with httpx.Client(timeout=self.TIMEOUT) as client:
                with client.stream("POST", self.base_url, json=payload, headers=headers) as response:
                    if response.status_code != 200:
                        error_body = response.read().decode("utf-8", errors="ignore")
                        raise ModelCallException(
                            f"Qwen 调用失败: HTTP {response.status_code}, 响应: {error_body[:500]}"
                        )
                    
                    for line in response.iter_lines():
                        # 官方格式是 "data: {...}"，不假设冒号后一定有空格：
                        # 写死 "data: " + line[6:] 时，网关若吐 "data:{...}"，
                        # 所有 chunk 会被静默 continue 掉 —— 一个字都不出且不报错
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        
                        try:
                            data = json.loads(data_str)
                            choices = data.get("choices") or []
                            if not choices or not isinstance(choices[0], dict):
                                continue

                            # 推理阶段可能返回 delta=null：必须跳过，不能打断整条流
                            delta = choices[0].get("delta")
                            if not isinstance(delta, dict):
                                continue
                            content = delta.get("content") or ""
                            if content:
                                yield content
                        except json.JSONDecodeError:
                            continue
                            
        except httpx.TimeoutException:
            raise ModelCallException(f"Qwen 调用超时（{self.TIMEOUT}秒）")
        except httpx.ConnectError:
            raise ModelCallException("无法连接 Qwen 服务，请检查 API 配置")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"Qwen 调用异常: {str(e)}")

    async def chat_stream_async(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """
        异步流式调用 Qwen API。

        为什么必须覆盖基类：基类自己拼 payload，既不会套 MIN_MAX_TOKENS 下限，
        也不会调用 `_extra_body()`。而**网页聊天的 SSE 主链路走的正是这条异步路径**
        （chat_service.call_llm_stream_async），结果是「网页关不掉 thinking、
        Agent 的同步链路反而关得掉」—— 同一个 provider 两条路径行为不同，
        线上表现是同一个问题时好时坏，排查成本极高。

        请求体统一由 `_build_payload` 生成，与 `chat` / `chat_stream` 共用同一份逻辑。
        """
        headers = self._build_headers()
        payload = self._build_payload(messages, temperature, max_tokens, stream=True)

        try:
            async with httpx.AsyncClient(timeout=self.TIMEOUT) as client:
                async with client.stream("POST", self.base_url, json=payload, headers=headers) as response:
                    if response.status_code != 200:
                        body = await response.aread()
                        raise ModelCallException(
                            f"Qwen 调用失败: HTTP {response.status_code}, "
                            f"响应: {body.decode('utf-8', errors='ignore')[:500]}"
                        )

                    async for line in response.aiter_lines():
                        # 同同步链路：不假设 "data:" 后一定有空格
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
                        # 只取 content：reasoning_content 是思考过程，不是答案
                        content = delta.get("content") or ""
                        if content:
                            yield content

        except httpx.TimeoutException:
            raise ModelCallException(f"Qwen 调用超时（{self.TIMEOUT}秒）")
        except httpx.ConnectError:
            raise ModelCallException("无法连接 Qwen 服务，请检查 API 配置")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"Qwen 调用异常: {str(e)}")

    def chat(
        self,
        messages: list,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """非流式调用 Qwen API"""
        headers = self._build_headers()
        payload = self._build_payload(messages, temperature, max_tokens, stream=False)

        try:
            with httpx.Client(timeout=self.TIMEOUT) as client:
                response = client.post(self.base_url, json=payload, headers=headers)
            
            if response.status_code != 200:
                error_body = response.text[:500]
                raise ModelCallException(
                    f"Qwen 调用失败: HTTP {response.status_code}, 响应: {error_body}"
                )
            
            data = response.json()
            choices = data.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                raise ModelCallException(f"Qwen 返回空 choices: {response.text[:300]}")
            
            # 推理阶段耗尽配额时 content / message 可能是 null：统一给空串，
            # 让调用方走「空响应」分支，而不是抛 KeyError、或把 None 拼进字符串变成 "None"
            message = choices[0].get("message")
            if not isinstance(message, dict):
                return ""
            return message.get("content") or ""
            
        except httpx.TimeoutException:
            raise ModelCallException(f"Qwen 调用超时（{self.TIMEOUT}秒）")
        except ModelCallException:
            raise
        except Exception as e:
            raise ModelCallException(f"Qwen 调用异常: {str(e)}")

    def chat_with_images(
        self,
        text: str,
        images: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """
        多模态对话（图片+文本）

        ⚠️ 当前**无调用方**：聊天主链路的图片是在 messages 里直接构造成
        `{"type": "image_url", ...}` 的（见 chat_service._build_multimodal_content），
        不需要这个便利方法。保留仅为外部脚本可能的使用，新代码请勿依赖。
        
        Args:
            text: 用户文本问题
            images: 图片列表 [{"url": "..."}, {"base64": "...", "mime_type": "..."}]
            system_prompt: 系统提示词
            temperature: 温度参数
            max_tokens: 最大生成长度
        
        Returns:
            模型回复文本
        """
        messages = []
        
        # 系统提示
        if system_prompt:
            messages.append({
                "role": "system",
                "content": system_prompt,
            })
        
        # 用户消息（多模态）
        user_content = self._build_multimodal_content(text, images)
        messages.append({
            "role": "user",
            "content": user_content,
        })
        
        return self.chat(messages, temperature, max_tokens)

    def chat_with_images_stream(
        self,
        text: str,
        images: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        """
        多模态流式对话（图片+文本）
        
        Args:
            text: 用户文本问题
            images: 图片列表
            system_prompt: 系统提示词
            temperature: 温度参数
            max_tokens: 最大生成长度
        
        Yields:
            流式文本片段
        """
        messages = []
        
        if system_prompt:
            messages.append({
                "role": "system",
                "content": system_prompt,
            })
        
        user_content = self._build_multimodal_content(text, images)
        messages.append({
            "role": "user",
            "content": user_content,
        })
        
        yield from self.chat_stream(messages, temperature, max_tokens)


class QwenVLProvider(QwenProvider):
    """
    Qwen VL（Vision-Language）Provider
    专门用于多模态场景，supports_vision = True
    """
    supports_vision = True
    platform_name = "qwen_vl"

    # 思考开关是给 Qwen3 **文本**模型调的：`chat_template_kwargs` 会进到
    # Qwen2.5-VL 的 chat template，该模板不认这个参数，vLLM 大概率直接 400。
    # 所以视觉端用独立变量，默认留空 —— 文本端的配置不能顺带把多模态打挂。
    EXTRA_BODY_ENV = "QWEN_VL_EXTRA_BODY"


# 导出
__all__ = ["QwenProvider", "QwenVLProvider"]
