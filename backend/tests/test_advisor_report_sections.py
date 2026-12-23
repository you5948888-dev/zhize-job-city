# -*- coding: utf-8 -*-
"""S1 验收：假数据也要出 8 段报告，且数字与假数据一致。

判据（验收交付文档 E3 · S1）：
    一条能出报告的链路；**假数据也能出 8 段报告且数字与假数据一致**（采集先 mock）。

这组测试不联网、不调 LLM（`chat_text` 打桩），所以它能进 CI 常跑 ——
真实采集在沙盒里跑不了，但「报告是否说得清」这件事可以完全离线验证。
"""
from __future__ import annotations

import pytest

from services.advisor import delivery
from services.advisor.agents import reporter
from services.advisor.graph import bridge
from services.advisor.graph.state import CityCost, IncomeResult, JobPosting

SECTION_TITLES = ["标题与元信息", "口径与假设", "数据可信度与可比性", "核心要点",
                  "对比表", "计算明细", "详细分析", "引用与执行记录"]


# ---------------------------------------------------------------- 夹具

def _jobs(estimated: bool = False) -> list[JobPosting]:
    rows = []
    for city in ("杭州", "郑州"):
        for i in range(3):
            rows.append(JobPosting(
                city=city, company=f"公司{i}", title="后端开发工程师",
                salary_min=15000, salary_max=25000,
                url=f"https://www.zhipin.com/{city}/{i}",
                source="web", is_estimated=estimated,
            ))
    return rows


def _cost(city: str, *, rent: int = 3000, living: int = 2500,
          samples: int = 2, estimated: bool = False) -> CityCost:
    return CityCost(city=city, rent=rent, living=living,
                    rent_samples=samples, living_samples=samples,
                    rent_estimated=estimated, living_estimated=estimated)


def _income(city: str, *, salary_min: int = 15000, salary_max: int = 25000,
            rent: int = 3000, living: int = 2500) -> IncomeResult:
    return IncomeResult(
        city=city, salary_min=salary_min, salary_max=salary_max, rent=rent, living=living,
        conservative=salary_min - rent - living, optimistic=salary_max - rent - living,
        salary_estimated=False, estimated=False,
    )


def _state(**over) -> dict:
    base = {
        "job": "后端开发", "city_a": "杭州", "city_b": "郑州",
        "jobs": _jobs(),
        "costs": [_cost("杭州"), _cost("郑州")],
        "incomes": [_income("杭州"), _income("郑州", salary_min=12000, salary_max=18000,
                                             rent=2000, living=2200)],
        "citations": [{"title": "BOSS 直聘岗位页", "url": "https://www.zhipin.com/job/1"}],
    }
    base.update(over)
    return base


@pytest.fixture
def fake_llm(monkeypatch):
    """LLM 不出网：要点与分行走固定文本，验证「LLM 挂了也不影响数字」。"""
    monkeypatch.setattr(reporter, "get_llm_by_type", lambda *a, **k: None)
    monkeypatch.setattr(
        reporter, "chat_text",
        lambda *a, **k: "- 杭州中位可支配收入更高\n- 郑州成本更低"
        if k.get("tag") == "report-highlights" else "### 收入水平对比\n杭州略高。",
    )


# ---------------------------------------------------------------- 8 段结构

def test_report_has_eight_sections_in_order(fake_llm):
    out = reporter.render_report(_state())
    for i, title in enumerate(SECTION_TITLES, 1):
        assert f"## {i} {title}" in out, f"缺少第 {i} 段：{title}"

    # 第 3 段必须在第 5 段之前：先交代数据有多硬，再看数字
    assert out.index("## 3 ") < out.index("## 5 ")
    sections = bridge.markdown_to_sections(out)
    assert len(sections) == 8


def test_every_section_is_non_empty(fake_llm):
    """G5 要求 8 段齐全且非空 —— 标题下必须有内容，不能只有一行标题。"""
    sections = bridge.markdown_to_sections(reporter.render_report(_state()))
    for s in sections:
        body = "\n".join(s.splitlines()[1:]).strip()
        assert len(body) >= 10, f"段落内容过短：{s.splitlines()[0]}"


def test_numbers_match_fake_data(fake_llm):
    """S1 判据：报告里的数字必须与假数据一致（N8 口径：中点集合的 P50）。"""
    out = reporter.render_report(_state())
    # 杭州：每岗中点 (15000+25000)/2 = 20000 → 20000 - 3000 - 2500 = 14500
    assert "14,500" in out
    # 郑州：中点 (12000+18000)/2 = 15000 → 15000 - 2000 - 2200 = 10800
    assert "10,800" in out


# ---------------------------------------------------------------- Gate

