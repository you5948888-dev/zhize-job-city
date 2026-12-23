# -*- coding: utf-8 -*-
"""契约层 + 能力层单测（S0 验收：四人各自造假数据能互喂不报错）。

覆盖 8 条不变式、7 条状态迁移、`scripts/selfcheck.py` 里 10 条断言的期望值，
以及三道闸门 / 5 Gate / 预算门禁的反例 —— 反例比正例重要，
「错了会报错」才是这批文档要的东西。
"""
from __future__ import annotations

import pytest

from services.advisor import calc, confidence, delivery, dispatcher, provenance, value_add
from services.advisor.budget import Budget
from services.advisor.contract import (
    CONFIDENCE_WEIGHTS,
    REPORT_SECTIONS,
    Confidence,
    ConfidenceLevel,
    CostStat,
    DisposableStat,
    GateFail,
    JobSample,
    Money,
    Provenance,
    Report,
    RunResult,
    SalaryStat,
    StepStatus,
    VerifyLevel,
    assert_transition,
    can_transition,
    check_invariants,
)
from services.advisor.gates import link_alive, verify_item
from services.advisor.provenance import Whitelist, pair_in_source, value_in_source

# ============================================================ 夹具

LONG_TEXT = ("杭州 后端开发工程师 招聘。薪资 15-25K，五险一金，要求本科及以上学历，"
             "三年以上相关经验，熟悉 Java / Python / MySQL / Redis / Kafka，"
             "负责服务端接口设计与性能优化，具备良好的沟通能力与团队协作意识，"
             "工作地点位于杭州市余杭区，薪资可面议。")


def make_run(city: str = "杭州") -> RunResult:
    prov = Provenance.real("https://www.zhipin.com/job/1", domain="zhipin.com",
                           level=VerifyLevel.L4, evidence="15-25K")
    return RunResult(
        city=city,
        salary=SalaryStat(p25=15000, p50=18000, p75=22000, n=3, real_n=3, domains_n=3),
        rent=CostStat(value=2000, n=3, domains_n=3, caliber="rent_shared"),
        living=CostStat(value=3000, n=3, domains_n=3, caliber="不含房租"),
        disposable=DisposableStat(
            conservative=10000, median=13000, optimistic=17000,
            breakdown={"salary_p25": 15000, "salary_p50": 18000, "salary_p75": 22000,
                       "rent": 2000, "living": 3000},
        ),
        confidence=confidence.evaluate({"salary": 0.5, "rent": 1.0, "living": 1.0}),
    )


def make_report(city_a: str = "杭州", city_b: str = "郑州") -> Report:
    return Report(
        run_id="run-1", job="后端开发", city_a=city_a, city_b=city_b,
        sections=[f"{t}\n本段内容用于占位，长度足够通过非空校验。" for t in REPORT_SECTIONS],
        citations=[
            {"url": f"https://a{i}.com/job", "verify_level": 3, "link_ok": True}
            for i in range(4)
        ],
    )


# ============================================================ 一、6 个核心对象与 8 条不变式

def test_money_rejects_negative():
    with pytest.raises(GateFail):
        Money(amount=-1)


def test_provenance_estimate_requires_source():
    with pytest.raises(GateFail):
        Provenance(is_estimate=True, estimate_source=None)


def test_job_sample_real_is_not_estimate():
    prov = Provenance.real("https://zhipin.com/j/1", domain="zhipin.com")
    job = JobSample(city="杭州", company="某公司", title="后端",
                    salary=Money(amount=18000), provenance=prov)
    assert job.is_estimate is False
    assert job.verify_level == VerifyLevel.L3


def test_invariants_pass_on_clean_data():
    assert check_invariants([make_run("杭州"), make_run("郑州")], make_report()) == []


def test_invariant_confidence_cannot_exceed_weakest():
    run = make_run()
    run.confidence = Confidence(level=ConfidenceLevel.STRONG,
                                scores={"salary": 0.3, "rent": 1.0, "living": 1.0})
    issues = check_invariants([run])
    assert any("可信度" in i for i in issues)


