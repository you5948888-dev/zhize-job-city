# -*- coding: utf-8 -*-
"""城市择居 · 契约层（S0 契约冻结）。

**唯一职责**：定义「什么算真实数据」「什么算达标」「门槛怎么判」的形状与常量。
本模块不做 IO、不调 LLM、不依赖任何图状态 —— 谁都可以 import 它，且不会形成环。

来源（2026-11-04 并档后）：
- **当前唯一文档**：[docs/城市择居_需求分析与实现.md] §5「需求基线」——12 条需求决策、边界清单、
  非功能需求、AC-01~AC-31 验收标准都在那里；
- **数据契约的唯一真相是本模块与 `graph/state.py` 的类型定义**，不在文档里重复 ——
  文档写错类型不会让代码出错，但代码改了类型文档也不会自动跟上，所以让代码做权威；
- 历史上的《四系统融合方案》《点位设计定稿》《流程与架构》《细节审查表》已于 2026-11-04 删除，
  需要追溯「某个常量当初怎么定的」时用 `git log -- docs/` 取回（本文档段落即由它们裁决而来）。

**跨文档冲突裁决（已固化，不要再回头争）**：
- 质量分权重：四维 `0.40/0.30/0.20/0.10`（五维那版是旧口径）
- 成本多源门槛：**3 个独立域名**（对应 AC-26），不是 2
- 预算：**三上限**（节点 / 墙钟 / 调用），不是双上限

**为什么 thresholds 只写在这里**：历史上 calculator 用 2、reporter 用 3，
同一份 2 条真实样本的数据，一个说「不算估值」一个说「样本不足」——
两个模块对同一事实给出相反结论。阈值只能有一处定义。
"""
from __future__ import annotations

from enum import Enum, IntEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ============================================================ 一、常量（唯一定义处）

CALIBER_VERSION = "2026-10"

# —— 达标线 ——
# **达标线 ≠ 起步线**：这里只放「够不够格」的门槛（caliber 判数量、bridge 判 insufficient）。
# 「够用了就切到这档」的门槛是另一组名字，见下面的 POOL_MIN / MULTI_SOURCE_MIN ——
# 一个名字两个值（曾同时是 2 和 3）是历史遗留的口径分裂，不要再合回去。
MIN_REAL_JOBS = 3          # 每城真实岗位达标线（n=2 只出 P50 且封顶 0.50）
MIN_COST_SAMPLES = 3       # 每城成本样本达标线
MIN_DOMAINS = 3            # 独立域名达标线（同域名 3 条 ≠ 3 个来源）
JOBS_KEEP_LIMIT = 5        # 每城保留上限
COST_KEEP_LIMIT = 5

# —— 起步线（「够了就升级口径」的门槛，与达标线是两个问题）——
# 真实岗位达到 2 条就不再混入估值样本、薪资维度也从 0.70 起步。
# 为什么不是 3：2 条真实样本已明显好过「1 真实 + 若干估值」，
# 而达标线（3）回答的是「能不能出 P25/P75」，两者不该共用一个数字。
SALARY_REAL_POOL_MIN = 2
# 成本「多源交叉」的满分线：旧采集链路每城只抽 1~3 个候选，且**没有域名维度**
# （bridge 注释已承认 domains_n 是用条数顶替）。按 3 条卡，成本维度会长期停在 0.50 以下，
# 表现为「报告永远到不了强」——那不是数据变差，是门槛和数据形态不匹配。
# 一旦采集层补上 domains_n，把本值提到 MIN_DOMAINS 即可，调用方无需改动。
COST_MULTI_SOURCE_MIN = 2

# —— 薪资口径 ——
SALARY_MIN, SALARY_MAX = 3000, 200_000     # 换算后必须落在这个区间
PAY_MONTHS_MIN, PAY_MONTHS_MAX = 12, 24

# —— 成本口径 ——
RENT_PLAUSIBLE = (300, 20_000)             # 只做量级校验，不定义「正常值」
LIVING_PLAUSIBLE = (800, 6000)
# 总额来源必须扣居住项，否则房租被扣两次（C 的原实现最大漏洞）
TIER_DEDUCT = {"一线": 0.26, "新一线": 0.23, "二线": 0.21, "其他": 0.19}

# —— 质量分 ——
SCORE_THRESHOLD = 0.6
MAX_RETRY = 2                              # 共 3 次执行
QUALITY_WEIGHTS_JOBS = {"coverage": 0.40, "completeness": 0.30,
                        "authenticity": 0.20, "relevance": 0.10}
QUALITY_WEIGHTS_COST = {"coverage": 0.50, "authenticity": 0.30, "sufficiency": 0.20}

