# -*- coding: utf-8 -*-
"""
薪资解析的守卫测试。

历史事故：正则写成 `万\\s*/?\\s*年?`，"年"是可选的，
导致「1-2万」（招聘里几乎都是月薪）被当年薪 ÷12，得到 833/1666 元/月 —— 量级错误。

真实数据里还有「7千-1.4万」这种混合单位，单值兜底会把右半截单独抓出来，丢掉左半截。
"""
import pytest

from services.salary_parser import parse_salary


@pytest.mark.parametrize(
    "raw, expected",
    [
        # 月薪·万（本次事故的主角）
        ("1-2万", (10000, 20000, "月")),
        ("1.5-2.3万", (15000, 23000, "月")),
        ("1.3-2万", (13000, 20000, "月")),
        ("2.5-5万16薪", (25000, 50000, "月")),
        ("3-5万", (30000, 50000, "月")),
        # 混合单位（真实数据里存在）
        ("7千-1.4万", (7000, 14000, "月")),
        ("9千-1.4万", (9000, 14000, "月")),
        ("9千-1.3万", (9000, 13000, "月")),
        # 单值
        ("1.5万", (15000, 15000, "月")),
        # 年薪（必须有明确"年"标识才折算）
        ("15-25万/年", (12500, 20833.3, "年")),
        ("年薪30-50万", (25000, 41666.7, "年")),
        ("每年20-30万", (16666.7, 25000, "年")),
        # 千（K）
        ("4-8K/月", (4000, 8000, "月")),
        ("15K-25K", (15000, 25000, "月")),
        # 日薪（按 21.75 天折算月薪）
        ("200-300元/天", (4350, 6525, "天")),
        # 无法解析
        ("面议", (None, None, None)),
        ("", (None, None, None)),
    ],
)
def test_parse_salary_formats(raw, expected):
    mn, mx, unit, _months = parse_salary(raw)
    exp_mn, exp_mx, exp_unit = expected
    if exp_mn is None:
        assert mn is None and mx is None
    else:
        assert mn == pytest.approx(exp_mn, rel=1e-3), f"{raw}: min {mn} != {exp_mn}"
        assert mx == pytest.approx(exp_mx, rel=1e-3), f"{raw}: max {mx} != {exp_mx}"
    assert unit == exp_unit, f"{raw}: unit {unit} != {exp_unit}"


def test_wan_is_monthly_unless_annual_marker_present():
    """核心判据：「万」默认按月薪，只有出现 年薪/每年//年 才折算。"""
    assert parse_salary("1-2万")[2] == "月"
    assert parse_salary("1-2万/年")[2] == "年"
    assert parse_salary("年薪 20-30 万")[2] == "年"


def test_audit_classify_flags_inconsistent_rows():
    """审计的分类规则本身要有守卫 —— 它一旦失灵会报「全部一致」，比不审计更糟。

    「原文 → 结构化值」的比对是唯一能发现解析错误的入口：库里字段一旦错，
    下游所有分位/月等效/报告都在算假数字，且全程不报错。
    """
    from types import SimpleNamespace

    from scripts.audit_salary_parse import classify

    def row(lo, hi, unit, months):
        return SimpleNamespace(salary_min=lo, salary_max=hi,
                               salary_unit=unit, salary_months=months)

    # 完全一致
    assert classify(row(9000, 18000, "月", 13), (9000.0, 18000.0, "月", 13)) == []
    # 0.5% 偏差是取整噪声，不算问题
    assert classify(row(9000, 18000, "月", 13), (8955.0, 18000.0, "月", 13)) == ["drift"]
    # 解析出数值但库里是空
    assert classify(row(None, None, None, None), (9000.0, 18000.0, "月", 13)) == ["stored_null"]
    # 数值偏差 > 1%
    assert classify(row(15000, 23000, "月", 12), (8000.0, 16000.0, "月", 12))[0] == "value_mismatch"
    # 单位错（日薪被当月薪，月等效差 21.75 倍）
    assert "unit_mismatch" in classify(row(300, 400, "月", 12), (300.0, 400.0, "天", 12))
    # 原文写了 N薪、库里还是 12
    assert "months_marker_missed" in classify(row(20000, 30000, "月", 12), (20000.0, 30000.0, "月", 15))
    # 面议：原文无数字，解析不出是正确的，不算问题
    assert classify(row(None, None, None, 12), (None, None, None, 12)) == []


@pytest.mark.parametrize(
    "raw, months",
    [
        ("30-50K", 12),            # 没写 N薪 就是 12，不能当成 0
        ("30-50K·13薪", 13),
        ("13-26K·20薪", 20),
        ("60-80K·24薪", 24),
        ("200-300元/天", 12),
        # 越界回 12：原文里的岗位数、绩效比例都可能被「N薪」正则误吃，
        # 一次误吃就把统计凭空放大十几倍
        ("20-30K·60薪", 12),
        # 年薪口径固定 12：年包已是全年实发，再乘 N/12 是重复计算
        ("30-50万/年·13薪", 12),
        ("面议", 12),
    ],
)
def test_salary_months_extraction(raw, months):
    """「N薪」必须一起解析出来。

    不解析、不落库，13 薪岗位就被按 12 薪参与统计，年包低估 8.3%；
    实测库内 25.4% 的岗位原文带 N薪，这不是舍入误差，是系统性偏低。
    """
    assert parse_salary(raw)[3] == months
