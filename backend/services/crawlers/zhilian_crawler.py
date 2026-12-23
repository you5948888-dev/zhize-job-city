# -*- coding: utf-8 -*-
"""
智联招聘采集器 - 基于 PlaywrightCrawler 基类 (v1.3 重构, DOM 模式)
  - 数据获取：DOM 解析（智联搜索页 SSR 渲染）
  - 翻页：纯滚动加载
  - 安全验证页检测：基类 _check_cookie_health 已覆盖，特殊验证在 parse_dom 内兜底
业务解析逻辑（_parse_job_card）保留不变。
"""
from pathlib import Path
from typing import List

from services.skill_extractor import extract_skills
from services.crawlers.playwright_base import PlaywrightCrawler
from services.crawlers.human_behavior import human_scroll, human_sleep

from core.logger import get_logger

logger = get_logger("zhilian_crawler")

PLATFORM_NAME = "智联"

CITY_CODES = {
    "全国": "489",
    "北京": "530",
    "上海": "538",
    "杭州": "653",
    "深圳": "765",
    "广州": "763",
    "南京": "635",
    "成都": "801",
    "武汉": "736",
    "西安": "854",
    "苏州": "639",
    "重庆": "551",
}

DEFAULT_KEYWORDS = [
    "大模型应用开发", "AI工程师", "人工智能", "机器学习工程师",
    "NLP工程师", "算法工程师", "Agent开发", "AIGC开发", "Python开发",
]

COOKIE_FILE = Path(__file__).resolve().parent.parent.parent.parent / "data" / "zhilian_cookies.json"

# 搜索 URL：基类自动 URL 编码
# 2026-12 智联整站改版：sou.zhaopin.com 301 到 www.zhaopin.com/jobs/，且改为纯滚动加载（无 p 翻页）
SEARCH_URL_TEMPLATE = "https://www.zhaopin.com/jobs/?jl={city_code}&kw={keyword}"
# 2026-12 新版卡片 class：.job-card（旧的 .joblist-box__item 已彻底不存在）
PAGE_READY_SELECTOR = ".job-card"


def _clean(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


def _parse_job_card(card) -> dict:
    """
    从智联岗位卡片提取数据。
    DOM 结构（2026-12 改版后实测）：
      div.job-card / .job-card--active
        div.job-card__title-row
          div.job-card__title-main  > span.vue-clamp__text  (岗位名)
          span.job-card__salary                              (薪资)
        div.job-card__skill-tags
          span.job-card__skill-tag × N  (学历/经验/行业标签，如「本科」「3-5年」「人工智能」)
        div.job-card__company-row
          div.job-card__company
            a.job-card__company-name  (公司名 + 链接到 companydetail)
          div.job-card__location > span  (城市 区 商圈，如「上海 松江 小昆山」)
    """
    try:
        title_el = card.query_selector(".job-card__title-main, .vue-clamp__text")
        job_title = _clean(title_el.inner_text()) if title_el else ""
        # 标题被 vue-clamp 包裹时，真实文本可能在 aria-label
        if not job_title and title_el:
            job_title = _clean(title_el.get_attribute("aria-label") or "")

        company_el = card.query_selector(".job-card__company-name, .job-card__company")
        company = _clean(company_el.inner_text()) if company_el else ""

        salary_el = card.query_selector(".job-card__salary")
        salary = _clean(salary_el.inner_text()) if salary_el else ""

        # 地点：如「上海 松江 小昆山」-> 城市取第一段
        loc_el = card.query_selector(".job-card__location span, .job-card__location")
        loc_text = _clean(loc_el.inner_text()) if loc_el else ""
        city = ""
        district = ""
        if loc_text:
            parts = loc_text.split()
            city = parts[0] if parts else ""
            district = " ".join(parts[1:]) if len(parts) > 1 else ""

        # 技能标签：混合了学历/经验/行业，按关键词分类
        tag_els = card.query_selector_all(".job-card__skill-tag")
        tag_texts = [_clean(t.inner_text()) for t in tag_els if _clean(t.inner_text())]
        education = ""
        experience = ""
        skill_parts = []
        for t in tag_texts:
            if any(kw in t for kw in ["本科", "硕士", "博士", "大专", "中专", "学历", "高中"]):
                education = t
            elif any(kw in t for kw in ["年", "应届", "经验", "在校"]):
                experience = t
            else:
                skill_parts.append(t)

        job_url = ""
        link_el = card.query_selector("a.job-card__company-name[href]")
        # 岗位详情链接：新版卡片本身可能不挂 jobdetail 直链（点标题 JS 跳转），
        # 有则用，无则留空 —— 不影响采集主流程
        job_link = card.query_selector("a[href*='jobdetail'], a[href*='jobs/']")
        if job_link:
            href = job_link.get_attribute("href") or ""
            if href:
                job_url = href if href.startswith("http") else f"https://www.zhaopin.com{href}"

        if not job_title:
            return {}
        if not company:
            # 未登录态部分卡片隐藏公司名：跳过（与旧逻辑一致）
            return None

        full_text = f"{job_title} {company} {' '.join(skill_parts)}"
        skills = extract_skills(full_text)

        return {
            "platform": PLATFORM_NAME,
            "job_title": job_title,
            "company": company,
            "city": city or "全国",
            "district": district,
            "salary": salary,
            "education": education,
            "experience": experience,
            "skills": skills,
            "description": "",
            "job_url": job_url,
            "publish_date": "",
        }
    except Exception:
        return {}


def _zhilian_parse_dom(page, city_name: str) -> List[dict]:
    """
    基类回调：从智联页面 DOM 解析岗位列表。
    先检测安全验证页，再滚动加载，最后提取卡片。

    注：滚动用 page.evaluate 即可 — 这里是内容加载（不是行为模拟），
    反检测节奏由基类 crawl() 主流程的 human_sleep/human_scroll 负责。
    安全验证改用轮询等待（v1.3 规范：不用 input 阻塞）。
    """
    # 安全验证页检测（智联特有）— 轮询替代 input() 阻塞
    try:
        title = page.title()
        if "Security Verification" in title or "验证" in title:
            print("  ⚠️ 触发安全验证，等待自动恢复（最多 60 秒）...")
            import time
            start = time.time()
            while time.time() - start < 60:
                try:
                    cur_title = page.title()
                    if "Security Verification" not in cur_title and "验证" not in cur_title:
                        print("  ✅ 安全验证已通过")
                        break
                except Exception:
                    break
                time.sleep(2)
            else:
                print("  ⚠️ 安全验证等待超时，继续尝试提取")
    except Exception:
        logger.debug("_zhilian_parse_dom 处忽略异常", exc_info=True)

    # 滚动加载（智联 2026-12 起为纯无限滚动，无翻页按钮，靠滚动触发懒加载）
    # 每滚一次约加载 20 条，滚 5 次约 100 条；target_count 由基类在循环里控制早停
    try:
        for _ in range(5):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2200)
    except Exception:
        logger.debug("_zhilian_parse_dom 处忽略异常", exc_info=True)

    # 提取卡片（新版 class 为 .job-card）
    try:
        cards = page.query_selector_all(".job-card")
    except Exception:
        cards = []

    rows = []
    for card in cards:
        row = _parse_job_card(card)
        if row and row.get("job_title"):
            rows.append(row)
    return rows


