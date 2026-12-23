# -*- coding: utf-8 -*-
"""旧图状态 → 新契约对象的桥（S1）。

**为什么需要桥**：采集层（`agents/job_researcher` / `cost_researcher`）仍产出旧对象
（`JobPosting` / `CityCost` / `IncomeResult`），而计算、可信度、交付 Gate 已迁到新契约
（`RunResult` / `Report`）。一次性重写采集层风险高（爬虫与搜索无法在沙盒验证），
所以先用一层**纯函数映射**：映射规则本身可单测，且不引入第二套口径。

桥接时的**诚实降级**（必须写进报告，不能假装有）：
- 旧 `CityCost` 只有 `rent_samples`/`living_samples`，没有域名维度 →
  `domains_n` 暂按样本数计，报告标注「旧链路未做域名去重」
- 旧 `IncomeResult` 只有保守/乐观两个点，没有 P25/P75 → 分位字段留空，
  代表值取两点中值（n=2 时中位数本来就是均值）
"""
from __future__ import annotations

from services.advisor import calc
from services.advisor.confidence import cost_dimension, evaluate as evaluate_confidence
from services.advisor.contract import (
    MIN_COST_SAMPLES,
    Confidence,
    ConfidenceLevel,
    CostStat,
    DisposableStat,
    Report,
    RunResult,
    SalaryStat,
    VerifyLevel,
)
from services.advisor.provenance import domain_of

LEGACY_CALIBER_NOTE = "旧采集链路按样本条数计来源，域名去重待采集层改造"


def _is_estimated_job(job) -> bool:
    return bool(getattr(job, "is_estimated", False) or getattr(job, "source", "") == "estimate")


def _job_domains(jobs: list) -> int:
    domains = {domain_of(getattr(j, "url", "")) for j in jobs}
    domains.discard("")
    return len(domains)


def _salary_dimension(jobs: list) -> float:
    if not jobs:
        return 0.0
    items_n = len(jobs)
    domains_n = _job_domains(jobs) or items_n
    amounts = [getattr(j, "salary_max", 0) for j in jobs if getattr(j, "salary_max", 0)]
    factor, tag = calc.dispersion_factor(amounts)
    score = calc.dimension_score(items_n=items_n, domains_n=domains_n, dispersion=factor)
    return round(score, 3)


def _cost_dimension(samples: int, estimated: bool, link_ok: bool | None = None) -> float:
    """成本维度：直接复用 `confidence.cost_dimension`。

    旧链路没有域名维度（`domains_n` 只能拿条数顶替），所以不能走
    `calc.dimension_score` 的域名双封顶 —— 那会让同一份数据在报告里 1.00、
    在 RunResult 里 0.30。两处算同一件事，就只能有一处实现。
    """
    return cost_dimension(estimated, samples, link_ok)


_LEVEL = {"强": ConfidenceLevel.STRONG, "中": ConfidenceLevel.MEDIUM,
          "弱": ConfidenceLevel.WEAK, "无数据": ConfidenceLevel.WEAK}


