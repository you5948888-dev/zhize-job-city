# -*- coding: utf-8 -*-
"""
前程无忧 (51job) 采集器 - 基于 PlaywrightCrawler 基类 (v1.3 重构)
  - 数据获取：拦截 we.51job.com/pc/search 发出的 api/job/search 响应
  - 翻页：点击 button.btn-next / .el-pagination
  - Cookie 持久化 / 登录等待 / stealth / 断点续爬：由基类统一处理
业务解析逻辑（_51job_item_to_row 等）保留不变。
"""
from pathlib import Path
from typing import List

from services.skill_extractor import extract_skills
from services.crawlers.playwright_base import PlaywrightCrawler

PLATFORM_NAME = "前程无忧"

# 51job 城市代码 (来自 Auto-JobHunter 项目)
CITY_CODES = {
    "全国": "000000",
    "北京": "010000",
    "上海": "020000",
    "广州": "030200",
    "深圳": "040000",
    "杭州": "080200",
    "成都": "090200",
    "南京": "070200",
    "武汉": "180200",
    "西安": "200200",
    "苏州": "070300",
    "重庆": "060000",
}

DEFAULT_KEYWORDS = [
    "大模型应用开发", "AI应用开发", "Agent开发", "智能体开发",
    "大模型工程师", "AI工程师", "算法工程师", "机器学习工程师",
    "NLP工程师", "RAG开发", "LangChain开发", "LLM应用开发", "AIGC开发",
    "Python开发",
]

COOKIE_FILE = Path(__file__).resolve().parent.parent.parent.parent / "data" / "51job_cookies.json"

# 搜索 URL 模板：基类会自动对 {keyword}/{city_code} 做 URL 编码
SEARCH_URL_TEMPLATE = "https://we.51job.com/pc/search?keyword={keyword}&jobArea={city_code}"
# 2026-12 接口变更：le search 接口由 api/job/search 改为 api/job/search-pc
# 响应结构不变（resultbody.job.items），字段与解析器完全兼容 —— 2026-12-10 实测 20 条/页
API_URL_PATTERN = "api/job/search-pc"
# 51job 翻页按钮选择器（与原实现 page.evaluate 中一致）
NEXT_PAGE_SELECTOR = "button.btn-next, li.next, .el-pagination button:last-child"
# 页面就绪信号
PAGE_READY_SELECTOR = ".joblist-item, .btn-next, .el-pagination"


