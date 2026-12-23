# -*- coding: utf-8 -*-
"""可信度（P57 / 融合方案 §5 / 细节审查表 B7）：0.50/0.25/0.25 + 短板封顶。

**三种分数不能混**：
- 质量分（单步，决定要不要重做）→ `agents/scorer.py`
- 可信度（单城，决定报告措辞）→ 本模块
- 交付分（整份，决定 `passed`）  → `delivery.py`

短板封顶的理由：可支配收入是减法，任何一项靠猜都会污染结果。
总分 0.95 但租金是孤证，最终等级不能是「强」。
"""
from __future__ import annotations

from services.advisor.contract import (
    CONFIDENCE_WEIGHTS,
    COST_DEADLINK_SCORE_CAP,
    COST_MULTI_SOURCE_MIN,
    GRADE_MEDIUM,
    GRADE_STRONG,
    SALARY_CAP_MID,
    SALARY_CAP_THIN,
    SALARY_MID_N,
    SALARY_REAL_POOL_MIN,
    SALARY_THIN_N,
    Confidence,
    ConfidenceLevel,
)

LIMITED_PHRASE = "本结论受样本限制，仅供参考，不构成决策建议"

WEAK_NOTE = {
    "salary": "岗位样本不足，薪资代表值由少量样本或估值给出",
    "rent": "租金样本不足，可能只覆盖单一房源类型或单一来源",
    "living": "消费样本不足，可能退化为城市等级估值",
}


def grade(score: float) -> ConfidenceLevel:
    """分档线只有一处：0.90 强 / 0.60 中。`_cap_level` 必须复用本函数。"""
    if score >= GRADE_STRONG:
        return ConfidenceLevel.STRONG
    if score >= GRADE_MEDIUM:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.WEAK


# ============================================================ 维度分（唯一定义处）
# reporter 与 bridge 曾经各写一套：同一条 2 样本成本，报告给 1.00、bridge 给 0.30。
# 两个模块算同一件事，就必须调同一个函数。

def salary_dimension(real: int, pool: int) -> float:
    """薪资维度 0~1。

    起步线用 `SALARY_REAL_POOL_MIN`，**不是**达标线 `MIN_REAL_JOBS`：
    「2 条真实样本能不能拿来做代表值」与「够不够出 P25/P75」是两个问题。
    达到起步线后每多 1 条真实样本 +0.10，3 条后封顶 —— 边际收益递减，
    样本多也不掩盖「来源单一」。孤证 0.40；全是估值给 0.15（聊胜于无，但不算无数据）。

    再按**样本量**分档封顶（`SALARY_THIN_N` / `SALARY_MID_N`）：
    旧公式只要 5 条真实样本就满 1.00，于是「全量 196 条」和「凑出 12 条」同分，
    全量统计做完也体现不出差别。现在 n<10 封 0.55、n<30 封 0.75。
    """
    if real >= SALARY_REAL_POOL_MIN:
        base = 0.70 + 0.30 * min((real - SALARY_REAL_POOL_MIN) / 3, 1.0)
    elif real == 1:
        base = 0.40
    else:
        base = 0.15 if pool > 0 else 0.0

    cap = (SALARY_CAP_THIN if real < SALARY_THIN_N
           else SALARY_CAP_MID if real < SALARY_MID_N else 1.0)
    return round(min(base, cap), 2)


def cost_dimension(estimated: bool, samples: int, link_ok: bool | None = None) -> float:
    """成本维度（租金 / 消费）0~1。

    先看是否估值（估值的值再多样本也是先验），再用 samples 区分孤证与多源交叉
    （`COST_MULTI_SOURCE_MIN`），最后看链接存活 —— 判死封顶到
    `COST_DEADLINK_SCORE_CAP`：数字可能真，但引用打不开就没人复核得了。
    """
    if estimated:
        return 0.0
    if (samples or 0) >= COST_MULTI_SOURCE_MIN:
        base = 1.0
    else:
        base = 0.80 if samples == 1 else 0.60
    if link_ok is False:
        base = min(base, COST_DEADLINK_SCORE_CAP)
    return base


def _rank(level: ConfidenceLevel) -> int:
    return {ConfidenceLevel.WEAK: 0, ConfidenceLevel.MEDIUM: 1, ConfidenceLevel.STRONG: 2}[level]


def evaluate(scores: dict[str, float]) -> Confidence:
    """按维度分算总可信度。缺失维度按 0 计（缺失不是满分）。"""
    dims = {k: max(0.0, min(1.0, float(v))) for k, v in (scores or {}).items()}
    if not dims:
        return Confidence(level=ConfidenceLevel.WEAK, scores={}, weakest="",
                          note="无任何维度数据。" + LIMITED_PHRASE)
    # 缺失维度按 0 计（缺失不是满分）：不补 0 会把权重归一化到剩余维度上，
    # 只传 salary=1.0 时总分仍是 1.00、等级直接变「强」，与口径相反。
    for key in CONFIDENCE_WEIGHTS:
        dims.setdefault(key, 0.0)

    total_w = sum(CONFIDENCE_WEIGHTS.get(k, 0.0) for k in dims)
    if total_w <= 0:
        total = sum(dims.values()) / len(dims)
    else:
        total = sum(dims.get(k, 0.0) * w for k, w in CONFIDENCE_WEIGHTS.items()) / total_w

    weakest = min(dims, key=lambda k: dims[k])
    # 短板封顶：等级取「总分等级」与「最弱维度等级」的较低者
    level = min((grade(total), grade(dims[weakest])), key=_rank)

    notes: list[str] = []
    if dims[weakest] < GRADE_MEDIUM:
        notes.append(WEAK_NOTE.get(weakest, f"{weakest} 维度样本不足"))
    if level == ConfidenceLevel.WEAK:
        notes.append(LIMITED_PHRASE)
    notes.append(f"总分 {total:.2f}（薪资 0.50 / 租金 0.25 / 消费 0.25），最弱项 {weakest} {dims[weakest]:.2f}")

    return Confidence(level=level, scores=dims, weakest=weakest, note="；".join(notes))


def with_dispersion(score: float, factor: float) -> float:
    """离散度降权（乙-6 / AC-29）：2–3 倍 ×0.7，≥3 倍不计多源。"""
    return round(score * factor, 3)
