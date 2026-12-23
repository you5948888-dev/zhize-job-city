# -*- coding: utf-8 -*-
"""BOSS 岗位链接守卫（第 41 轮，差距 #48）。

取证结论：真实库 739 条里 `job_url` 只有 96 条有值（12%），
而缺的 643 条 **全部来自 BOSS 直聘** —— 其他 5 个平台都是 100%。

原因：`_boss_job_to_row()` 只读 `job.get("jobId")`。BOSS 2024+ 的 joblist
接口把自增 ID 换成了加密串 `encryptJobId`，于是 `job_id` 恒为空，
连带 `job_url` 为空、description 也不带链接（空链接不会拼进去）。

影响链：
- RAG 来源卡片无链接可跳（v2.1.5 专门做过「点击定位岗位」）
- 城市择居 `jobdb` 的「链接可追溯」退化成「无原文」，引用升不到 L3
- 导出表里 87% 的行没有原链接

本文件钉住：多候选键都能取到、都取不到时如实返回空串、URL 格式可打开。
"""
import pytest

from services.crawlers.boss_crawler import _boss_job_to_row


def _job(**overrides):
    """最小 BOSS joblist item，只保留断言需要的字段。"""
    base = {
        "jobName": "大模型应用开发工程师",
        "brandName": "某某科技",
        "salaryDesc": "25-40K",
        "jobDegree": "2",
        "jobExperience": "3",
        "skills": ["Python", "RAG"],
        "brandIndustry": "互联网",
        "brandScaleName": "500-999人",
        "areaDistrict": "海淀区",
        "businessDistrict": "上地",
        "welfareList": ["五险一金"],
    }
    base.update(overrides)
    return base


def test_encrypt_job_id_is_preferred():
    """BOSS 2024+ 的加密 ID 要能取到——这是 643 条 job_url 全空的直接原因。"""
    row = _boss_job_to_row(_job(encryptJobId="abc123XYZ"), "北京")
    assert row["job_url"] == "https://www.zhipin.com/job_detail/abc123XYZ.html"


def test_legacy_job_id_still_works():
    """老接口字段要保持兼容，不能为修新的而弄坏旧的。"""
    row = _boss_job_to_row(_job(jobId="98765"), "北京")
    assert row["job_url"] == "https://www.zhipin.com/job_detail/98765.html"


def test_encrypt_id_wins_when_both_present():
    """两个键同时存在时用加密 ID（老 jobId 在新接口里可能只是个占位值）。"""
    row = _boss_job_to_row(_job(encryptJobId="enc999", jobId="123"), "北京")
    assert "enc999" in row["job_url"]
    assert "123" not in row["job_url"]


@pytest.mark.parametrize("missing_key", ["encryptJobId", "jobId"])
def test_empty_string_id_is_skipped(missing_key):
    """空串不能被当成有效 ID（`job.get(...)` 返回 "" 时仍是假值）。"""
    row = _boss_job_to_row(_job(**{missing_key: ""}), "北京")
    assert row["job_url"] == ""


def test_no_id_at_all_yields_empty_url():
    """取不到 ID 时如实返回空串，不能编一个假链接——下游会据此判断「无原文」。"""
    row = _boss_job_to_row(_job(), "北京")
    assert row["job_url"] == ""
    # 没有链接时 description 不该留下尾随空格
    assert row["description"] == row["description"].strip()


def test_description_excludes_url_even_when_available():
    """v2.12 起 description 不再拼链接：`job_url` 已独立落库，重复域名只会稀释 embedding。

    历史：此前这里钉的是「description 要带上链接」（v2.6 为了让人从检索结果看到原文入口）。
    实测库内 `www.zhipin.com` / `detail` 各出现 904 次，全部来自这条拼接，而 `job_url`
    本身有值 —— 所以改为反向断言，别让后来者「顺手」把它拼回去。
    """
    row = _boss_job_to_row(_job(encryptJobId="xyz789"), "北京")
    assert row["job_url"] == "https://www.zhipin.com/job_detail/xyz789.html"
    assert "zhipin.com" not in row["description"]
    assert "http" not in row["description"]


def test_other_fields_unaffected():
    """job_url 的改动不能影响其他字段的解析结果。"""
    row = _boss_job_to_row(_job(encryptJobId="k1"), "杭州")
    assert row["platform"] == "BOSS直聘"
    assert row["job_title"] == "大模型应用开发工程师"
    assert row["company"] == "某某科技"
    assert row["city"] == "杭州"
    assert row["salary"] == "25-40K"
    assert row["education"] == "本科"
    assert row["experience"] == "1-3年"
    assert row["district"] == "海淀区"
