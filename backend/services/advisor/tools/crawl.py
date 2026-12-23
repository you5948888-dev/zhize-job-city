"""网页抓取工具：Jina Reader 优先，直连兜底。失败返回空串。

约束 3：不破解验证码、不伪造身份绕过反爬。抓不到就是抓不到，交给上层降级。
"""
import logging

import requests
from services.advisor.config import env_int, get_env

logger = logging.getLogger(__name__)

_TIMEOUT = env_int("CRAWL_TIMEOUT", 15)
_MAX_LEN = env_int("CRAWL_MAX_LEN", 4000)
_UA = get_env(
    "CRAWL_UA",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
)


def _jina(url: str) -> str:
    try:
        resp = requests.get(f"https://r.jina.ai/{url}", timeout=_TIMEOUT)
        if resp.status_code == 200 and resp.text:
            logger.info(f"[crawl] Jina 抓取成功: {url}")
            return resp.text[:_MAX_LEN]
    except Exception as e:
        logger.warning(f"[crawl] Jina 失败: {e}")
    return ""


def _direct(url: str) -> str:
    try:
        resp = requests.get(url, timeout=_TIMEOUT, headers={"User-Agent": _UA})
        resp.raise_for_status()
        return resp.text[:_MAX_LEN]
    except Exception as e:
        logger.warning(f"[crawl] 直连失败: {e}")
        return ""


def crawl_page(url: str, use_jina: bool = True) -> str:
    """抓取网页可读内容。任何失败返回 ''。"""
    if not url:
        return ""
    from services.advisor.budget import charge

    if not charge("fetch"):
        logger.warning("[crawl] 抓取调用已达预算上限，跳过该页")
        return ""
    if use_jina:
        text = _jina(url)
        if text:
            return text
    return _direct(url)
