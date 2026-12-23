"""Reporter（N10 / 步骤 5）：把采集与计算结果组装成 8 段 Markdown 报告。

分工原则：
- **数字和链接由代码渲染**（8 段里只有第 4、7 段是 LLM 写的）
- LLM 只写「核心要点」和「详细分析」，写坏了也只是文字差，不影响数据正确性
- 可信度判定与渲染只有一处实现：`confidence.evaluate` + `report_sections.confidence_blocks`
"""
import logging
from concurrent.futures import ThreadPoolExecutor

from services.advisor import decision, report_sections, value_add
from services.advisor.confidence import (
    cost_dimension,
    evaluate as evaluate_confidence,
    salary_dimension,
)
from services.advisor.contract import SALARY_REAL_POOL_MIN, Comparability, DecisionType
from services.advisor.graph.bridge import build_run_results
from services.advisor.llm import chat_text, get_llm_by_type

logger = logging.getLogger(__name__)

SOURCE_LABEL = {"jobdb": "本地岗位库", "web": "搜索抽取", "estimate": "估值"}

HIGHLIGHT_SYSTEM = """你是城市择居决策分析师。基于给定结构化数据，写报告的「核心要点」。

报告另有一张代码生成的「决策卡」，已写明：结论、月差额与区间、概率、翻转条件。
**不要复述决策卡**，你的任务是补上它装不下的证据与行动。

要求：
- 恰好 4 条，每条一行，格式为 `- **维度**：内容`，维度与顺序固定：
  1. 差额来源：月薪、月租金、月消费各贡献多少差距（元/月），哪一项是主因
  2. 薪资样本：两城各几条岗位、其中真实几条，来源构成（本地岗位库/搜索抽取/估值各几条）
  3. 成本口径：租金与消费各几条来源、哪些是估值，估值项可能把差额往哪个方向带偏
  4. 下一步行动：要让结论更稳，最该补哪一份数据；若两城可信度都已是「强」，改写「什么情况下需要重新评估」
- 每条不超过 70 字，必须含具体数字（样本条数也算数字），不要复述计算过程
- 数据里的 `confidence` 是代码按「加权总分 + 短板封顶」算好的结论（含 level/total/scores/note），
  样本数、分数、等级**必须原样引用**，不许自己重新统计或改判；
  等级为「弱」或「无数据」的城市，必须在相关要点里限定，原因取自 note
- 禁止空话：「数据仅供参考」「综上所述」「总的来说」「各有优劣」「需要综合考虑」一律不许出现
- 不要标题、不要前言，直接输出 4 行要点
"""

ANALYSIS_SYSTEM = """你是城市择居决策分析师。基于给定结构化数据，写「详细分析」部分。

要求：
- 严格使用下面这 4 个三级标题，顺序不变，不要新增或删减：
  ### 收入水平对比
  ### 居住与生活成本对比
  ### 岗位供给与技能要求
  ### 风险提示与决策建议
- 每个小节 3-5 句，必须引用具体数字，但**不要再把决策卡和核心要点的数字重新罗列一遍**：
  要点回答「差多少」，你回答「为什么」和「怎么办」
- 「收入水平对比」：解释薪资差距的可能来源（岗位结构、公司类型、样本构成）；
  样本少或含估值时，说明它会怎样拉动中位数，而不是笼统写「样本不足」
- 「居住与生活成本对比」：算出「租金 + 消费」占月薪的比重（%）并对比，说明成本端能否逆转结论
- 「岗位供给与技能要求」：必须写出两城各自的**岗位样本条数**和**数据来源构成**（本地岗位库/搜索抽取各几条），
  并依据 jobs.skills 归纳两城技能要求的实际差异，没有差异就直说样本看不出差异
- 「风险提示与决策建议」：点明哪些数据是估值、`confidence.level` 等级、短板维度、结论成立的前提；
  收尾给 2 条可执行建议（具体到补哪类样本、看哪类公司或区域），不许写「建议综合考虑」
- 数据里附了代码算好的「结论翻转条件」，可以解释它的含义，但不要另算一个阈值
- 数据缺失或为估值的地方要如实说明，不要用「数据仅供参考」这类空话带过
"""


