# -*- coding: utf-8 -*-
"""城市成本先验的守卫测试。

背景：估值兜底原先是「让 LLM 凭常识估算」，合法区间是全局的 800~20000。
实测 LLM 给出「郑州单间租金 12240 元/月」，落在区间内未被拦截，
最终把郑州可支配收入算成 -3440 元，报告结论完全失真。
现在改为按城市等级的先验区间校验与兜底。
"""
import inspect

import pytest

from services.advisor.data.city_tiers import (
    prior_range,
    prior_value,
    sanity,
    tier_of,
)


def test_city_tier_mapping():
    assert tier_of("北京") == "一线"
    assert tier_of("上海") == "一线"
    assert tier_of("杭州") == "新一线"
    assert tier_of("郑州") == "新一线"
    assert tier_of("南昌") == "二线"


def test_city_tier_handles_suffix_and_unknown():
    """「杭州市」要能识别成杭州；未收录城市归入「其他」，但区间仍受控。"""
    assert tier_of("杭州市") == "新一线"
    assert tier_of("某个没收录的城市") == "其他"
    low, high = prior_range("某个没收录的城市", "rent")
    assert 0 < low < high


def test_rent_sanity_rejects_absurd_value():
    """
    核心守卫：一二线城市的租金区间必须足够窄，才能拦住离谱值。

    郑州真实单间租金约 1500~2500，12240 属于明显错误，必须被判为不合理。
    """
    assert sanity(12240, "郑州", "rent") is False
    assert sanity(2000, "郑州", "rent") is True
    assert sanity(3500, "杭州", "rent") is True
    assert sanity(3500, "北京", "rent") is True


def test_high_end_rent_in_tier_one_city_is_not_rejected():
    """
    上限定得太紧会把**真实的高价房源**当噪声丢掉，然后退回更低的先验中位数。

    实测代价：上海一居室整租 9000 元被判非法，三个候选全废 → 落回先验 3500，
    两城差额凭空多出 5500 元、可支配收入被系统性高估，而且完全静默。
    上限只该拦量级错误（年租 42000、押一付三总价），不该拦真实分布。
    """
    assert sanity(9000, "上海", "rent") is True
    assert sanity(12000, "上海", "rent") is True
    assert sanity(42000, "上海", "rent") is False, "年租属于量级错误"
    assert sanity(12240, "郑州", "rent") is False, "新一线仍要拦住 12240 这类值"


def test_sanity_rejects_non_positive():
    assert sanity(0, "杭州", "rent") is False
    assert sanity(-100, "杭州", "living") is False


def test_prior_value_within_range():
    """先验兜底值本身必须在区间内，否则兜底会直接产出非法数据。"""
    for city in ("北京", "杭州", "郑州", "南昌", "未知城市"):
        for field in ("rent", "living"):
            low, high = prior_range(city, field)
            value = prior_value(city, field)
            assert low <= value <= high, f"{city}/{field} 先验值 {value} 超出 {low}~{high}"


def test_cost_researcher_uses_city_aware_validation():
    """
    守卫：成本抽取的越界判定必须用城市区间，不能退回全局区间。

    全局区间一旦回归，12240 这类值会重新通过校验。
    """
    from services.advisor.agents import cost_researcher

    src = inspect.getsource(cost_researcher._extract_value)
    assert "prior_range" in src, "成本抽取未使用城市级区间"
    assert "meta['low']" not in src, "成本抽取仍在用全局区间"


def test_cost_researcher_falls_back_to_prior_not_llm():
    """
    守卫：拿不到真实数据时应走城市先验，而不是让 LLM 再估一次。

    LLM 估值正是 12240 的来源；先验值可控、稳定，且省一次调用。
    """
    from services.advisor.agents import cost_researcher

    src = inspect.getsource(cost_researcher._collect_one_city)
    assert "prior_value" in src