def test_g1_recomputes_from_breakdown(fake_llm):
    state = _state()
    runs = bridge.build_run_results(state)
    sections = bridge.markdown_to_sections(reporter.render_report(state))
    report = bridge.build_report(state, sections, state["citations"])
    score, passed, gates = delivery.evaluate(runs, report, jobs=state["jobs"])

    g1 = next(g for g in gates if g.id == "G1")
    assert g1.passed is True, g1.issues


def test_g2_blocks_unverified_citations_and_caps_score(fake_llm):
    """旧链路没有数值回验：引用只能是 L1，G2 必须拦下并把总分封顶 0.5。

    这是**诚实**的结果：报告能出，但交付自检要说"引用未回验"，
    而不是把 L1 当 L3 让 5 道 Gate 全绿。
    """
    state = _state()
    runs = bridge.build_run_results(state)
    sections = bridge.markdown_to_sections(reporter.render_report(state))
    report = bridge.build_report(state, sections, state["citations"])
    score, passed, gates = delivery.evaluate(runs, report, jobs=state["jobs"])

    g2 = next(g for g in gates if g.id == "G2")
    assert g2.passed is False
    assert passed is False
    assert score <= 0.5
    assert report.self_score == score


def test_gate_conclusion_is_written_into_section_8(fake_llm):
    state = _state()
    runs = bridge.build_run_results(state)
    draft = reporter.render_report(state)
    report = bridge.build_report(state, bridge.markdown_to_sections(draft), state["citations"])
    _, _, gates = delivery.evaluate(runs, report, jobs=state["jobs"])
    rows = [g.model_dump() for g in gates]

    out = reporter.render_report({**state, "gate_result": rows, "duration_ms": 1234})
    assert "### 8.4 交付自检" in out
    assert "G2 **未通过**" in out
    assert "总耗时：1.2s" in out


# ---------------------------------------------------------------- 缺失与口径

def test_missing_rent_is_not_treated_as_zero(fake_llm):
    """缺失不是 0：租金没采到 → 可支配收入为 None，报告写「—」而不是算出个假数。"""
    state = _state(incomes=[_income("杭州", rent=0, living=0)])
    runs = bridge.build_run_results(state)

    assert runs[0].disposable.median is None
    assert runs[0].rent.value is None
    out = reporter.render_report(state)
    assert "缺失项按「缺失」处理" in out


def test_caliber_section_states_what_is_excluded(fake_llm):
    """AC-24：未计入项必须列出来，不能只写「数据仅供参考」。"""
    out = reporter.render_report(_state())
    for item in ("通勤成本", "搬家摩擦成本", "落户与社保差异"):
        assert item in out
    assert "职级未控" in out
    assert "区域级未做" in out


def test_low_sample_is_flagged_in_confidence_section(fake_llm):
    """2 条样本 → 只出代表值，可信度封顶 0.5（等级最多「中」以下）。"""
    state = _state(costs=[_cost("杭州", samples=2), _cost("郑州", samples=2)])
    runs = bridge.build_run_results(state)
    assert runs[0].rent.insufficient is True
    out = reporter.render_report(state)
    assert "可信度：" in out


# ---------------------------------------------------------------- S2：引用升到 L3

def test_verified_citations_reach_l3(monkeypatch):
    """数值在搜索摘要里命中 + 白名单内 → L3，才允许计入 G2 的有效引用。"""
    from services.advisor.agents import job_researcher as jr
    from services.advisor.provenance import Whitelist
    from services.advisor.tools.linkcheck import LinkState

    monkeypatch.setattr(jr, "check_urls",
                        lambda urls: {u: LinkState(200, "岗位薪资 15-25K", True) for u in urls})
    posting = JobPosting(city="杭州", company="某公司", title="后端开发",
                         salary_min=15000, salary_max=25000,
                         url="https://www.zhipin.com/job/1", source="web")
    whitelist = Whitelist()
    results = [{"url": posting.url, "title": "杭州 后端", "content": "薪资 15-25K"}]
    whitelist.record(results)

    cites = jr._verified_citations("杭州", [posting], results, whitelist)

    assert len(cites) == 1
    assert cites[0]["verify_level"] >= 3
    assert cites[0]["link_ok"] is True


def test_fabricated_url_is_stripped_and_marked_estimate(monkeypatch):
    """白名单外的链接 = 编的：剥链接 + 标估值，且不产生引用。"""
    from services.advisor.agents import job_researcher as jr
    from services.advisor.provenance import Whitelist

    monkeypatch.setattr(jr, "check_urls", lambda urls: {})
    posting = JobPosting(city="杭州", company="某公司", title="后端开发",
                         salary_min=15000, salary_max=25000,
                         url="https://fake.example/x", source="web")
    whitelist = Whitelist()          # 空白名单：这条链接从未出现在搜索结果里

    cites = jr._verified_citations("杭州", [posting], [], whitelist)

    assert cites == []
    assert posting.url == ""
    assert posting.is_estimated is True


