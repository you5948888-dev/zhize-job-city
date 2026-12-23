"""统一的环境 / 配置加载层（已并入主项目）。

与独立版本的区别：不再维护第二套 .env。两边的 LLM 地址、模型、MySQL 库本来就是同一个，
这里把主项目的统一配置**桥接**成 advisor 沿用的旧变量名，做到「主项目改一处，这里自动跟随」。

优先级：进程真实环境变量 > 本目录 .env.local > 本目录 .env > 主项目 settings 桥接值
"""
import math
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from core.logger import get_logger

logger = get_logger("config")

# Windows 控制台默认 GBK：日志/输出里出现非 GBK 字符（如特殊破折号、emoji）会直接
# 抛 UnicodeEncodeError 打断整个研究流程。这里统一把标准输出切成 UTF-8。
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8")
            except Exception:  # noqa: BLE001  已重定向/已关闭的流不用管
                logger.debug("module 处忽略异常", exc_info=True)

_ROOT = Path(__file__).parent
_loaded = False

# advisor 沿用的旧变量名 → 主项目 settings 字段
_BRIDGE_MAP = {
    # LLM：改用 DeepSeek 官方 API。
    # 原因：内网 Qwen 在长任务里连续 504（每次重试约 60s），一次城市研究实测被拖到 693 秒。
    # 想切回内网：把下面三行换成 QWEN_*，或在 .env 里直接写 BASIC_MODEL__base_url / __model / __api_key。
    "BASIC_MODEL__base_url": "DEEPSEEK_BASE_URL",
    "BASIC_MODEL__model": "DEEPSEEK_MODEL",
    "BASIC_MODEL__api_key": "DEEPSEEK_API_KEY",
    "JOB_DB_HOST": "DB_HOST",
    "JOB_DB_PORT": "DB_PORT",
    "JOB_DB_USER": "DB_USER",
    "JOB_DB_PASSWORD": "DB_PASSWORD",
    "JOB_DB_NAME": "DB_NAME",
}


def _to_base_url(url: str) -> str:
    """
    主项目存的是**完整端点**（.../v1/chat/completions），
    而 langchain 的 ChatOpenAI 要的是**基础地址**（.../v1）——它会自己再拼 /chat/completions。
    不转换就会请求 .../chat/completions/chat/completions → HTTP 404。
    """
    cleaned = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if cleaned.endswith(suffix):
            return cleaned[: -len(suffix)]
    return cleaned


def _bridge_from_main_settings() -> None:
    """把主项目配置映射到 advisor 变量名（不覆盖已存在的环境变量）。"""
    try:
        from core.config import settings
    except Exception:  # 单独跑 CLI 且主项目不可用时，退回 self-conf
        return

    for advisor_key, main_attr in _BRIDGE_MAP.items():
        if os.environ.get(advisor_key):
            continue
        value = getattr(settings, main_attr, None)
        if not value:
            continue
        # LLM 地址需要做端点 → 基础地址的语义转换
        if advisor_key == "BASIC_MODEL__base_url":
            value = _to_base_url(str(value))
        os.environ[advisor_key] = str(value)


def load_env(force: bool = False) -> None:
    """加载本目录 .env / .env.local（幂等），随后桥接主项目配置。"""
    global _loaded
    if _loaded and not force:
        return
    load_dotenv(_ROOT / ".env", override=False)
    load_dotenv(_ROOT / ".env.local", override=False)
    _bridge_from_main_settings()
    _loaded = True


def get_env(name: str, default: str = "") -> str:
    """读取环境变量（自动先加载 .env）。空值一律返回 default。"""
    load_env()
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def _parse_number(name: str, default, cast):
    """数值型配置统一解析：非法值（含 nan/inf）告警并回落默认值。

    以前各模块 import 期直接 `int(get_env(...))` / `float(get_env(...))`，
    一个手滑的 typo 就让整个模块 import 失败，图编译/研究任务一起挂。
    """
    raw = get_env(name, str(default))
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        logger.warning(f"[config] {name}={raw!r} 非法，回落默认值 {default}")
        return default
    if isinstance(value, float) and not math.isfinite(value):
        logger.warning(f"[config] {name}={raw!r} 不是有限数，回落默认值 {default}")
        return default
    return value


def env_int(name: str, default: int) -> int:
    return _parse_number(name, int(default), int)


def env_float(name: str, default: float) -> float:
    return _parse_number(name, float(default), float)


def has_key(name: str) -> bool:
    return bool(get_env(name))


# import 即生效
load_env()