def test_invariant_breakdown_missing_is_flagged():
    run = make_run()
    run.disposable = DisposableStat(median=13000, breakdown={})
    assert any("无法复算" in i for i in check_invariants([run]))


def test_invariant_citation_below_l3_is_flagged():
    report = make_report()
    report.citations.append({"url": "https://x.com", "verify_level": 2})
    assert any("未达 L3" in i for i in check_invariants([make_run()], report))


def test_invariant_missing_section_is_flagged():
    report = make_report()
    report.sections = report.sections[:5]
    assert any("缺少段落" in i for i in check_invariants([make_run()], report))


# ============================================================ 二、状态机（7 条迁移）

def test_seven_transitions_allowed():
    pairs = [
        (StepStatus.PENDING, StepStatus.RUNNING),
        (StepStatus.RUNNING, StepStatus.DONE),
        (StepStatus.RUNNING, StepStatus.PENDING),
        (StepStatus.RUNNING, StepStatus.FAILED),
        (StepStatus.FAILED, StepStatus.PENDING),
        (StepStatus.PENDING, StepStatus.DROPPED),
        (StepStatus.DROPPED, StepStatus.PENDING),
    ]
    assert len(pairs) == 7
    for a, b in pairs:
        assert can_transition(a, b), f"{a} → {b} 应被允许"
        assert_transition(a, b)


@pytest.mark.parametrize("a,b", [(StepStatus.DONE, StepStatus.PENDING),
                                 (StepStatus.PENDING, StepStatus.DONE)])
def test_illegal_transition_rejected(a, b):
    assert can_transition(a, b) is False
    with pytest.raises(GateFail):
        assert_transition(a, b)


# ============================================================ 三、selfcheck 10 条断言的期望值

def test_ac18_monthly_equiv():
    assert calc.monthly_equiv(10000, 13) == 10833
    assert calc.monthly_equiv(10000, 30) == 10000


def test_ac27_infer_unit():
    assert calc.infer_unit(30) == (25000, "annual_wan")
    assert calc.infer_unit(50) == (41667, "annual_wan")
    assert calc.infer_unit(250000) == (20833, "annual")


def test_ac17_rent_not_mixed():
    rents = [{"amount": 1800, "caliber": "rent_shared"},
             {"amount": 2000, "caliber": "rent_shared"},
             {"amount": 2200, "caliber": "rent_shared"},
             {"amount": 4500, "caliber": "rent_1br"},
             {"amount": 4800, "caliber": "rent_1br"}]
    r = calc.split_rent_by_caliber(rents)
    assert r["used"] == "rent_shared"
    assert r["value"] == 2000


def test_ac25_living_from_total():
    assert calc.living_from_total(30000, "一线") == 22200


def test_ac22_disposable():
    assert calc.disposable(13332, None, 3200) == (None, "missing")
    assert calc.disposable(5000, 3000, 3000) == (-1000, "ok")


def test_ac26_count_samples():
    assert calc.count_samples([{"domain": "a.com"}] * 3) == (3, 1)
    assert calc.count_samples([{"domain": d} for d in "abc"]) == (3, 3)


def test_ac29_dispersion():
    assert calc.dispersion_factor([1550, 2500, 1882]) == (1.0, "normal")
    assert calc.dispersion_factor([800, 1200, 3000]) == (0.0, "no_multi_source")
    assert calc.dispersion_factor([1000, 1500, 2200]) == (0.7, "discounted")


def test_ac28_dispatcher_guard():
    assert dispatcher.dispatcher_guard([{"status": "pending"}] * 4) == "collect"
    assert dispatcher.dispatcher_guard([]) == "report"
    assert dispatcher.dispatcher_guard([{"status": "done"}] * 4) == "report"


def test_ac06_identity():
    assert calc.check_identity(18620, 20420, 23000, 23500, 4380, 3080) is True
    assert calc.check_identity(18620, 20420, 23000, 23500, 4380, 9999) is False


def test_n2_only_p50_and_capped():
    stat = calc.salary_stat([15000, 20000])
    assert stat.p25 is None and stat.p75 is None and stat.p50 == 17500
    assert calc.dimension_score(items_n=2, domains_n=2) == 0.5


# ============================================================ 四、可信度短板封顶

