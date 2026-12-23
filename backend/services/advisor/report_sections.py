# -*- coding: utf-8 -*-
"""报告 8 段（P61–P67 / 融合方案 §7）。

**顺序不可变，第 3 段必须在第 5 段之前**：先交代「这份数据有多硬」，再看具体数字。
读者不该读完四张表才发现「只有 1 条岗位」。

**分工**：只有第 4、7 段由 LLM 写（输入是确定性数据简报，明令只能引用其中的数字）；
其余 6 段的数字与表格全部由代码生成 —— 报告里每个金额都必须能在 breakdown 找到算式。
LLM 挂了也不影响数据正确性：两段都有程序化兜底。
"""
from __future__ import annotations

from datetime import datetime

from services.advisor.graph.bridge import LEGACY_CALIBER_NOTE, money
from services.advisor.identity import identity_note
from services.advisor.provenance import domain_of

EST = "⚠️估值"
DEAD_LINK = "⚠️引用链接已失效"


def _sample_mark(samples: int, link_ok: bool | None) -> str:
    """样本数后的小标记。两种降级可以叠加：估值（没有来源）+ 链接失效（来源打不开）。"""
    marks = []
    if not samples:
        marks.append(EST)
    if link_ok is False:
        marks.append(DEAD_LINK)
    return "".join(marks)

# 三条主动承认：不写就是装严谨（验收文档 E7）
COMMITMENTS = [
    "**职级未控**：样本含不同职级，可比性只做到「同岗位名称」这一层",
    "**口径为税前**：不折算五险一金与个税，实际到手因人因城差异较大",
    "**区域级未做**：城市均值抹平市区 / 郊区差异",
]

EXCLUDED = ["通勤成本", "搬家摩擦成本", "两地薪资涨幅差", "落户与社保差异"]


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.0%}"


def section_meta(state: dict, run_id: str = "") -> str:
    job = state.get("job") or ""
    a, b = state.get("city_a") or "", state.get("city_b") or ""
    return "\n".join([
        "## 1 标题与元信息",
        f"# {job}：{a} vs {b} 择居决策研究报告",
        "",
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M}",
        f"- 运行编号：{run_id or '（未落库）'}",
        f"- 口径版本：2026-10",
        f"- 计算公式：可支配收入 = 月薪 - 月租金 - 月消费",
    ])


def section_caliber(state: dict, runs: list) -> str:
    caliber_notes = []
    for r in runs:
        if "未分组" in (r.rent.caliber or ""):
            caliber_notes.append(f"{r.city} 租金口径未分组（合租 / 整租混算风险）")
    lines = [
        "## 2 口径与假设",
        "**薪资**：保守值取薪资下限中位数，乐观值取薪资上限中位数；发薪月数已折算为月等效（12–24 薪）。",
    ]
    # 用工身份必须写在第 2 段：读者看完结论才被告知「这是社招口径」，
    # 对应届生就是一句误导。识别不出时 router 已回落社招，所以这里一定有值
    id_note = identity_note(state.get("identity") or "")
    if id_note:
        lines.append(id_note)
    lines += [
        "**成本**：租金为合租单间或一居整租；消费为在职单身口径、不含房租。",
        "**口径为税前**：只算税前月薪，不折算五险一金与个税 —— 缴纳基数与比例因人因城"
        "差异很大，套统一的系数只会制造假精度，所以本报告不做这一步。",
        "",
        "**本报告的三条主动承认**：",
        *[f"- {c}" for c in COMMITMENTS],
        "",
        "**未计入项**：" + "、".join(EXCLUDED) + "。",
    ]
    if caliber_notes:
        lines += ["", "**口径降级**：", *[f"- {n}" for n in caliber_notes]]
        lines.append(f"- {LEGACY_CALIBER_NOTE}")
    if state.get("budget_exhausted"):
        lines += ["", f"**提前结束**：{state['budget_exhausted']}"]
    return "\n".join(lines)


