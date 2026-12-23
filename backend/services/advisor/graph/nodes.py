"""图节点层。

定位：**薄壳**。节点只负责「调度 + 写状态」，业务逻辑全部下沉到 ../agents 的专职 agent。
这样多智能体流程（谁先谁后、失败怎么办）肉眼可见地集中在本文件和 builder.py。
"""
import functools
import logging
import re
import time

from services.advisor import calc
from services.advisor.agents.cost_researcher import collect_cost, ensure_costs
from services.advisor.agents.job_researcher import collect_jobs
from services.advisor.agents.reporter import render_report, report_summary, salary_stats_used
from services.advisor.agents.router import route
from services.advisor.agents.scorer import score_step
from services.advisor.budget import bind as bind_budget
from services.advisor.cancel import check_cancelled
from services.advisor.config import env_float, env_int
from services.advisor.contract import MAX_RETRY as DEFAULT_MAX_RETRY
from services.advisor.contract import SALARY_REAL_POOL_MIN
from services.advisor.contract import SCORE_THRESHOLD as DEFAULT_SCORE_THRESHOLD
from services.advisor.data.cities import normalize
from services.advisor.graph.state import IncomeResult, State, Step

logger = logging.getLogger(__name__)

# env 可覆盖，但默认值只能来自 contract —— 两处各写一个 0.6，改了一处另一处不会动
MAX_RETRY = env_int("MAX_RETRY", DEFAULT_MAX_RETRY)          # 单步最多重做次数（约束 2）
SCORE_THRESHOLD = env_float("SCORE_THRESHOLD", DEFAULT_SCORE_THRESHOLD)


# ============ 节点耗时埋点 ============
#
# 整轮研究实测 189 秒，但此前只有「总耗时」一个数字，日志只能说明跑了什么、
# 说不清慢在哪一步 —— 优化全靠猜。这里给每个节点记耗时，并写进 logs
# （SSE 会把最后几条 logs 推给前端，用户也能看到每步花了多久）。

def timed_node(name: str):
    """给节点函数套一层计时。节点可能被多次调用（重做），每次都单独记一行。"""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            state = args[0] if args else kwargs.get("state")
            # 取消检查放在最前：任务与请求解耦后，用户随时可能按下停止。
            # 粒度是节点边界 —— 不硬杀线程，正在跑的 LLM/搜索调用让它跑完
            check_cancelled(state)
            # 每个节点执行都：①把 Budget 绑定到当前线程（工具层据此记账）
            # ②记一次节点数。tick 返回 False 也不在这里中断 ——
            # 是否收尾由 pick 的「预算优先」统一判定，节点不该各自决定去留。
            budget = state.get("budget") if isinstance(state, dict) else None
            if budget is not None:
                bind_budget(budget)
                budget.tick_node()
            started = time.monotonic()
            try:
                result = fn(*args, **kwargs)
            finally:
                cost = time.monotonic() - started
                # research 节点一步跑三次（job/rent/living），不带维度的话三行日志分不清
                label = name
                if name == "research" and isinstance(state, dict):
                    idx = state.get("current_step", -1)
                    plan = state.get("plan") or []
                    if 0 <= idx < len(plan):
                        label = f"research[{plan[idx].target}]"
                logger.info(f"[timing] {label} {cost:.1f}s")
            if isinstance(result, dict):
                result.setdefault("logs", []).append(f"[耗时] {label} {cost:.1f}s")
            return result
        return wrapper
    return deco


# ============ 1. 意图分流 ============

@timed_node("router")
def router_node(state: State) -> dict:
    return {**route(state["question"]), "logs": ["router: 意图识别完成"]}


@timed_node("chat")
def chat_node(state: State) -> dict:
    # 不 print：Web 端的回复走 SSE 推给前端，终端再打一遍纯属噪声；
    # 且 Windows GBK 控制台可能因特殊字符抛 UnicodeEncodeError
    logger.info(f"[chat] {state['chat_reply']}")
    return {"logs": ["chat: 直接回复，未启动研究流程"]}


# ============ 2. 研究规划（固定 4 步） ============

