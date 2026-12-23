# -*- coding: utf-8 -*-
"""城市名归一化的守卫测试。

背景：合并器（reducer）、报告、前端都用 city 字符串做 key / 精确比较。
只要「杭州」与「杭州市」同时出现在状态里，同一城市就会在对比表里占两行，
其中一行字段为 0 —— 这类问题不报错、串行跑也看不出来，只能用用例锁住。
"""
import inspect

import pytest

from services.advisor.data.cities import is_city_value, is_known, known_cities, normalize
from services.advisor.graph.state import (
    CityCost,
    IncomeResult,
    JobPosting,
    merge_costs,
    merge_incomes,
    merge_jobs,
)


# ==================== 归一化规则 ====================

@pytest.mark.parametrize("raw, expected", [
    ("杭州", "杭州"),
    ("杭州市", "杭州"),
    (" 杭州 市 ", "杭州"),
    ("\u3000杭州市\u3000", "杭州"),   # 全角空格
    ("羊城", "广州"),
    ("鹏城市", "深圳"),
    ("上海", "上海"),
    ("", ""),
    (None, ""),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_normalize_is_idempotent():
    """合并器会在已归一的数据上再归一一次，不幂等就会越跑越歪。"""
    for raw in ("杭州市", "上海", "南京路", "自治区某市", " 北京 "):
        once = normalize(raw)
        assert normalize(once) == once, f"{raw!r} 连续归一结果不一致"


def test_normalize_does_not_guess_by_prefix():
    """「南京路」不该被并进南京：运行时不做前缀猜测，长尾脏值交给审计脚本。"""
    assert normalize("南京路") == "南京路"
    assert normalize("杭州湾") == "杭州湾"


def test_is_known_reflects_prior_table():
    assert is_known("杭州市")
    assert is_known("北京")
    # 未收录 ≠ 不合法：仍可研究，只是成本按「其他」档处理
    assert not is_known("嘉兴")
    assert not is_known("")
    assert "杭州" in known_cities()


# ==================== 模型层构造即归一 ====================

def test_models_normalize_city_on_construction():
    """所有构造点（agent 抽取、搜素解析、库适配）都不该各自记得归一。"""
    assert CityCost(city="杭州市").city == "杭州"
    assert JobPosting(city="深圳市").city == "深圳"
    assert IncomeResult(city="北京市").city == "北京"


# ==================== 合并器：同一城市只能留一行 ====================

def test_merge_costs_collapses_suffix_variant():
    """
    核心守卫：rent / living 两步写成不同城市名时，必须合并成一行。

    退化成两行的后果是前端对比表出现「杭州」「杭州市」两行，
    其中一行租金为 0，可支配收入被算高，且没人会怀疑数据。
    """
    rent_step = [CityCost(city="杭州", rent=3500, rent_estimated=False)]
    living_step = [CityCost(city="杭州市", living=2500, living_estimated=False)]

    merged = merge_costs(rent_step, living_step)

    assert len(merged) == 1
    assert merged[0].city == "杭州"
    assert (merged[0].rent, merged[0].living) == (3500, 2500)


def test_merge_incomes_collapses_suffix_variant():
    merged = merge_incomes(
        [IncomeResult(city="杭州", conservative=1000)],
        [IncomeResult(city="杭州市", conservative=2000)],
    )

    assert len(merged) == 1
    assert (merged[0].city, merged[0].conservative) == ("杭州", 2000)


def test_merge_jobs_replaces_suffix_variant_city():
    """重做拿到「杭州市」的新数据，必须替换掉「杭州」的旧数据，而不是两批并存。"""
    old = [JobPosting(city="杭州", company="A"), JobPosting(city="郑州", company="B")]
    new = [JobPosting(city="杭州市", company="C")]

    merged = merge_jobs(old, new)

    assert [j.company for j in merged if j.city == "杭州"] == ["C"]
    assert [j.company for j in merged if j.city == "郑州"] == ["B"]


def test_reducer_normalizes_data_that_bypasses_validation():
    """
    守卫：LangGraph 反序列化、`model_construct` 都会绕过 validator。

    合并器必须自己再归一一次，否则一条旧格式数据就能撑出第二行。
    """
    bypass = CityCost.model_construct(city="杭州市", rent=3500, living=0)

    merged = merge_costs([bypass], [CityCost(city="杭州", living=2500)])

    assert len(merged) == 1
    assert merged[0].city == "杭州"
    assert (merged[0].rent, merged[0].living) == (3500, 2500)


def test_ensure_costs_normalizes_bypassed_city_and_keeps_fields():
    """ensure_costs 也必须按规范名匹配：绕过校验的「杭州市」不能把已有成本换成空对象。"""
    from services.advisor.agents.cost_researcher import ensure_costs

    bypass = CityCost.model_construct(city="杭州市", rent=3500, rent_estimated=False,
                                      rent_samples=2, rent_url="https://example.com/a")
    out = ensure_costs([bypass], "杭州", "郑州")

    by = {c.city: c for c in out}
    assert set(by) == {"杭州", "郑州"}
    hz = by["杭州"]
    assert hz.rent == 3500, "已有租金不得因城市名写法不同丢失"
    assert hz.rent_estimated is False
    assert hz.rent_samples == 2
    assert hz.rent_url == "https://example.com/a"
    assert by["郑州"].rent == 0 and by["郑州"].rent_estimated is True


# ==================== 入口：router 输出即规范名 ====================

def test_router_normalizes_extracted_cities(monkeypatch):
    """LLM 抽出「杭州市 / 郑州市」时，进入状态的必须是规范名。"""
    from services.advisor.agents import router as router_mod

    monkeypatch.setattr(router_mod, "get_llm_by_type", lambda _kind: object())
    monkeypatch.setattr(
        router_mod,
        "chat_json",
        lambda *a, **k: {
            "intent": "research", "job": "后端开发",
            "city_a": "杭州市", "city_b": "郑州市", "reply": "",
        },
    )

    out = router_mod.route("做后端开发，去杭州市还是郑州市？")

    assert out["intent"] == "research"
    assert (out["city_a"], out["city_b"]) == ("杭州", "郑州")


def test_router_rule_fallback_normalizes_cities(monkeypatch):
    """LLM 不可用时走规则抽取，出口同样要经过归一。"""
    from services.advisor.agents import router as router_mod

    monkeypatch.setattr(router_mod, "get_llm_by_type", lambda _kind: None)
    monkeypatch.setattr(router_mod, "chat_json", lambda *a, **k: None)

    out = router_mod.route("做后端开发，去杭州市还是郑州市")

    assert out["intent"] == "research"
    assert (out["city_a"], out["city_b"]) == ("杭州", "郑州")


# ==================== 岗位库适配：查库与覆盖统计 ====================

def test_jobdb_normalizes_city_before_query():
    """守卫：查库前必须归一，否则「杭州市」查不到库里存的「杭州」。"""
    from services.advisor.tools import jobdb

    assert "normalize(" in inspect.getsource(jobdb.query_jobs)


def test_jobdb_coverage_aggregates_by_canonical_city():
    """守卫：SQL 的 GROUP BY 按原始字符串分组，返回前必须按规范名再聚合。"""
    from services.advisor.tools import jobdb

    assert "normalize(" in inspect.getsource(jobdb.coverage)


def test_jobdb_coverage_excludes_non_city_values():
    """守卫：「全国」这类取值是真实岗位但没有单一城市归属，不能算作一座城市。"""
    from services.advisor.tools import jobdb

    assert "is_city_value(" in inspect.getsource(jobdb.coverage)


def test_is_city_value():
    assert is_city_value("北京")
    assert is_city_value("嘉兴")          # 未收录但真实存在，仍算城市
    assert not is_city_value("全国")
    assert not is_city_value("全国市")     # 归一后仍是「全国」
    assert not is_city_value("不限")
    assert not is_city_value("")
