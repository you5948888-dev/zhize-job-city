# -*- coding: utf-8 -*-
"""三道闸门（P39–P44 / 融合方案 §7）：防编造的全部逻辑。

| 闸门 | 拦什么 | 失败后果 |
|---|---|---|
| 1 白名单 | 链接是**编的** | 剥链接 → L0 估值 |
| 2 存活   | 链接**死了/漂移** | 剔引用，数字留（L2） |
| 3 回验   | 链接真但**数字对不上** | 降级为估值 + note |

**必须分开记**：合成一个扣分就分不清该修哪一段。
顺序也固定：便宜的先做（内存比对 → 网络 → 需要补爬）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from services.advisor.contract import VerifyLevel
from services.advisor.provenance import (
    Whitelist,
    assign_level,
    domain_of,
    pair_in_source,
)

# 判失效的状态码；403/405/5xx 属于「无法判断」，不能判死（R7-6）
DEAD_CODES = {404, 410, 451}
UNKNOWN_CODES = {401, 403, 405, 429}


@dataclass
class LinkVerdict:
    state: str                 # ok / dead / unknown
    reason: str = ""

    @property
    def alive(self) -> bool:
        return self.state == "ok"


def link_alive(status: int | None, text: str, keywords: list[str] | None = None) -> LinkVerdict:
    """闸门 2（P41 / R7-6 / R7-7）。三态：ok / dead / unknown。

    - 404/410/451 → dead
    - 403/405/401/429 与 5xx → unknown（照常引用，不判死）
    - 200 但正文 <100 字，或有 keywords 但一个都没命中 → dead（漂移）
    """
    if status is None:
        return LinkVerdict("unknown", "无响应")
    if status in DEAD_CODES:
        return LinkVerdict("dead", f"HTTP {status}")
    if status in UNKNOWN_CODES or status >= 500:
        return LinkVerdict("unknown", f"HTTP {status} 无法判断")
    if status >= 400:
        return LinkVerdict("dead", f"HTTP {status}")
    body = (text or "").strip()
    if len(body) < 100:
        return LinkVerdict("dead", "正文过短")
    if keywords:
        hit = [k for k in keywords if k and k in body]
        if not hit:
            return LinkVerdict("dead", "正文不含关键词（疑似漂移）")
    return LinkVerdict("ok", "")


@dataclass
class VerifyOutcome:
    verify_level: VerifyLevel
    url: str
    link_ok: bool | None            # True / False / None（无法判断）
    value_hit: bool
    estimate: bool
    note: str = ""
    gates: dict[str, str] = field(default_factory=dict)


def verify_item(*, url: str, lo: float, hi: float, source_text: str,
                whitelist: Whitelist, status: int | None = None,
                page_text: str = "", keywords: list[str] | None = None,
                refetch=None, supplement_budget: int = 6) -> VerifyOutcome:
    """三道闸门串联（P39–P44）。

    `refetch(url) -> (status, text)`：闸门 3 未命中时补爬一次（同 URL 只爬一次，
    单次构建最多补爬 6 个新 URL，R7-5）。补爬失败按未命中处理，不抛异常。
    """
    gates: dict[str, str] = {}

    # —— 闸门 1：白名单（便宜，先做）——
    if not whitelist.contains(url):
        rebound, note = whitelist.resolve(url, "")
        gates["gate1"] = "fail"
        return VerifyOutcome(VerifyLevel.L0, "", None, False, True,
                             note or "unbound:url_not_in_whitelist", gates)
    gates["gate1"] = "pass"

    # —— 闸门 2：链接存活 ——
    verdict = link_alive(status, page_text, keywords)
    gates["gate2"] = verdict.state

    # —— 闸门 3：数值回验 ——
    hit = pair_in_source(lo, hi, page_text if page_text else source_text)
    if not hit and refetch is not None and supplement_budget > 0:
        try:
            new_status, new_text = refetch(url)
            if new_status:
                verdict = link_alive(new_status, new_text, keywords)
                gates["gate2"] = verdict.state
            hit = pair_in_source(lo, hi, new_text or "")
            gates["gate3"] = "hit_after_refetch" if hit else "miss"
        except Exception:                      # noqa: BLE001 - 补爬失败不影响主流程
            gates["gate3"] = "refetch_failed"
    else:
        gates["gate3"] = "hit" if hit else "miss"

    # unknown（403/405/5xx）必须传 None，不能压成 False —— 否则会把「无法判断」判成死链
    alive = True if verdict.state == "ok" else (None if verdict.state == "unknown" else False)
    level = assign_level(url=url, link_alive=alive, value_hit=hit,
                         domain=domain_of(url))
    note = ""
    if not hit:
        note = "数值未在源文本命中"
    elif not verdict.alive:
        note = f"链接{verdict.state}，仅保留数字"
    return VerifyOutcome(level, url, verdict.alive, hit, not level.computable, note, gates)