def confidence_blocks(conf_rows: list[dict]) -> str:
    """可信度正文块。`reporter._fmt_confidence` 与第 3 段共用这一份实现。"""
    if not conf_rows:
        return "（本次未生成可支配收入，无可信度可评估）"
    blocks = []
    for c in conf_rows:
        scores = c.get("scores") or {}
        weakest = c.get("weakest") or {}
        src = "、".join(f"{k} {v} 条" for k, v in (c.get("sources") or {}).items()) or "无"
        plat = c.get("platforms") or {}
        plat_text = "、".join(
            f"{k} {v} 条" for k, v in sorted(plat.items(), key=lambda kv: -kv[1])
        ) or "无（本地库无数据）"
        mark_rent = _sample_mark(c.get("rent_samples", 0), c.get("rent_link_ok"))
        mark_living = _sample_mark(c.get("living_samples", 0), c.get("living_link_ok"))
        # 渠道（jobdb/web/estimate）回答「数据是怎么来的」，
        # 平台（BOSS/猎聘/实习僧）回答「会不会被单一平台垄断」—— 两个问题都得写，
        # 只写渠道时「本地岗位库 12 条」等于告诉读者「这 12 条全来自同一家」
        if c.get("salary_stats_used"):
            salary_line = (
                f"- 薪资统计：全量 {c.get('salary_n', 0)} 条"
                f"（库内命中 {c.get('salary_total', 0)} 条"
                f"{'，等距抽样' if c.get('salary_sampled') else ''}，按公司+岗位去重后计入）"
            )
        else:
            salary_line = (
                f"- 薪资统计：{c.get('salary_n', 0)} 条（库内该岗位不足 20 条，"
                f"已退回「库内 + 网络抽取」混合口径）"
            )
        blocks.append("\n".join([
            f"#### {c.get('city', '')}",
            f"- 岗位展示样本：{c.get('job_count', 0)} 条（真实 {c.get('real_job_count', 0)} 条）；渠道：{src}",
            f"- 平台分布：{plat_text}",
            salary_line,
            f"- 月租金来源 {c.get('rent_samples', 0)} 条 {mark_rent}".rstrip(),
            f"- 月消费来源 {c.get('living_samples', 0)} 条 {mark_living}".rstrip(),
            f"- 评分：薪资 {scores.get('salary', 0):.2f}×0.50 + 租金 {scores.get('rent', 0):.2f}×0.25 "
            f"+ 消费 {scores.get('living', 0):.2f}×0.25 = {c.get('total', 0):.3f}",
            "- 短板：无（三项均已达「强」线）" if weakest.get("score", 0) >= 0.9
            else f"- 短板：{weakest.get('label', '')} {weakest.get('score', 0):.2f} 分 → "
                 f"等级不超过「{weakest.get('cap', '弱')}」",
            f"- **可信度：{c.get('level', '无数据')}** —— {c.get('note', '')}",
        ]))
    return "\n\n".join(blocks)


def section_confidence(conf_rows: list[dict], context: dict | None = None) -> str:
    """第 3 段：可信度 + 可比性档位 + 未通过判据（REQ-CMP-01）。

    可比性必须和可信度放在同一段：读者需要先知道「这份对比成不成立」，
    再去看差额是多少。只给等级不给档位，等于让人自己猜能不能下结论。
    """
    lines = ["## 3 数据可信度与可比性", "", confidence_blocks(conf_rows)]
    if context:
        lines += ["", "### 可比性判定"]
        if context.get("decision"):
            lines.append(f"- {context['decision']}")
        lines.append(f"- **可比性档位：{context.get('level', '未判定')}**")
        reasons = context.get("reasons") or []
        if reasons:
            lines += [f"- 未通过的判据：{r}" for r in reasons]
        else:
            lines.append("- 三条粗判据（薪资区间不重叠 / 样本量 / 房源类型一致）均通过")
        lines += [f"- {extra}" for extra in (context.get("extra") or [])]
    return "\n".join(lines)


def section_highlights(text: str, headline: list[str] | None = None) -> str:
    """第 4 段：先给三行决策卡（代码生成），再给 LLM 的 4–6 条要点。

    顺序不能反：LLM 的文字可以有倾向，但「概率 / 区间 / 翻转条件」必须是算出来的。
    """
    body = (text or "").strip() or "- 未能生成要点，请参考下方表格与计算明细自行判断。"
    blocks = ["## 4 核心要点"]
    if headline:
        blocks += ["**决策卡（三行）**", ""]
        blocks += [f"{i}. {line}" for i, line in enumerate(headline, 1)]
        blocks.append("")
    blocks.append(body)
    return "\n".join(blocks)


def disposable_band(runs: list) -> dict | None:
    """两城可支配差额与区间（元/月）。数据不足时返回 None，不拿 0 冒充。

    第 4 段决策卡与前端摘要卡共用这一份计算：
    区间在别处再写一遍，迟早出现「正文一个区间、卡片另一个区间」。
    """
    if len(runs) < 2:
        return None
    a, b = runs[0], runs[1]
    if a.disposable.median is None or b.disposable.median is None:
        return None

    def or_median(value, median):
        # 分位缺失时退化为中位；注意不能用 `or`，0 是合法金额
        return median if value is None else value

    return {
        "a": a.city,
        "b": b.city,
        "median": a.disposable.median - b.disposable.median,
        "low": or_median(a.disposable.conservative, a.disposable.median)
               - or_median(b.disposable.optimistic, b.disposable.median),
        "high": or_median(a.disposable.optimistic, a.disposable.median)
                - or_median(b.disposable.conservative, b.disposable.median),
    }


