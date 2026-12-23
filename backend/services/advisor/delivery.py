# -*- coding: utf-8 -*-
"""交付自检（P68–P69 / 融合方案 §7 / AC-05 06 10 24）。

5 道 Gate，**门槛是二元的**：

    G1 可复算：用原始样本重算每个展示数字（取整误差 ±50 写进 note）
    G2 引用：有效引用 ≥4 且全部 L3+
    G3 估值标注：所有估值项都有可见标记
    G4 相关性：相关率 ≥80%
    G5 完整：8 段齐全且非空

任一问题 → `score = min(weighted_score, 0.5)`，`passed = 无问题 and score ≥ 0.6`。
扣分制（1.0 − 0.1 = 0.9 仍然通过）会让「报告缺一段」照样交付。
"""
from __future__ import annotations

import re

from services.advisor.contract import (
    GATE_SCORE_CAP,
    MIN_CITATIONS,
    RELEVANCE_PASS,
    REPORT_SECTIONS,
    SCORE_THRESHOLD,
    GateResult,
    Report,
    RunResult,
    VerifyLevel,
)
from services.advisor.relevance import relevance_hit

ROUND_TOLERANCE = 50          # 允许取整误差，不要求误差 0（那是另一种强求）


def g1_recomputable(runs: list[RunResult]) -> GateResult:
    """G1：每个金额都能由 breakdown 复算，且差额恒等式成立。"""
    issues: list[str] = []
    for r in runs:
        bd = r.disposable.breakdown or {}
        for field, salary_key in (("conservative", "salary_p25"), ("median", "salary_p50"),
                                  ("optimistic", "salary_p75")):
            shown = getattr(r.disposable, field, None)
            if shown is None:
                continue
            if salary_key not in bd or "rent" not in bd or "living" not in bd:
                issues.append(f"{r.city}.{field} 缺少 breakdown 来源")
                continue
            if None in (bd[salary_key], bd["rent"], bd["living"]):
                continue        # 缺失项不参与复算，也绝不按 0 计入
            expect = bd[salary_key] - bd["rent"] - bd["living"]
            if abs(expect - shown) > ROUND_TOLERANCE:
                issues.append(f"{r.city}.{field} 复算不符（期望 {expect:.0f}，展示 {shown:.0f}）")
    return GateResult(id="G1", passed=not issues, issues=issues,
                      detail=f"复算 {len(runs)} 城，容差 ±{ROUND_TOLERANCE}")


def g2_citations(report: Report) -> GateResult:
    """G2：有效引用 ≥4 且每条都是 L3+。"""
    issues: list[str] = []
    valid = 0
    for i, c in enumerate(report.citations or []):
        if not c.get("url"):
            continue        # 估值说明行：没有链接，不参与引用计数，也不算失败
        level = c.get("verify_level")
        link_ok = c.get("link_ok", True)
        if level is None or int(level) < int(VerifyLevel.L3):
            issues.append(f"引用[{i}] verify_level={level} 未达 L3")
            continue
        if link_ok is False:
            issues.append(f"引用[{i}] 链接已判失效")
            continue
        valid += 1
    if valid < MIN_CITATIONS:
        issues.append(f"有效引用 {valid} < {MIN_CITATIONS}")
    return GateResult(id="G2", passed=not issues, issues=issues,
                      detail=f"有效引用 {valid}/{len(report.citations or [])}")


def g3_estimate_marked(runs: list[RunResult], report_text: str) -> GateResult:
    """G3：估值必须有可见标记（AC-07：断网时 100% 带标记）。"""
    issues: list[str] = []
    est_dims = 0
    for r in runs:
        for stat, name in ((r.salary, "薪资"), (r.rent, "租金"), (r.living, "消费")):
            if _is_estimate_stat(stat):
                est_dims += 1
                if "估值" not in (report_text or ""):
                    issues.append(f"{r.city} {name} 为估值但报告未标注")
    if est_dims == 0 and runs and "估值" in (report_text or ""):
        pass
    return GateResult(id="G3", passed=not issues, issues=issues,
                      detail=f"估值维度 {est_dims} 个")


def _is_estimate_stat(stat) -> bool:
    level = getattr(stat, "verify_level", None)
    if level is not None:
        return int(level) < int(VerifyLevel.L3)
    # SalaryStat / CostStat 没有 level 字段时，用 n / domains_n 判断
    n = getattr(stat, "n", 0) or 0
    real_n = getattr(stat, "real_n", None)
    if real_n is not None:
        return n == 0 or real_n == 0
    domains_n = getattr(stat, "domains_n", 0) or 0
    return n == 0 or domains_n == 0


def g4_relevance(jobs: list, target_job: str) -> GateResult:
    """G4：相关率 ≥80%。与质量分用**同一个** relevance_hit（乙-8）。"""
    issues: list[str] = []
    jobs = jobs or []
    if not jobs:
        return GateResult(id="G4", passed=False, issues=["无岗位样本可评估"])
    hit = 0
    for j in jobs:
        title = j.get("title", "") if isinstance(j, dict) else getattr(j, "title", "")
        if relevance_hit(target_job, title):
            hit += 1
    rate = hit / len(jobs)
    if rate < RELEVANCE_PASS:
        issues.append(f"相关率 {rate:.0%} < {RELEVANCE_PASS:.0%}")
    return GateResult(id="G4", passed=not issues, issues=issues,
                      detail=f"{hit}/{len(jobs)} 条相关")


def g5_complete(report: Report) -> GateResult:
    """G5：8 段齐全且非空。"""
    issues: list[str] = []
    texts = [str(s) for s in (report.sections or [])]
    for title in REPORT_SECTIONS:
        key = title.split(" ", 1)[1]
        hit = next((t for t in texts if key in t), "")
        if not hit or len(re.sub(r"\s", "", hit)) < 10:
            issues.append(f"缺段落或段落为空：{title}")
    return GateResult(id="G5", passed=not issues, issues=issues,
                      detail=f"{len(texts)} 段")


def evaluate(runs: list[RunResult], report: Report, jobs: list | None = None,
             weighted_score: float | None = None) -> tuple[float, bool, list[GateResult]]:
    """跑 5 道 Gate，返回 `(self_score, passed, gates)`。"""
    report_text = "\n".join(str(s) for s in (report.sections or []))
    gates = [
        g1_recomputable(runs),
        g2_citations(report),
        g3_estimate_marked(runs, report_text),
        g4_relevance(jobs or [], report.job),
        g5_complete(report),
    ]
    issues = [f"{g.id}: {i}" for g in gates for i in g.issues]
    score = weighted_score if weighted_score is not None else _weighted(gates)
    if issues:
        score = min(score, GATE_SCORE_CAP)
    passed = (not issues) and score >= SCORE_THRESHOLD
    report.gates = gates
    report.self_score = round(score, 2)
    return round(score, 2), passed, gates


def _weighted(gates: list[GateResult]) -> float:
    """没有外部加权分时的默认：5 道等权。"""
    return sum(1.0 for g in gates if g.passed) / max(1, len(gates))
