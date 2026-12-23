# -*- coding: utf-8 -*-
"""详情页正文采集守卫（第 40 轮，差距 #46）。

取证结论：库里 6 个平台的 `description` 质量差异极大——

    BOSS直聘  643 条  中位 63 字符   （列表卡片的亮点标签 + job_url）
    前程无忧   28 条  中位 601 字符  （API 的 jobDescribe，完整 JD）
    实习僧     29 条  中位 737 字符  （详情页正文，已有实现）
    智联       20 条  0 字符         （API 拦截失败 → 降级 DOM，卡片无正文）
    猎聘       10 条  0 字符         （详情页一直在访问，正文被丢弃）
    牛客        9 条  4 字符         （同智联）

猎聘这一条是纯浪费：详情页访问成本早就付过，正文取出来只喂了
`extract_skills` 就被扔掉。本文件钉住三件事：

1. 正文提取只取「岗位描述区」，不把技能标签区当正文；
2. 同一次详情页访问里正文和技能都要落，不额外发请求（风控面不变）；
3. 已有 description 不被覆盖——正文是补充，不是覆写。
"""
import pytest

from services.crawlers.liepin_crawler import (
    _LiepinCrawler,
    _extract_detail_text_from_page,
)


class _FakeElement:
    def __init__(self, text):
        self._text = text

    def inner_text(self):
        return self._text


class _FakePage:
    """最小 page 替身：按 selector 字符串直接查出文本，不模拟真实 DOM。"""

    def __init__(self, mapping=None, raise_for=None):
        self._mapping = mapping or {}
        self._raise_for = set(raise_for or ())
        self.url = "https://www.liepin.com/zhaopin/?key=test"
        self.visited = []

    def query_selector(self, selector):
        if selector in self._raise_for:
            raise RuntimeError("selector boom")
        text = self._mapping.get(selector)
        return _FakeElement(text) if text is not None else None

    def query_selector_all(self, selector):
        if selector in self._raise_for:
            raise RuntimeError("selector boom")
        return []

    def goto(self, url, **kwargs):
        self.visited.append(url)

    def evaluate(self, script):
        return ""


def _make_crawler():
    """绕过 __init__（会建目录/读 cookie），只装配测试需要的行为桩。"""
    crawler = _LiepinCrawler.__new__(_LiepinCrawler)
    crawler.platform_name = "猎聘"
    crawler.detail_skill_enabled = True
    crawler._human_sleep = lambda *a, **k: None
    crawler._human_scroll = lambda *a, **k: None
    crawler._random_idle_actions = lambda *a, **k: None
    crawler._detect_risk_page = lambda page: False
    return crawler


# ==================== 正文提取 ====================

def test_extract_detail_text_hits_description_block():
    page = _FakePage({
        ".job-description": "岗位职责：负责大模型应用的后端链路开发，"
                            "包括 RAG 检索、Agent 编排与推理服务的性能优化，"
                            "并承担检索准确率与响应延迟的持续改进。",
    })
    text = _extract_detail_text_from_page(page)
    assert text.startswith("岗位职责")
    assert len(text) > 50


def test_extract_detail_text_picks_longest_block():
    """多个选择器都能命中时，取最长的一块（详情页常有侧栏/推荐位噪声）。"""
    page = _FakePage({
        ".job-detail": "短的一段岗位描述，五十个字符都不到。",
        ".job-qualifications": "任职要求：" + "熟悉 Python、FastAPI、MySQL；" * 5,
    })
    text = _extract_detail_text_from_page(page)
    assert text.startswith("任职要求")


def test_extract_detail_text_falls_back_to_main_when_short():
    """描述区命中但太短（<50）时，退到 main/article 取大块文本。"""
    page = _FakePage({
        ".job-description": "太短",
        "main, article, .content, #content": "这是主内容区的完整岗位描述，" * 4,
    })
    text = _extract_detail_text_from_page(page)
    assert text.startswith("这是主内容区")