def build_plan(job: str, city_a: str, city_b: str) -> list[Step]:
    """固定 4 步：3 个搜索步 + 1 个计算步。城市/岗位随输入变化（验收标准 2、7）。"""
    return [
        Step(index=1, title=f"采集 {city_a}、{city_b} 两城「{job}」岗位的在招信息与薪资",
             step_type="search", target="job"),
        Step(index=2, title=f"采集 {city_a}、{city_b} 两城的单间月租金水平",
             step_type="search", target="rent"),
        Step(index=3, title=f"采集 {city_a}、{city_b} 两城的日常月消费水平",
             step_type="search", target="living"),
        # 注意：这里用 ASCII 减号，不用 U+2212（−）——
        # 后者在 Windows GBK 控制台/日志里会抛 UnicodeEncodeError
        Step(index=4, title=f"按「月薪 - 月租金 - 月消费」计算 {city_a}、{city_b} 两城可支配收入并对比",
             step_type="calc", target="income"),
    ]


@timed_node("planner")
def planner_node(state: State) -> dict:
    from services.advisor.contract import DecisionType
    from services.advisor.decision import classify, explain

    plan = build_plan(state["job"], state["city_a"], state["city_b"])

    # 决策类型在 router 已判定；走到这里只能是 planner 被单独调用的情况。
    # 信息不足时**默认跨层**并标注「未识别类型，按通用模型计算」——
    # 默认拒答比默认粗算更糟：用户问的是真问题，只是信息没给全。
    raw = (state.get("decision_type") or "").strip()
    try:
        dtype = DecisionType(raw) if raw else None
    except ValueError:
        dtype = None
    if dtype is None:
        dtype, note = classify(state.get("question") or "", state["city_a"], state["city_b"])
        decision_note = explain(dtype, note) if note else "未识别类型，按通用模型计算"
    else:
        decision_note = state.get("decision_note") or explain(dtype, "")

    logger.info(
        f"[planner] 研究计划（{len(plan)} 步）：{state['job']} —— "
        f"{state['city_a']} vs {state['city_b']} | {decision_note} | "
        + " ; ".join(
            f"{s.index}.[{'搜索' if s.step_type == 'search' else '计算'}]{s.title}" for s in plan
        )
    )
    return {"plan": plan, "current_step": 0, "decision_type": dtype.value,
            "decision_note": decision_note,
            "logs": [f"planner: 生成固定 4 步计划（{decision_note}）"]}


# ============ 3. 人工审核（加分项 7，默认关闭） ============

@timed_node("review")
def human_review_node(state: State, config=None) -> dict:
    review = bool(((config or {}).get("configurable") or {}).get("review", False))
    if not review:
        return {}

    print("\n" + "-" * 60)
    print("人工审核：输入 [ACCEPT] 接受计划，或输入 [EDIT] 修改后继续")
    print("-" * 60)

    while True:
        ans = input("> ").strip().upper()
        if ans == "[ACCEPT]":
            logger.info("[review] 计划已接受")
            return {"logs": ["review: 用户接受计划"]}
        if ans.startswith("[EDIT]"):
            job = input(f"岗位（回车保持 {state['job']}）> ").strip() or state["job"]
            # 手输的城市必须归一：下游 merge_costs/merge_incomes 拿 city 当 dict key，
            # 报告与前端又用 city == 精确匹配。这里放「杭州市」进去，同一座城市会在
            # 对比表里占两行，可支配收入直接算不出来
            city_a = normalize(input(f"城市 A（回车保持 {state['city_a']}）> ").strip() or state["city_a"])
            city_b = normalize(input(f"城市 B（回车保持 {state['city_b']}）> ").strip() or state["city_b"])
            plan = build_plan(job, city_a, city_b)
            print("\n修改后的计划：")
            for s in plan:
                print(f"  {s.index}. [{'搜索' if s.step_type == 'search' else '计算'}] {s.title}")
            logger.info(f"[review] 计划已修改：job={job}, {city_a} vs {city_b}")
            return {
                "job": job, "city_a": city_a, "city_b": city_b, "plan": plan, "current_step": 0,
                "logs": [f"review: 用户修改计划为 {job} / {city_a} vs {city_b}"],
            }
        print("无法识别，请输入 [ACCEPT] 或 [EDIT]")


