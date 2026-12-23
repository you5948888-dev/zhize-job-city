# -*- coding: utf-8 -*-
"""薪资统计口径层的守卫测试。

背景（实测）：同一批库，主站统计与城市择居给出的城市中位数差到 25%
（上海 20000 vs 25000）。根因不是算法，是**口径分散在两地**：
类型过滤、薪资下限、去重键、统计量各写一套。这些用例锁住三件事：

1. 口径只有一处（两条链路指向同一常量与同一聚合函数）
2. 去重与分位的规则不被悄悄改回"分位数=行数"
3. 小样本必须降级，不能把 n=1 包装成分布
"""
import pytest

from services.salary_stats import (
    DEFAULT_MIN_N,
    MIN_QUANTILE_N,
    MIN_SALARY,
    MONTHS_MAX,
    MONTHS_MIN,
    aggregate,
    clean_title,
    months_of,
    quantile,
)


def _rows(*triples, platform="BOSS直聘"):
    """(company, title, lo, hi) → aggregate 需要的 dict 行。"""
    return [
        {"company": c, "title": t, "salary_min": lo, "salary_max": hi, "platform": platform}
        for c, t, lo, hi in triples
    ]


def test_family_of_tolerates_none_title():
    """`family_of(None)` 曾直接 AttributeError：存量里有 job_title 空行。

    统计链路要遍历全表算族，这里崩一次就是整页统计 500。
    """
    from services.job_family import canonical_title, family_of

    assert family_of(None) is None
    assert family_of("") is None
    assert canonical_title(None) == ""


def test_caliber_constants_have_single_source():
    """两条链路必须指向同一常量 —— 这是 25% 差异的结构性根因。"""
    from services.advisor.tools import jobdb
    from services import job_service

    assert jobdb.MIN_SALARY == MIN_SALARY
    assert job_service.MIN_SALARY == MIN_SALARY
    assert jobdb.DEFAULT_MIN_N == DEFAULT_MIN_N


def test_pay_months_bounds_match_advisor_contract():
    """发薪月数区间两边必须相等：一处 12~24、另一处 12~16 会让「同一岗位是否折算」分叉。"""
    from services.advisor.contract import PAY_MONTHS_MAX, PAY_MONTHS_MIN

    assert (MONTHS_MIN, MONTHS_MAX) == (PAY_MONTHS_MIN, PAY_MONTHS_MAX)


def test_months_of_falls_back_to_twelve():
    """12 是「信息缺失」的取值：缺失/脏值/越界都不能变成 0 个月或放大十几倍。"""
    assert months_of(None) == 12
    assert months_of("") == 12
    assert months_of("面议") == 12
    assert months_of(0) == 12
    assert months_of(13) == 13
    assert months_of("14") == 14
    assert months_of(60) == 12      # 误吃原文里的岗位数/绩效比例
    assert months_of(11) == 12      # 低于 12 说明不是「发薪月数」，而是别的数字


def test_aggregate_folds_months_to_month_equivalent():
    """13 薪的 20000 与 12 薪的 21667 是同一份年包，统计口径必须一致。

    不折算的后果是系统性的：库内 25.4% 的岗位带 N薪，全部按 12 薪参与混算，
    中位数被压低 8%~25%，而报告第 2 段早已写着「发薪月数已折算为月等效」。
    """
    rows = [
        {"company": "A", "title": "后端开发", "salary_min": 20000,
         "salary_max": 20000, "salary_months": 12, "platform": "BOSS直聘"},
        {"company": "B", "title": "后端开发", "salary_min": 20000,
         "salary_max": 20000, "salary_months": 15, "platform": "BOSS直聘"},
    ]
    s = aggregate(rows, city="杭州")

    # A 组 20000；B 组 20000×15/12 = 25000
    assert sorted(s["points"]) == [20000.0, 25000.0]
    assert s["months_adjusted"] == 1, "只有 B 那条被折算"
    assert s["avg_min"] == pytest.approx(22500), "上下限均值必须与分位同为月等效"
    assert s["avg_max"] == pytest.approx(22500)

    # 不折算时中点应停在 20000 —— 这条断言防的是「口径悄悄退回月基薪」
    same = aggregate([{**r, "salary_months": 12} for r in rows], city="杭州")
    assert sorted(same["points"]) == [20000.0, 20000.0]
    assert same["months_adjusted"] == 0


