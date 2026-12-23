"""LLM 工厂 + 容错 JSON 解析。

两个能力：
1. get_llm_by_type()：conf.yaml 打底 + ``BASIC_MODEL__<key>`` 环境变量覆盖 + 实例缓存
2. chat_json() / chat_text()：LLM 调用失败一律返回默认值，**绝不向上抛异常**
"""
import json
import logging
import os
import re
import time
from pathlib import Path

from services.advisor.config import load_env
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
import yaml

logger = logging.getLogger(__name__)

_CONF_PATH = Path(__file__).parent / "conf.yaml"
_KEY = {"basic": "BASIC_MODEL"}
_llm_cache: dict[str, ChatOpenAI] = {}


def _load_conf() -> dict:
    if not _CONF_PATH.exists():
        return {}
    try:
        with open(_CONF_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception as e:  # 配置坏了也不能让主流程挂掉
        logger.warning(f"[llm] conf.yaml 读取失败（忽略）: {e}")
        return {}


def _env_overrides(key: str) -> dict:
    load_env()  # 确保 .env 已加载（uv run 不会自动加载）
    prefix = f"{key}__"
    return {k[len(prefix):].lower(): v for k, v in os.environ.items() if k.startswith(prefix)}


def get_llm_by_type(llm_type: str = "basic") -> ChatOpenAI:
    load_env()
    if llm_type in _llm_cache:
        return _llm_cache[llm_type]

    key = _KEY.get(llm_type)
    if not key:
        raise ValueError(f"未知 LLM 类型: {llm_type}")

    merged = {**_load_conf().get(key, {}), **_env_overrides(key)}
    if merged.get("api_key") is not None:
        merged["api_key"] = str(merged["api_key"])
    merged.setdefault("max_retries", 3)

    if not merged.get("model"):
        raise ValueError("未配置 model，请检查 conf.yaml / .env")

    llm = ChatOpenAI(**merged)
    _llm_cache[llm_type] = llm
    logger.info(f"[llm] 已创建 LLM 实例: {merged.get('model')}")
    return llm


# ============ 容错解析 ============

try:  # json-repair 可选
    import json_repair as _json_repair
except ImportError:  # pragma: no cover
    _json_repair = None


def _loads(raw: str):
    """从 LLM 输出里尽力抠出 JSON：去围栏 → json.loads → json_repair 兜底。"""
    text = (raw or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.find("[")
    if start == -1 and end == -1:
        raise ValueError("输出中没有 JSON 结构")
    first = min(i for i in (start, end) if i != -1)
    text = text[first:]
    try:
        return json.loads(text)
    except Exception:
        if _json_repair is None:
            raise
        return _json_repair.loads(text)


def chat_json(llm: ChatOpenAI, system: str, user: str, default=None, tag: str = ""):
    """让 LLM 输出 JSON；解析失败或调用失败都返回 default。"""
    name = tag or "chat_json"
    from services.advisor.budget import charge

    if not charge("llm"):
        logger.warning(f"[llm] {name} 跳过：LLM 调用已达预算上限")
        return default
    started = time.monotonic()
    try:
        resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        return _loads(resp.content)
    except Exception as e:
        logger.warning(f"[llm] {name} 失败（返回默认值）: {e}")
        return default
    finally:
        # 每次调用都留耗时：整轮 189 秒的分布只能靠这些数字说话，
        # 否则「推理模型思考慢」永远是一句无法验证的猜测
        logger.info(f"[llm] {name} 耗时 {time.monotonic() - started:.1f}s")


def chat_text(llm: ChatOpenAI, system: str, user: str, default: str = "", tag: str = "") -> str:
    """让 LLM 输出自然语言；失败返回 default。"""
    name = tag or "chat_text"
    from services.advisor.budget import charge

    if not charge("llm"):
        logger.warning(f"[llm] {name} 跳过：LLM 调用已达预算上限")
        return default
    started = time.monotonic()
    try:
        resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        return (resp.content or "").strip() or default
    except Exception as e:
        logger.warning(f"[llm] {name} 失败（返回默认值）: {e}")
        return default
    finally:
        logger.info(f"[llm] {name} 耗时 {time.monotonic() - started:.1f}s")