def test_extract_detail_text_returns_empty_on_miss():
    """全都取不到时返回空串，不能抛异常——详情页结构会变，崩了会中断整批采集。"""
    assert _extract_detail_text_from_page(_FakePage()) == ""


def test_extract_detail_text_survives_selector_error():
    """单个选择器抛异常只跳过该选择器，其余仍要尝试。"""
    page = _FakePage(
        {".job-require": "岗位要求：" + "扎实的后端工程能力与项目经验。" * 4},
        raise_for={".job-description"},
    )
    text = _extract_detail_text_from_page(page)
    assert text.startswith("岗位要求")


# ==================== 详情页采集：技能 + 正文一起落 ====================

def test_detail_pass_fills_empty_description():
    """技能不足触发详情页访问时，空 description 要被填上正文。"""
    crawler = _make_crawler()
    page = _FakePage({
        ".job-description": "岗位职责：负责 RAG 检索链路与 Agent 工具编排，" * 3,
    })
    rows = [{"job_url": "https://www.liepin.com/job/1.shtml", "skills": "", "description": ""}]

    crawler.extract_detail_skills(page, rows)

    assert rows[0]["description"], "详情页正文必须落到 description"
    assert "RAG" in rows[0]["description"]
    # 同一次访问，不额外 goto
    assert len(page.visited) == 1


def test_detail_pass_does_not_overwrite_existing_description():
    """正文是补充而非覆写：列表页已采到内容时保持原样。"""
    crawler = _make_crawler()
    page = _FakePage({".job-description": "详情页的另一段描述，" * 5})
    original = "列表页已有的岗位亮点与福利说明"
    rows = [{"job_url": "https://www.liepin.com/job/2.shtml", "skills": "", "description": original}]

    crawler.extract_detail_skills(page, rows)

    assert rows[0]["description"] == original


def test_detail_pass_skips_when_skills_sufficient():
    """技能已够 2 条的岗位不进详情页——否则详情页访问量会翻几倍，风控面扩大。"""
    crawler = _make_crawler()
    page = _FakePage({".job-description": "不该被读到" * 10})
    rows = [{
        "job_url": "https://www.liepin.com/job/3.shtml",
        "skills": "Python;FastAPI;MySQL",
        "description": "",
    }]

    crawler.extract_detail_skills(page, rows)

    assert page.visited == []
    assert rows[0]["description"] == ""


def test_detail_pass_respects_run_limit():
    """单次详情页访问数不超过 MAX_DETAIL_PER_RUN（风控熔断的硬上限）。"""
    crawler = _make_crawler()
    page = _FakePage({".job-description": "岗位描述正文，" * 10})
    rows = [
        {"job_url": f"https://www.liepin.com/job/{i}.shtml", "skills": "", "description": ""}
        for i in range(crawler.MAX_DETAIL_PER_RUN + 5)
    ]

    crawler.extract_detail_skills(page, rows)

    assert len(page.visited) == crawler.MAX_DETAIL_PER_RUN
    assert all(r["description"] for r in rows[:crawler.MAX_DETAIL_PER_RUN])
    assert all(r["description"] == "" for r in rows[crawler.MAX_DETAIL_PER_RUN:])


@pytest.mark.parametrize("job_url", ["", "/job/relative.shtml", "not-a-url"])
def test_detail_pass_handles_odd_urls(job_url):
    """空 URL 跳过；相对路径补全域名；非 http 开头的丢弃，均不抛异常。"""
    crawler = _make_crawler()
    page = _FakePage({".job-description": "正文" * 30})
    rows = [{"job_url": job_url, "skills": "", "description": ""}]

    crawler.extract_detail_skills(page, rows)

    if job_url == "/job/relative.shtml":
        assert page.visited == ["https://www.liepin.com/job/relative.shtml"]
    else:
        assert page.visited == []