def test_aggregate_dedups_same_company_and_title():
    """同公司同标题的多平台重复发布只算一条，组内取中点中位数。"""
    rows = _rows(
        ("A公司", "大模型应用开发工程师", 20000, 30000),
        ("A公司", "大模型应用开发工程师", 24000, 36000),
        ("B公司", "大模型应用开发工程师", 15000, 20000),
    )
    s = aggregate(rows, city="杭州")

    assert s["n"] == 2
    assert s["raw_n"] == 3, "原始行数要保留，用于披露「去重前多少条」"
    assert sorted(s["points"]) == [17500.0, 27500.0]
    assert s["companies"] == 2


def test_quantiles_only_when_enough_samples():
    """n<3 不出 P25/P75：两点中位数等于均值，没有抗离群性。"""
    two = aggregate(_rows(
        ("A", "后端开发", 10000, 10000),
        ("B", "后端开发", 20000, 20000),
    ), city="杭州")

    assert two["n"] == 2
    assert two["p50"] == 15000
    assert two["p25"] is None and two["p75"] is None
    assert "两点均值" in two["note"]

    one = aggregate(_rows(("A", "后端开发", 12000, 12000)), city="杭州")
    assert one["note"] == "孤证"
    assert one["p25"] is None


def test_p25_p50_p75_by_linear_interpolation():
    s = aggregate(_rows(
        ("A", "后端开发", 10000, 10000),
        ("B", "后端开发", 20000, 20000),
        ("C", "后端开发", 30000, 30000),
    ), city="杭州")

    assert (s["p25"], s["p50"], s["p75"]) == (15000, 20000, 25000)
    assert s["sufficient"] is False, "3 条不达「样本充分」门槛"


def test_mean_is_fragile_but_median_is_not():
    """为什么不能只给「平均薪资」：单点高薪就能把均值拉爆，中位数不动。

    真实案例：兼职只有 2 条有薪资，月中点 47500。
    """
    rows = _rows(
        ("A", "后端开发", 15000, 15000),
        ("B", "后端开发", 15000, 15000),
        ("C", "后端开发", 16000, 16000),
        ("D", "后端开发", 16000, 16000),
        ("E", "后端开发", 17000, 17000),
        ("F", "后端开发", 35000, 80000),      # 单条高薪，把均值拽走
    )
    s = aggregate(rows, city="杭州")

    # 主体 5 条都在 15000~17000，中位数落在主体上（F 那条中点 57500）
    assert s["p50"] == 16000, "中位数应落在主体样本上"
    # 而均值被单条拽高 40%+ —— 「平均薪资」单独展示就是一个不存在的岗位
    assert s["mean_mid"] > s["p50"] * 1.3
    # 上下限各自均值同理，且上限被拉得更狠
    assert s["avg_max"] > s["avg_min"] > s["p50"]


def test_aggregate_handles_empty_and_dirty_rows():
    assert aggregate([], city="杭州")["n"] == 0
    assert aggregate([], city="杭州")["note"] == "无样本"

    # 全零薪资是缺失而不是「月薪 0」，必须丢弃
    s = aggregate(_rows(("A", "后端开发", 0, 0)), city="杭州")
    assert s["n"] == 0

    # 上下限倒挂：清洗后仍需成立，不能算出负的中点
    s = aggregate(_rows(("A", "后端开发", 30000, 10000)), city="杭州")
    assert s["points"] == [20000.0]


def test_clean_title_prefers_longest_segment():
    """牛客来源把用工身份拼进了标题，取最长片段才拿到真岗位名。"""
    assert clean_title("社招 | 人形机器人多智能体算法开发工程师", "社招") \
        == "人形机器人多智能体算法开发工程师"
    assert clean_title(None) == ""


def test_quantile_matches_reference_values():
    """分位是「可复算」的基础：实现对不上，报告里任何一个数都无法回溯。"""
    xs = [10000, 20000, 30000]
    assert quantile(xs, 0.5) == 20000
    assert quantile(xs, 0.25) == 15000
    assert quantile(xs, 0.75) == 25000
    assert quantile([], 0.5) is None
    assert quantile([7], 0.75) == 7


def test_jobdb_summarize_delegates_to_shared_aggregate():
    """顾问线的 `_summarize_rows` 必须是薄适配层，不能各算一套。"""
    from services.advisor.tools import jobdb

    rows = [
        ("A公司", "大模型应用开发工程师", 20000, 30000, "BOSS直聘"),
        ("A公司", "大模型应用开发工程师", 24000, 36000, "猎聘"),
        ("B公司", "大模型应用开发工程师", 15000, 20000, "BOSS直聘"),
    ]
    s = jobdb._summarize_rows(rows, "杭州")

    assert s["n"] == 2
    assert sorted(s["points"]) == [17500.0, 27500.0]
    assert s["platforms"] == {"BOSS直聘": 2, "猎聘": 1}
    assert s["p50"] == pytest.approx(22500)
