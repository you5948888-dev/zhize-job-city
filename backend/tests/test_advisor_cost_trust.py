# -*- coding: utf-8 -*-
"""成本数据可信度的守卫测试。

背景：房租 / 日常消费是择居结论的减项，差一倍结论就反过来。
原来的实现已经做了「多候选取中位 + 城市区间校验」，但**看不出这个数字有几条依据**——
同样显示 2500 元，「3 个来源取中位」和「某篇帖子说 2500」在报告里长得一模一样。

这里锁三件事：样本数要真实、来源要留痕、兜底必须显式标注为估值。
"""
import pytest

from services.advisor.agents import cost_researcher as cr
from services.advisor.graph.state import CityCost

_RESULTS = [
    {"title": "a", "url": "https://example.com/a", "content": "杭州单间租金 2400 元左右"},
    {"title": "b", "url": "https://example.com/b", "content": "杭州一居室月租 2600 元"},
    {"title": "c", "url": "https://example.com/c", "content": "杭州租房均价 2500 元/月"},
]


def _patch_llm(monkeypatch, payload):
    monkeypatch.setattr(cr, "get_llm_by_type", lambda *a, **k: object())
    monkeypatch.setattr(cr, "chat_json", lambda *a, **k: payload)


def test_extract_value_reports_source_count(monkeypatch):
    _patch_llm(monkeypatch, {"values": [
        {"value": 2400, "source_index": 1},
        {"value": 2600, "source_index": 2},
        {"value": 2500, "source_index": 3},
    ]})

    value, url, samples, span = cr._extract_value("rent", "杭州", _RESULTS)

    assert value == 2500, "三个候选取中位数"
    assert samples == 3, "样本数必须是真正参与中位数的候选条数"
    assert url.startswith("https://example.com/")


def test_single_candidate_is_flagged_as_one_sample(monkeypatch):
    """孤证也要如实记成 1，不能因为「至少拿到一个数」就当成可信数据。"""
    _patch_llm(monkeypatch, {"values": [{"value": 2500, "source_index": 1}]})

    value, _url, samples, _span = cr._extract_value("rent", "杭州", _RESULTS)

    assert value == 2500
    assert samples == 1


def test_out_of_range_value_is_discarded(monkeypatch):
    """「郑州租金 12240 元」这类荒谬值必须被城市区间拦掉，否则收入会算成负数。"""
    _patch_llm(monkeypatch, {"values": [
        {"value": 12240, "source_index": 1},
        {"value": 1500, "source_index": 2},
    ]})

    value, _url, samples, _span = cr._extract_value("rent", "郑州", _RESULTS)

    assert value == 1500
    assert samples == 1, "被丢弃的候选不计入样本数"


def test_no_candidate_returns_zero(monkeypatch):
    _patch_llm(monkeypatch, {"values": []})

    assert cr._extract_value("rent", "杭州", _RESULTS) == (0, "", 0, None)


def test_prior_fallback_marks_estimated_with_zero_samples(monkeypatch):
    """
    检索完全失败时用城市先验兜底：必须同时标 estimated=True 且 samples=0。

    只标 estimated 不标样本数，前端就会把它显示成「单一来源」——
    把「我猜的」说成「有依据的」，这是最不能接受的失真。
    """
    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: [])
    _patch_llm(monkeypatch, {"values": []})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    hz = {c.city: c for c in costs}["杭州"]
    assert hz.rent > 0
    assert hz.rent_estimated is True
    assert hz.rent_samples == 0
    assert any("估值" in c["title"] for c in citations)


def test_whitelist_drop_resets_samples(monkeypatch):
    """
    链接被白名单剔除后，数值必须退回「估值 + 0 样本」，不能留着原来的样本数。

    否则报告会同时出现「估值」和「2 个来源取中位」——既说没有依据，又说有两条依据，
    读者只能二选一地相信，而这正是可信度体系最该消灭的自相矛盾。
    """
    class _RejectAll:
        def record(self, results):
            pass

        def contains(self, url):
            return False

    monkeypatch.setattr(cr, "Whitelist", _RejectAll)
    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    _patch_llm(monkeypatch, {"values": [
        {"value": 2400, "source_index": 1},
        {"value": 2600, "source_index": 2},
    ]})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    hz = {c.city: c for c in costs}["杭州"]
    assert hz.rent_estimated is True, "链接不可信，数字不能仍标「真实」"
    assert hz.rent_samples == 0, "样本数必须同步归零"
    assert hz.rent_url == ""
    cite = [c for c in citations if c["title"].startswith("杭州")][0]
    assert "估值" in cite["title"]
    assert "个来源" not in cite["title"], "剥掉链接后不该再声称多源交叉"


def test_citation_title_states_data_strength(monkeypatch):
    """引用标题要写清数据强度，报告读者据此判断该不该信这个数。"""
    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    _patch_llm(monkeypatch, {"values": [
        {"value": 2400, "source_index": 1},
        {"value": 2600, "source_index": 2},
    ]})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    hz_cite = [c for c in citations if c["title"].startswith("杭州")]
    assert hz_cite, "每个城市都该有一条引用"
    assert "2 个来源" in hz_cite[0]["title"]


