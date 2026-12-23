"""全局状态与数据契约。

多智能体协作的关键：**agent 之间不互相调用，只往这里写结构化数据**，下游只读。
每个数据模型都带 is_estimated 标记 —— 这是「降级可追溯」的地基（约束 5）。

## 合并策略（显式化）

LangGraph 里多个节点写同一个 key 时，若没有 reducer，**后写的就是整体覆盖**。
原实现靠「每个 agent 自觉返回全量」这一隐式契约维持正确性，
一旦并行（同一轮两个城市各自采集）就会互相抹掉对方的数据。

现在按数据类型分别定义合并方式：

| 字段 | 合并方式 | 理由 |
|---|---|---|
| jobs | 按城市整批替换 | 重做是为了「换一批更好的」，新旧混算会稀释改进 |
| costs | 按城市**字段级**合并 | rent / living 由两个步骤分别采集，整体覆盖会把另一个清零 |
| incomes | 按城市覆盖 | 同城只保留最后一次计算结果 |
| citations | 按 url 去重追加 | 重做会让同一批链接反复追加 |
| logs | 直接追加 | 审计流水，重复无害 |
"""
from operator import add
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator
from typing_extensions import TypedDict

from services.advisor.data.cities import normalize


# ============ 可信度口径 ============
# 阈值一律在 `contract.py`（唯一定义处），本模块不再另存一份 ——
# 曾经这里写 2、contract 写 3，同一份 2 条真实样本的数据，
# 一个说「不算估值」、一个说「样本不足」，两个模块对同一事实给出相反结论。


# ============ 研究计划 ============

class Step(BaseModel):
    """计划中的一步。step_type 决定调度到哪个 agent，target 决定该 agent 采什么。"""
    index: int
    title: str
    step_type: Literal["search", "calc"]
    target: Literal["job", "rent", "living", "income"]
    status: Literal["pending", "done"] = "pending"
    score: float = 0.0
    retry: int = 0  # 已重做次数，硬上限由 MAX_RETRY 控制


# ============ 采集产物 ============

class _CityKeyed(BaseModel):
    """
    以城市为 key 的数据模型基类。

    city 在**构造时**归一：合并器拿它当 dict key，report 与前端拿它做精确比较
    （`c.city == income.city`）。只要有一条数据保留「杭州市」这种写法，
    对比表就会多出一行。在模型层收口，比在每个 agent 的构造点各归一一次可靠。
    """
    city: str

    @field_validator("city", mode="after")
    @classmethod
    def _normalize_city(cls, value: str) -> str:
        return normalize(value)


class JobPosting(_CityKeyed):
    """一条真实岗位信息（步骤 1 的产出单元）。单位统一为「元/月」。

    `salary_min/max` 是**月基薪**（岗位实发的月薪），不是月等效：
    表格要让人对上招聘页原文。折算成月等效只在算分位时做（`calc.monthly_equiv`），
    依据是 `pay_months` —— 不带着这个字段，「·13薪」的岗位就按 12 薪进了分位池，
    同一份库上统计图（已折算）和报告回退口径（未折算）会给出两个中位数。
    """
    company: str = ""
    title: str = ""
    salary_min: int = 0
    salary_max: int = 0
    pay_months: int = 12        # 年发薪月数：12 = 无年终奖信息，13/14/15 常见，最高 24
    skills: list[str] = Field(default_factory=list)
    url: str = ""
    is_estimated: bool = False  # True = 搜索未取到真实数据，为估值
    source: str = "web"         # 数据来源：jobdb（本地岗位库）/ web（搜索抽取）/ estimate（估值）
    platform: str = ""          # 本地库来源平台（BOSS直聘/猎聘…）；搜索抽取为空


