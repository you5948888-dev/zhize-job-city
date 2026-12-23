# -*- coding: utf-8 -*-
"""城市择居 · 计算与引用可信度守卫（第 95 轮整表走查）。

三处都是「看起来验过了、其实结论被抬高」的静默错判：
- 数值变体用裸子串匹配，`8000` 命中在 `18000` / `8k` 命中在 `18k` 里；
- `Whitelist.resolve(company=...)` 调用不存在的 `_first_url_with`，公司反查直接抛错；
- `confidence.evaluate` 缺失维度被权重归一化吃掉，只给一项满分就评「强」。
"""
from __future__ import annotations

from services.advisor import confidence
from services.advisor.contract import ConfidenceLevel
from services.advisor.provenance import Whitelist, pair_in_source, value_in_source


def test_value_verification_requires_digit_boundary():
    assert value_in_source(8000, "薪资 18000 元") is False
    assert pair_in_source(7000, 8000, "薪资 17000-18000") is False
    assert value_in_source(8000, "月薪 18k") is False
    assert value_in_source(8, "月薪 8k") is False
    assert value_in_source(30, "年薪 30万") is False
    # 合法写法不受影响
    assert value_in_source(8000, "月薪 8000 元") is True
    assert value_in_source(8000, "月薪 8k") is True
    assert pair_in_source(7000, 8000, "7-8k") is True
    assert pair_in_source(7000, 8000, "7,000-8,000") is True


def test_whitelist_company_rebind_returns_recorded_url():
    wl = Whitelist()
    wl.record([
        {"url": "https://a.com/1", "title": "字节跳动招聘", "snippet": "后端 15-25K"},
        {"url": "https://b.com/2", "title": "其他公司", "snippet": "产品 10-15K"},
    ])
    url, note = wl.resolve("https://fake.com/9", "字节跳动有限公司")
    assert url == "https://a.com/1"
    assert note == "unbound:url_rebound_by_company"
    assert wl.resolve("https://fake.com/9", "完全不存在的公司名") == ("", "unbound:company_core_not_found")
    assert wl.resolve("https://a.com/1", "字节跳动有限公司") == ("https://a.com/1", "")


def test_confidence_missing_dimensions_count_as_zero():
    c = confidence.evaluate({"salary": 1.0})
    assert c.scores == {"salary": 1.0, "rent": 0.0, "living": 0.0}
    assert c.level == ConfidenceLevel.WEAK
    assert c.weakest == "rent"

    partial = confidence.evaluate({"salary": 0.95, "living": 0.95})
    assert partial.scores["rent"] == 0.0
    assert partial.level == ConfidenceLevel.WEAK

    # 三维齐全时口径不变
    full = confidence.evaluate({"salary": 1.0, "rent": 0.95, "living": 0.95})
    assert full.level == ConfidenceLevel.STRONG