def _clean(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


def _build_skills(item: dict, job_title: str, job_tags: list = None) -> str:
    """从 jobName + jobTags + industry 提取技能"""
    parts = [job_title]
    tags = job_tags if job_tags is not None else (item.get("jobTags") or [])
    if isinstance(tags, list):
        parts.extend([str(t) for t in tags if t])
    industry = item.get("companyIndustryType1Str", "")
    if industry:
        parts.append(str(industry))
    full_text = " ".join(parts)
    return extract_skills(full_text)


def _51job_item_to_row(item: dict, city_name: str) -> dict:
    """将 51job API 返回的一条岗位转为统一格式"""
    job_title = _clean(item.get("jobName", ""))
    company = _clean(item.get("companyName", ""))
    city = _clean(item.get("jobAreaString", "")) or city_name

    # 薪资降级处理：空值填充"面议"
    salary = _clean(item.get("provideSalaryString", ""))
    if not salary:
        salary = "面议"  # ← 新增降级

    education = _clean(item.get("degreeString", ""))
    experience = _clean(item.get("workYearString", ""))
    company_size = _clean(item.get("companySizeString", ""))

    job_href = item.get("jobHref", "") or ""
    job_url = job_href if job_href.startswith("http") else (
        f"https://we.51job.com{job_href}" if job_href else ""
    )

    publish_date = ""
    issue_date = item.get("issueDateString", "")
    if issue_date:
        publish_date = str(issue_date).split(" ")[0]

    # 技能标签降级处理：jobTags 为空时，从 jobHighlight 提取
    job_tags = item.get("jobTags") or []
    if not job_tags:
        # jobTags 为空时，尝试从 jobHighlight 或 keyword 提取
        job_tags = item.get("jobHighlight", "").split(",") if item.get("jobHighlight") else []

    # 描述：行业 + 福利 + JD
    welfare = job_tags
    welfare_text = ";".join([_clean(t) for t in welfare]) if isinstance(welfare, list) else _clean(welfare)
    desc_parts = [
        _clean(item.get("companyIndustryType1Str", "")),
        welfare_text,
        _clean(item.get("jobDescribe", "")),
    ]
    description = " ".join([x for x in desc_parts if x])

    skills = _build_skills(item, job_title, job_tags)

    return {
        "platform": PLATFORM_NAME,
        "job_title": job_title,
        "company": company,
        "city": city,
        "district": "",
        "salary": salary,
        "education": education,
        "experience": experience,
        "skills": skills,
        "description": description,
        "job_url": job_url,
        "publish_date": publish_date,
        "company_size": company_size,
    }


def _is_valid_row(row: dict) -> bool:
    """过滤无效数据"""
    if not row.get("job_title"):
        return False
    if not row.get("company"):
        return False
    return True


def _51job_parse_response(data, city_name: str) -> List[dict]:
    """
    基类回调：解析单个拦截到的 api/job/search 响应 -> 行列表。
    响应结构：data.resultbody.job.items
    """
    rows = []
    try:
        items = (
            data.get("resultbody", {})
            .get("job", {})
            .get("items", [])
        )
    except Exception:
        items = []

    for item in items:
        row = _51job_item_to_row(item, city_name)
        if _is_valid_row(row):
            rows.append(row)
    return rows


def _build_crawler(headless: bool = False) -> PlaywrightCrawler:
    """构造 51job 的 PlaywrightCrawler 实例"""
    crawler = PlaywrightCrawler(
        platform_name=PLATFORM_NAME,
        cookie_file=str(COOKIE_FILE),
        search_url_template=SEARCH_URL_TEMPLATE,
        api_url_pattern=API_URL_PATTERN,
        parse_response=_51job_parse_response,
        # 登录页用首页而非 /pc/login：实测已登录时 /pc/login 是空白页（body 为空，
        # 读不到任何文案 → 预热登录会误报失败）；首页已登录会显示「Hi，<用户名>」「在线简历」。
        login_url="https://www.51job.com/",
        headless=headless,
        next_page_selector=NEXT_PAGE_SELECTOR,
        page_ready_selector=PAGE_READY_SELECTOR,
        encode_url_params=True,
    )
    # 实测 2026-12 已登录页 header 显示「在线简历」「<用户名>」，而**没有「登录/注册」**；
    # 未登录页一定有「登录/注册」。基类正向文案（退出登录/我的简历）在 51job 新页面上不出现，
    # 会导致预热登录误报失败 —— 补上 51job 特有的已登录文案「在线简历」。
    crawler.login_text_marks = tuple(crawler.login_text_marks) + ("在线简历",)
    return crawler


def crawl_51job(
    keywords: List[str] = None,
    cities: List[str] = None,
    target_count: int = 100,
    cancel_event=None,
    task_id: int = None,
    page_interval: float = 3.0,
    pages_per_keyword_city: int = 5,
    headless: bool = False,
    login_only: bool = False,
    **kwargs,
) -> List[dict]:
    """
    51job 采集入口函数（v1.3 迁移到 PlaywrightCrawler 基类）。

    Args:
        keywords: 搜索关键词列表
        cities: 城市名称列表（内部用 CITY_CODES 转编码）
        target_count: 目标采集数量
        cancel_event: 取消事件 (threading.Event)
        task_id: 任务ID（用于日志 + 断点文件名）
        page_interval: 翻页间隔秒数
        pages_per_keyword_city: 每个关键词+城市组合采集页数
        headless: 是否无头模式（默认 False，方便首次手动登录）
        login_only: 仅登录不采集（首次配置用）

    Returns:
        岗位数据列表
    """
    crawler = _build_crawler(headless=headless)
    if task_id is not None:
        crawler._set_checkpoint("data/checkpoint_51job.json")

    if login_only:
        crawler.login_only()
        return []

    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if cities is None:
        cities = ["北京", "上海", "杭州", "深圳"]

    # 入参是城市名列表，转为 {城市名: 编码} 供基类使用
    cities_dict = {c: CITY_CODES.get(c, "000000") for c in cities}

    return crawler.crawl(
        keywords=keywords,
        cities=cities_dict,
        target_count=target_count,
        cancel_event=cancel_event,
        task_id=task_id,
        page_interval=page_interval,
        max_pages=pages_per_keyword_city,
    )