# ============ 4. 步骤调度 ============

@timed_node("pick")
def pick_step_node(state: State) -> dict:
    """选第一个未完成的步骤；全部完成或预算触顶则返回 -1，交给 reporter。"""
    from services.advisor.budget import current as current_budget
    from services.advisor.dispatcher import budget_exhausted_note

    budget = state.get("budget") or current_budget()
    # 预算必须排第一：否则会出现「节点数已超 → 仍派发一次 → 又超一次」的越界
    if budget is not None and not budget.ok():
        note = budget_exhausted_note(state)
        logger.warning(f"[pick] {note}")
        return {"current_step": -1, "budget_exhausted": note, "logs": [f"[预算] {note}"]}

    for i, s in enumerate(state["plan"]):
        if s.status != "done":
            logger.info(f"[pick] 执行步骤 {s.index}：{s.title}")
            return {"current_step": i}
    return {"current_step": -1}


@timed_node("research")
def researcher_node(state: State) -> dict:
    """StepManager 把 step.target 分发给对应的专职 agent。"""
    step = state["plan"][state["current_step"]]
    logger.info(f"[researcher] 开始执行步骤 {step.index}（target={step.target}）")

    if step.target == "job":
        # 身份由 router 定好（默认社招），这里只负责透传 ——
        # 采集与分位必须同一口径，否则表里是社招岗、分位是社招+校招
        jobs, cites, stats = collect_jobs(state["job"], state["city_a"], state["city_b"],
                                          state.get("identity"))
        return {"jobs": jobs, "citations": cites, "salary_stats": stats}

    costs, cites = collect_cost(step.target, state["city_a"], state["city_b"], state["costs"])
    return {"costs": costs, "citations": cites}