# ============ 可信度评分（口径唯一、可复算） ============
# 表格与段落渲染已迁到 `report_sections`（8 段）；本模块只保留可信度判定与 LLM 两段。
#
# 一条原则：可支配收入 = 薪资 − 租金 − 消费，是**减法**。
# 所以可信度不能只看总体均值：任何一项靠猜，结果就被污染。分两步：
#
#   1) 加权总分 = 0.50×薪资 + 0.25×租金 + 0.25×消费
#   2) 短板封顶：最终等级不超过「最弱那一项」单独能撑起的等级
#
# 权重为什么是 5 : 2.5 : 2.5 —— 薪资既是减法的最大项，也是唯一决定两城差异的项，
# 方差远大于有市场锚的租金/消费；两项成本对结论影响等价，故平分。
# 两根分档线（0.90 / 0.60）由总分与短板共用，杜绝「按总分算强、按短板算弱」两套尺子。
WEIGHTS = {"salary": 0.50, "rent": 0.25, "living": 0.25}
WEAKEST_LABEL = {"salary": "薪资", "rent": "月租金", "living": "月消费"}


def _grade(score: float) -> str:
    """分数 → 等级。分档线只在 `confidence.grade` 定义，这里只做中文映射。"""
    if score <= 0:
        return "无数据"
    return {"strong": "强", "medium": "中", "weak": "弱"}[evaluate_confidence(
        {"v": score}).level.value]


def _cap_level(min_score: float) -> str:
    """
    最弱项能撑起的最高等级 —— 减法结构下，短板决定上限。

    必须复用 _grade 的同一组线，不能另设一套：曾用「≥0.60 就许强」，
    结果 5 条真实岗位 + 租金孤证（0.80）也被判成「强」，而「强」的定义
    恰恰是成本多源交叉 —— 尺子不一致，结论就会自相矛盾。
    唯一例外：单项 0 分是「完全没取到」，降到「弱」而不是「无数据」
    （「无数据」留给三项全空，由总分判定）。
    """
    if min_score <= 0:
        return "弱"
    return _grade(min_score)


def salary_stats_used(state: dict, st: dict) -> bool:
    """全量薪资统计是否参与分位（calculator 与 reporter 共用判据）。

    身份单算时，只要库内有同身份样本（`points` 非空）就优先用全量，
    哪怕 `sufficient=False`（<20 条）也不退回展示样本 —— 两处必须同口径，
    否则计算器用 n=8 的全量分位、报告却写「真实岗位 1 条」。
    """
    identity = (state.get("identity") or "").strip()
    return bool(st.get("points")) and (bool(st.get("sufficient")) or bool(identity))


