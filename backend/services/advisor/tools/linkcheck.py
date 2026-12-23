# -*- coding: utf-8 -*-
"""链接存活校验（闸门 2 的唯一网络入口）。

**为什么单独成模块**：闸门 2 是整条链路里唯一「必须联网才能判定」的环节。
把它关在一个模块里，断网演练时只要 `LINK_CHECK_ENABLED=false`，
其余逻辑一点都不用改。

三态而非两态：
- `ok=True`   → 200 且正文够长
- `ok=False`  → 404 / 410 / 451（判死，剔引用）
- `ok=None`   → 403 / 405 / 5xx / 超时（**无法判断**，照常引用）

把 403 当死链会误杀：很多站点对本机 IP 直接 403，但链接对人有效。
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import httpx

from services.advisor.config import get_env
from services.advisor.contract import (
    FETCH_CACHE_MAX,
    FETCH_CACHE_TTL,
    FETCH_TEXT_LEN,
    LINK_CHECK_LIMIT,
    LINK_CHECK_TIMEOUT,
    LINK_CHECK_WORKERS,
)

logger = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

DEAD_CODES = {404, 410, 451}
UNKNOWN_CODES = {401, 403, 405, 429}

_CACHE: dict[str, tuple[float, "LinkState"]] = {}
_LOCK = threading.Lock()


@dataclass(frozen=True)
class LinkState:
    status: int | None
    text: str
    ok: bool | None          # True / False / None(无法判断)


def _enabled() -> bool:
    return get_env("LINK_CHECK_ENABLED", "true").lower() not in ("0", "false", "no")


def _fetch(url: str, timeout: float) -> LinkState:
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout,
                          headers={"User-Agent": UA}) as client:
            resp = client.get(url)
        text = (resp.text or "")[:FETCH_TEXT_LEN]
        code = resp.status_code
        if code in DEAD_CODES:
            return LinkState(code, text, False)
        if code in UNKNOWN_CODES or code >= 500:
            return LinkState(code, text, None)
        if code >= 400:
            return LinkState(code, text, False)
        return LinkState(code, text, True)
    except Exception as exc:                       # noqa: BLE001
        logger.debug(f"[link] {url} 校验失败（按无法判断处理）: {exc}")
        return LinkState(None, "", None)


def check_urls(urls: list[str], *, limit: int = LINK_CHECK_LIMIT,
               workers: int = LINK_CHECK_WORKERS,
               timeout: float = LINK_CHECK_TIMEOUT) -> dict[str, LinkState]:
    """批量校验，返回 `{url: LinkState}`。未启用的 URL 不出现在结果里。

    单次构建最多校验 `limit` 个**新** URL（缓存命中不占额度），
    避免一次研究把 60 个链接全爬一遍把墙钟吃光（R7-5）。
    """
    uniq = [u for u in dict.fromkeys(urls or []) if u]
    if not uniq or not _enabled():
        return {}

    now = time.monotonic()
    todo: list[str] = []
    with _LOCK:
        for u in uniq:
            hit = _CACHE.get(u)
            if hit and now - hit[0] < FETCH_CACHE_TTL:
                continue
            todo.append(u)
        todo = todo[:limit]

    if todo:
        with ThreadPoolExecutor(max_workers=max(1, workers),
                                thread_name_prefix="advisor-link") as pool:
            states = list(pool.map(lambda u: _fetch(u, timeout), todo))
        with _LOCK:
            if len(_CACHE) + len(todo) > FETCH_CACHE_MAX:
                _CACHE.clear()
            stamp = time.monotonic()
            for u, st in zip(todo, states):
                _CACHE[u] = (stamp, st)

    out: dict[str, LinkState] = {}
    with _LOCK:
        for u in uniq:
            hit = _CACHE.get(u)
            if hit:
                out[u] = hit[1]
    return out


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