class CityCost(_CityKeyed):
    """单个城市的成本数据（步骤 2/3 的产出单元）。"""
    rent: int = 0                    # 单间月租金
    living: int = 0                  # 日常月消费
    rent_estimated: bool = True
    living_estimated: bool = True
    rent_url: str = ""
    living_url: str = ""
    # 参与中位数的来源条数：**可信度的直接刻度**
    # 0 = 纯先验估值（最弱），1 = 孤证，≥2 = 多源交叉（最强）
    rent_samples: int = 0
    living_samples: int = 0
    # 来源链接的存活三态：None = 未校验（无 url / 403 无法判断），False = 判死。
    # 三态不能压成两态 —— 「没校验」和「判死」对可信度的影响完全不同，
    # 而 estimated 只回答「数字是不是猜的」，回答不了「引用能不能打开」。
    rent_link_ok: bool | None = None
    living_link_ok: bool | None = None


class IncomeResult(_CityKeyed):
    """单个城市的可支配收入（N8 的产出单元）。

    三档口径（P52/P56）：**保守 = P25，中位 = P50（结论主值），乐观 = P75**。
    `p25`/`p75` 在样本 <3 时为 0（只出 P50）—— 不拿两点均值假装分位数。
    """
    conservative: int = 0   # P25 − 租金 − 消费
    median: int = 0         # P50 − 租金 − 消费（结论主值）
    optimistic: int = 0     # P75 − 租金 − 消费
    salary_min: int = 0     # 以下留痕，供验收标准 4 手动复算
    salary_max: int = 0
    p25: int = 0            # 薪资分位（月等效中点集合）；n<3 时为 0
    p50: int = 0
    p75: int = 0
    sample_n: int = 0       # 参与统计的样本数（含估值）
    real_n: int = 0         # 其中真实样本数
    rent: int = 0
    living: int = 0
    salary_estimated: bool = True   # 仅薪资维度是否估值（报告里单独标注）
    estimated: bool = True          # 三者任一为估值即为 True


# ============ 合并器（LangGraph reducer） ============
# 只写「合并语义」，不做校验：数据合法性由各 agent 保证，这里负责不丢、不重、不互相覆盖。


def _key(item: _CityKeyed) -> str:
    """
    合并用 key：一律走归一化。

    模型层已有 validator，这里是第二道闸——LangGraph 反序列化、
    `model_construct` 或上游手工拼 dict 都可能绕过校验，而 key 一旦不一致，
    后果是「同一城市两行」，不是报错，没人会立刻发现。
    """
    return normalize(item.city)


def _canonical(item: _CityKeyed) -> _CityKeyed:
    """深拷贝并把 city 字段同步成规范名：对象里的名字要和 dict key 字面一致。"""
    key = _key(item)
    if item.city == key:
        return item.model_copy(deep=True)
    return item.model_copy(deep=True, update={"city": key})


def merge_jobs(left: list[JobPosting], right: list[JobPosting]) -> list[JobPosting]:
    """
    岗位合并：**以新数据出现的城市为准整批替换，其余城市原样保留**。

    为什么不按条去重后累积：
      qcheck 判低分才会重做，重做的语义就是「换一批更好的数据」。
      新旧样本混在一起再取中位数，旧的低质量样本会稀释重做的收益。

    为什么按城市而非整体替换：
      并行采集时每个 agent 只负责一个城市，整体替换会让先完成的那批被抹掉。
    """
    right = list(right or [])
    if not right:
        return list(left or [])
    # 比较与替换都按规范名：「杭州市」的整批新数据必须能替换掉「杭州」的旧数据
    refreshed = {_key(p) for p in right}
    kept = [p for p in (left or []) if _key(p) not in refreshed]
    return kept + right


def merge_costs(left: list[CityCost], right: list[CityCost]) -> list[CityCost]:
    """
    成本合并：按城市做**字段级**合并。

    rent 与 living 是两个独立步骤分别采集，各自只填自己那个字段。
    若按「后写整体覆盖」，living 步骤会把 rent 步骤刚采到的租金清零。
    """
    merged: dict[str, CityCost] = {}
    for c in left or []:
        merged[_key(c)] = _canonical(c)

    for c in right or []:
        key = _key(c)
        hit = merged.get(key)
        if hit is None:
            merged[key] = _canonical(c)
            continue
        # 只在新区间有效（>0）时覆盖，并同步该字段的估值标记、来源链接与样本数。
        # 样本数是可信度刻度，漏同步会让「3 源交叉」降级显示成「孤证」
        if c.rent > 0:
            hit.rent = c.rent
            hit.rent_estimated = c.rent_estimated
            hit.rent_url = c.rent_url
            hit.rent_samples = c.rent_samples
            hit.rent_link_ok = c.rent_link_ok
        if c.living > 0:
            hit.living = c.living
            hit.living_estimated = c.living_estimated
            hit.living_url = c.living_url
            hit.living_samples = c.living_samples
            hit.living_link_ok = c.living_link_ok
    return list(merged.values())