def _confidence(state: dict, city: str) -> dict:
    """
    可信度由**代码判定**，不交给 LLM 自评：

    LLM 数不清「几条真实、几条估值」，让它自评只会写出一句「数据仅供参考」。
    报告正文与 prompt 共用这一份结论，保证两边口径完全一致。
    """
    jobs = [j for j in (state.get("jobs") or []) if j.city == city]
    cost = next((c for c in (state.get("costs") or []) if c.city == city), None)

    sources, estimated = {}, 0
    for j in jobs:
        label = SOURCE_LABEL.get(j.source, j.source or "web")
        sources[label] = sources.get(label, 0) + 1
        # is_estimated 与 source=estimate 是两条独立口径，任一成立都算估值
        if j.is_estimated or j.source == "estimate":
            estimated += 1

    # 全量统计可用时，薪资维度按**库内全部岗位**的样本量给分，
    # 而不是按报告里那 12 条展示样本 —— 否则「全量 196 条」和「全量 8 条」同分，
    # 分了半天样本量等于没分。判定条件与 calculator 完全一致（同一处口径）。
    st = (state.get("salary_stats") or {}).get(city) or {}
    stats_used = salary_stats_used(state, st)

    if stats_used:
        real = pool = int(st.get("n") or 0)
    else:
        real = len(jobs) - estimated
        # 与 calculator 取同一个池：真实样本够就只用真实样本，不够才混入估值样本
        pool = real if real >= SALARY_REAL_POOL_MIN else len(jobs)

    scores = {
        "salary": round(salary_dimension(real, pool), 2),
        "rent": round(cost_dimension(cost.rent_estimated, cost.rent_samples,
                                     cost.rent_link_ok) if cost else 0.0, 2),
        "living": round(cost_dimension(cost.living_estimated, cost.living_samples,
                                       cost.living_link_ok) if cost else 0.0, 2),
    }
    total = round(sum(scores[k] * w for k, w in WEIGHTS.items()), 3)

    # 等级与短板封顶收口到 confidence.evaluate：分档线 0.90 / 0.60 只有一处定义，
    # 否则「按总分算中、按短板算弱」会同时存在，同一份数据两个结论
    conf = evaluate_confidence(scores)
    worst = conf.weakest or min(scores, key=lambda k: scores[k])
    level = {"strong": "强", "medium": "中", "weak": "弱"}[conf.level.value]
    if all(v <= 0 for v in scores.values()):
        level = "无数据"

    if level == "无数据":
        note = "未采集到岗位样本，可支配收入不可用，不应据此下结论"
    elif scores[worst] <= 0:
        note = f"{WEAKEST_LABEL[worst]}完全依赖估值，可支配收入的方向也可能失真"
    elif level == "强":
        note = "三项均为真实采集且成本多源交叉，可据此决策"
    elif level == "中":
        note = f"短板在{WEAKEST_LABEL[worst]}（{scores[worst]:.2f} 分），方向可信、精度有限"
    elif stats_used:
        # 全量口径下 n 已经不小，再说「样本偏少」就是自相矛盾；弱是因为别的维度
        note = f"库内 {real} 条真实岗位仍不足以支撑强结论，短板在{WEAKEST_LABEL[worst]}"
    else:
        note = f"真实岗位 {real} 条，样本偏少，中位数易被单条带偏"

    return {
        "level": level,
        "total": total,
        "scores": scores,
        "weakest": {"label": WEAKEST_LABEL[worst], "score": scores[worst],
                    "cap": _cap_level(scores[worst])},
        "note": note,
        "job_count": len(jobs),
        "real_job_count": len(jobs) - estimated,
        "estimated_job_count": estimated,
        # 薪资统计口径：`salary_n` 是**参与分位计算**的条数（全量或退化的展示样本），
        # `salary_total` 是库内命中的原始行数，`platforms` 用来暴露「是否单一平台垄断」
        "salary_n": real,
        "salary_stats_used": stats_used,
        "salary_total": int(st.get("total") or 0),
        "salary_sampled": bool(st.get("sampled")),
        "platforms": st.get("platforms") or {},
        "sources": sources,
        "estimated_items": [
            *([f"岗位 {estimated}/{len(jobs)} 条"] if estimated else []),
            *(["月租金"] if cost and cost.rent_estimated else []),
            *(["月消费"] if cost and cost.living_estimated else []),
            *(["月租金/月消费（未采集到成本数据）"] if cost is None else []),
        ],
        "rent_samples": cost.rent_samples if cost else 0,
        "living_samples": cost.living_samples if cost else 0,
        # 链接三态原样下发：报告要能写「引用打不开」，不能只让分数悄悄变低
        "rent_link_ok": cost.rent_link_ok if cost else None,
        "living_link_ok": cost.living_link_ok if cost else None,
        "link_dead": [
            *(["月租金"] if cost and cost.rent_link_ok is False else []),
            *(["月消费"] if cost and cost.living_link_ok is False else []),
        ],
    }


def confidence_payload(state: dict) -> list[dict]:
    """
    可信度的结构化版本，供 SSE / status / done 直接下发。

    报告正文（`_fmt_confidence`）与前端对比表必须消费同一份结论：
    前端曾自算一套「N 源交叉 / 单一来源」标签 —— 只看成本、不看薪资，
    也没有短板封顶，结果报告写「可信度：弱」，表格却显示「3 源交叉」。
    同一定义两处实现，迟早漂移，所以这里把结论导出成数据结构。
    """
    return [
        {"city": income.city, **_confidence(state, income.city)}
        for income in (state.get("incomes") or [])
    ]


def _fmt_confidence(state: dict) -> str:
    """「数据可信度与样本说明」小节 —— 与报告第 3 段共用同一份渲染。"""
    return ("## 数据可信度与样本说明\n\n"
            + report_sections.confidence_blocks(confidence_payload(state)))


def _context(state: dict) -> str:
    """喂给 LLM 的精简上下文（只给数据与口径，让它没机会瞎编数字）。"""
    payload = {
        "job": state["job"],
        "incomes": [
            {
                "city": i.city,
                "conservative": i.conservative,
                "optimistic": i.optimistic,
                "salary_min": i.salary_min,
                "salary_max": i.salary_max,
                "rent": i.rent,
                "living": i.living,
                "salary_estimated": i.salary_estimated,
                "estimated": i.estimated,
            }
            for i in state["incomes"]
        ],
        "jobs": [
            {
                "city": j.city, "company": j.company, "title": j.title,
                "salary_min": j.salary_min, "salary_max": j.salary_max,
                "skills": j.skills, "is_estimated": j.is_estimated, "source": j.source,
            }
            for j in state["jobs"]
        ],
        "costs": [
            {
                "city": c.city, "rent": c.rent, "living": c.living,
                "rent_estimated": c.rent_estimated, "living_estimated": c.living_estimated,
                # 参与中位数的来源条数：模型层已注明是「可信度的直接刻度」，
                # 之前没喂给 LLM，它就只能靠感觉评估数据是否可靠
                "rent_samples": c.rent_samples, "living_samples": c.living_samples,
            }
            for c in state["costs"]
        ],
        # 可信度结论由代码算好，LLM 只负责解读，不许自己重新统计
        "confidence": [
            {"city": i.city, **_confidence(state, i.city)}
            for i in state["incomes"]
        ],
    }
    import json
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ============ 对外接口 ============