def _zhilian_parse_response(json_data: dict, city_name: str) -> List[dict]:
    """解析智联搜索 API JSON 响应"""
    rows = []
    try:
        results = json_data.get("data", {}).get("results", [])
        if not results:
            # 兼容另一种响应结构
            results = json_data.get("results", [])
        for item in results:
            company = item.get("company", {}) or {}
            job_info = item.get("jobType", {}) or {}
            row = {
                "job_title": _clean(item.get("jobName", "") or item.get("name", "")),
                "company": _clean(company.get("name", "")),
                "salary": _clean(item.get("salary", "") or item.get("salaryReal", "")),
                "city": _clean(city_name),
                "experience": _clean(item.get("workingExp", "") or job_info.get("workingExp", "")),
                "education": _clean(item.get("education", "") or job_info.get("education", "")),
                "skills": [],
                "description": _clean(
                    (item.get("jobDesc", "") or "") + " " +
                    (company.get("name", "") or "") + " " +
                    (company.get("size", "") or "") + " " +
                    (company.get("type", "") or "")
                ),
                "job_url": item.get("positionURL", "") or "",
                "district": _clean(item.get("city", {}).get("display", "") if isinstance(item.get("city"), dict) else ""),
                "publish_date": _clean(item.get("updateDate", "")),
            }
            if row["job_title"]:
                rows.append(row)
    except Exception as e:
        print(f"⚠️ 智联 API 响应解析异常: {e}")
    return rows


def _build_crawler(headless: bool = False) -> PlaywrightCrawler:
    """构造智联的 PlaywrightCrawler 实例（2026-12 改版后为纯 DOM 模式）"""
    crawler = PlaywrightCrawler(
        platform_name=PLATFORM_NAME,
        cookie_file=str(COOKIE_FILE),
        search_url_template=SEARCH_URL_TEMPLATE,
        api_url_pattern="search/positions",          # 旧接口已废弃，保留兼容（实际走 DOM）
        parse_response=_zhilian_parse_response,       # API 解析回调（新版无稳定岗位 XHR，仅兜底）
        parse_dom=_zhilian_parse_dom,                 # ★ 主路径：SSR 渲染进 HTML，解析 DOM
        login_url="https://www.zhaopin.com/",         # 智联主页（用户在主页顶部弹窗登录）
        headless=headless,
        page_ready_selector=PAGE_READY_SELECTOR,
        encode_url_params=True,
        data_mode="dom",                              # 2026-12 起岗位数据 SSR in HTML，不再走 API 拦截
    )
    # 智联的登录是**站内弹窗**：URL 不会变成 /login，登录前后 DOM class 也不通用，
    # 所以主判据交给基类的页面文案。实测 2026-12 已登录页有「消息」「我的简历」而**没有「登录/注册」**，
    # 未登录页一定有「登录/注册」。这里补上正向文案「消息」（已登录才出现的 header 元素）。
    crawler.login_text_marks = tuple(crawler.login_text_marks) + ("消息",)
    # cookie 名兜底（未经真机逐个核对，命中不受影响，误命中代价是提前关窗口，故放兜底位）
    crawler.login_cookie_marks = ("zp_login", "login_user", "login_token")
    return crawler


def crawl_zhilian(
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
    智联招聘采集入口（v1.3 迁移到 PlaywrightCrawler 基类, DOM 模式）。
    """
    crawler = _build_crawler(headless=headless)
    if task_id is not None:
        crawler._set_checkpoint("data/checkpoint_zhilian.json")

    if login_only:
        crawler.login_only()
        return []

    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if cities is None:
        cities = ["北京", "上海", "杭州", "深圳"]

    cities_dict = {c: CITY_CODES.get(c, "489") for c in cities}

    return crawler.crawl(
        keywords=keywords,
        cities=cities_dict,
        target_count=target_count,
        cancel_event=cancel_event,
        task_id=task_id,
        page_interval=page_interval,
        max_pages=pages_per_keyword_city,
    )

