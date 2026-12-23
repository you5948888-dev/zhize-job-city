# -*- coding: utf-8 -*-
"""溯源层（P35–P36 / R7-x / 融合方案 §7）：五级 L0–L4 与数值回验。

**核心纪律**：白名单只从工具实例的**实际返回**里读，绝不从模型回复里读。
模型没有输出 URL 的能力，就谈不上编造 —— 所以抽取阶段要求模型只回引 `[n]`，
URL 由代码按编号回填；白名单是第二道防线，用于校验代码回填后被篡改的情况。

五级：
    L0 无 url / 估值        L1 有 url 未校验
    L2 链接存活 + 正文相关   L3 数值在源文本命中   L4 L3 + 权威域名
只有 L3+ 允许进计算（AC-04），只有 L3+ 允许进引用（AC-05）。
"""
from __future__ import annotations

import re
import unicodedata

from services.advisor.contract import EstSource, Provenance, VerifyLevel

# 权威域名：政策/统计/头部招聘站。命中即 L4（可信度满分）
AUTHORITATIVE_DOMAINS = {
    "stats.gov.cn", "gov.cn", "mohrss.gov.cn", "zhipin.com",
    "zhaopin.com", "51job.com", "liepin.com", "nowcoder.com",
}

_DASHES = "~～—–−ー"
_NORM_RE = re.compile(r"\s+")