@timed_node("calc")
def calculator_node(state: State) -> dict:
    """纯代码计算，不调用 LLM —— 保证报告里的数字能被手动复算（验收标准 4）。"""
    costs = ensure_costs(state["costs"], state["city_a"], state["city_b"])
    incomes: list[IncomeResult] = []

    stats_by_city = state.get("salary_stats") or {}
    for cost in costs:
        same_city = [j for j in state["jobs"] if j.city == cost.city]
        st = stats_by_city.get(cost.city) or {}

        # 身份单算时，只要库内有**同身份**样本就优先用它，哪怕不足 20 条。
        # 原本 insufficient 会退回「库内抽样 + 网络抽取」混合口径，但搜索结果
        # 不区分身份 —— 那等于用不区分来源的样本冒充「校招结论」，比样本少更误导。
        # 宁可给 n=11 的校招分位并标 ⚠️样本不足，也不混算。
        identity = (state.get("identity") or "").strip()
        use_full = salary_stats_used(state, st)

        if use_full:
            # **全量统计优先**：分位来自库内该族全部岗位（去重后），
            # 不再受 12 条展示样本的随机波动影响 —— 实测同一问题只抽 12 条时
            # P50 在 20000~25750 之间跳，而报告的可支配收入直接拿它做减法。
            points = list(st["points"])
            s_min = _median(list(st.get("mins") or points))
            s_max = _median(list(st.get("maxs") or points))
            sample_n = int(st.get("n") or len(points))
            real_n = sample_n
            logger.info(
                f"[calc] {cost.city} 采用全量统计 n={sample_n}"
                f"（库内 {st.get('total')} 条{'，等距抽样' if st.get('sampled') else ''}）"
            )
            if not st.get("sufficient"):
                logger.warning(
                    f"[calc] {cost.city} 身份口径={identity}，库内仅 {sample_n} 条（<20）："
                    f"仍用同身份全量，不混入不区分身份的搜索样本"
                )
        else:
            if not same_city:
                logger.warning(f"[calc] {cost.city} 无岗位数据，可支配收入置 0 并标记缺失")
                incomes.append(
                    IncomeResult(city=cost.city, conservative=0, optimistic=0,
                                 rent=cost.rent, living=cost.living, estimated=True)
                )
                continue

            # 真实样本达到 SALARY_REAL_POOL_MIN 时只用真实样本；不足则混入估值样本（并标注），
            # 避免被单条校招/实习岗带偏整个城市的代表薪资
            real = [j for j in same_city if not j.is_estimated]
            pool = real if len(real) >= SALARY_REAL_POOL_MIN else same_city

            # N8 步骤 ③：对「每条岗位的月等效中点」取分位，而不是分别取上下限中位数。
            # 上下限各自取中位，等于假设「薪资最高的那个人也拿最高的下限」——
            # 两个中位数拼出来的人并不存在，P25/P75 才有分布含义。
            #
            # 先折月等效再进池：13 薪的 20000 与 12 薪的 21667 是同一份年包。
            # 不折的话，这条回退口径会与上面「全量统计」（已折算）给出两个中位数，
            # 而报告第 2 段写着「发薪月数已折算为月等效」—— 同一份报告里两句话打架。
            eq = [(calc.monthly_equiv(j.salary_min, j.pay_months),
                   calc.monthly_equiv(j.salary_max, j.pay_months)) for j in pool]
            points = [(lo + hi) / 2 for lo, hi in eq]
            s_min = _median([lo for lo, _ in eq])
            s_max = _median([hi for _, hi in eq])
            sample_n = len(pool)
            real_n = len(real)
            if st.get("points"):
                logger.warning(
                    f"[calc] {cost.city} 库内该族仅 {st.get('n')} 条（<20），"
                    f"退回「库内 + 网络抽取」混合口径，n={sample_n}"
                )

        stat = calc.salary_stat(points)
        p50 = int(stat.p50 or 0)
        p25 = int(stat.p25) if stat.p25 is not None else 0
        p75 = int(stat.p75) if stat.p75 is not None else 0
        salary_est = real_n < SALARY_REAL_POOL_MIN

        # 样本 <3 时没有 P25/P75：保守/乐观都退化为 P50（并在报告里说明只有代表值）
        cons_salary = p25 or p50
        opt_salary = p75 or p50
        incomes.append(IncomeResult(
            city=cost.city,
            conservative=cons_salary - cost.rent - cost.living,
            median=p50 - cost.rent - cost.living,
            optimistic=opt_salary - cost.rent - cost.living,
            p25=p25, p50=p50, p75=p75,
            sample_n=sample_n, real_n=real_n,
            salary_min=s_min, salary_max=s_max,
            rent=cost.rent, living=cost.living,
            salary_estimated=salary_est,
            estimated=salary_est or cost.rent_estimated or cost.living_estimated,
        ))
        logger.info(
            f"[calc] {cost.city}: P25={p25 or '—'} P50={p50} P75={p75 or '—'} "
            f"（n={sample_n}，真实 {real_n}）→ 保守={incomes[-1].conservative} "
            f"中位={incomes[-1].median} 乐观={incomes[-1].optimistic}"
        )

    # 计算步骤不经质量检查，这里直接标记完成；否则 pick 会反复选中它
    plan = [s.model_copy(deep=True) for s in state["plan"]]
    if state["current_step"] < len(plan):
        plan[state["current_step"]].status = "done"
        plan[state["current_step"]].score = 1.0

    return {"costs": costs, "incomes": incomes, "plan": plan}


def _median(xs: list[int]) -> int:
    """中位数，取整到百位（取月薪代表值）。"""
    if not xs:
        return 0
    s = sorted(xs)
    n = len(s)
    mid = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) // 2
    return mid // 100 * 100


# ============ 5. 质量检查（加分项 6） ============

@timed_node("qcheck")
def quality_check_node(state: State) -> dict:
    plan = [s.model_copy(deep=True) for s in state["plan"]]
    idx = state["current_step"]
    step = plan[idx]

    # target 传给质量分是为了 relevance 维度：不传就等于四维权重表里有一维恒为 0
    step.score = score_step(step, state["jobs"], state["costs"], state["city_a"], state["city_b"],
                            target=state.get("job", ""))

    if step.score < SCORE_THRESHOLD and step.retry < MAX_RETRY:
        step.retry += 1
        logger.warning(
            f"[score] 步骤{step.index} 质量分 {step.score} < {SCORE_THRESHOLD}，触发重做（{step.retry}/{MAX_RETRY}）"
        )
    elif step.score < SCORE_THRESHOLD:
        # 已耗尽重做次数：认命，同样置为 done（否则 pick 会一直选中它 → 死循环）
        logger.warning(
            f"[score] 步骤{step.index} 质量分 {step.score} 未达标但已重做 {MAX_RETRY} 次，保留当前结果继续"
        )
        step.status = "done"
    else:
        step.status = "done"

    return {"plan": plan, "logs": [f"步骤{step.index} 质量分={step.score}, retry={step.retry}"]}


