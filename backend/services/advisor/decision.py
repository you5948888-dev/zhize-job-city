# -*- coding: utf-8 -*-
"""决策类型与可比性（P11–P12 / D12 / REQ-CMP-01/02）。

**一条总原则**：拒答只发生在「算出来必然错」的地方（同城），
不发生在「算得出来但要说清前提」的地方（同层、回流）。

四类：
| 类型 | 判据 | 输出差异 |
|---|---|---|
| 跨层 | 城市等级差 ≥1 | 完整计算 + 给结论 |
| 同层 | 等级差 0，且无回流信号 | 粗算 + 强制声明（P50 差 <15% 说「钱不是决定因素」） |
| 回流 | 回老家 / 家里有房 / 父母 | 粗算 + **禁结论句** + 必列隐性补贴 |
| 同城 | 两城相同，或换区/通勤/搬 | **拒答**（薪资差恒为 0，硬套公式无意义） |

判定必须可解释：报告要写「本次判定为跨层（一线 → 新一线）」，
否则读者无法判断这份对比是否适用于自己的情况。
"""
from __future__ import annotations

from services.advisor.contract import (
    Comparability,
    DecisionType,
    RunResult,
)
from services.advisor.data.city_tiers import tier_delta, tier_of

# —— 信号词 ——
# 「回」单字会误伤「回龙观」「回访」，只认成词的组合
RETURN_HOME_WORDS = ("回老家", "老家", "家里有房", "父母", "回家")
SAME_CITY_WORDS = ("换区", "通勤", "搬")

# —— 原文文案（AC-03a / AC-23b，不要改写）——
SAME_CITY_MSG = "需要两个不同城市"
REGION_MSG = "区域级对比暂不支持，当前只到城市粒度"
MULTI_CITY_MSG = "你提到 3 个城市，本系统一次只比两个。先比哪两个？"

SAME_TIER_GAP = 0.15        # P50 差 <15% 必须输出「钱不是决定因素」

LABEL = {
    DecisionType.CROSS_TIER: "跨层",
    DecisionType.SAME_TIER: "同层",
    DecisionType.RETURN_HOME: "回流",
    DecisionType.SAME_CITY: "同城",
}


def classify(question: str, city_a: str, city_b: str) -> tuple[DecisionType, str]:
    """返回 `(类型, 判定依据)`。依据要能原样写进报告。"""
    a, b = (city_a or "").strip(), (city_b or "").strip()
    q = question or ""

    if a and a == b:
        return DecisionType.SAME_CITY, "两城同名"
    for word in SAME_CITY_WORDS:
        if word in q:
            return DecisionType.SAME_CITY, f"提到「{word}」，属于区域级对比"
    for word in RETURN_HOME_WORDS:
        if word in q:
            return DecisionType.RETURN_HOME, f"提到「{word}」，按回流场景处理"

    delta = tier_delta(a, b)
    if delta >= 1:
        return DecisionType.CROSS_TIER, f"{tier_of(a)} → {tier_of(b)}"
    return DecisionType.SAME_TIER, f"{tier_of(a)} = {tier_of(b)}"


def explain(decision: DecisionType, note: str) -> str:
    return f"本次判定为{LABEL[decision]}（{note}）"


def reject_message(question: str, decision: DecisionType) -> str:
    """同城拒答文案。真同城与「换区/通勤」用两句不同的原文。"""
    if decision != DecisionType.SAME_CITY:
        return ""
    q = question or ""
    return REGION_MSG if any(w in q for w in SAME_CITY_WORDS) else SAME_CITY_MSG


def allow_conclusion(decision: DecisionType) -> bool:
    """只有跨层允许下「哪边更划算」的结论句（REQ-CMP-02）。"""
    return decision == DecisionType.CROSS_TIER


def same_tier_declaration(gap_ratio: float | None) -> str:
    """同层声明。P50 差不足 15% 时必须说「钱不是决定因素」。"""
    if gap_ratio is not None and abs(gap_ratio) < SAME_TIER_GAP:
        return ("两城 P50 可支配收入差不足 15% —— **钱不是决定因素**，"
                "请优先考虑生活节奏、通勤时间与家人距离。")
    return "同层对比：账面差异可参考，但**不构成「哪边更划算」的结论**。"


def return_home_items() -> list[str]:
    """回流必列的隐性补贴清单（AC-23a）。"""
    return [
        "家庭住房（可能等于租金归零）",
        "家庭餐饮补贴",
        "本地人脉（求职渠道与信息优势）",
        "社保连续性（断缴影响购房/落户资格）",
    ]


# ============================================================ 可比性三档

def comparability(run_a: RunResult, run_b: RunResult,
                  decision: DecisionType) -> tuple[Comparability, list[str]]:
    """三条粗判据（不做显著性检验）：薪资区间重叠 / 样本量 / 房源类型一致。

    返回 `(档位, 未通过的判据)`；REQ-CMP-01 要求把「哪条没通过」写进报告。
    """
    reasons: list[str] = []

    if decision == DecisionType.RETURN_HOME:
        return Comparability.INCOMPARABLE, ["回流场景：家庭住房、餐饮补贴与本地人脉无法量化"]

    hard = False
    if run_a.salary.real_n < 2 or run_b.salary.real_n < 2:
        reasons.append("某城真实岗位样本不足 2 条")
        hard = True

    if _overlap(run_a.salary.p25, run_a.salary.p75, run_a.salary.p50,
                run_b.salary.p25, run_b.salary.p75, run_b.salary.p50):
        reasons.append("两城薪资区间重叠（P25–P75 有交集）")

    if (run_a.rent.caliber or "") != (run_b.rent.caliber or ""):
        reasons.append("房源类型不一致（合租 / 整租）")

    if hard:
        return Comparability.INCOMPARABLE, reasons
    if reasons:
        level = Comparability.WEAK
    else:
        level = Comparability.COMPARABLE

    # 同层强制降档：等级相同、区间又重叠时，账面差异本来就撑不起「更划算」
    if decision == DecisionType.SAME_TIER and level == Comparability.COMPARABLE:
        level = Comparability.WEAK
        reasons.append("同层对比，档位强制下调")
    return level, reasons


def _overlap(a25, a75, a50, b25, b75, b50) -> bool:
    """区间是否重叠。n<3 时没有 P25/P75，退化为用 P50 点比较（不重叠即无交集）。"""
    if a50 is None or b50 is None:
        return False
    a_lo = a25 if a25 is not None else a50
    a_hi = a75 if a75 is not None else a50
    b_lo = b25 if b25 is not None else b50
    b_hi = b75 if b75 is not None else b50
    return not (a_hi < b_lo or b_hi < a_lo)


def conclusion_sentence(level: Comparability, city_a: str, city_b: str,
                        diff: float | None) -> str:
    """按档位给结论措辞（原文口径）。不可比时**只给差异拆解，不下结论**。"""
    if diff is None:
        return "两城数据不足，无法给出可支配收入差额。"
    if level == Comparability.COMPARABLE:
        better = city_a if diff > 0 else city_b
        return f"{better} 每月可支配高 {abs(diff):,.0f} 元。"
    if level == Comparability.WEAK:
        return "按现有样本各有高低，但样本可比性不足，建议补充验证。"
    return (f"两城数据不可比，不输出「哪边更划算」的结论；"
            f"可参考的差异是可支配收入相差 {abs(diff):,.0f} 元/月。")