def _decision_pack(state: dict, runs: list, conf_rows: list[dict]) -> dict:
    """可比性 / 概率 / 翻转条件 / 三行决策卡：报告、摘要、LLM 提示共用一份。"""
    dtype = _decision_of(state)
    if len(runs) >= 2:
        level, reasons = decision.comparability(runs[0], runs[1], dtype)
    else:
        level, reasons = Comparability.INCOMPARABLE, ["两城完整结果不足 2 条"]
    prob, flip_text = _value_add_headline(state, runs)
    return {
        "level": level,
        "reasons": reasons,
        "prob": prob,
        "flip_text": flip_text,
        "headline": report_sections.build_headline(
            runs=runs, level=level, prob=prob, flip_text=flip_text,
            conf_note=_confidence_brief(conf_rows),
        ),
        "context": {
            "decision": state.get("decision_note") or decision.explain(dtype, ""),
            "level": level.value,
            "reasons": reasons,
            "extra": _decision_extra(dtype, runs),
        },
    }


def _llm_prompt(state: dict, pack: dict) -> str:
    """数据 + 已生成的决策结论一起喂：LLM 只补证据与解释，不再自己下结论。"""
    prob = pack["prob"]
    headline = "\n".join(pack["headline"]) or "（数据不足，决策卡未给出结论）"
    return (
        f"研究岗位：{state['job']}，对比城市：{state['city_a']} vs {state['city_b']}\n\n"
        f"数据：\n{_context(state)}\n\n"
        f"决策卡（代码已生成，禁止复述或改写其中的数字）：\n{headline}\n"
        f"可比性档位：{pack['level'].value}；未通过判据：{'；'.join(pack['reasons']) or '无'}\n"
        f"结论翻转条件：{pack['flip_text'] or '暂无可计算的翻转条件'}\n"
        f"结论成立概率：{f'{prob:.0%}' if prob is not None else '样本不足，未计算'}"
    )


def generate_llm_sections(state: dict) -> dict:
    """生成第 4、7 段自然语言。**一次研究只调这一轮**。

    报告要渲染两遍（Gate 前审稿、Gate 后写回自检结论），以前每遍都重新生成：
    既多花两次 LLM 调用，又让「Gate 审过的文本」和「交付给用户的文本」不是同一份。
    现在由节点生成一次、两遍渲染复用。
    """
    llm = get_llm_by_type("basic")
    conf_rows = confidence_payload(state)
    runs = build_run_results(state, conf_rows=conf_rows)
    prompt = _llm_prompt(state, _decision_pack(state, runs, conf_rows))

    # 两段自然语言互不依赖，并行发出。
    # 推理模型的单次调用是耗时大头，串行等于把一次思考的时间白等一遍。
    # chat_text 内部已吞掉所有异常并返回 default，result() 不会抛。
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="advisor-report") as pool:
        f_highlights = pool.submit(
            chat_text, llm, HIGHLIGHT_SYSTEM, prompt,
            default="- 数据采集或模型调用异常，未能生成要点，请参考下方表格与明细自行判断。",
            tag="report-highlights",
        )
        f_analysis = pool.submit(
            chat_text, llm, ANALYSIS_SYSTEM, prompt,
            default="（模型调用异常，详细分析未生成；请以下方计算明细为准。）",
            tag="report-analysis",
        )
        highlights, analysis = f_highlights.result(), f_analysis.result()

    return {"highlights": highlights, "analysis": analysis}


def report_summary(state: dict) -> dict:
    """决策摘要的结构化版本，供 SSE done / 报告详情 / 导出使用（不触发 LLM）。"""
    conf_rows = confidence_payload(state)
    runs = build_run_results(state, conf_rows=conf_rows)
    pack = _decision_pack(state, runs, conf_rows)
    return report_sections.build_summary(
        state=state, runs=runs, conf_rows=conf_rows, level=pack["level"],
        prob=pack["prob"], flip_text=pack["flip_text"],
        headline=pack["headline"], reasons=pack["reasons"],
    )


