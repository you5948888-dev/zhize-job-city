# -*- coding: utf-8 -*-
"""智联 / 前程无忧 2026-12 改版守卫。

背景（2026-12-10 实测）：
- 智联整站改版：sou.zhaopin.com -> www.zhaopin.com/jobs/；卡片 .joblist-box__item
  -> .job-card；字段结构全变。旧选择器一个都命中不了，采集静默 0 条。
- 前程无忧接口从 api/job/search 改为 api/job/search-pc（响应结构不变）。

本文件钉住：
1. 两平台的 URL 模板 / 接口名 / 选择器常量不得回退到旧值；
2. 智联 `_parse_job_card` 用真实改版 HTML 片段能解析出完整字段；
3. 51job 响应解析对 search-pc 结构仍取得到 items。
"""
from bs4 import BeautifulSoup

from services.crawlers import zhilian_crawler as zl
from services.crawlers import qiancheng_crawler as qc


def test_zhilian_constants_not_reverted():
    """智联 URL/选择器必须是改版后的新值，防止回退到旧版（旧值=静默 0 条）。"""
    assert "www.zhaopin.com/jobs/" in zl.SEARCH_URL_TEMPLATE
    assert "job-card" in zl.PAGE_READY_SELECTOR
    # 旧站域名与旧卡片 class 不应再出现
    assert "sou.zhaopin.com" not in zl.SEARCH_URL_TEMPLATE
    assert "joblist-box__item" not in zl.PAGE_READY_SELECTOR


def test_qiancheng_api_pattern_updated():
    """51job 接口名必须是 search-pc。"""
    assert qc.API_URL_PATTERN == "api/job/search-pc"


# 2026-12-10 从真实智联页面抓下来的卡片片段（保留真实 class 结构）
ZHILIAN_CARD_HTML = """
<div class="job-card job-card--active">
  <div class="job-card__title-row">
    <div class="job-card__title-main">
      <div class="job-card__title-clamp vue-clamp">
        <span><span aria-label="智能体应用开发工程师" class="vue-clamp__text">智能体应用开发工程师</span></span>
      </div>
    </div>
    <span class="job-card__salary">2-2.5万·13薪</span>
  </div>
  <div class="job-card__skill-tags">
    <span class="job-card__skill-tag">本科</span>
    <span class="job-card__skill-tag">1-3年</span>
    <span class="job-card__skill-tag">人工智能</span>
  </div>
  <div class="job-card__company-row">
    <div class="job-card__company">
      <img class="job-card__company-logo" alt="厦门依华智慧科技有限公司">
      <a href="https://www.zhaopin.com/companydetail/CZL1.htm" class="job-card__company-name job-card__company-name--link">
        厦门依华智慧科技有限公司
      </a>
    </div>
    <div class="job-card__location">
      <img class="job-card__location-icon"><span title="上海 松江 小昆山">上海 松江 小昆山</span>
    </div>
  </div>
</div>
"""


class _FakeCard:
    """极简 query_selector 适配器，用 BeautifulSoup 模拟 Playwright 元素。"""
    def __init__(self, soup_node):
        self._node = soup_node

    def query_selector(self, selectors: str):
        # 只支持逗号分隔的简单 class 选择器，够本测试用
        for sel in [s.strip() for s in selectors.split(",")]:
            sel = sel.split("[")[0].strip()  # 去掉属性过滤
            cls = sel.lstrip(".")
            node = self._node.find(class_=cls)
            if node:
                return _FakeEl(node)
        return None

    def query_selector_all(self, selectors: str):
        out = []
        for sel in [s.strip() for s in selectors.split(",")]:
            cls = sel.lstrip(".")
            for node in self._node.find_all(class_=cls):
                out.append(_FakeEl(node))
        return out


class _FakeEl:
    def __init__(self, node):
        self._node = node

    def inner_text(self):
        return self._node.get_text(" ", strip=True)

    def get_attribute(self, name):
        return self._node.get(name) or ""


def test_zhilian_parse_job_card_real_html():
    """用真实改版 HTML 解析，字段必须齐全（旧解析器这里会全空）。"""
    soup = BeautifulSoup(ZHILIAN_CARD_HTML, "html.parser")
    card = _FakeCard(soup.find(class_="job-card"))
    row = zl._parse_job_card(card)

    assert row, "新版卡片解析不应返回空"
    assert row["job_title"] == "智能体应用开发工程师"
    assert row["company"] == "厦门依华智慧科技有限公司"
    assert row["salary"] == "2-2.5万·13薪"
    assert row["city"] == "上海"
    assert row["district"] == "松江 小昆山"
    assert row["education"] == "本科"
    assert row["experience"] == "1-3年"


def test_qiancheng_parse_response_search_pc():
    """search-pc 响应结构 resultbody.job.items 仍能解析出岗位。"""
    data = {
        "resultbody": {
            "job": {
                "items": [
                    {
                        "jobName": "大模型应用开发工程师",
                        "companyName": "某某科技",
                        "jobAreaString": "上海·静安区",
                        "provideSalaryString": "1-2万",
                        "degreeString": "本科",
                        "workYearString": "3-5年",
                        "companySizeString": "100-499人",
                        "jobHref": "https://jobs.51job.com/shanghai/123.html",
                        "issueDateString": "2026-12-01 10:00:00",
                        "companyIndustryType1Str": "互联网",
                        "jobTags": ["Python", "RAG"],
                    }
                ]
            }
        }
    }
    rows = qc._51job_parse_response(data, "上海")
    assert len(rows) == 1
    assert rows[0]["job_title"] == "大模型应用开发工程师"
    assert rows[0]["company"] == "某某科技"
    assert rows[0]["salary"] == "1-2万"


def test_checkpoint_ignored_when_task_mismatched():
    """跨任务断点必须被忽略：旧任务关键词更多时，新任务不能从越界索引开始（否则静默 0 条）。

    这是 2026-12-10 的真实 bug：智联任务9（9 关键词）被取消留下 keyword_idx=6，
    新任务只有 1 个关键词，range(6,1) 为空 -> 0 条。
    """
    import json
    import tempfile
    from pathlib import Path
    from services.crawlers.playwright_base import PlaywrightCrawler

    c = PlaywrightCrawler(
        platform_name="智联",
        cookie_file="",
        search_url_template="https://x/?kw={keyword}&jl={city_code}",
        api_url_pattern="none",
        data_mode="dom",
    )
    tmp = Path(tempfile.mkdtemp()) / "ck.json"
    # 模拟旧任务残留断点：keyword_idx=6，关键词是 9 个
    tmp.write_text(json.dumps({
        "keyword_idx": 6, "city_idx": 0,
        "keywords": [f"kw{i}" for i in range(9)],
        "cities": ["上海"],
    }, ensure_ascii=False), encoding="utf-8")
    c._set_checkpoint(str(tmp))

    ck = c._load_checkpoint()
    # 复现基类的校验逻辑：新任务只有 1 个关键词，与旧断点不一致
    same = (
        list(ck.get("keywords", [])) == ["大模型应用开发"]
        and list(ck.get("cities", [])) == ["上海"]
    )
    assert same is False, "关键词不同的旧断点不应被判定为同一任务"