def test_confidence_weakest_caps():
    c = confidence.evaluate({"salary": 0.95, "rent": 0.3, "living": 0.95})
    assert c.level == ConfidenceLevel.WEAK
    assert c.weakest == "rent"


def test_confidence_weights_sum():
    assert abs(sum(CONFIDENCE_WEIGHTS.values()) - 1.0) < 1e-9


def test_confidence_all_strong():
    c = confidence.evaluate({"salary": 1.0, "rent": 0.95, "living": 0.95})
    assert c.level == ConfidenceLevel.STRONG


# ============================================================ 五、三道闸门

def test_gate1_rejects_fabricated_url():
    wl = Whitelist()
    wl.record([{"url": "https://a.com/1", "title": "x", "snippet": "15-25K"}])
    out = verify_item(url="https://fake.com/9", lo=15000, hi=25000,
                      source_text=LONG_TEXT, whitelist=wl, status=200, page_text=LONG_TEXT)
    assert out.verify_level == VerifyLevel.L0
    assert out.estimate is True
    assert out.gates["gate1"] == "fail"


def test_gate2_dead_link_keeps_value_but_drops_reference():
    """失效链接：数字仍留在源文本里 → L2（可复算、但不能再当引用）。"""
    wl = Whitelist()
    wl.record([{"url": "https://a.com/1", "title": "x"}])
    out = verify_item(url="https://a.com/1", lo=15000, hi=25000,
                      source_text=LONG_TEXT, whitelist=wl, status=404, page_text=LONG_TEXT)
    assert out.verify_level == VerifyLevel.L2
    assert out.link_ok is False


def test_assign_level_matrix():
    """五级矩阵：未校验也能靠数值命中到 L3；判死则封顶 L2。"""
    from services.advisor.provenance import assign_level

    assert assign_level(url="", link_alive=True, value_hit=True) == VerifyLevel.L0
    assert assign_level(url="https://a.com/1", link_alive=None, value_hit=True) == VerifyLevel.L3
    assert assign_level(url="https://a.com/1", link_alive=None, value_hit=False) == VerifyLevel.L1
    assert assign_level(url="https://a.com/1", link_alive=True, value_hit=False) == VerifyLevel.L2
    assert assign_level(url="https://a.com/1", link_alive=False, value_hit=True) == VerifyLevel.L2
    assert assign_level(url="https://a.com/1", link_alive=False, value_hit=False) == VerifyLevel.L1
    # 权威域名 + 命中 = L4
    assert assign_level(url="https://www.zhipin.com/job/1", link_alive=True,
                        value_hit=True) == VerifyLevel.L4


def test_linkcheck_disabled_degrades_to_no_result(monkeypatch):
    """断网演练开关：关掉后一条都不校验，而不是抛异常打断采集。"""
    from services.advisor.tools import linkcheck

    monkeypatch.setenv("LINK_CHECK_ENABLED", "false")
    assert linkcheck.check_urls(["https://a.com/1"]) == {}


def test_gate2_403_is_unknown_not_dead():
    v = link_alive(403, LONG_TEXT, ["后端"])
    assert v.state == "unknown"


def test_gate2_drift_is_dead():
    v = link_alive(200, LONG_TEXT, ["完全不存在的关键词"])
    assert v.state == "dead"


def test_gate3_value_mismatch_downgrades():
    wl = Whitelist()
    wl.record([{"url": "https://a.com/1"}])
    out = verify_item(url="https://a.com/1", lo=15000, hi=25000,
                      source_text="与薪资无关的正文", whitelist=wl, status=200,
                      page_text=LONG_TEXT.replace("15-25K", "面议"), keywords=["后端"])
    assert out.verify_level == VerifyLevel.L2
    assert out.note == "数值未在源文本命中"


def test_gate3_hit_to_l3():
    wl = Whitelist()
    wl.record([{"url": "https://a.com/1"}])
    out = verify_item(url="https://a.com/1", lo=15000, hi=25000,
                      source_text=LONG_TEXT, whitelist=wl, status=200,
                      page_text=LONG_TEXT, keywords=["后端"])
    assert out.verify_level.value >= 3