def merge_incomes(left: list[IncomeResult], right: list[IncomeResult]) -> list[IncomeResult]:
    """可支配收入：同一城市只保留最后一次计算结果（重算即覆盖）。"""
    merged: dict[str, IncomeResult] = {}
    for i in list(left or []) + list(right or []):
        merged[_key(i)] = _canonical(i)
    return list(merged.values())


def merge_citations(left: list[dict], right: list[dict]) -> list[dict]:
    """
    引用：按 url 去重追加。重做会让同一批链接反复进入状态。

    无 url 的引用直接丢弃：报告渲染时（reporter._fmt_citations）本来就跳过无链接条目，
    留在状态里只会在重做时不断堆积冗余数据。
    """
    out: list[dict] = []
    seen: set[str] = set()
    for c in list(left or []) + list(right or []):
        if not isinstance(c, dict):
            continue
        url = (c.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(c)
    return out


# ============ 图状态 ============

class State(TypedDict):
    # — 输入与意图 —
    question: str
    intent: Literal["chat", "research", ""]
    chat_reply: str
    job: str
    city_a: str
    city_b: str
    # 用工身份口径（社招 / 校招 / 实习）：由 router 从提问里识别，默认社招。
    # 社招与校招的薪资差按城市翻转（北京校招 +22%、郑州 -32%），
    # 两城对比时混算等于比「岗位结构」而不是比「同一个人」，见 advisor/identity.py
    identity: str

    # — 计划调度 —
    plan: list[Step]
    current_step: int          # -1 表示全部完成

    # — 采集结果 —
    # 全部带 reducer：并行/重做时由合并器决定「叠加还是替换」，
    # 不再依赖「节点必须返回全量」这种靠自觉维持的隐式契约
    jobs: Annotated[list[JobPosting], merge_jobs]
    costs: Annotated[list[CityCost], merge_costs]
    incomes: Annotated[list[IncomeResult], merge_incomes]
    # 每城的**全量**薪资统计（本地库去重后）：报告分位用它，展示表格仍用 jobs。
    # 不带 reducer —— 重做时整体替换，混两份统计会让「n=196」这种数字失去意义。
    salary_stats: dict[str, dict]

    # — 产出 —
    citations: Annotated[list[dict], merge_citations]   # [{title, url}]
    final_report: str
    # 决策摘要的结构化版本：前端摘要卡 / 对比图 / 导出都消费它，
    # 与报告第 4 段决策卡同源，前端不再从 markdown 里抠数字
    report_summary: dict
    report_path: str
    logs: Annotated[list[str], add]

    # — 交付自检（v2.4.3：5 道 Gate）—
    duration_ms: int
    self_score: float
    gate_result: list[dict]      # GateResult 的 dict 版本，便于 SSE / 落库
    started_monotonic: float     # 单调时钟起点：墙钟预算与总耗时的唯一来源

    # — 预算（v2.4.3：节点 / 墙钟 / 调用三上限）—
    budget: object               # Budget 实例（工具层通过线程本地作用域记账）
    budget_exhausted: str        # 触顶说明，非空时报告第 2 段必须写明提前结束原因

    # — 取消信号（v2.9：任务与 HTTP 请求解耦后必须能叫停）—
    # threading.Event：任务管理器塞进来，节点入口检查；CLI 直跑 / 单测时为 None
    cancel_event: object

    # — 决策类型与可比性（P11/P12 / D12）—
    decision_type: str           # cross_tier / same_tier / return_home / same_city
    decision_note: str           # 「本次判定为跨层（一线 → 新一线）」
    comparability: dict          # {level, reasons}
