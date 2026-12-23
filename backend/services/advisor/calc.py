# -*- coding: utf-8 -*-
"""城市择居 · 计算层（P51–P56 / P30–P31 / P37–P38）。

**纯函数、零 IO、零 LLM**：同一个输入两次运行必须逐位相同（AC-11）。
一个数字的六次变形全在这里：
    原文 → 抽取 → 单位反推 → 月等效 → 分位 → 可支配（税前口径）

数量纪律（照抄《点位设计定稿》）：
- 缺失不是 0：缺失是事实，0 是估计
- 负数不截断（可支配收入为负是真实结论，截断成 0 会让人以为刚好打平）
- n<3 不出 P25/P75；n=2 只出 P50（两点中位数等于均值，没有抗离群性）
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass

from services.advisor.contract import (
    LIVING_PLAUSIBLE,
    MIN_DOMAINS,
    MIN_REAL_JOBS,
    PAY_MONTHS_MAX,
    PAY_MONTHS_MIN,
    RENT_PLAUSIBLE,
    SALARY_MAX,
    SALARY_MIN,
    TIER_DEDUCT,
)
# 分位的实现在 `services/salary_stats`（主站与顾问线共用同一口径）。
# 这里只 re-export：`value_add` 等模块仍从 calc 取，但**不要在此重写一份**。
from services.salary_stats import quantile  # noqa: F401

# ============================================================ 一、单位与月等效

def infer_unit(value: float) -> tuple[float | None, str]:
    """单位反推（P38 / 甲-6）：用「换算后是否落在 3000–200000」判定，不靠数值大小猜。

    返回 `(月薪, 标记)`，标记必须能显示在报告里：
      monthly / annual_wan（万/年）/ annual（元/年）/ unresolved（丢弃）
    """
    if 1000 <= value <= SALARY_MAX:
        return float(value), "monthly"
    if value <= 0:
        return None, "unresolved"
    if value < 1000:
        guess = value * 10000 / 12
        if SALARY_MIN <= guess <= SALARY_MAX:
            return float(round(guess)), "annual_wan"
        guess = value / 12
        if SALARY_MIN <= guess <= SALARY_MAX:
            return float(round(guess)), "annual"
        return None, "unresolved"
    guess = value / 12
    if SALARY_MIN <= guess <= SALARY_MAX:
        return float(round(guess)), "annual"
    return None, "unresolved"


def monthly_equiv(salary: float, pay_months: int = 12) -> int:
    """月等效（P51）：月薪 × 发薪月数 ÷ 12。越界月数按 12。"""
    months = pay_months if PAY_MONTHS_MIN <= pay_months <= PAY_MONTHS_MAX else 12
    return int(round(salary * months / 12))


def salary_pair(lo: float, hi: float, pay_months: int = 12) -> tuple[int, int, list[str]]:
    """上下限都要做单位反推 + 月等效。返回 `(月等效下限, 月等效上限, 标记列表)`。"""
    m_lo, t_lo = infer_unit(lo)
    m_hi, t_hi = infer_unit(hi)
    if m_lo is None or m_hi is None:
        return 0, 0, [t_lo, t_hi]
    if m_lo > m_hi:                     # 倒挂则交换（P37）
        m_lo, m_hi = m_hi, m_lo
    return monthly_equiv(m_lo, pay_months), monthly_equiv(m_hi, pay_months), [t_lo, t_hi]


def sanitize_range(lo: float, hi: float) -> tuple[float, float] | None:
    """数值清洗（P37）：负数归 0、上下限倒挂交换、全零丢弃。"""
    lo, hi = max(0.0, lo), max(0.0, hi)
    if lo > hi:
        lo, hi = hi, lo
    if lo == 0 and hi == 0:
        return None
    return lo, hi


# ============================================================ 二、分位与统计

def median_int(values: list[float], unit: int = 1) -> int:
    """中位数并取整（薪资到百、成本到 10）。取整后的数必须还能算回恒等式。"""
    if not values:
        return 0
    v = statistics.median(values)
    return int(round(v / unit) * unit) if unit > 1 else int(round(v))


@dataclass
class Stat:
    p25: float | None
    p50: float | None
    p75: float | None
    n: int
    note: str = ""


def salary_stat(values: list[float], unit: int = 100) -> Stat:
    """薪资分位（P52 / 甲-8 / 甲-9）：n<3 不出 P25/P75。"""
    xs = [float(v) for v in values if v]
    n = len(xs)
    if n == 0:
        return Stat(None, None, None, 0, "无样本")
    p50 = round(quantile(xs, 0.5) / unit) * unit
    if n < 3:
        why = "仅 2 条样本，代表值等于两点均值" if n == 2 else "孤证"
        return Stat(None, p50, None, n, why)
    return Stat(round(quantile(xs, 0.25) / unit) * unit,
                p50,
                round(quantile(xs, 0.75) / unit) * unit,
                n, "")


def count_samples(items: list) -> tuple[int, int]:
    """样本口径（P59 / AC-26）：返回 `(items_n, domains_n)`，同域名只算 1。"""
    domains = set()
    for i in items:
        d = i.get("domain") if isinstance(i, dict) else getattr(getattr(i, "provenance", None), "domain", "")
        if d:
            domains.add(d)
    return len(items), len(domains)


def dispersion_factor(cands: list[float]) -> tuple[float, str]:
    """离散度（P30 / 乙-6 / AC-29）：<2 正常；2–3 可信度 ×0.7；≥3 不计多源。"""
    xs = [float(c) for c in cands if c and c > 0]
    if not xs or min(xs) <= 0:
        return 1.0, "normal"
    spread = max(xs) / min(xs)
    if spread >= 3:
        return 0.0, "no_multi_source"
    if spread >= 2:
        return 0.7, "discounted"
    return 1.0, "normal"


# ============================================================ 三、租金与消费口径

def split_rent_by_caliber(rents: list) -> dict:
    """租金分组（P30 / AC-17）：合租与整租**不混算**。

    「月租 2500」在合租语境是次卧、整租语境是郊区一居、床位语境是四人房间 ——
    三个数字长得一样，含义完全不同。优先合租（目标人群是单人求职）。
    """
    shared, onebr = [], []
    for r in rents:
        amount = r.get("amount") if isinstance(r, dict) else getattr(r, "amount", None)
        caliber = r.get("caliber") if isinstance(r, dict) else getattr(r, "kind", None)
        caliber = getattr(caliber, "value", caliber)
        if not amount or amount <= 0:
            continue
        if caliber == "rent_shared":
            shared.append(float(amount))
        elif caliber == "rent_1br":
            onebr.append(float(amount))

    if len(shared) >= 3:
        return {"used": "rent_shared", "value": median_int(shared, 10),
                "n": len(shared), "insufficient": False}
    if len(onebr) >= 3:
        return {"used": "rent_1br", "value": median_int(onebr, 10),
                "n": len(onebr), "insufficient": False}
    if shared or onebr:
        allv = shared + onebr
        return {"used": "merged", "value": median_int(allv, 10), "n": len(allv),
                "insufficient": True}
    return {"used": None, "value": None, "n": 0, "insufficient": True}


def living_from_total(total: float, tier: str) -> float:
    """消费总额扣居住项（P31 / 甲-1 / AC-25）。

    统计口径的「居民人均消费支出」含居住；不扣就会在可支配收入里把房租扣两次。
    """
    ratio = TIER_DEDUCT.get(tier, TIER_DEDUCT["其他"])
    return round(total * (1 - ratio))


def deduct_ratio(tier: str) -> float:
    return TIER_DEDUCT.get(tier, TIER_DEDUCT["其他"])


def living_from_basket(meal_price: float = 25.0) -> tuple[float, list[dict]]:
    """固定篮子（P31）：每个系数显式，读者改一个系数就能自己重算。"""
    rows: list[dict] = []

    def add(item: str, formula: str, amount: float) -> None:
        rows.append({"item": item, "formula": formula, "amount": round(amount, 2)})

    meal = 60 * (0.6 * meal_price + 0.4 * meal_price * 0.45)
    add("餐饮", f"60 顿 × (0.6×{meal_price} + 0.4×{meal_price}×0.45)", meal)
    add("交通月票", "200", 200)
    add("水电燃气", "150", 150)
    add("日用品", "100", 100)
    add("社交聚餐", f"2 × 2.5 × {meal_price}", 2 * 2.5 * meal_price)
    add("保险", "120", 120)
    add("手机", "60", 60)
    add("宽带", "60", 60)
    add("健身", "150", 150)
    add("牛仔裤摊销", "200 × 0.25", 200 * 0.25)
    add("运动鞋摊销", "400 × 0.15", 400 * 0.15)
    add("电影", "2 × 45", 90)
    add("常备药摊销", "30 × 0.2", 6)
    total = sum(r["amount"] for r in rows)
    return round(total), rows


def living_stat_from_samples(samples: list[float], tier: str = "其他") -> float | None:
    """消费取真实样本中位数；全为估值时才退化用全部（R8-1）。"""
    xs = [float(s) for s in samples if s and s > 0]
    if not xs:
        return None
    value = median_int(xs, 10)
    lo, hi = LIVING_PLAUSIBLE
    if not (lo <= value <= hi):
        return None                     # 量级不合理 → 不出结论，禁止按 0 计入
    return float(value)


def rent_plausible(value: float | None) -> bool:
    """租金只做量级校验（P30）：不定义「一线 2000–8000」这种正常值区间。"""
    if value is None:
        return False
    lo, hi = RENT_PLAUSIBLE
    return lo <= value <= hi


# ============================================================ 四、可支配
#
# 口径是**税前**：不折算五险一金与个税。
# 原因很实际 —— 缴纳基数、比例与专项扣除因人因城差异很大，统一系数算出来的数
# 看着精确、其实不可用。宁可少算一步，也不制造假精度。
# 报告第 2 段只声明「口径为税前」，不写具体扣减比例。

def disposable(salary: float | None, rent: float | None,
               living: float | None) -> tuple[float | None, str]:
    """可支配收入（P56 / AC-22，税前口径）：缺失不按 0；负数不截断。"""
    if salary is None or rent is None or living is None:
        return None, "missing"
    return round(salary - rent - living, 2), "ok"


def disposable_triplet(sal_p25: float | None, sal_p50: float | None, sal_p75: float | None,
                       rent: float | None, living: float | None) -> dict:
    """保守 = P25 − 租金 − 消费；中位 = P50 − …；乐观 = P75 − …（R8-5）。"""
    out: dict = {}
    for key, sal in (("conservative", sal_p25), ("median", sal_p50), ("optimistic", sal_p75)):
        value, why = disposable(sal, rent, living)
        out[key] = value
        out[f"{key}_why"] = why
    return out


def check_identity(cons_a: float, cons_b: float, sal_a: float, sal_b: float,
                   cost_a: float, cost_b: float) -> bool:
    """差额恒等式（P55 / G1）：保守差 = 薪资差 − 总成本差。"""
    return abs((cons_a - cons_b) - ((sal_a - sal_b) - (cost_a - cost_b))) < 1e-6


def cost_of(city_rent: float | None, city_living: float | None) -> float | None:
    if city_rent is None or city_living is None:
        return None
    return round(city_rent + city_living, 2)


# ============================================================ 五、可信度输入

def dimension_score(items_n: int, domains_n: int, dispersion: float = 1.0) -> float:
    """单维度可信度（甲-7 / 甲-8 / AC-26）。

    `domains_n` 决定上限（同域名 3 条不算多源，门槛读 `MIN_DOMAINS`），
    `items_n` 决定封顶（n=2 只能 0.50，达标线读 `MIN_REAL_JOBS`）。

    只在拿得到**域名维度**的维度上使用（例如岗位有 url）；成本在旧链路里没有域名，
    走 `confidence.cost_dimension`，不要拿条数假冒域名来调本函数。
    """
    base = (1.0 if domains_n >= MIN_DOMAINS else 0.85 if domains_n == 2
            else 0.60 if domains_n == 1 else 0.0)
    cap = (1.0 if items_n >= MIN_REAL_JOBS else 0.50 if items_n == 2
           else 0.40 if items_n == 1 else 0.0)
    return round(min(base, cap) * dispersion, 3)
