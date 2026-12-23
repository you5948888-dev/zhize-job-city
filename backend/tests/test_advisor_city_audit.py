# -*- coding: utf-8 -*-
"""城市主数据审计的守卫测试（纯函数，不连库）。

审计要区分四类问题，处理方式完全不同：
脏值要在采集侧拦、未收录城市要补先验、写法不一致要统一、
有先验无岗位只是采集缺口。混为一谈就会给出错误建议。
"""
from services.advisor.data.audit import audit_cities


_KNOWN = {"北京", "上海", "杭州", "郑州", "成都"}


def test_detects_non_city_values():
    """「全国」这类取值不是城市，不能当成「未收录城市」去补先验。"""
    result = audit_cities({"全国": 6, "北京": 10}, known=_KNOWN)

    assert result["non_city"] == {"全国": 6}
    assert result["unlisted"] == {}


def test_detects_unlisted_cities():
    result = audit_cities({"嘉兴": 4, "北京": 10}, known=_KNOWN)

    assert result["unlisted"] == {"嘉兴": 4}
    assert result["non_city"] == {}


def test_detects_inconsistent_spellings():
    """同一城市多种写法会在对比表里撑出两行，必须单独报出来。"""
    result = audit_cities({"杭州": 10, "杭州市": 3, "北京": 5}, known=_KNOWN)

    assert result["inconsistent"] == {"杭州": {"杭州": 10, "杭州市": 3}}
    # 「杭州市」归一后是已收录城市，不该再报未收录
    assert result["unlisted"] == {}


def test_unlisted_counts_are_merged_after_normalize():
    result = audit_cities({"嘉兴": 2, "嘉兴市": 3}, known=_KNOWN)

    assert result["unlisted"] == {"嘉兴": 5}
    assert result["inconsistent"] == {"嘉兴": {"嘉兴": 2, "嘉兴市": 3}}


def test_reports_known_cities_without_jobs():
    result = audit_cities({"北京": 1}, known=_KNOWN)

    assert set(result["empty"]) == {"上海", "杭州", "郑州", "成都"}
    assert result["empty"] == sorted(result["empty"])


def test_handles_empty_input():
    result = audit_cities({}, known=_KNOWN)

    assert result["total"] == 0
    assert result["non_city"] == {}
    assert result["unlisted"] == {}
    assert result["inconsistent"] == {}
    assert set(result["empty"]) == _KNOWN


def test_ignores_blank_city():
    """空城市名既不进脏值也不进未收录——它没有可操作的归属。"""
    result = audit_cities({"": 2, "  ": 1, "北京": 1}, known=_KNOWN)

    assert result["non_city"] == {}
    assert result["unlisted"] == {}
    assert result["total"] == 4