# —— 预算三上限 ——
MAX_NODES = 50
WALL_CLOCK_S = 240                         # P95 目标 180s
MAX_SEARCH_CALLS = 32
MAX_LLM_CALLS = 16
MAX_FETCH_CALLS = 20

# —— 可信度 ——
CONFIDENCE_WEIGHTS = {"salary": 0.50, "rent": 0.25, "living": 0.25}
GRADE_STRONG, GRADE_MEDIUM = 0.90, 0.60    # 短板封顶复用同一组分档线
# 成本链接判死（link_alive=False）时的维度分上限：数字可能是真的，但引用打不开、
# 谁也无法复核，不能拿「多源交叉」的分。与「0 样本档」同分。
COST_DEADLINK_SCORE_CAP = 0.60

# 薪资维度按**真实样本量**分档封顶：n=12 与 n=196 不该同分。
# 全量统计上线后，样本量第一次真正可分辨，不打分等于白算。
# 注意这是硬上限，不是加分项：n 少只能更低，不会因为别的原因更高。
SALARY_THIN_N = 10          # 少于 10 条：连一个像样的分布都谈不上
SALARY_MID_N = 30           # 少于 30 条：P25/P75 的边际还在抖
SALARY_CAP_THIN = 0.55
SALARY_CAP_MID = 0.75

# —— 交付 Gate ——
MIN_CITATIONS = 4
GATE_SCORE_CAP = 0.5                       # 任一 issue → score = min(score, 0.5)
RELEVANCE_PASS = 0.80                      # G4 相关率门槛

# —— 采集与抓取 ——
FETCH_TEXT_LEN = 2500                      # 存：供回验与引用
PROMPT_TEXT_LEN = 800                      # 喂模型
FETCH_TIMEOUT_S = 10
FETCH_CACHE_TTL, FETCH_CACHE_MAX = 600, 200
LINK_CHECK_LIMIT, LINK_CHECK_WORKERS, LINK_CHECK_TIMEOUT = 16, 4, 6
JOB_FRESHNESS_DAYS = 90
ESTIMATE_FALLBACK_MIN = MIN_REAL_JOBS      # 兜底补不满等于没兜（甲-2）

# —— 搜索降级 ——
SEARCH_BACKOFF_429 = (6, 12)
SEARCH_BACKOFF_ERR = (1.5, 3.0)
SAME_HOST_INTERVAL_S = 1.0


# ============================================================ 二、枚举

class VerifyLevel(IntEnum):
    """五级溯源。L3 以上才允许进计算（AC-04）。"""

    L0 = 0   # 无 url，或 estimate_source ∈ {llm, prior, static}
    L1 = 1   # 有 url 但未校验
    L2 = 2   # 链接存活 + 正文相关
    L3 = 3   # 数值在源文本命中
    L4 = 4   # L3 + 权威域名

    @property
    def computable(self) -> bool:
        return self >= VerifyLevel.L3


class MoneyPeriod(str, Enum):
    MONTH = "month"
    YEAR = "year"


class MoneyBasis(str, Enum):
    GROSS = "gross"
    NET = "net"


class StepRole(str, Enum):
    """路由只看 role，不看标题 —— 人审允许改标题，但不许改路由。"""

    JOBS = "jobs"
    RENT = "rent"
    LIVING = "living"
    CALC = "calc"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    DROPPED = "dropped"


class EstSource(str, Enum):
    LLM = "llm"
    PRIOR = "prior"
    STATIC = "static"
    UNBOUND = "unbound"


class CostKind(str, Enum):
    RENT_SHARED = "rent_shared"
    RENT_1BR = "rent_1br"
    LIVING = "living"


class ConfidenceLevel(str, Enum):
    STRONG = "strong"
    MEDIUM = "medium"
    WEAK = "weak"


class DecisionType(str, Enum):
    """决策类型决定「采什么」与「允不允许给结论句」。"""

    CROSS_TIER = "cross_tier"   # 跨层：完整计算 + 给结论
    SAME_TIER = "same_tier"     # 同层：粗算 + 强制声明「钱不是决定因素」
    RETURN_HOME = "return_home" # 回流：粗算 + 禁结论句 + 必列隐性补贴
    SAME_CITY = "same_city"     # 同城：拒答（薪资差恒为 0）


class Comparability(str, Enum):
    """可比性三档（D12 / REQ-CMP-01）。**不可比时禁止输出「哪边更划算」**。"""

    COMPARABLE = "可比"
    WEAK = "弱可比"
    INCOMPARABLE = "不可比"


class GateFail(Exception):
    """契约被违反。用于「不该发生的状态」，不要用它做普通业务判断。"""


# ============================================================ 三、状态机（7 条迁移）

