"""QualityChecker（加分项 6）：给每个搜索步骤的产物打 0-1 质量分。

评分采用**规则打分**（稳定、便宜、可解释）。

**权重表在 `contract.QUALITY_WEIGHTS_JOBS / QUALITY_WEIGHTS_COST`（唯一定义处）**，
本模块只负责算出各维度的取值 —— 以前这里的权重是硬编码的另一套
（0.40/0.35/0.25 与 0.50/0.50），contract 里那张表从来没人读，写着写着就成了两份口径。

维度：
- 岗位四维：覆盖度 / 完整度 / 真实度 / 相关性
- 成本三维：覆盖度 / 真实度 / 充分度
想更"智能"可以把覆盖度换成 LLM 相关性判断，规则部分建议保留做兜底。
"""
import logging

from services.advisor.agents.job_researcher import MIN_JOBS_PER_CITY, is_placeholder
from services.advisor.contract import (
    COST_MULTI_SOURCE_MIN,
    QUALITY_WEIGHTS_COST,
    QUALITY_WEIGHTS_JOBS,
)
from services.advisor.graph.state import Step
from services.advisor.relevance import relevance_rate

logger = logging.getLogger(__name__)


def _score_jobs(jobs: list, city_a: str, city_b: str, target: str = "") -> float:
    if not jobs or not city_a:
        return 0.0

    # 1) 覆盖度：每城是否达标
    hit = 0
    for city in (city_a, city_b):
        if len([j for j in jobs if j.city == city]) >= MIN_JOBS_PER_CITY:
            hit += 1
    coverage = hit / 2

    # 2) 完整度：公司/岗位/薪资/链接/技能
    fields = 0
    for j in jobs:
        fields += 0.2 if not is_placeholder(j.company) else 0
        fields += 0.2 if j.title else 0
        fields += 0.3 if j.salary_min > 0 and j.salary_max > 0 else 0
        fields += 0.1 if j.skills else 0
        fields += 0.2 if j.url else 0
    completeness = fields / len(jobs)

    # 3) 真实度：真实采集结果占比（不是估值的比例）
    authenticity = len([j for j in jobs if not j.is_estimated]) / len(jobs)

    # 4) 相关性：与 G4 共用 relevance_hit —— 两套实现会变成
    #    「质量分说相关、Gate 说不相关」，而没人知道该信哪个
    relevance = relevance_rate([j.title for j in jobs], target)

    w = QUALITY_WEIGHTS_JOBS
    return round(w["coverage"] * coverage
                 + w["completeness"] * completeness
                 + w["authenticity"] * authenticity
                 + w["relevance"] * relevance, 2)


def _score_cost(costs: list, field: str) -> float:
    if not costs:
        return 0.0
    attr = "rent" if field == "rent" else "living"
    values = [(getattr(c, attr), getattr(c, f"{attr}_estimated"), getattr(c, f"{attr}_samples"))
              for c in costs]
    with_value = len([v for v, _, _ in values if v > 0])
    coverage = with_value / len(values)
    real = len([1 for v, est, _ in values if v > 0 and not est])
    authenticity = real / with_value if with_value else 0.0
    # 充分度：样本够不够到「多源」线（1 条算半份，2 条及以上满分）
    suff = [min(1.0, s / COST_MULTI_SOURCE_MIN) for v, _, s in values if v > 0 and s]
    sufficiency = sum(suff) / len(suff) if suff else 0.0

    w = QUALITY_WEIGHTS_COST
    return round(w["coverage"] * coverage
                 + w["authenticity"] * authenticity
                 + w["sufficiency"] * sufficiency, 2)


def score_step(step: Step, jobs: list, costs: list, city_a: str, city_b: str,
               target: str = "") -> float:
    """按 step.target 选择评分函数。calc 类步骤得分恒为 1.0（确定性结果无需评估）。

    `target` 是用户问的目标岗位，只给相关性维度用；不传时该维按 0 计。
    """
    if step.target == "job":
        s = _score_jobs(jobs, city_a, city_b, target)
    elif step.target in ("rent", "living"):
        s = _score_cost(costs, step.target)
    else:
        s = 1.0
    logger.info(f"[score] 步骤{step.index}（{step.target}）质量分 = {s}")
    return s