def test_dead_link_is_recorded_and_declared(monkeypatch):
    """
    链接判死 ≠ 数字是猜的：数值与样本数都保留，但三态必须落库并写进引用标题。

    之前 link_ok 只进了 citation，下游计分完全看不见，死链样本照样按「多源交叉」算满分。
    """
    from types import SimpleNamespace

    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    monkeypatch.setattr(cr, "check_urls",
                        lambda urls: {u: SimpleNamespace(ok=False) for u in urls})
    _patch_llm(monkeypatch, {"values": [
        {"value": 2400, "source_index": 1},
        {"value": 2600, "source_index": 2},
    ]})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    hz = {c.city: c for c in costs}["杭州"]
    assert hz.rent == 2500
    assert hz.rent_estimated is False, "链接打不开不代表数字是猜的"
    assert hz.rent_samples == 2, "样本数不因链接失效而清零"
    assert hz.rent_link_ok is False, "三态必须落库，否则下游计分看不见"
    cite = [c for c in citations if c["title"].startswith("杭州")][0]
    assert "失效" in cite["title"], "引用标题要如实写「打不开」，不能让读者以为能复核"


def test_dead_link_caps_cost_score():
    """死链样本不能拿满分：数字可能真，但没人复核得了，「多源交叉」这个结论就不成立。"""
    from services.advisor.confidence import cost_dimension
    from services.advisor.contract import COST_DEADLINK_SCORE_CAP

    assert cost_dimension(False, 3, None) == 1.0, "未校验按原档（不假装判死）"
    assert cost_dimension(False, 3, True) == 1.0
    assert cost_dimension(False, 3, False) == COST_DEADLINK_SCORE_CAP
    assert cost_dimension(False, 1, False) <= COST_DEADLINK_SCORE_CAP
    assert cost_dimension(True, 3, False) == 0.0, "估值优先于链接状态"


def test_cost_dimension_shared_by_report_and_bridge():
    """
    同一份 2 样本成本，报告与 RunResult 必须给同一个分。

    以前 reporter 自己写一套阶梯（2 条 → 1.00），bridge 走 calc.dimension_score
    的域名双封顶（2 条 → 0.30）—— 同一份数据两个结论，报告写「强」、
    前端卡片写「弱」。
    """
    from services.advisor.confidence import cost_dimension
    from services.advisor.graph.bridge import _cost_dimension, build_run_results
    from services.advisor.graph.state import CityCost, IncomeResult

    for samples in (0, 1, 2, 3):
        for estimated in (False, True):
            for link_ok in (None, True, False):
                assert _cost_dimension(samples, estimated, link_ok) == \
                    cost_dimension(estimated, samples, link_ok)

    # 端到端确认：2 条真实样本在两边都算「多源」
    cost = CityCost(city="杭州", rent=3000, rent_estimated=False, rent_samples=2)
    runs = build_run_results({
        "jobs": [], "costs": [cost],
        "incomes": [IncomeResult(city="杭州", rent=3000, living=2000)],
    })
    assert runs[0].confidence.scores["rent"] == 1.0


def test_thresholds_have_single_definition():
    """
    阈值只能有一处定义：`contract.py`。

    state.py 曾另存一份 MIN_REAL_JOBS=2 / MIN_COST_SAMPLES=2，与 contract 的 3 并存 ——
    改一处另一处不跟，同一份数据两套结论。
    """
    import inspect

    from services.advisor.graph import state as state_mod

    src = inspect.getsource(state_mod)
    assert "MIN_REAL_JOBS =" not in src, "state.py 又自己定义阈值了"
    assert "MIN_COST_SAMPLES =" not in src


def test_quality_score_reads_contract_weights():
    """质量分权重必须来自 contract，而不是 scorer 里再写一套。"""
    import inspect

    from services.advisor.agents import scorer
    from services.advisor.contract import QUALITY_WEIGHTS_COST, QUALITY_WEIGHTS_JOBS

    assert abs(sum(QUALITY_WEIGHTS_JOBS.values()) - 1.0) < 1e-9, "岗位四维权重必须归一到 1"
    assert abs(sum(QUALITY_WEIGHTS_COST.values()) - 1.0) < 1e-9, "成本三维权重必须归一到 1"
    src = inspect.getsource(scorer)
    assert "QUALITY_WEIGHTS_JOBS" in src and "QUALITY_WEIGHTS_COST" in src


def test_merge_keeps_link_state():
    """合并器漏同步 link_ok，死链会在下一步被洗成「未校验」，封顶随之失效。"""
    from services.advisor.graph.state import merge_costs

    left = [CityCost(city="杭州", rent=3500, rent_estimated=False, rent_samples=3,
                     rent_link_ok=False)]
    right = [CityCost(city="杭州", living=2500, living_estimated=False, living_samples=1,
                      living_link_ok=True)]

    merged = merge_costs(left, right)[0]

    assert merged.rent_link_ok is False
    assert merged.living_link_ok is True