def build_run_results(state: dict, conf_rows: list[dict] | None = None) -> list[RunResult]:
    """把一次研究的旧状态映射成新契约的 `RunResult`（每城一条）。

    `conf_rows` 由 `reporter.confidence_payload` 传入时以它为准 —— 报告正文、
    SSE 下发与 RunResult 必须是同一份可信度结论，不能各算一遍。
    """
    jobs = state.get("jobs") or []
    costs = {c.city: c for c in (state.get("costs") or [])}
    conf_by_city = {c.get("city"): c for c in (conf_rows or []) if isinstance(c, dict)}
    runs: list[RunResult] = []

    for income in state.get("incomes") or []:
        city = income.city
        city_jobs = [j for j in jobs if j.city == city]
        real_jobs = [j for j in city_jobs if not _is_estimated_job(j)]
        cost = costs.get(city)

        # 缺失不是 0：旧模型用 0 表示「没采到」，桥接时必须还原成 None，
        # 否则报告会显示「租金 0，可支配 = 薪资」，而这是最容易被当成结论的错数
        rent = float(income.rent) if income.rent else None
        living = float(income.living) if income.living else None
        # N8 已经给出分位：优先用 p25/p50/p75；旧状态（无分位字段）回退到两点中值
        sample_n = int(getattr(income, "sample_n", 0) or 0)
        sal_p50 = float(income.p50) if getattr(income, "p50", 0) else (
            round((income.salary_min + income.salary_max) / 2, 2)
            if income.salary_min and income.salary_max else None)
        sal_p25 = float(income.p25) if (sample_n >= 3 and getattr(income, "p25", 0)) else None
        sal_p75 = float(income.p75) if (sample_n >= 3 and getattr(income, "p75", 0)) else None

        # 分位缺失时保守/乐观退化为中位（不拿两点均值假装分位数）
        cons_salary = sal_p25 if sal_p25 is not None else sal_p50
        opt_salary = sal_p75 if sal_p75 is not None else sal_p50
        median, why = calc.disposable(sal_p50, rent, living)
        conservative, _ = calc.disposable(cons_salary, rent, living)
        optimistic, _ = calc.disposable(opt_salary, rent, living)

        rent_samples = int(getattr(cost, "rent_samples", 0) or 0) if cost else 0
        living_samples = int(getattr(cost, "living_samples", 0) or 0) if cost else 0
        rent_est = bool(getattr(cost, "rent_estimated", True)) if cost else True
        living_est = bool(getattr(cost, "living_estimated", True)) if cost else True
        # 链接三态原样取：None（未校验）不能当成 False（判死），反之也不行
        rent_link_ok = getattr(cost, "rent_link_ok", None) if cost else None
        living_link_ok = getattr(cost, "living_link_ok", None) if cost else None

        scores = {
            "salary": _salary_dimension(city_jobs),
            "rent": _cost_dimension(rent_samples, rent_est, rent_link_ok),
            "living": _cost_dimension(living_samples, living_est, living_link_ok),
        }
        if city in conf_by_city:
            row = conf_by_city[city]
            conf = Confidence(
                level=_LEVEL.get(str(row.get("level") or "弱"), ConfidenceLevel.WEAK),
                scores=row.get("scores") or scores,
                weakest=str((row.get("weakest") or {}).get("label") or ""),
                note=str(row.get("note") or ""),
            )
        else:
            conf = evaluate_confidence(scores)

        runs.append(RunResult(
            city=city,
            salary=SalaryStat(
                p25=None if (len(real_jobs) < 3 or sal_p25 is None) else sal_p25,
                p50=sal_p50,
                p75=None if (len(real_jobs) < 3 or sal_p75 is None) else sal_p75,
                n=len(city_jobs),
                real_n=len(real_jobs),
                domains_n=_job_domains(city_jobs),
                dispersion="normal",
                unit_assumed="monthly",
            ),
            rent=CostStat(
                value=rent, n=rent_samples, domains_n=rent_samples,
                caliber="rent_shared（旧链路未分组）",
                # insufficient 是「达不达标」，与维度分用的「多源满分线」是两个阈值
                insufficient=rent_samples < MIN_COST_SAMPLES,
            ),
            living=CostStat(
                value=living, n=living_samples, domains_n=living_samples,
                caliber="不含房租（旧链路）",
                insufficient=living_samples < MIN_COST_SAMPLES,
            ),
            disposable=DisposableStat(
                conservative=conservative, median=median, optimistic=optimistic,
                breakdown={"salary_p25": cons_salary, "salary_p50": sal_p50,
                           "salary_p75": opt_salary,
                           "rent": rent, "living": living,
                           "formula": "salary(税前) - rent - living",
                           "missing": why},
            ),
            confidence=conf,
        ))
    return runs


def build_report(state: dict, sections: list[str], citations: list[dict],
                 gates: list | None = None, self_score: float = 0.0) -> Report:
    """组装报告对象。`sections` 是 8 段正文（每段含 `## ` 标题）。"""
    normalized: list[dict] = []
    for c in citations or []:
        item = dict(c) if isinstance(c, dict) else {"url": str(c)}
        if "verify_level" not in item:
            # 旧链路没有回验：有 url 记 L1，无 url 记 L0 —— 绝不假装 L3
            item["verify_level"] = int(VerifyLevel.L1) if item.get("url") else int(VerifyLevel.L0)
        normalized.append(item)
    return Report(
        run_id=str(state.get("run_id") or ""),
        job=str(state.get("job") or ""),
        city_a=str(state.get("city_a") or ""),
        city_b=str(state.get("city_b") or ""),
        data_window=str(state.get("data_window") or ""),
        sections=sections,
        citations=normalized,
        gates=gates or [],
        self_score=self_score,
    )


def markdown_to_sections(text: str) -> list[str]:
    """按 `## ` 切段。G5 的「8 段齐全」必须能机器判定，不能靠人眼数标题。"""
    parts: list[str] = []
    current: list[str] = []
    for line in (text or "").splitlines():
        if line.startswith("## "):
            if current:
                parts.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        parts.append("\n".join(current).strip())
    return [p for p in parts if p]


def money(value: float | None) -> str:
    """金额显示：缺失给「—」，不要写 0（0 是估计，缺失是事实）。"""
    if value is None:
        return "—"
    return f"{value:,.0f}"