def norm_text(text: str) -> str:
    """归一化：NFKC（全角→半角）→ 小写 → 去空白 → 各种破折号统一为 `-`。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = _NORM_RE.sub("", t)
    for d in _DASHES:
        t = t.replace(d, "-")
    return t.replace("到", "-").replace("至", "-")


def _num_variants(value: float) -> set[str]:
    """一个数字的合法写法：原样 / 千分位 / k / 万。"""
    out: set[str] = set()
    if value <= 0:
        return out
    if abs(value - round(value)) < 1e-9:
        i = int(round(value))
        out.add(str(i))
        out.add(f"{i:,}")
        if i % 1000 == 0 and 1000 <= i < 1_000_000:
            out.add(f"{i // 1000}k")
        if i % 10000 == 0 and i >= 10000:
            out.add(f"{i // 10000}万")
    else:
        out.add(f"{value:g}")
    return out


def _pair_variants(lo: float, hi: float) -> set[str]:
    """区间整体写法：`7000-8000` / `7,000-8,000` / `7-8k` / `30-36万`。"""
    out: set[str] = set()
    lo_i, hi_i = int(round(lo)), int(round(hi))
    out.add(f"{lo_i}-{hi_i}")
    out.add(f"{lo_i:,}-{hi_i:,}")
    if lo_i % 1000 == 0 and hi_i % 1000 == 0:
        out.add(f"{lo_i / 1000:g}-{hi_i / 1000:g}k")
    if lo_i % 10000 == 0 and hi_i % 10000 == 0:
        out.add(f"{lo_i / 10000:g}-{hi_i / 10000:g}万")
    return out


def _variant_hit(text: str, variant: str) -> bool:
    """变体按「数字边界」命中：`8000` 不能命中 `18000`，`8k` 不能命中 `18k`。"""
    if not variant:
        return False
    pattern = (r"(?<![0-9])" + re.escape(variant)
               + r"(?![0-9]|[.,][0-9]|[万千百kK])")
    return re.search(pattern, text) is not None


def value_in_source(value: float, text: str) -> bool:
    """单个数字是否能在源文本里按变体命中（R7-3）。无源文本 → 保守判未命中。"""
    if not text or value is None or value <= 0:
        return False
    t = norm_text(text)
    return any(_variant_hit(t, v) for v in _num_variants(float(value)))


def pair_in_source(lo: float, hi: float, text: str) -> bool:
    """区间回验（R7-3）：整体命中 **或** 上下限分别命中。

    只验「有真实链接且模型未自标估值」的条目；这里只负责判定，筛选由调用方做。
    """
    if not text or not lo or not hi:
        return False
    t = norm_text(text)
    if any(_variant_hit(t, v) for v in _pair_variants(float(lo), float(hi))):
        return True
    return value_in_source(lo, text) and value_in_source(hi, text)


def assign_level(*, url: str, link_alive: bool | None, value_hit: bool,
                 domain: str = "") -> VerifyLevel:
    """合成五级（融合方案 §7）。

    `link_alive` 允许 `None`（未校验 / 403 无法判断），三态不能压成两态：
    - 没 url → L0
    - 判死（False）→ 数字命中保留 L2，否则 L1（**剔引用**）
    - 命中 → L3（权威域名 L4），即使未做存活校验
    - 未命中但存活 → L2；未命中且未校验 → L1
    """
    if not url:
        return VerifyLevel.L0
    if link_alive is False:
        return VerifyLevel.L2 if value_hit else VerifyLevel.L1
    if value_hit:
        return VerifyLevel.L4 if is_authoritative(domain or domain_of(url)) else VerifyLevel.L3
    return VerifyLevel.L2 if link_alive else VerifyLevel.L1


def domain_of(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url or "", re.I)
    host = (m.group(1) if m else "").lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def is_authoritative(domain: str) -> bool:
    d = (domain or "").lower()
    return any(d == a or d.endswith("." + a) for a in AUTHORITATIVE_DOMAINS)


# ============================================================ 白名单（每步新建）

class Whitelist:
    """一步（一城 × 一 role）的 URL 白名单。

    **必须每步新建实例**：全局单例会让上一步的链接留在记录里，白名单形同虚设（R7-2）。
    """

    def __init__(self) -> None:
        self._urls: set[str] = set()
        self._snippets: list[tuple[str, str, str]] = []   # [(url, title, summary)]

    def record(self, results: list[dict]) -> None:
        for r in results or []:
            url = (r.get("url") or "").strip()
            if url:
                self._urls.add(url)
            text = " ".join(str(r.get(k) or "") for k in ("title", "snippet", "content"))
            if text.strip():
                self._snippets.append((url, r.get("title") or "", text))

    def record_urls(self, urls: list[str]) -> None:
        """只登记 URL（本地岗位库这类「没有摘要、但 URL 确实来自工具返回」的来源）。"""
        for u in urls or []:
            u = (u or "").strip()
            if u:
                self._urls.add(u)

    def __len__(self) -> int:
        return len(self._urls)

    def contains(self, url: str) -> bool:
        return (url or "").strip() in self._urls

    def resolve(self, url: str, company: str = "") -> tuple[str, str]:
        """两级绑定（P35/P36）：URL 精确匹配 → 公司核心名反查 → 失败给空。

        返回 `(url, note)`；note 非空表示降级原因，必须进报告的估值标记。
        """
        if self.contains(url):
            return url.strip(), ""
        if company and len(company) >= 4:
            for url_, title, text in self._snippets:
                if url_ and company_in_text(company, f"{title} {text}"):
                    return url_, "unbound:url_rebound_by_company"
            return "", "unbound:company_core_not_found"
        return "", "unbound:no_url"


# ============================================================ 公司名三级匹配（P36）

_REGION_PREFIX = re.compile(
    r"^(北京|上海|广州|深圳|杭州|成都|武汉|南京|西安|苏州|天津|重庆|长沙|郑州|青岛|"
    r"合肥|厦门|福州|济南|大连|宁波|无锡|东莞|佛山|沈阳|昆明|南昌|贵阳|太原|石家庄)"
)
_CORP_SUFFIX = re.compile(
    r"(股份有限公司|有限责任公司|有限公司|股份公司|集团|控股|科技|技术|信息|网络|"
    r"电子商务|文化|传媒|服务|中心|公司)$"
)


def company_core(name: str) -> str:
    """剥地域前缀与公司后缀，得到「字节跳动」这种核心名（≥3 字才算数）。"""
    core = (name or "").strip()
    core = _REGION_PREFIX.sub("", core)
    for _ in range(3):
        new = _CORP_SUFFIX.sub("", core)
        if new == core:
            break
        core = new
    return core if len(core) >= 3 else ""


def _lcs_len(a: str, b: str) -> int:
    """最长公共子串长度（连续），用于三级匹配的最后一级。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for ch in a:
        cur = [0] * (len(b) + 1)
        for j, cj in enumerate(b, 1):
            if ch == cj:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def company_in_text(company: str, text: str) -> bool:
    """三级匹配（甲-5）：全称精确 → 核心名命中 → 最长公共子串 ≥4。"""
    if not company or not text:
        return False
    if company in text:
        return True
    core = company_core(company)
    if core and core in text:
        return True
    return bool(core) and _lcs_len(core, text) >= 4


def estimated_provenance(source: EstSource, note: str) -> Provenance:
    return Provenance(verify_level=VerifyLevel.L0, is_estimate=True,
                      estimate_source=source, note=note[:120])
