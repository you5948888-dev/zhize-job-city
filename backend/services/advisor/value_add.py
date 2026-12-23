# -*- coding: utf-8 -*-
"""增值层（验收交付文档 P0-8）：概率 + 区间 + 翻转阈值 + 分位交叉表。

**为什么值得做**：算差额只告诉你「多 2212 元」；增值层告诉你
「多 2212 元，但概率只有 68%，而且租金再降 32% 就打平」。

**为什么全部是纯计算**：模型给不出可复现的概率。bootstrap 用固定种子，
同输入两次运行必须一致（AC-11）；报告里必须写明「对样本重采样 1000 次」。
"""
from __future__ import annotations

import random

from services.advisor.calc import quantile

BOOTSTRAP_N = 1000
BOOTSTRAP_SEED = 42


def interval(samples: list[float]) -> dict:
    """区间：P25 / P50 / P75。样本不足 3 条只给 P50（n=2 时中位数=均值，没有抗离群性）。"""
    xs = [float(x) for x in samples if x]
    if not xs:
        return {"p25": None, "p50": None, "p75": None, "n": 0, "note": "无样本"}
    p50 = quantile(xs, 0.5)
    if len(xs) < 3:
        return {"p25": None, "p50": p50, "p75": None, "n": len(xs),
                "note": "样本不足 3 条，只给代表值"}
    return {"p25": quantile(xs, 0.25), "p50": p50, "p75": quantile(xs, 0.75),
            "n": len(xs), "note": ""}


# 给「结论成立概率」的最低样本量（每城独立岗位数）。
# 3 条时中位数标准误约 22%，两城差额 95% 区间 ±60%，算出来的「概率 100%」
# 只是几个点两两相减的算术巧合，不是统计置信度；8 条才勉强够谈分布。
MIN_PROB_SAMPLES = 8


def simulate(diff_samples: list[float], *, n: int = BOOTSTRAP_N,
             seed: int = BOOTSTRAP_SEED, min_samples: int = 3) -> dict:
    """A 优于 B 的概率：对「两城可支配收入之差」的样本做 bootstrap 重采样。

    `diff_samples` 是逐对差额（A−B）的观测值；>0 表示 A 更好。
    样本 <3 组 → 返回 `prob=None`（R2：样本不足时只给区间，不给概率）。
    没有样本也绝不默认 50% —— 那是编造。
    """
    xs = [float(x) for x in diff_samples if x is not None]
    if len(xs) < min_samples:
        return {"prob": None, "n": len(xs),
                "note": f"逐对差额仅 {len(xs)} 组（<{min_samples}），不给概率"}
    rng = random.Random(seed)                 # 固定种子：两次运行必须一致
    wins = 0
    for _ in range(n):
        draw = sum(rng.choice(xs) for _ in range(len(xs))) / len(xs)
        if draw > 0:
            wins += 1
    prob = round(wins / n, 3)
    if prob in (0.0, 1.0):
        note = "样本量小，方向一致但不宜当作确定性结论"
    else:
        note = ""
    return {"prob": prob, "n": n, "note": note}


def breakeven_rent(gap: float, base_rent: float) -> dict:
    """翻转阈值（租金侧）：贵的那城租金降多少才能打平。

    `gap` = 可支配收入差额（正数表示当前城市更差）；`base_rent` = 要被调整那城的租金。
    """
    if not base_rent or base_rent <= 0:
        return {"amount": None, "ratio": None, "text": "租金数据缺失，无法给出翻转条件"}
    ratio = max(0.0, gap / base_rent)
    if gap > base_rent:
        # 以前直接写「租金再降 500% 即打平」：比例超过 100% 的翻转条件不可能成立，
        # 写出来反而误导读者以为差距很容易抹平
        text = (f"租金即使降到 0（最多再降 {base_rent:.0f} 元）也打不平，"
                f"仍差 {gap - base_rent:.0f} 元/月，需要薪资侧同步改善")
    else:
        text = f"租金再降 {ratio:.0%}（约 {gap:.0f} 元）即打平"
    return {
        "amount": round(gap, 2),
        "ratio": round(ratio, 3),
        "text": text,
    }


def breakeven_salary(gap: float, base_salary: float) -> dict:
    if not base_salary or base_salary <= 0:
        return {"amount": None, "ratio": None, "text": "薪资数据缺失，无法给出翻转条件"}
    ratio = max(0.0, gap / base_salary)
    return {
        "amount": round(gap, 2),
        "ratio": round(ratio, 3),
        "text": f"薪资再高 {ratio:.0%}（约 {gap:.0f} 元/月）即打平",
    }


def cross_table(salary_samples: dict[str, list[float]],
                rent: dict[str, float | None],
                living: dict[str, float | None]) -> list[dict]:
    """分位交叉表：薪资 P25/P50/P75 × 可支配收入，两城并列。

    **未接入报告（V04，P1 可选）**：第 5.1 段已经给了保守/中位/乐观三行，
    再叠一张 3×3 交叉表信息增量很小，所以保留函数、不渲染，别以为报告里有它。
    """
    rows: list[dict] = []
    for q, label in ((0.25, "P25"), (0.5, "P50"), (0.75, "P75")):
        row: dict = {"quantile": label}
        for city, samples in salary_samples.items():
            xs = [float(x) for x in samples if x]
            if len(xs) < 3 and q != 0.5:
                row[city] = None
                continue
            sal = quantile(xs, q)
            r, lv = rent.get(city), living.get(city)
            if sal is None or r is None or lv is None:
                row[city] = None
            else:
                row[city] = round(sal - r - lv, 2)
        rows.append(row)
    return rows


def headline(prob: float | None, cons: float | None, flip: str) -> str:
    """首屏三行内必须出现：概率 + 区间 + 一条翻转条件。"""
    if prob is None or cons is None:
        return "本次样本不足以给出概率与翻转条件，仅提供样本明细。"
    who = "前一座城市" if prob >= 0.5 else "后一座城市"
    pct = prob if prob >= 0.5 else 1 - prob
    return (f"{who}更优的概率约 {pct:.0%}；"
            f"可支配收入区间中位为 {cons:.0f} 元/月；{flip or '暂无可计算的翻转条件'}。")