def render_report(state: dict, llm_sections: dict | None = None) -> str:
    """组装完整报告。返回 markdown 文本。

    `llm_sections` 由 `generate_llm_sections` 生成；不传则复用 state 里那份，
    没有才现场生成。节点用同一个 dict 渲染两遍（Gate 前 / Gate 后），
    因此第二遍不会再调 LLM，Gate 审的文本与交付文本也是同一份。
    """
    conf_rows = confidence_payload(state)
    # 报告表格 / Gate / SSE 共用同一份 RunResult，避免三处各算一遍
    runs = build_run_results(state, conf_rows=conf_rows)
    pack = _decision_pack(state, runs, conf_rows)
    if llm_sections is None:
        llm_sections = state.get("_llm_sections") or generate_llm_sections(state)
        state["_llm_sections"] = llm_sections

    return report_sections.render(
        state=state,
        runs=runs,
        conf_rows=conf_rows,
        highlights=llm_sections.get("highlights") or "",
        analysis=llm_sections.get("analysis") or "",
        gates=state.get("gate_result") or [],
        duration_ms=int(state.get("duration_ms") or 0),
        run_id=str(state.get("run_id") or ""),
        context=pack["context"],
        headline=pack["headline"],
    )


def _decision_of(state: dict) -> DecisionType:
    """决策类型兜底为跨层（信息不足时默认跨层 + 标注，不默认拒答）。"""
    raw = (state.get("decision_type") or "").strip()
    try:
        return DecisionType(raw) if raw else DecisionType.CROSS_TIER
    except ValueError:
        return DecisionType.CROSS_TIER


def _decision_extra(dtype: DecisionType, runs: list) -> list[str]:
    """同层/回流必须写进报告的话（P12 边界 / AC-19 / AC-23a）。"""
    extra: list[str] = []
    if dtype == DecisionType.SAME_TIER:
        gap = None
        if len(runs) >= 2 and runs[0].disposable.median and runs[1].disposable.median:
            gap = (runs[0].disposable.median - runs[1].disposable.median) / runs[1].disposable.median
        extra.append(decision.same_tier_declaration(gap))
    if dtype == DecisionType.RETURN_HOME:
        extra.append("回流场景：家庭住房、餐饮补贴与本地人脉无法量化，**不输出「哪边更划算」**")
        extra += [f"隐性补贴：{item}" for item in decision.return_home_items()]
    return extra


def _confidence_brief(conf_rows: list[dict]) -> str:
    """三行卡第二行要的「可信度 + 短板」一句话。"""
    levels = [c.get("level") for c in conf_rows if c.get("level")]
    if not levels:
        return "可信度未评定"
    rank = {"弱": 0, "无数据": 0, "中": 1, "强": 2}
    worst = min(levels, key=lambda x: rank.get(x, 0))
    row = next((c for c in conf_rows if c.get("level") == worst), {})
    label = (row.get("weakest") or {}).get("label") or ""
    return f"可信度「{worst}」" + (f"（短板：{label}）" if label else "")


def _value_add_headline(state: dict, runs: list) -> tuple[float | None, str]:
    """概率与翻转条件（V01 / V03）。

    每城独立岗位不足 `MIN_PROB_SAMPLES` 时**不给概率**：3 条样本算出来的
    「100%」没有统计含义，宁可写「样本不足」也不制造假精度。
    """
    if len(runs) < 2:
        return None, ""
    jobs = state.get("jobs") or []
    rent = {r.city: r.rent.value for r in runs}
    living = {r.city: r.living.value for r in runs}

    def points(city: str) -> list[float]:
        if rent.get(city) is None or living.get(city) is None:
            return []
        return [(j.salary_min + j.salary_max) / 2 - rent[city] - living[city]
                for j in jobs if j.city == city]

    pa, pb = points(runs[0].city), points(runs[1].city)
    prob = None
    if len(pa) >= value_add.MIN_PROB_SAMPLES and len(pb) >= value_add.MIN_PROB_SAMPLES:
        diffs = [x - y for x in pa for y in pb]
        prob = value_add.simulate(diffs)["prob"]

    diff = (runs[0].disposable.median or 0) - (runs[1].disposable.median or 0)
    worse = runs[1] if diff > 0 else runs[0]
    flip = value_add.breakeven_rent(abs(diff), worse.rent.value or 0)["text"]
    return prob, flip