ALLOWED_TRANSITIONS: set[tuple[StepStatus, StepStatus]] = {
    (StepStatus.PENDING, StepStatus.RUNNING),   # 调度派发
    (StepStatus.RUNNING, StepStatus.DONE),      # 执行成功
    (StepStatus.RUNNING, StepStatus.PENDING),   # 评估打回（擦回）
    (StepStatus.RUNNING, StepStatus.FAILED),    # 不可恢复错误
    (StepStatus.FAILED, StepStatus.PENDING),    # 人工重试
    (StepStatus.PENDING, StepStatus.DROPPED),   # 人审 DROP
    (StepStatus.DROPPED, StepStatus.PENDING),   # 人审 RESTORE
}


def can_transition(src: StepStatus, dst: StepStatus) -> bool:
    return (StepStatus(src), StepStatus(dst)) in ALLOWED_TRANSITIONS


def assert_transition(src: StepStatus, dst: StepStatus) -> None:
    if src == dst:
        return
    if not can_transition(src, dst):
        raise GateFail(f"非法状态迁移：{src.value} → {dst.value}")


# ============================================================ 四、6 个核心对象

class Money(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float = 0.0
    currency: str = "CNY"
    period: MoneyPeriod = MoneyPeriod.MONTH
    basis: MoneyBasis = MoneyBasis.GROSS
    caliber: str = ""

    @model_validator(mode="after")
    def _non_negative(self):
        if self.amount < 0:
            raise GateFail("Money.amount 不得为负（负数应归 0 或丢弃）")
        return self


class Provenance(BaseModel):
    """溯源。`is_estimate` / `estimate_source` 不在融合方案的对象字段里，
    但 8 条不变式的第 2 条依赖它们 —— 放在溯源里统一管理，避免每个对象各写一份。
    """

    model_config = ConfigDict(extra="forbid")

    url: str = ""
    domain: str = ""
    source_kind: Literal["jobdb", "site", "search", "llm", "prior", "static", "unbound"] = "search"
    verify_level: VerifyLevel = VerifyLevel.L0
    fetched_at: str = ""
    evidence: str = ""      # 命中的原文片段（回验失败也要留）
    note: str = ""
    is_estimate: bool = True
    estimate_source: EstSource | None = EstSource.UNBOUND

    @model_validator(mode="after")
    def _estimate_needs_source(self):
        # 不变式 2：is_estimate=true ⟹ estimate_source 非空
        if self.is_estimate and self.estimate_source is None:
            raise GateFail("is_estimate=True 必须给 estimate_source")
        return self

    @classmethod
    def real(cls, url: str, *, domain: str = "", level: VerifyLevel = VerifyLevel.L3,
             evidence: str = "", source_kind: str = "search", note: str = "") -> "Provenance":
        return cls(url=url, domain=domain, source_kind=source_kind, verify_level=level,
                   evidence=evidence, note=note, is_estimate=False, estimate_source=None)

    @classmethod
    def estimated(cls, source: EstSource, *, note: str = "") -> "Provenance":
        return cls(verify_level=VerifyLevel.L0, is_estimate=True,
                   estimate_source=source, note=note)


class JobSample(BaseModel):
    """一条岗位样本。`salary` 是**月等效代表值**，原始区间另存以便复算（AC-06）。"""

    model_config = ConfigDict(extra="forbid")

    city: str
    company: str = ""
    title: str = ""
    job_type: Literal["社招", "校招", ""] = ""
    salary: Money
    salary_lo: Money | None = None
    salary_hi: Money | None = None
    pay_months: int = 12
    skills: list[str] = Field(default_factory=list)
    freshness_days: int | None = None
    provenance: Provenance

    @property
    def is_estimate(self) -> bool:
        return self.provenance.is_estimate

    @property
    def verify_level(self) -> VerifyLevel:
        return self.provenance.verify_level


class CostSample(BaseModel):
    """一条成本样本。`items_n` / `domains_n` 必须拆开（AC-26）。"""

    model_config = ConfigDict(extra="forbid")

    city: str
    kind: CostKind
    amount: float
    items_n: int = 1
    domains_n: int = 1
    basket_detail: list[dict] = Field(default_factory=list)
    dispersion: Literal["normal", "discounted", "no_multi_source"] = "normal"
    provenance: Provenance

    @model_validator(mode="after")
    def _count_sanity(self):
        if self.items_n < self.domains_n:
            raise GateFail("items_n 不得小于 domains_n")
        return self

    @property
    def is_estimate(self) -> bool:
        return self.provenance.is_estimate


class SalaryStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    p25: float | None = None
    p50: float | None = None
    p75: float | None = None
    n: int = 0
    real_n: int = 0
    domains_n: int = 0
    dispersion: Literal["normal", "discounted", "no_multi_source"] = "normal"
    unit_assumed: str = "monthly"


class CostStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float | None = None
    n: int = 0
    domains_n: int = 0
    caliber: str = ""
    insufficient: bool = False


class DisposableStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conservative: float | None = None
    optimistic: float | None = None
    median: float | None = None
    basis: MoneyBasis = MoneyBasis.GROSS
    breakdown: dict = Field(default_factory=dict)


class Confidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: ConfidenceLevel = ConfidenceLevel.WEAK
    scores: dict[str, float] = Field(default_factory=dict)
    weakest: str = ""
    note: str = ""


class RunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str
    salary: SalaryStat = Field(default_factory=SalaryStat)
    rent: CostStat = Field(default_factory=CostStat)
    living: CostStat = Field(default_factory=CostStat)
    disposable: DisposableStat = Field(default_factory=DisposableStat)
    confidence: Confidence = Field(default_factory=Confidence)


class GateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    passed: bool
    issues: list[str] = Field(default_factory=list)
    detail: str = ""


REPORT_SECTIONS = [
    "1 标题与元信息",
    "2 口径与假设",
    "3 数据可信度与可比性",
    "4 核心要点",
    "5 对比表",
    "6 计算明细",
    "7 详细分析",
    "8 引用与执行记录",
]


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    job: str
    city_a: str
    city_b: str
    caliber_version: str = CALIBER_VERSION
    data_window: str = ""
    sections: list[str] = Field(default_factory=list)
    citations: list[dict] = Field(default_factory=list)
    gates: list[GateResult] = Field(default_factory=list)
    self_score: float = 0.0


# ============================================================ 五、8 条不变式

def check_invariants(runs: list[RunResult], report: Report | None = None) -> list[str]:
    """返回违反项列表；空列表 = 全部成立。

    这些不变式是「报告敢不敢交出去」的最后一道自检，不是构造期校验 ——
    构造期只拦明显错误（如负数金额），跨对象的一致性只能整体检查。
    """
    issues: list[str] = []

    for r in runs:
        # 1. L3+ ⟺ 有 url ∧ 存活 ∧ 数值命中（统计层看不到 url，只能在样本层逐条校验；
        #    这里验证它的推论：有真实样本才允许出分位）
        if r.salary.p25 is not None and r.salary.real_n < MIN_REAL_JOBS:
            issues.append(f"{r.city}: 真实样本 {r.salary.real_n} 条却输出了 P25/P75")

        # 3. items_n ≥ 1 ⟹ 至少一条 L3+ 参与统计
        if r.salary.n >= MIN_REAL_JOBS and r.salary.real_n < 1:
            issues.append(f"{r.city}: 薪资有 {r.salary.n} 条样本但无真实样本参与统计")

        # 4. confidence.level ≤ grade(最弱维度)
        if r.confidence.scores:
            from services.advisor.confidence import grade

            weakest = min(r.confidence.scores.values())
            cap = grade(weakest)
            if _rank(r.confidence.level) > _rank(cap):
                issues.append(
                    f"{r.city}: 可信度 {r.confidence.level.value} 高于最弱维度所能支撑的 {cap.value}"
                )

        # 5. disposable = net − rent − living，breakdown 可复算
        bd = r.disposable.breakdown or {}
        if {"salary_p50", "rent", "living"} <= set(bd) and r.disposable.median is not None:
            expect = bd["salary_p50"] - bd["rent"] - bd["living"]
            if abs(expect - r.disposable.median) > 1:
                issues.append(f"{r.city}: 可支配收入不可复算（breakdown={expect}, 实际={r.disposable.median}）")
        elif r.disposable.median is not None:
            issues.append(f"{r.city}: 可支配收入缺少 breakdown，无法复算（AC-06）")

    if report is not None:
        # 6. 报告每个金额能在 breakdown 找到来源 —— 由 delivery.G1 做，这里只查段落
        # 8. citations 每条都是 L3+
        for i, c in enumerate(report.citations):
            lv = c.get("verify_level")
            if lv is None or int(lv) < int(VerifyLevel.L3):
                issues.append(f"引用[{i}] 未达 L3（verify_level={lv}）")
        # G5 的前置：8 段齐全
        missing = [s for s in REPORT_SECTIONS if not any(s.split(" ", 1)[1] in x for x in report.sections)]
        if missing:
            issues.append("报告缺少段落：" + "、".join(missing))

    return issues


def _rank(level: ConfidenceLevel) -> int:
    return {ConfidenceLevel.WEAK: 0, ConfidenceLevel.MEDIUM: 1, ConfidenceLevel.STRONG: 2}[level]


def assert_invariants(runs: list[RunResult], report: Report | None = None) -> None:
    issues = check_invariants(runs, report)
    if issues:
        raise GateFail("；".join(issues))


__all__ = [name for name in dir() if not name.startswith("_")]
