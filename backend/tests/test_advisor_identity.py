# -*- coding: utf-8 -*-
"""用工身份口径的守卫测试（S4）。

背景（实测，同城同族隔离）：社招 vs 校招的薪资差**方向按城市翻转** ——
北京校招比社招高 22.6%，郑州低 32.0%。混算不是「偏一档」，而是单城 25% 以上的误差，
两城对比时比的甚至是「岗位结构」而不是「同一个人」。

所以这层要守住三件事：识别准确、透传不断、报告如实披露。
"""
import pytest

from services.advisor.identity import (
    DEFAULT_IDENTITY,
    IDENTITIES,
    detect_identity,
    identity_label,
    identity_note,
)


@pytest.mark.parametrize("question,expected", [
    ("应届生做后端开发，去杭州还是郑州", "校招"),
    ("2027届毕业生去北京还是上海做算法", "校招"),
    ("在校生实习，去深圳还是广州", "实习"),
    ("找个实习岗位，杭州 vs 成都", "实习"),
    ("秋招拿到的 offer 该选上海还是北京", "校招"),
    ("做后端开发 3 年了，去杭州还是郑州", "社招"),
    ("", "社招"),
])
def test_detect_identity(question, expected):
    assert detect_identity(question) == expected


def test_intern_wins_over_campus():
    """「实习转正」问的是实习期收入：实习中位 5500，与校招不是一个口径。"""
    assert detect_identity("应届生实习期间薪资够不够，去北京还是上海") == "实习"


def test_default_identity_is_social():
    assert DEFAULT_IDENTITY == "社招"
    assert set(IDENTITIES) == {"社招", "校招", "实习"}


def test_identity_label_falls_back():
    assert identity_label("校招") == "校招"
    assert identity_label("外包") == DEFAULT_IDENTITY, "不支持的身份必须回落而不是原样透传"
    assert identity_label(None) == DEFAULT_IDENTITY


def test_identity_note_declares_scope():
    assert "社招" in identity_note("社招")
    assert "校招" in identity_note("校招")
    assert "实习" in identity_note("实习")
    assert identity_note("") == ""


def test_types_for_single_identity_vs_default():
    """传身份 → 单值；不传 → env 名单（保持旧行为，不静默改变默认口径）。"""
    from services.advisor.tools import jobdb

    assert jobdb.types_for("校招") == ("校招",)
    assert jobdb.types_for("实习") == ("实习",)
    assert jobdb.types_for(None) == jobdb._TYPES
    assert jobdb.types_for("") == jobdb._TYPES


def test_from_db_passes_identity_to_query(monkeypatch):
    """展示样本必须与分位同口径，否则表格是社招、分位是混算。"""
    from services.advisor.agents import job_researcher
    from services.advisor.tools import jobdb

    seen = {}

    def fake_query(job, city, limit=5, job_type=None):
        seen["job_type"] = job_type
        return []

    monkeypatch.setattr(jobdb, "query_jobs", fake_query)

    job_researcher._from_db("后端开发", "杭州", "校招")

    assert seen["job_type"] == "校招"


def test_caliber_section_declares_identity():
    """第 2 段必须写明口径：读者看完结论才被告知「这是社招」，对应届生就是误导。"""
    from services.advisor.report_sections import section_caliber

    campus = section_caliber({"identity": "校招"}, [])
    social = section_caliber({"identity": "社招"}, [])

    assert "校招" in campus
    assert "社招" in social
    assert "用工身份" in campus


def test_summary_payload_carries_identity():
    """摘要卡是第一屏：口径标签必须随 summary 下发，不能等读者滚到报告第 2 段。"""
    from services.advisor.report_sections import build_summary

    out = build_summary(
        state={"job": "后端开发", "city_a": "杭州", "city_b": "郑州", "identity": "校招"},
        runs=[], conf_rows=[], level=None, prob=None, flip_text="", headline=[],
    )

    assert out["identity"] == "校招"


def test_caliber_section_without_identity_omits_line():
    """老报告/手工构造的 state 没有 identity 时不能崩，只是少一行。"""
    from services.advisor.report_sections import section_caliber

    text = section_caliber({}, [])

    assert "## 2 口径与假设" in text
    assert "用工身份" not in text
