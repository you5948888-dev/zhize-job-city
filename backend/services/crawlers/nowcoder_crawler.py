# -*- coding: utf-8 -*-
"""
牛客采集器 - 基于 PlaywrightCrawler 基类 (v2.0 重构, DOM 模式)
  - 数据获取：DOM 解析（牛客搜索页 SSR 渲染）
  - 翻页：滚动加载 + API 拦截双模式
  - 无需登录
v2.0 修复：根据真实 DOM 结构重写 _parse_job_card（job-info-item 拆分解析）
"""
from pathlib import Path
from typing import List

from services.skill_extractor import extract_skills
from services.crawlers.playwright_base import PlaywrightCrawler

from core.logger import get_logger

logger = get_logger("nowcoder_crawler")

PLATFORM_NAME = "牛客"

CITY_CODES = {
    "全国": "",
    "北京": "北京",
    "上海": "上海",
    "杭州": "杭州",
    "深圳": "深圳",
    "广州": "广州",
    "南京": "南京",
    "成都": "成都",
    "武汉": "武汉",
    "西安": "西安",
    "苏州": "苏州",
    "重庆": "重庆",
}

# 已知城市名集合（用于从 job-info-item 中识别城市字段）
KNOWN_CITIES = set(CITY_CODES.keys()) | {"全国"}

# 学历关键词
EDUCATION_KEYWORDS = ["本科", "硕士", "博士", "大专", "学历", "不限"]

# 经验关键词（包含 届/年/天/周/月 等）
EXPERIENCE_KEYWORDS = ["届", "年", "天/周", "个月", "经验", "应届"]

DEFAULT_KEYWORDS = [
    "大模型", "AI", "人工智能", "机器学习", "深度学习",
    "NLP", "算法工程师", "Agent", "AIGC", "Python",
]

COOKIE_FILE = Path(__file__).resolve().parent.parent.parent.parent / "data" / "nowcoder_cookies.json"

# 搜索 URL：城市参数用城市名
SEARCH_URL_TEMPLATE = "https://www.nowcoder.com/search?query={keyword}&type=job&city={city_code}"
PAGE_READY_SELECTOR = ".job-card-item, .job-card, .job-list-item, .nc-job-list, .search-job-list"


def _clean(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


def _parse_job_info_items(info_text: str) -> dict:
    """
    拆分 .job-info-item 的管道分隔文本，提取城市/学历/经验/标签。
    牛客真实结构：单个 .job-info-item 里用 | 分隔所有字段，如：
      "兼顾学业 | HR刚处理简历 | 上海 | 2027届 | 硕士"
      "暑假可投 | HR今日在线 | 北京 | 4天/周 | 最少2个月 | 本科"
    """
    if not info_text:
        return {"city": "", "education": "", "experience": "", "tags": []}

    parts = [p.strip() for p in info_text.split("|") if p.strip()]
    city = ""
    education = ""
    experience_parts = []
    tags = []

    for p in parts:
        # 城市检测
        if p in KNOWN_CITIES:
            city = p
            continue
        # 学历检测
        if any(kw in p for kw in EDUCATION_KEYWORDS):
            education = p
            continue
        # 经验检测（届/年/天/周/月）
        if any(kw in p for kw in EXPERIENCE_KEYWORDS):
            experience_parts.append(p)
            continue
        # 其余为标签
        tags.append(p)

    experience = " | ".join(experience_parts) if experience_parts else ""
    return {"city": city, "education": education, "experience": experience, "tags": tags}


def _parse_job_card(card) -> dict:
    """从一个岗位卡片 DOM 元素提取数据（v2.0 基于真实 DOM 重写）"""
    try:
        # 1. 岗位名（.job-name）
        title_el = card.query_selector(".job-name")
        job_title = _clean(title_el.inner_text()) if title_el else ""
        if not job_title:
            # 兜底
            title_el = card.query_selector("h3 a, .job-title, .recruit-job-title")
            job_title = _clean(title_el.inner_text()) if title_el else ""

        # 2. 公司名（.company-name）
        company_el = card.query_selector(".company-name")
        company = _clean(company_el.inner_text()) if company_el else ""
        if not company:
            company_el = card.query_selector(
                ".nc-job-card-company, .job-card-company, "
                ".company-info .company-name, .recruit-company-name"
            )
            company = _clean(company_el.inner_text()) if company_el else ""

        # 3. 薪资（.job-salary）
        salary_el = card.query_selector(".job-salary")
        salary = _clean(salary_el.inner_text()) if salary_el else ""

        # 4. ★ 岗位信息（.job-info-item 管道分隔）—— 城市/学历/经验/标签全在这里
        info_el = card.query_selector(".job-info-item")
        info_text = _clean(info_el.inner_text()) if info_el else ""
        info = _parse_job_info_items(info_text)

        # 5. 公司信息（.company-info-item）—— 行业/规模/标签
        cinfo_el = card.query_selector(".company-info-item")
        company_info = _clean(cinfo_el.inner_text()) if cinfo_el else ""

        # 6. 详情链接
        link_el = card.query_selector("a[href*='/jobs/detail/'], a[href*='/job/']")
        job_url = ""
        if link_el:
            href = link_el.get_attribute("href") or ""
            if href:
                job_url = href if href.startswith("http") else f"https://www.nowcoder.com{href}"

        # 7. 技能提取：用完整卡片文本（标题 + 公司 + 岗位信息 + 公司信息）
        full_text = f"{job_title} {company} {info_text} {company_info}"
        skills = extract_skills(full_text)

        if not job_title:
            return {}

        return {
            "platform": PLATFORM_NAME,
            "job_title": job_title,
            "company": company,
            "city": info["city"] or "全国",
            "district": "",
            "salary": salary,
            "education": info["education"],
            "experience": info["experience"],
            "skills": skills,
            "description": company_info or "",
            "job_url": job_url,
            "publish_date": "",
        }
    except Exception:
        return {}


def _nowcoder_parse_dom(page, city_name: str) -> List[dict]:
    """基类回调：从牛客页面 DOM 解析岗位列表"""
    # 滚动加载更多（内容加载，反检测节奏由基类 crawl() 主流程负责）
    try:
        for _ in range(3):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2000)
    except Exception:
        logger.debug("_nowcoder_parse_dom 处忽略异常", exc_info=True)

    try:
        # 优先匹配真实 DOM 结构 .job-card-item（牛客2025+版本）
        cards = page.query_selector_all(".job-card-item")
        if not cards:
            cards = page.query_selector_all(
                ".job-card-item, .job-card, .nc-job-card, "
                ".recruit-list li, [class*='job-card']"
            )
    except Exception:
        cards = []

    rows = []
    for card in cards:
        row = _parse_job_card(card)
        if row and row.get("job_title"):
            rows.append(row)
    return rows