def test_merge_keeps_sample_count(monkeypatch):
    """合并器漏同步 samples，会让「3 源交叉」在下一步降级成「孤证」。"""
    from services.advisor.graph.state import merge_costs

    left = [CityCost(city="杭州", rent=3500, rent_estimated=False, rent_samples=3)]
    right = [CityCost(city="杭州", living=2500, living_estimated=False, living_samples=1)]

    merged = merge_costs(left, right)[0]

    assert merged.rent_samples == 3
    assert merged.living_samples == 1


def test_non_finite_candidate_is_skipped_not_fatal(monkeypatch):
    """单个非有限候选（inf/1e309）只能丢弃该条，不能把整轮两城成本都打空。"""
    from types import SimpleNamespace

    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    monkeypatch.setattr(cr, "check_urls",
                        lambda urls: {u: SimpleNamespace(ok=True) for u in urls})
    _patch_llm(monkeypatch, {"values": [
        {"value": "inf", "source_index": 1},
        {"value": "1e309", "source_index": 2},
        {"value": 2500, "source_index": 3},
    ]})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    by = {c.city: c for c in costs}
    assert set(by) == {"杭州", "郑州"}, "非有限候选不能导致城市从成本列表消失"
    hz = by["杭州"]
    assert hz.rent == 2500
    assert hz.rent_estimated is False
    assert hz.rent_samples == 1
    assert hz.rent_url == "https://example.com/c"
    assert len(citations) == 2


def test_duplicate_source_is_not_counted_multiple_times(monkeypatch):
    """同一来源重复回引只能算 1 条，不能把一个页面刷成「3 个来源取中位」。"""
    from types import SimpleNamespace

    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    monkeypatch.setattr(cr, "check_urls",
                        lambda urls: {u: SimpleNamespace(ok=True) for u in urls})
    _patch_llm(monkeypatch, {"values": [
        {"value": 2400, "source_index": 1},
        {"value": 2600, "source_index": 1},
        {"value": 2500, "source_index": 1},
    ]})

    value, url, samples, _span = cr._extract_value("rent", "杭州", _RESULTS)
    assert value == 2400, "重复来源只保留首条候选"
    assert samples == 1, "同一 URL 不能重复计入样本数"
    assert url == "https://example.com/a"

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])
    hz = {c.city: c for c in costs}["杭州"]
    assert hz.rent_samples == 1
    cite = [c for c in citations if c["title"].startswith("杭州")][0]
    assert "3 个来源" not in cite["title"]
    assert "单一来源" in cite["title"]


def test_invalid_source_index_is_not_attributed_to_first_result(monkeypatch):
    """越界/缺失的 source_index 不能拿 results[0] 顶替，否则链接与数字不对应。"""
    from types import SimpleNamespace

    monkeypatch.setattr(cr, "multi_search", lambda queries, max_results=5: _RESULTS)
    monkeypatch.setattr(cr, "check_urls",
                        lambda urls: {u: SimpleNamespace(ok=True) for u in urls})

    _patch_llm(monkeypatch, {"values": [
        {"value": 2500, "source_index": 99},
        {"value": 2600, "source_index": 2},
    ]})
    value, url, samples, _span = cr._extract_value("rent", "杭州", _RESULTS)
    assert value == 2600
    assert url == "https://example.com/b"
    assert samples == 1

    _patch_llm(monkeypatch, {"values": [{"value": 2500, "source_index": 99}]})
    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])
    hz = {c.city: c for c in costs}["杭州"]
    assert hz.rent_url == "", "无效引用不得挂到首条结果链接"
    assert hz.rent_samples == 0
    assert hz.rent_estimated is True
    cite = [c for c in citations if c["title"].startswith("杭州")][0]
    assert cite["url"] == ""
    assert "估值" in cite["title"]


def test_city_exception_falls_back_to_prior_without_dropping_city(monkeypatch):
    """单城采集异常时该城应落城市先验估值，而不是从 costs 消失让下游按租金 0 算。"""
    from types import SimpleNamespace

    from services.advisor.data.city_tiers import prior_value

    def flaky(queries, max_results=5):
        if any("郑州" in q for q in queries):
            raise RuntimeError("search down")
        return _RESULTS

    monkeypatch.setattr(cr, "multi_search", flaky)
    monkeypatch.setattr(cr, "check_urls",
                        lambda urls: {u: SimpleNamespace(ok=True) for u in urls})
    _patch_llm(monkeypatch, {"values": [{"value": 2500, "source_index": 1}]})

    costs, citations = cr.collect_cost("rent", "杭州", "郑州", [])

    by = {c.city: c for c in costs}
    assert set(by) == {"杭州", "郑州"}, "单城异常不能让该城从 costs 消失"
    zz = by["郑州"]
    assert zz.rent == prior_value("郑州", "rent")
    assert zz.rent_estimated is True
    assert zz.rent_samples == 0
    assert zz.rent_url == ""
    cite = [c for c in citations if c["title"].startswith("郑州")][0]
    assert "估值" in cite["title"] and cite["url"] == ""