# ============================================================ 六、数值回验变体

@pytest.mark.parametrize("text", ["7-8k", "7000-8000", "7,000-8,000", "7000到8000"])
def test_value_variants_hit(text):
    assert pair_in_source(7000, 8000, text)


@pytest.mark.parametrize("text", ["30-36万", "30万-36万", "300000-360000"])
def test_wan_variants_hit(text):
    assert pair_in_source(300000, 360000, text)


def test_single_value_with_comma():
    assert value_in_source(1650, "月租 1,650 元")


def test_no_source_text_is_miss():
    assert pair_in_source(7000, 8000, "") is False


# ============================================================ 七、5 Gate 与封顶

def test_gates_all_pass():
    runs = [make_run("杭州"), make_run("郑州")]
    report = make_report()
    jobs = [{"title": "后端开发工程师"}, {"title": "Java 后端"}, {"title": "服务端开发"}]
    score, passed, gates = delivery.evaluate(runs, report, jobs=jobs)
    assert [g.id for g in gates] == ["G1", "G2", "G3", "G4", "G5"]
    assert passed is True, [g.issues for g in gates]
    assert score >= 0.6


def test_gates_cap_when_issue():
    runs = [make_run("杭州")]
    report = make_report()
    report.sections = report.sections[:3]          # 缺段 → G5 失败
    score, passed, _ = delivery.evaluate(runs, report, jobs=[{"title": "后端"}])
    assert passed is False
    assert score <= 0.5                            # 封顶，不是扣分


def test_g2_needs_four_citations():
    report = make_report()
    report.citations = report.citations[:2]
    assert delivery.g2_citations(report).passed is False


def test_g4_rejects_sales_titles():
    """「前端开发工程师」vs「后端开发」必须不相关（旧实现会算 0.75）。"""
    from services.advisor.relevance import relevance_hit

    assert relevance_hit("后端开发", "前端开发工程师") is False
    assert relevance_hit("后端开发", "Java 后端工程师") is True
    assert relevance_hit("后端开发", "销售代表") is False


# ============================================================ 八、预算与重做门禁

def test_budget_three_limits():
    b = Budget()
    b.max_search = 1
    assert b.tick("search") is True
    assert b.tick("search") is False
    assert b.exhausted == "call"


def test_budget_node_limit():
    b = Budget(max_nodes=1)
    assert b.tick_node() is True
    assert b.tick_node() is False
    assert b.exhausted == "node"


def test_retry_blocked_when_budget_low():
    b = Budget()
    b.search = b.max_search            # 搜索额度用尽，抓取只剩 5 次
    b.fetch = b.max_fetch - 5
    ok, why = b.allow_retry(score=0.3, attempt=0)
    assert ok is False and why == "retry_blocked_budget"


def test_retry_allowed_when_score_and_attempt_ok():
    b = Budget()
    ok, why = b.allow_retry(score=0.3, attempt=0)
    assert ok is True and why == ""


def test_retry_refused_when_score_ok_or_attempts_exhausted():
    b = Budget()
    assert b.allow_retry(score=0.9, attempt=0) == (False, "score_ok")
    assert b.allow_retry(score=0.3, attempt=2) == (False, "retry_exhausted")


# ============================================================ 九、调度优先级

def test_budget_first_then_evaluate():
    b = Budget(max_nodes=0)
    b.tick_node()
    state = {"budget": b, "plan": [{"role": "jobs", "status": "done", "score": None}]}
    assert dispatcher.route(state) == "report"


def test_evaluate_before_dispatch():
    state = {"plan": [
        {"role": "jobs", "status": "done", "score": None, "evaluated": False},
        {"role": "rent", "status": "pending"},
    ]}
    assert dispatcher.route(state) == "evaluate"


def test_calc_routes_to_calc():
    state = {"plan": [{"role": "calc", "status": "pending"}]}
    assert dispatcher.route(state) == "calc"


def test_all_pending_must_dispatch():
    state = {"plan": [{"role": "jobs", "status": "pending"}] * 4}
    assert dispatcher.route(state) == "collect"


# ============================================================ 十、增值层确定性