def _nowcoder_parse_response(json_data: dict, city_name: str) -> List[dict]:
    """解析牛客搜索 API JSON 响应（v2.0 技能提取增强）"""
    rows = []
    try:
        # 牛客 API 响应结构兼容多种格式
        job_list = json_data.get("data", {}).get("jobList", [])
        if not job_list:
            job_list = json_data.get("data", {}).get("list", [])
        if not job_list:
            job_list = json_data.get("jobList", [])

        for item in job_list:
            company = item.get("company", {}) or {}
            job_title = _clean(item.get("jobName", "") or item.get("name", "") or item.get("title", ""))
            company_name = _clean(
                company.get("name", "") or
                item.get("companyName", "") or
                item.get("companyShortName", "") or
                ""
            )
            salary = _clean(item.get("salary", "") or item.get("salaryStr", ""))
            experience = _clean(item.get("workYear", "") or item.get("experience", ""))
            education = _clean(item.get("education", "") or item.get("degree", ""))
            job_desc = _clean(str(item.get("jobDesc", "") or ""))
            industry = _clean(str(company.get("industryName", "") or ""))
            scale = _clean(str(company.get("scaleName", "") or ""))

            # ★ 技能提取：用完整上下文（标题 + 公司 + 描述 + 行业 + 规模）
            full_text = f"{job_title} {company_name} {job_desc} {industry} {scale} {experience} {education}"
            skills = extract_skills(full_text)

            row = {
                "job_title": job_title,
                "company": company_name,
                "salary": salary,
                "city": _clean(city_name),
                "experience": experience,
                "education": education,
                "skills": skills,
                "description": f"{job_desc} {company_name} {industry} {scale}".strip(),
                "job_url": item.get("url", "") or item.get("jobUrl", "") or "",
                "district": "",
                "publish_date": _clean(item.get("publishTime", "") or item.get("createTime", "")),
            }
            if row["job_title"]:
                rows.append(row)
    except Exception as e:
        print(f"⚠️ 牛客 API 响应解析异常: {e}")
    return rows


def _build_crawler(headless: bool = False) -> PlaywrightCrawler:
    """构造牛客的 PlaywrightCrawler 实例（API 模式 + DOM 兜底）"""
    return PlaywrightCrawler(
        platform_name=PLATFORM_NAME,
        cookie_file=str(COOKIE_FILE),
        search_url_template=SEARCH_URL_TEMPLATE,
        api_url_pattern="search/job",                 # 拦截牛客搜索 XHR
        parse_response=_nowcoder_parse_response,      # API 解析回调
        parse_dom=_nowcoder_parse_dom,                # 保留 DOM 兜底
        headless=headless,
        page_ready_selector=PAGE_READY_SELECTOR,
        login_url="https://www.nowcoder.com/login",   # 预热登录页
        encode_url_params=True,
        data_mode="api",
    )


def crawl_nowcoder(
    keywords: List[str] = None,
    cities: List[str] = None,
    target_count: int = 100,
    cancel_event=None,
    task_id: int = None,
    page_interval: float = 3.0,
    pages_per_keyword_city: int = 3,
    headless: bool = False,
    login_only: bool = False,
    **kwargs,
) -> List[dict]:
    """
    牛客采集入口（v1.3 迁移到 PlaywrightCrawler 基类, DOM 模式）。
    """
    crawler = _build_crawler(headless=headless)
    if task_id is not None:
        crawler._set_checkpoint("data/checkpoint_nowcoder.json")

    if login_only:
        crawler.login_only()
        return []

    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if cities is None:
        cities = ["北京", "上海", "杭州", "深圳"]

    cities_dict = {c: CITY_CODES.get(c, c) for c in cities}

    return crawler.crawl(
        keywords=keywords,
        cities=cities_dict,
        target_count=target_count,
        cancel_event=cancel_event,
        task_id=task_id,
        page_interval=page_interval,
        max_pages=pages_per_keyword_city,
    )