def test_g2_passes_with_four_verified_citations(monkeypatch, fake_llm):
    """4 条 L3 引用 → G2 通过（S2 的验收点）。"""
    state = _state()
    state["citations"] = [
        {"title": f"岗位{i}", "url": f"https://www.zhipin.com/job/{i}",
         "verify_level": 3, "link_ok": True}
        for i in range(4)
    ]
    runs = bridge.build_run_results(state)
    draft = reporter.render_report(state)
    report = bridge.build_report(state, bridge.markdown_to_sections(draft), state["citations"])
    _, _, gates = delivery.evaluate(runs, report, jobs=state["jobs"])

    g2 = next(g for g in gates if g.id == "G2")
    assert g2.passed is True, g2.issues


# ---------------------------------------------------------------- 信源

def test_section8_reports_source_mix(fake_llm):
    """第 8 段必须回答「数据来自哪里」：按域名列出引用数与 L3+ 条数。"""
    state = _state(citations=[
        {"title": "a", "url": "https://www.zhipin.com/job/1", "verify_level": 3},
        {"title": "b", "url": "https://www.zhipin.com/job/2", "verify_level": 1},
        {"title": "c", "url": "https://www.zhaopin.com/job/3", "verify_level": 3},
    ])
    out = reporter.render_report(state)
    assert "### 8.2 信源构成" in out
    assert "zhipin.com：2 条（其中 L3+ 1 条）" in out
    assert "zhaopin.com：1 条（其中 L3+ 1 条）" in out


def test_search_failover_uses_second_source(monkeypatch):
    """第一个源返回空 → 自动切第二个源，而不是整条链路降级成估值。"""
    from services.advisor.tools import search

    search._AVAIL.clear()
    monkeypatch.setattr(search, "_available", lambda e: True)
    monkeypatch.setattr(search, "get_env",
                        lambda n, d="": {"SEARCH_APIS": "duckduckgo,tavily"}.get(n, d))
    monkeypatch.setattr(search, "_ddgs_search", lambda q, n: [])
    monkeypatch.setattr(search, "_tavily_search",
                        lambda q, n: [{"title": "t", "url": "https://a.com/1", "content": "c"}])

    rows = search.web_search("q")

    assert len(rows) == 1
    assert rows[0]["engine"] == "tavily"


def test_search_multi_source_merges(monkeypatch):
    """`SEARCH_MULTI_SOURCE=true` 时合并两个源的结果（召回优先）。"""
    from services.advisor.tools import search

    search._AVAIL.clear()
    monkeypatch.setattr(search, "_available", lambda e: True)
    monkeypatch.setattr(search, "get_env",
                        lambda n, d="": {"SEARCH_APIS": "duckduckgo,tavily",
                                         "SEARCH_MULTI_SOURCE": "true"}.get(n, d))
    monkeypatch.setattr(search, "_ddgs_search",
                        lambda q, n: [{"title": "d", "url": "https://d.com/1", "content": "c"}])
    monkeypatch.setattr(search, "_tavily_search",
                        lambda q, n: [{"title": "t", "url": "https://t.com/1", "content": "c"}])

    rows = search.web_search("q")

    assert {r["engine"] for r in rows} == {"duckduckgo", "tavily"}
    assert len(rows) == 2


def test_unavailable_source_does_not_consume_budget(monkeypatch):
    """没配 Key 的源不该扣预算：先判可用性，再记账。"""
    from services.advisor import budget
    from services.advisor.tools import search

    search._AVAIL.clear()
    b = budget.Budget()
    budget.bind(b)
    try:
        monkeypatch.setattr(search, "get_env",
                            lambda n, d="": {"SEARCH_APIS": "tavily"}.get(n, d))
        assert search.web_search("q") == []
        assert b.search == 0
    finally:
        budget.bind(None)


# ---------------------------------------------------------------- 节点级集成

def test_reporter_node_produces_report_and_gates(fake_llm):
    """N10 + N11 整段：出报告、跑 5 Gate、把结论写回第 8 段。"""
    import time
    from pathlib import Path

    from services.advisor.graph import nodes

    state = {**_state(), "started_monotonic": time.monotonic()}
    out = nodes.reporter_node(state)

    try:
        assert len(out["gate_result"]) == 5
        assert out["self_score"] == 0.5            # G2 未过 → 封顶
        assert "### 8.4 交付自检" in out["final_report"]
        assert "总耗时" in out["final_report"]
        assert Path(out["report_path"]).exists()
    finally:
        Path(out["report_path"]).unlink(missing_ok=True)
