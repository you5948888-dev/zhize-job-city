# -*- coding: utf-8 -*-
"""城市择居 · 反解层（P56 的反向形式 / 测算面板）。

**这不是「估值」**：项目里的 `is_estimate` / `EstSource` 指的是「没有真实来源、
靠推理填出来的数」。本模块一个数都不填 —— 输入由用户给，输出是算术反解，
所以命名用 requirement（薪资要求）而不是 estimate。

**唯一职责**：给定「房租 + 日常消费 + 储蓄目标」，反解需要多少税前月薪。

口径与 `calc.disposable()` **严格互逆**：

    可支配 = 税前 − 租金 − 消费                  （calc.disposable）
    税前   = 租金 + 消费 + 储蓄目标               （本模块，令 可支配 = 储蓄目标）

因此这里同样**不折算五险一金与个税**（见 calc.py 第 249–252 行的理由）。
不要在这里补一张个税表：缴纳基数与专项扣除因人因城差异极大，套统一系数
只会让「看起来精确」的数字变得不可用，而且会让反解与可支配两条链路
给出互相矛盾的口径 —— 那正是 contract.py 开头记录的「同一事实两个结论」。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from services.advisor.contract import (
    LIVING_PLAUSIBLE,
    PAY_MONTHS_MAX,
    PAY_MONTHS_MIN,
    RENT_PLAUSIBLE,
    SALARY_MAX,
)

# 口径声明：与 report_sections 第 2 段的措辞同源，前端直接展示，不要另写一份
CALIBER_NOTE = "**口径为税前**：不折算五险一金与个税，实际到手因人因城差异较大"

# 十元以下的小数对月薪没有意义，展示时统一取整（恒等式校验用未取整值）
_ROUND_UNIT = 10


def _num(value: float):
    """整数就返回 int，否则保留两位小数 —— 避免前端显示 11000.0 这种噪声。"""
    v = round(float(value), 2)
    return int(v) if v == int(v) else v


@dataclass
class _Row:
    item: str
    amount: float


def required_gross(
    rent: float,
    living: float,
    target_saving: float = 0.0,
    pay_months: int = 12,
) -> dict:
    """反解所需税前收入。

    `pay_months` 只影响「月固定工资」这一列的折算，不改变年总额：
    13 薪的人年包不变，月固定可以低一点 —— 这正是用户想问的那个数。

    越界只给 warning 不拒答：房租 25000 在北上完全可能是真的，
    拿一个「常见量级」去拒答等于用自己的假设否决用户的现实。
    """
    warnings: list[str] = []

    def _non_negative(value, label: str) -> float:
        v = float(value)
        if not math.isfinite(v):
            warnings.append(f"{label} 不是有限数字，按 0 计")
            return 0.0
        return max(0.0, v)

    rent_v = _non_negative(rent, "房租")
    living_v = _non_negative(living, "日常消费")
    saving_v = _non_negative(target_saving, "储蓄目标")

    months = int(pay_months)
    if not (PAY_MONTHS_MIN <= months <= PAY_MONTHS_MAX):
        warnings.append(
            f"年发薪月数 {pay_months} 超出 {PAY_MONTHS_MIN}~{PAY_MONTHS_MAX}，按月薪 12 发计算"
        )
        months = 12

    # —— 量级校验：只提示，不改数 ——
    for label, value, (lo, hi) in (
        ("月租", rent_v, RENT_PLAUSIBLE),
        ("月日常消费", living_v, LIVING_PLAUSIBLE),
    ):
        if value and not (lo <= value <= hi):
            warnings.append(f"{label} {_num(value)} 元超出常见量级 {lo}~{hi} 元，仍按输入计算")

    total = round(rent_v + living_v + saving_v, 2)
    annual = round(total * 12, 2)
    monthly_fixed = round(annual / months, 2)

    if total > SALARY_MAX:
        warnings.append(
            f"所需税前月薪 {_num(total)} 元超过本系统薪资口径上限 {SALARY_MAX} 元，"
            f"该结论仅作算术结果参考"
        )
    if total == 0:
        warnings.append("三项输入均为 0，无法反解 —— 至少填写房租或日常消费")

    rows = [_Row("房租", rent_v), _Row("日常消费", living_v), _Row("储蓄目标", saving_v)]
    breakdown = [
        {
            "item": r.item,
            "amount": _num(r.amount),
            "share": round(r.amount / total, 3) if total else 0.0,
        }
        for r in rows
    ]

    # 恒等式：反解结果代回 calc.disposable() 必须正好等于储蓄目标
    back = round(total - rent_v - living_v, 2)
    return {
        "required_monthly_gross": _num(round(total / _ROUND_UNIT) * _ROUND_UNIT),
        "required_annual_gross": _num(annual),
        # 13 薪 / 14 薪场景下的月固定工资；等于月需求时说明是 12 薪
        "monthly_fixed_by_pay_months": _num(round(monthly_fixed / _ROUND_UNIT) * _ROUND_UNIT),
        "pay_months": months,
        "disposable_target": _num(saving_v),
        "breakdown": breakdown,
        "saving_rate": round(saving_v / total, 3) if total else 0.0,
        "identity": {
            "ok": abs(back - saving_v) < 0.01,
            "text": f"{_num(total)} − {_num(rent_v)} − {_num(living_v)} = {_num(back)}",
            "meaning": "反解值按可支配收入口径代回，剩余额度正好等于储蓄目标",
        },
        "caliber": CALIBER_NOTE,
        "warnings": warnings,
    }