# ============ 6. 报告产出 ============

def _safe_name(text: str) -> str:
    """文件名安全化：Windows 禁止 \\ / : * ? " < > | 与空白，城市名罕见但别赌。"""
    return re.sub(r'[\\/:*?"<>|\s]+', "_", text or "").strip("_") or "unknown"


def _write_report(out_dir, pair: str, report: str):
    """独占创建报告文件：同秒同城市对冲突时追加序号，不覆盖已有报告。"""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"report_{pair}_{stamp}.md"
    seq = 1
    while True:
        try:
            with open(path, "x", encoding="utf-8") as fh:
                fh.write(report)
            return path
        except FileExistsError:
            path = out_dir / f"report_{pair}_{seq}_{stamp}.md"
            seq += 1


@timed_node("report")
def reporter_node(state: State) -> dict:
    """N10 + N11：出 8 段报告，跑 5 道 Gate，再把 Gate 结论写回第 8 段。

    为什么渲染两遍：Gate 要看报告全文（G5 查 8 段、G2 查引用），
    而 Gate 结论本身又要出现在第 8 段。第一遍只作为 Gate 的输入，
    第二遍才是交付文本 —— 两遍共用同一份 LLM 文本与决策结论，
    否则 Gate 审的和用户读的不是同一份，还白多两次模型调用。
    """
    from pathlib import Path

    from services.advisor.agents.reporter import confidence_payload
    from services.advisor.delivery import evaluate as evaluate_gates
    from services.advisor.graph.bridge import build_report, build_run_results, markdown_to_sections

    started = state.get("started_monotonic") or time.monotonic()
    # 兜底 1ms：整条图在桩化测试里可能 <1ms，`int()` 会截断成 0，看起来像
    # 「墙钟计时没接上」（AC-08a 因此间歇红）。真实研究要跑几十秒，
    # 这个下限只影响测试可读性，不会污染生产数字。
    duration_ms = max(1, int((time.monotonic() - started) * 1000))

    draft_state = {**state, "duration_ms": duration_ms}
    draft = render_report(draft_state)

    runs = build_run_results(state, conf_rows=confidence_payload(state))
    report_obj = build_report(state, markdown_to_sections(draft), state.get("citations") or [])
    score, passed, gates = evaluate_gates(runs, report_obj, jobs=state.get("jobs") or [])
    gate_rows = [g.model_dump() for g in gates]

    # draft_state 里已带 `_llm_sections`，第二遍复用同一份文本，不再调模型
    report = render_report({**draft_state, "gate_result": gate_rows, "self_score": score})

    out_dir = Path(__file__).parent.parent / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    # 带时间戳：固定名 report_杭州vs郑州.md 一跑就覆盖，同一城市对的第二次研究
    # 会把上一次的报告冲掉（DB 里有留档，但磁盘上看不到演进过程）；
    # 同秒并发用独占创建 + 序号，不能互相覆盖
    pair = _safe_name(f"{state['city_a']}vs{state['city_b']}")
    path = _write_report(out_dir, pair, report)
    logger.info(f"[report] 报告已保存：{path}（Gate {sum(1 for g in gates if g.passed)}/{len(gates)} 通过，"
                f"self_score={score}）")
    if not passed:
        bad = [f"{g.id}:{i}" for g in gates for i in g.issues]
        logger.warning(f"[report] 交付自检未通过：{'；'.join(bad[:6])}")
    return {
        "final_report": report,
        "report_summary": report_summary(draft_state),
        "report_path": str(path),
        "gate_result": gate_rows,
        "self_score": score,
        "duration_ms": duration_ms,
    }
