# -*- coding: utf-8 -*-
"""日志脱敏：字段白名单 + 正则掩码。

为什么要有这个文件：现在「登录密码没进日志」是**碰巧**——
中间件只记 GET query，而登录是 POST。哪天有人顺手改成记 body，
password / token / 身份证就会整段落进 `log_entries.request_params`，
而且没人会立刻发现（日志表只有管理员看）。

口径（与 docs/日志规范.md 一致）：
  1. **键名命中**一律打码，不看值（`password`、`token`、`authorization`…）；
  2. 字符串值再过一遍正则（手机号 / 邮箱 / 身份证 / Bearer token），
     防止敏感信息藏在 `message`、`error_detail` 这类自由文本里；
  3 **不做可逆加密**：日志不需要还原原值，掩码就够；
  4. 单值超过 `MAX_VALUE_LEN` 截断，避免大 payload 把表撑爆。
"""
import re
from typing import Any, Dict

MASK = "***"

# 键名命中即打码（小写比较，包含匹配：`user_password` / `access_token` 都能命中）
SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
    "id_card",
    "idcard",
    "bank_card",
    "phone",
    "mobile",
)

MAX_VALUE_LEN = 200
MAX_ITEMS = 50

# 值的正则掩码：这些形状本身就是个人信息，键名再正常也不能原样落库。
# 不能用 `\b`：Python 正则里中文属于 `\w`，"手机号13800138000" 这类中文紧贴
# 数字/邮箱的写法没有词边界，整条都会漏脱敏；改用 ASCII 字母数字的前后断言。
_PATTERNS = (
    # 手机号（中国大陆）：138****8000
    (re.compile(r"(?<![0-9A-Za-z])(1[3-9]\d)\d{4}(\d{4})(?![0-9A-Za-z])"), r"\1****\2"),
    # 邮箱：只留首字母与域名后缀
    (
        re.compile(
            r"(?<![A-Za-z0-9_.+-])([A-Za-z0-9_.+-])[A-Za-z0-9_.+-]*"
            r"@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)"
        ),
        r"\1***@\2",
    ),
    # 身份证：保留前 6 后 4（地区码 + 尾号，中间生日打码）
    (
        re.compile(r"(?<![0-9A-Za-z])(\d{6})\d{8}(\d{3}[\dXx])(?![0-9A-Za-z])"),
        r"\1********\2",
    ),
    # 各种 Bearer / 长 token（支持 `token=...` / `token: ...` 写法）
    (
        re.compile(r"(?i)(?<![A-Za-z0-9])(bearer)\s+[A-Za-z0-9._\-]{12,}"),
        r"\1 ***",
    ),
    (
        re.compile(
            r"(?i)(?<![A-Za-z0-9])(token)\s*(?:[:=]\s*|\s+)[A-Za-z0-9._\-]{12,}"
        ),
        r"\1 ***",
    ),
)


def redact_text(value: Any, max_len: int = MAX_VALUE_LEN) -> str:
    """字符串脱敏 + 截断。非字符串按 str() 处理。"""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    if len(text) > max_len:
        text = text[:max_len] + "…"
    return text


def _is_sensitive_key(key: str) -> bool:
    k = str(key).lower()
    return any(part in k for part in SENSITIVE_KEY_PARTS)


def redact_dict(data: Any, _depth: int = 0) -> Dict[str, Any]:
    """字典脱敏。只做一层层浅拷贝，不改原对象（调用方还要用原值）。"""
    if not isinstance(data, dict):
        return {}
    if _depth > 2:  # 日志不该记录深层嵌套，超过两层直接收敛
        return {"_truncated": True}

    out: Dict[str, Any] = {}
    for idx, (key, value) in enumerate(data.items()):
        if idx >= MAX_ITEMS:
            out["_truncated"] = f"还有 {len(data) - MAX_ITEMS} 个字段"
            break
        if _is_sensitive_key(key):
            out[key] = MASK
        elif isinstance(value, dict):
            out[key] = redact_dict(value, _depth + 1)
        elif isinstance(value, (list, tuple)):
            out[key] = [
                redact_dict(v, _depth + 1) if isinstance(v, dict) else redact_text(v, 80)
                for v in list(value)[:MAX_ITEMS]
            ]
        elif value is None or isinstance(value, (int, float, bool)):
            out[key] = value
        else:
            out[key] = redact_text(value)
    return out