def _city_breakdown(state: dict, city: str) -> dict:
    """样本构成：几条岗位、几家不同公司、平台分布。

    摘要卡要给的是「这个数字由几条数据算出来」——只写「真实样本 3/3」
    看不出样本是否全来自一家公司、一个平台。
    """
    jobs = [j for j in (state.get("jobs") or []) if getattr(j, "city", "") == city]
    companies = {
        (getattr(j, "company", "") or "").strip()
        for j in jobs
        if (getattr(j, "company", "") or "").strip()
        and not (getattr(j, "company", "") or "").startswith("（")
    }
    platforms: dict[str, int] = {}
    for j in jobs:
        name = (getattr(j, "platform", "") or "").strip()
        if not name:
            name = "估值" if getattr(j, "is_estimated", False) else (
                "本地岗位库" if getattr(j, "source", "") == "jobdb" else "搜索抽取"
            )
        platforms[name] = platforms.get(name, 0) + 1
    return {"job_n": len(jobs), "company_n": len(companies), "platforms": platforms}


def build_summary(*, state: dict, runs: list, conf_rows: list[dict], level,
                  prob: float | None, flip_text: str, headline: list[str],
                  reasons: list[str] | None = None) -> dict:
    """决策摘要的结构化版本：前端摘要卡 / 对比图 / HTML 导出都消费它。

    原则与 `confidence_payload` 相同：结论只在这里算一次，
    前端不再从 markdown 里正则抠数字，也不自己另算一套差额与区间。
    """
    conf_by_city = {c.get("city"): c for c in (conf_rows or [])}
    cities = []
    for r in runs:
        conf = conf_by_city.get(r.city) or {}
        cities.append({
            **_city_breakdown(state, r.city),
            "city": r.city,
            "salary_p50": r.salary.p50,
            "salary_n": r.salary.n,
            "salary_real_n": r.salary.real_n,
            "rent": r.rent.value,
            "rent_n": r.rent.n,
            "living": r.living.value,
            "living_n": r.living.n,
            "disposable": {
                "conservative": r.disposable.conservative,
                "median": r.disposable.median,
                "optimistic": r.disposable.optimistic,
            },
            "confidence_level": conf.get("level") or r.confidence.level.value,
            "confidence_note": conf.get("note") or r.confidence.note,
            "confidence_weakest": (conf.get("weakest") or {}).get("label") or r.confidence.weakest,
            "estimated_items": conf.get("estimated_items") or [],
        })

    return {
        "job": state.get("job") or "",
        "city_a": state.get("city_a") or "",
        "city_b": state.get("city_b") or "",
        # 用工身份口径：摘要卡是用户第一屏，口径错了整张对比图都错，
        # 不能等读者滚到报告第 2 段才知道「这是社招口径」
        "identity": state.get("identity") or "",
        # 三行决策卡原文：摘要卡与报告第 4 段保持一致，不另写一套结论
        "headline": list(headline or []),
        "comparability": getattr(level, "value", str(level or "")),
        "comparability_reasons": list(reasons or []),
        "probability": prob,
        "flip": flip_text or "",
        "diff": disposable_band(runs),
        "cities": cities,
        "basis": "税前口径，不折算五险一金与个税；可支配收入 = 月薪 - 月租金 - 月消费",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def build_headline(*, runs: list, level, prob: float | None,
                   flip_text: str, conf_note: str) -> list[str]:
    """三行卡（P66 + S5 判据）：结论 + 概率 / 差额 + 区间 / 翻转条件 + 未计入项。

    区间用「保守差 ~ 乐观差」：把两城的 P25/P75 交叉相减，
    比单点差额宽，也更能说明「这个结论有多稳」。
    """
    band = disposable_band(runs)
    if band is None:
        if len(runs) < 2:
            return []
        return ["结论：两城数据不足，本次不输出可支配收入结论。",
                "差额：缺失项按「缺失」处理，未按 0 计入。",
                "风险：样本补齐前，任何方向性判断都不可靠。"]

    a, b = runs[0], runs[1]
    diff, lo, hi = band["median"], band["low"], band["high"]

    from services.advisor.decision import conclusion_sentence

    conclusion = conclusion_sentence(level, a.city, b.city, diff)
    pct = f"概率 {prob:.0%}" if prob is not None else "样本不足 3 组，暂不给概率"
    return [
        f"结论：{conclusion}（{pct}）",
        f"差额：{diff:+,.0f} 元/月，区间 {lo:+,.0f} ~ {hi:+,.0f}，{conf_note}",
        f"风险：{flip_text or '暂无可计算的翻转条件'}；未计入通勤与搬家成本",
    ]


def _diff(a: float | None, b: float | None) -> str:
    if a is None or b is None:
        return "—"
    return f"{a - b:+,.0f}"


def section_tables(state: dict, runs: list) -> str:
    a, b = state.get("city_a") or "", state.get("city_b") or ""
    by_city = {r.city: r for r in runs}
    ra, rb = by_city.get(a), by_city.get(b)

    lines = ["## 5 对比表", "", "### 5.1 可支配收入（元/月）", "",
             "| 城市 | 保守 | 中位 | 乐观 |", "| --- | --- | --- | --- |"]
    for r in runs:
        d = r.disposable
        lines.append(f"| {r.city} | {money(d.conservative)} | {money(d.median)} | {money(d.optimistic)} |")

    lines += ["", "### 5.2 成本结构（元/月）", "",
              f"| 项目 | {a} | {b} | 差值（{a} - {b}） |", "| --- | --- | --- | --- |"]
    if ra and rb:
        rows = [
            ("月薪（中位）", ra.salary.p50, rb.salary.p50),
            ("月租金", ra.rent.value, rb.rent.value),
            ("月消费", ra.living.value, rb.living.value),
            ("可支配（中位）", ra.disposable.median, rb.disposable.median),
        ]
        for label, va, vb in rows:
            lines.append(f"| {label} | {money(va)} | {money(vb)} | {_diff(va, vb)} |")
    else:
        lines.append("| — | 未生成两城完整结果 | — | — |")

    lines += ["", "### 5.3 岗位明细", ""]
    for r in runs:
        city_jobs = [j for j in (state.get("jobs") or []) if j.city == r.city]
        if not city_jobs:
            lines.append(f"**{r.city}**：未采集到岗位数据")
            continue
        lines += [
            f"**{r.city}**（{len(city_jobs)} 条）",
            "",
            "| 公司 | 岗位 | 薪资下限 | 薪资上限 | 发薪月数 | 数据源 | 来源 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for j in city_jobs:
            mark = EST if getattr(j, "is_estimated", False) else ""
            link = f"[原文]({j.url})" if getattr(j, "url", "") else "无"
            # 月数必须单独一列：表里是月基薪，分位用的是月等效（×N/12），
            # 不写出来读者按表格复算 P50 会永远差一截，还会怀疑表格造假
            months = getattr(j, "pay_months", 12) or 12
            lines.append(
                f"| {j.company or '—'} | {j.title or '—'} | {money(j.salary_min)} | {money(j.salary_max)} "
                f"| {months} 薪 | {getattr(j, 'source', 'web')} | {link} {mark} |"
            )
        lines.append("")

    lines += ["### 5.4 成本明细（汇总口径）", "",
              "| 城市 | 月租金 | 租金样本 | 月消费 | 消费样本 | 口径 |",
              "| --- | --- | --- | --- | --- | --- |"]
    for r in runs:
        lines.append(f"| {r.city} | {money(r.rent.value)} | {r.rent.n} | {money(r.living.value)} "
                     f"| {r.living.n} | {r.rent.caliber} |")
    lines += ["", f"> 成本中位数取整到 10 元；{LEGACY_CALIBER_NOTE}。"]
    return "\n".join(lines)


def section_breakdown(runs: list) -> str:
    lines = ["## 6 计算明细（可手动复算）"]
    if not runs:
        return lines[0] + "\n（无可支配收入结果）"
    for r in runs:
        bd = r.disposable.breakdown or {}
        lines += [
            f"#### {r.city}",
            f"- 月薪下限中位数：{money(bd.get('salary_p25'))} 元（税前）",
            f"- 月薪上限中位数：{money(bd.get('salary_p75'))} 元（税前）",
            f"- 月租金：{money(bd.get('rent'))} 元；月消费：{money(bd.get('living'))} 元",
            f"- **保守可支配 = {money(bd.get('salary_p25'))} - {money(bd.get('rent'))} - {money(bd.get('living'))} "
            f"= {money(r.disposable.conservative)} 元/月**",
            f"- **中位可支配 = {money(bd.get('salary_p50'))} - {money(bd.get('rent'))} - {money(bd.get('living'))} "
            f"= {money(r.disposable.median)} 元/月**",
            f"- **乐观可支配 = {money(bd.get('salary_p75'))} - {money(bd.get('rent'))} - {money(bd.get('living'))} "
            f"= {money(r.disposable.optimistic)} 元/月**",
        ]
        if bd.get("missing") and bd.get("missing") != "ok":
            lines.append("- 缺失项按「缺失」处理，未按 0 计入（缺失是事实，0 是估计）")
        lines.append("")
    return "\n".join(lines).strip()


def section_analysis(text: str) -> str:
    body = (text or "").strip() or "（模型调用异常，详细分析未生成；请以下方计算明细为准。）"
    return f"## 7 详细分析\n{body}"


def section_citations(citations: list, gates: list, *, duration_ms: int = 0,
                      logs: list[str] | None = None) -> str:
    lines = ["## 8 引用与执行记录", "", "### 8.1 引用"]
    seen, rows = set(), []
    for c in citations or []:
        url = (c or {}).get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        level = (c or {}).get("verify_level")
        tag = f"（L{level}，未完成数值回验）" if level is not None and int(level) < 3 else ""
        rows.append(f"- [{(c or {}).get('title') or url}]({url}) {tag}".rstrip())
    lines += rows or ["（本次运行未取到任何可用链接）"]
    unbound = sum(1 for c in (citations or []) if not (c or {}).get("url"))
    if unbound:
        lines.append(f"- 另有 {unbound} 项为估值/无来源说明，不计入引用")

    dead = [c for c in (citations or []) if (c or {}).get("link_ok") is False]
    lines += ["", "### 8.2 信源构成"]
    mix = _source_mix(citations or [])
    if mix:
        for domain, (total, verified) in mix.items():
            lines.append(f"- {domain}：{total} 条（其中 L3+ {verified} 条）")
        lines.append("- L3+ 表示数值已在源文本中回验命中，才计入有效引用")
    else:
        lines.append("- 本轮没有可用链接，数据全部为估值")

    lines += ["", "### 8.3 失效说明"]
    if dead:
        lines += [f"- 已判失效并剔除引用：{len(dead)} 条（数字保留，仅不再作为链接引用）"]
    else:
        lines.append("- 本轮未做链接存活校验，引用未经二次复核")

    lines += ["", "### 8.4 交付自检（5 道 Gate）"]
    if gates:
        for g in gates:
            def pick(key, default=""):
                return g.get(key, default) if isinstance(g, dict) else getattr(g, key, default)

            gid = pick("id", "")
            passed = bool(pick("passed", False))
            issues = pick("issues", []) or []
            detail = pick("detail", "")
            mark = "通过" if passed else "**未通过**"
            tail = f"；{'; '.join(issues)}" if issues else (f"；{detail}" if detail else "")
            lines.append(f"- {gid} {mark}{tail}")
    else:
        lines.append("- 未运行（报告未经过 Gate 自检）")

    lines += ["", "### 8.5 执行记录", f"- 总耗时：{duration_ms / 1000:.1f}s"]
    for line in (logs or [])[-5:]:
        lines.append(f"- {line}")
    return "\n".join(lines)


def _source_mix(citations: list) -> dict[str, tuple[int, int]]:
    """按域名统计引用数与该域名下达到 L3 的条数（保序，不用 Counter 打乱顺序）。"""
    rows: dict[str, tuple[int, int]] = {}
    for c in citations:
        url = (c or {}).get("url") or ""
        if not url:
            continue
        domain = domain_of(url) or url
        total, verified = rows.get(domain, (0, 0))
        level = int((c or {}).get("verify_level") or 0)
        rows[domain] = (total + 1, verified + (1 if level >= 3 else 0))
    return rows


def render(*, state: dict, runs: list, conf_rows: list[dict], highlights: str,
           analysis: str, gates: list | None = None, duration_ms: int = 0,
           run_id: str = "", context: dict | None = None,
           headline: list[str] | None = None) -> str:
    """拼 8 段。顺序不可变。"""
    return "\n\n".join([
        section_meta(state, run_id),
        section_caliber(state, runs),
        section_confidence(conf_rows, context),
        section_highlights(highlights, headline),
        section_tables(state, runs),
        section_breakdown(runs),
        section_analysis(analysis),
        section_citations(state.get("citations") or [], gates or [],
                          duration_ms=duration_ms, logs=state.get("logs") or []),
    ])
