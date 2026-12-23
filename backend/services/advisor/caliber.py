# -*- coding: utf-8 -*-
"""口径层（P13 / P30 / P31 / P34 / P43）：口径字符串与校验规则**同源**。

口径只写进 prompt 等于提示词，不是需求 —— 模型一次自由发挥就会把整租和合租
混在一起，而报告上看不出来。所以这里的常量既下发给采集端，也作为后处理的
校验参数（P13 断言：N7 读到的口径 == 计划里的口径）。

**接入状态（v2.4.3）**：`classify_rent` / `classify_living` / `CALIBERS` 已生效；
`dedup_*` / `check_counts` / `rent_summary` **尚未接入主链路** —— 采集层已有
`_merge_unique` 去重，再挂一层会改变现有计数语义。这几项保留作后续替换，
不要误以为已经生效。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from services.advisor.calc import dispersion_factor, split_rent_by_caliber
from services.advisor.contract import (
    COST_KEEP_LIMIT,
    MIN_COST_SAMPLES,
    MIN_DOMAINS,
    MIN_REAL_JOBS,
    SALARY_MAX,
    SALARY_MIN,
    CostKind,
)

# ============================================================ 一、口径常量（唯一定义处）

CALIBERS: dict[str, str] = {
    "jobs": "社招/校招，排除实习；薪资需为月薪或可折算；每城 ≥3 条真实样本",
    "rent": "合租单间或一居整租，二选一不混算；排除床位、城中村、押付总价、多居室",
    "living": "在职单身、不含房租；排除学生生活费、家庭口径",
    "calc": "月薪 - 月租金 - 月消费；缺失项不得按 0 计入",
}

MIN_COUNTS: dict[str, int] = {"jobs": MIN_REAL_JOBS, "rent": MIN_COST_SAMPLES,
                              "living": MIN_COST_SAMPLES}

# 学生口径 / 家庭口径的否决词（命中即丢弃，P43 消费口径）
_STUDENT_WORDS = ("学生", "大学生", "校园", "生活费", "宿舍", "家长", "零花钱")
_FAMILY_WORDS = ("家庭", "三口之家", "四口", "赡养", "育儿", "学区")
# 床位 / 城中村 / 押付总价：租金口径外
_RENT_BAD_WORDS = ("床位", "上下铺", "城中村", "押一付三", "押一付一", "总价", "两居", "三居", "4居")
_SHARED_WORDS = ("合租", "合租单间", "次卧")
_ONEBR_WORDS = ("整租", "一居", "1居", "一室", "1室")
# 岗位口径外
_JOB_BAD_WORDS = ("实习", "实习生", "兼职", "日结")


@dataclass
class CaliberIssue:
    code: str
    detail: str


def classify_rent(text: str) -> CostKind | None:
    """租金口径分组（P30）：合租 / 整租一居 / 都不是（多居室、床位、押付总价）。"""
    t = text or ""
    if any(w in t for w in _RENT_BAD_WORDS):
        return None
    has_shared = any(w in t for w in _SHARED_WORDS)
    has_onebr = any(w in t for w in _ONEBR_WORDS)
    if has_shared and has_onebr:
        return None                       # 两种口径同时出现，无法归属 → 丢弃
    if has_shared:
        return CostKind.RENT_SHARED
    if has_onebr:
        return CostKind.RENT_1BR
    return None


def classify_living(text: str) -> bool:
    """消费口径校验：学生/家庭口径一律丢弃（P31）。"""
    t = text or ""
    return not any(w in t for w in _STUDENT_WORDS + _FAMILY_WORDS)


def job_in_caliber(text: str) -> bool:
    t = text or ""
    return not any(w in t for w in _JOB_BAD_WORDS)


def salary_plausible(lo: float, hi: float) -> bool:
    """薪资合理区间 3000–200000（换算后）。"""
    return SALARY_MIN <= lo <= SALARY_MAX and SALARY_MIN <= hi <= SALARY_MAX and lo <= hi


# ============================================================ 二、去重与冲突裁决（P43）

def _job_key(item) -> tuple[str, str, str]:
    get = (lambda k: item.get(k, "")) if isinstance(item, dict) else (lambda k: getattr(item, k, ""))
    return (str(get("city") or ""), str(get("company") or "").strip(), str(get("title") or "").strip())


def dedup_jobs(items: list) -> list:
    """岗位去重：键 = 城市 + 公司 + 岗位。**真实永远排估值前**。"""
    best: dict[tuple, object] = {}
    for it in items:
        key = _job_key(it)
        if key not in best:
            best[key] = it
            continue
        cur = best[key]
        if _is_est(cur) and not _is_est(it):
            best[key] = it
    return list(best.values())


def _cost_key(item) -> tuple[str, str, float]:
    get = (lambda k: item.get(k, "")) if isinstance(item, dict) else (lambda k: getattr(item, k, ""))
    kind = get("kind") or get("caliber")
    kind = getattr(kind, "value", kind)
    prov = get("provenance")
    url = getattr(prov, "url", "") if prov is not None and not isinstance(prov, dict) else (
        (prov or {}).get("url", "") if isinstance(prov, dict) else "")
    return (str(get("city") or ""), str(url or ""), float(get("amount") or 0))


def dedup_costs(items: list) -> list:
    """成本去重：键 = 城市 + 链接 + 金额（同链接同金额重复出现只算一条）。"""
    best: dict[tuple, object] = {}
    for it in items:
        key = _cost_key(it)
        cur = best.get(key)
        if cur is None or (_is_est(cur) and not _is_est(it)):
            best[key] = it
    return list(best.values())


def _is_est(item) -> bool:
    if isinstance(item, dict):
        prov = item.get("provenance") or {}
        return bool(prov.get("is_estimate", True))
    prov = getattr(item, "provenance", None)
    return bool(getattr(prov, "is_estimate", True))


def resolve_conflict(values: list[tuple[float, str]]) -> tuple[float, str]:
    """同岗位不同薪资（P43）：比域名可信度，高者胜；同级取区间并集。

    `values` = [(金额, 域名)]。返回 `(代表值, note)`。
    """
    if not values:
        return 0.0, "no_value"
    if len(values) == 1:
        return values[0][0], ""
    domains = {d for _, d in values}
    if len(domains) > 1:
        from services.advisor.provenance import AUTHORITATIVE_DOMAINS

        def rank(dom: str) -> int:
            return 2 if any(dom == a or dom.endswith("." + a) for a in AUTHORITATIVE_DOMAINS) else 1

        top = max(rank(d) for _, d in values)
        top_values = [v for v, d in values if rank(d) == top]
        return sum(top_values) / len(top_values), "多来源薪资差异（按域名可信度裁决）"
    amounts = [v for v, _ in values]
    return (min(amounts) + max(amounts)) / 2, "多来源薪资差异（同级取区间并集）"


# ============================================================ 三、数量校验（去重之后！）

@dataclass
class CountReport:
    city: str
    role: str
    items_n: int
    domains_n: int
    real_n: int
    ok: bool
    reason: str = ""


def check_counts(city: str, role: str, items: list) -> CountReport:
    """数量校验（P43 / R7-9）：**必须在去重之后**。

    去重前数到 3 条就判达标，去重后只剩 1 条 —— 错误方向偏乐观，没人会发现。
    """
    deduped = dedup_jobs(items) if role == "jobs" else dedup_costs(items)
    items_n, domains_n = 0, 0
    from services.advisor.calc import count_samples

    items_n, domains_n = count_samples(deduped)
    real_n = len([1 for it in deduped if not _is_est(it)])
    need = MIN_COUNTS.get(role, MIN_REAL_JOBS)

    if role == "jobs":
        ok = real_n >= need
        reason = "" if ok else f"真实岗位 {real_n} < 达标线 {need}"
    else:
        ok = items_n >= need and domains_n >= MIN_DOMAINS
        reason = "" if ok else f"样本 {items_n} 条 / 独立域名 {domains_n} 个（要求 ≥{need} 条且 ≥{MIN_DOMAINS} 域）"
    return CountReport(city, role, items_n, domains_n, real_n, ok, reason)


def rent_summary(rents: list) -> dict:
    """租金分组 + 离散度，一次算完，供 N8 与报告共用。"""
    grouped = split_rent_by_caliber(rents)
    amounts = [r.get("amount") if isinstance(r, dict) else getattr(r, "amount", 0) for r in rents]
    factor, tag = dispersion_factor([a for a in amounts if a])
    grouped["dispersion_factor"] = factor
    grouped["dispersion"] = tag
    return grouped


def keep_limit(items: list, limit: int = COST_KEEP_LIMIT) -> list:
    """保留上限：真实优先，其次按原始顺序（确定性，不用 set 迭代序）。"""
    real = [i for i in items if not _is_est(i)]
    est = [i for i in items if _is_est(i)]
    return (real + est)[:limit]


_NUM = re.compile(r"\d+(?:\.\d+)?")


def parse_amounts(text: str) -> list[float]:
    """从一段文本里抓所有数字（只用于诊断，不参与计算）。"""
    return [float(x) for x in _NUM.findall(text or "")]