def test_simulate_is_deterministic():
    a = value_add.simulate([1200, 800, 1500, 300])
    b = value_add.simulate([1200, 800, 1500, 300])
    assert a == b and 0.0 <= a["prob"] <= 1.0


def test_simulate_without_samples_gives_no_probability():
    assert value_add.simulate([])["prob"] is None


def test_interval_needs_three():
    assert value_add.interval([100, 200])["p25"] is None
    assert value_add.interval([100, 200, 300])["p25"] is not None


def test_breakeven_ratio():
    r = value_add.breakeven_rent(gap=640, base_rent=2000)
    assert r["ratio"] == pytest.approx(0.32)
    assert "32%" in r["text"]


def test_breakeven_beyond_rent_is_honest():
    """差距大于租金时不能写「再降 500%」：那种翻转条件永远不可能成立。"""
    r = value_add.breakeven_rent(gap=6000, base_rent=1200)
    assert "降到 0" in r["text"]
    assert "500%" not in r["text"]


# ============================================================ 十一、样本量与概率门槛

def _stub_run(city, median, rent, living):
    from types import SimpleNamespace
    return SimpleNamespace(
        city=city,
        rent=SimpleNamespace(value=rent),
        living=SimpleNamespace(value=living),
        disposable=SimpleNamespace(median=median),
    )


def test_probability_requires_min_samples():
    """每城 3 条样本的「概率 100%」只是几个点两两相减的算术巧合，不是置信度。"""
    from types import SimpleNamespace
    from services.advisor.agents import reporter

    runs = [_stub_run("杭州", 19000, 2500, 2500), _stub_run("郑州", 13000, 1200, 1800)]

    def jobs(n):
        return ([SimpleNamespace(city="杭州", salary_min=20000, salary_max=24000)] * n
                + [SimpleNamespace(city="郑州", salary_min=14000, salary_max=18000)] * n)

    prob, _ = reporter._value_add_headline({"jobs": jobs(3)}, runs)
    assert prob is None, f"3 条样本不得给概率，实际 {prob}"

    prob2, _ = reporter._value_add_headline({"jobs": jobs(value_add.MIN_PROB_SAMPLES)}, runs)
    assert prob2 is not None, "达到门槛后应给出概率"


def test_summary_exposes_sample_breakdown():
    """摘要卡要能回答「这个数字是几条数据算的」：只看「真实 3/3」看不出公司与平台集中度。"""
    from types import SimpleNamespace
    from services.advisor import report_sections

    jobs = [
        SimpleNamespace(city="杭州", company="A", platform="BOSS直聘", source="jobdb", is_estimated=False),
        SimpleNamespace(city="杭州", company="B", platform="BOSS直聘", source="jobdb", is_estimated=False),
        SimpleNamespace(city="杭州", company="A", platform="猎聘", source="jobdb", is_estimated=False),
        SimpleNamespace(city="郑州", company="C", platform="", source="web", is_estimated=False),
    ]

    def run(city, p50):
        return SimpleNamespace(
            city=city,
            salary=SimpleNamespace(p50=p50, n=3, real_n=3),
            rent=SimpleNamespace(value=2000, n=1),
            living=SimpleNamespace(value=2000, n=1),
            disposable=SimpleNamespace(
                conservative=p50 - 4000, median=p50 - 4000, optimistic=p50 - 4000,
            ),
            confidence=SimpleNamespace(level=SimpleNamespace(value="中"), note="", weakest="薪资"),
        )

    summary = report_sections.build_summary(
        state={"job": "后端开发", "city_a": "杭州", "city_b": "郑州", "jobs": jobs},
        runs=[run("杭州", 20000), run("郑州", 15000)],
        conf_rows=[], level=SimpleNamespace(value="可比"), prob=None,
        flip_text="", headline=[],
    )
    hangzhou = summary["cities"][0]
    assert hangzhou["job_n"] == 3
    assert hangzhou["company_n"] == 2, "同一公司的多条岗位不能算成多家公司"
    assert hangzhou["platforms"] == {"BOSS直聘": 2, "猎聘": 1}
    assert summary["cities"][1]["platforms"] == {"搜索抽取": 1}
