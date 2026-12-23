# -*- coding: utf-8 -*-
"""
猎聘采集器 - 基于 PlaywrightCrawler 基类 (v1.3 重构, DOM 模式)
  - 数据获取：DOM 解析
  - 翻页：纯滚动加载
  - 强制登录：基类 _check_cookie_health + _wait_for_login 已覆盖
  - 详情页技能提取：v2.1 新增，从详情页 DOM 提取岗位要求文本
业务解析逻辑（_parse_job_card）保留不变。
"""
from pathlib import Path
from typing import List

from services.skill_extractor import extract_skills
from services.crawlers.playwright_base import PlaywrightCrawler

from core.logger import get_logger

logger = get_logger("liepin_crawler")

PLATFORM_NAME = "猎聘"

CITY_CODES = {
    "全国": "",
    "北京": "010",
    "上海": "020",
    "杭州": "070020",
    "深圳": "050090",
    "广州": "050020",
    "南京": "070070",
    "成都": "280020",
    "武汉": "170020",
    "西安": "270020",
}

DEFAULT_KEYWORDS = [
    "大模型应用开发", "AI应用开发", "Agent开发", "智能体开发",
    "大模型工程师", "AI工程师", "算法工程师", "机器学习工程师",
    "NLP工程师", "RAG开发", "LangChain开发", "LLM应用开发",
]

COOKIE_FILE = Path(__file__).resolve().parent.parent.parent.parent / "data" / "liepin_cookies.json"

SEARCH_URL_TEMPLATE = "https://www.liepin.com/zhaopin/?key={keyword}&dq={city_code}"
PAGE_READY_SELECTOR = ".job-card-pc-container, [data-tlg-elem-id*='job_listcard']"


def _clean(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


def _parse_job_card(card) -> dict:
    """
    从猎聘岗位卡片提取数据。
    DOM 结构（2025 版，hash class 不稳定，用 data-nick/结构选择）：
      div.job-card-pc-container
        div.job-detail-box
          a[data-nick="job-detail-job-info"] href=详情链接
            div.ellipsis-1[title] (岗位名)
            div > span.ellipsis-1 (城市-区)
            span (急聘/热门 等标记，可忽略)
            span (薪资，如 100-120元/天)
            div > span (实习/3个月/本科 等标签)
          div[data-nick="job-detail-company-info"]
            span.ellipsis-1 (公司名)
            div.ellipsis-1 > span (行业/融资/规模)
    """
    try:
        # 岗位详情 a 标签
        info_link = card.query_selector("a[data-nick='job-detail-job-info']")
        if not info_link:
            return {}

        job_url = info_link.get_attribute("href") or ""

        # 岗位名：第一个 div.ellipsis-1
        title_el = info_link.query_selector("div.ellipsis-1")
        job_title = _clean(title_el.inner_text()) if title_el else ""

        # 城市-区：嵌套的 span.ellipsis-1
        city_el = info_link.query_selector("span.ellipsis-1")
        city = _clean(city_el.inner_text()) if city_el else ""

        # 薪资：info_link 下所有 span，找"元/天"或"K"或数字范围的
        # 关键修复：薪资必须包含数字，且排除已被识别为城市的文本
        # 否则"北京-海淀区"会因包含"-"被误识别为薪资
        salary = ""
        spans = info_link.query_selector_all("span")
        for s in spans:
            t = _clean(s.inner_text())
            if not t or t in ["急聘", "热门", "新职位"]:
                continue
            # 排除已被识别为城市的文本（如"北京-海淀区"）
            if city and t == city:
                continue
            # 薪资必须包含数字（"北京-海淀区"无数字，会被此处拦截）
            if not any(ch.isdigit() for ch in t):
                continue
            # 薪资特征：薪资单位 或 数字范围
            if any(kw in t for kw in ["元/天", "元/月", "K", "k", "万", "面议", "薪资"]) or "-" in t:
                salary = t
                break

        # 标签（实习/3个月/本科 等）：info_link 内部第二层 div 的 spans
        education = ""
        experience = ""
        tag_divs = info_link.query_selector_all("div")
        for div in tag_divs:
            tag_spans = div.query_selector_all("span")
            if len(tag_spans) >= 2:
                for span in tag_spans:
                    t = _clean(span.inner_text())
                    if any(kw in t for kw in ["本科", "硕士", "博士", "大专", "学历"]):
                        education = t
                    elif any(kw in t for kw in ["经验", "应届", "年", "月"]):
                        experience = t

        # 公司信息
        company_el = card.query_selector(
            "[data-nick='job-detail-company-info'] span.ellipsis-1, "
            ".job-detail-company-info span.ellipsis-1"
        )
        company = _clean(company_el.inner_text()) if company_el else ""

        # 公司标签（行业/融资/规模）
        company_info_spans = card.query_selector_all(
            "[data-nick='job-detail-company-info'] div span, "
            ".job-detail-company-info div span"
        )
        tag_texts = [_clean(s.inner_text()) for s in company_info_spans]

        full_text = f"{job_title} {company} {' '.join(tag_texts)}"
        skills = extract_skills(full_text)

        if not job_title:
            return {}

        return {
            "platform": PLATFORM_NAME,
            "job_title": job_title,
            "company": company,
            "city": city or "全国",
            "district": "",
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


def _liepin_parse_dom(page, city_name: str) -> List[dict]:
    """
    基类回调：从猎聘页面 DOM 解析岗位列表。
    基类 _check_cookie_health 已检测 login/passport，这里只做滚动+解析。
    """
    # 滚动加载
    try:
        for _ in range(3):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2000)
    except Exception:
        logger.debug("_liepin_parse_dom 处忽略异常", exc_info=True)

    try:
        cards = page.query_selector_all(
            ".job-card-pc-container, [data-tlg-elem-id*='job_listcard'], "
            "[class*='job-card-pc']"
        )
    except Exception:
        cards = []

    rows = []
    for card in cards:
        row = _parse_job_card(card)
        if row and row.get("job_title"):
            rows.append(row)
    return rows


def _extract_detail_skills_from_page(page) -> str:
    """
    从猎聘详情页 DOM 提取技能标签。
    详情页常见 DOM 结构：
      - .job-description / .job-qualifications / .job-detail（岗位描述）
      - .tags / .skill-tags（技能标签）
      - .job-require（任职要求）
    策略：取最大块的文本区域 → extract_skills
    """
    # 优先找技能标签区域（最精准）
    # 注意：标签文本必须经过 extract_skills 过滤，避免把公司规模/融资/行业标签误当技能
    skill_selectors = [
        ".job-labels .labels-tag",
        ".skill-tag",
        ".tags span",
        "[class*='skill'] span",
        "[class*='tag'] span",
    ]
    for sel in skill_selectors:
        try:
            els = page.query_selector_all(sel)
            if els and len(els) >= 2:
                texts = [e.inner_text().strip() for e in els if e.inner_text().strip()]
                if texts:
                    # 关键修复：通过 extract_skills 过滤，只保留真正的技能标签
                    # 否则会把"1-49人/A轮/已上市/IT服务"等公司标签当成技能返回
                    filtered = extract_skills(" ".join(texts))
                    if filtered:
                        return filtered
        except Exception:
            continue

    # 找岗位描述/任职要求区域（最大文本块）
    desc_selectors = [
        ".job-description",
        ".job-qualifications",
        ".job-detail",
        ".job-require",
        "[class*='job-desc']",
        "[class*='description']",
        "[class*='requirement']",
    ]
    all_text = ""
    for sel in desc_selectors:
        try:
            el = page.query_selector(sel)
            if el:
                t = _clean(el.inner_text())
                if len(t) > len(all_text):
                    all_text = t
        except Exception:
            continue

    # 兜底：取 main / article 内所有文本
    if len(all_text) < 50:
        try:
            main_el = page.query_selector("main, article, .content, #content")
            if main_el:
                all_text = _clean(main_el.inner_text())
        except Exception:
            logger.debug("_extract_detail_skills_from_page 处忽略异常", exc_info=True)

    return extract_skills(all_text) if all_text else ""


def _extract_detail_text_from_page(page) -> str:
    """
    从猎聘详情页 DOM 提取**岗位描述正文**（不是技能标签）。

    与 `_extract_detail_skills_from_page` 的分工：
      - 那个函数优先取「技能标签区」，拿不到才回退正文区，目的是精准提技能
      - 这个函数只取正文区，目的是把 JD 原文落进 `jobs.description`

    为什么单独做一个（v2.5.1 取证）：详情页一致在访问，但正文只喂给
    `extract_skills` 就被丢掉了。库里 10 条猎聘岗位 `description` 全空，
    而访问成本早就付过 —— 正文是白捡的，不取等于白跑一趟。
    """
    desc_selectors = [
        ".job-description",
        ".job-qualifications",
        ".job-detail",
        ".job-require",
        "[class*='job-desc']",
        "[class*='description']",
        "[class*='requirement']",
    ]
    best = ""
    for sel in desc_selectors:
        try:
            el = page.query_selector(sel)
            if el:
                text = _clean(el.inner_text())
                if len(text) > len(best):
                    best = text
        except Exception:
            continue

    # 兜底：取 main / article 内所有文本
    if len(best) < 50:
        try:
            main_el = page.query_selector("main, article, .content, #content")
            if main_el:
                text = _clean(main_el.inner_text())
                if len(text) > len(best):
                    best = text
        except Exception:
            logger.debug("_extract_detail_text_from_page 处忽略异常", exc_info=True)

    return best


class _LiepinCrawler(PlaywrightCrawler):
    """猎聘专用爬虫（开启详情页技能提取）"""

    # 详情页反检测配置
    MAX_DETAIL_PER_RUN = 15          # 单次采集最多访问详情页数量（避免大量访问触发风控）
    RISK_KEYWORDS = ("验证", "滑块", "拖动", "安全验证", "异常", "captcha", "verify", "登录失效", "账号被封")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.detail_skill_enabled = True

    def _detect_risk_page(self, page) -> bool:
        """
        风控熔断检测：检查当前页面是否被风控拦截。
        触发条件：URL 含 login/verify 关键词，或页面正文含风控提示词。
        返回 True 表示已被风控，应立即停止详情页访问。
        """
        try:
            current_url = (page.url or "").lower()
            if any(kw in current_url for kw in ["login", "verify", "captcha", "passport"]):
                return True
            # 抽样检测页面文本（避免每次全量 inner_text 开销）
            body_text = page.evaluate("() => document.body ? document.body.innerText.slice(0, 500) : ''")
            if body_text and any(kw in body_text for kw in self.RISK_KEYWORDS):
                return True
        except Exception:
            logger.debug("_detect_risk_page 处忽略异常", exc_info=True)
        return False

    def extract_detail_skills(self, page, rows: list, task_id=None):
        """
        详情页采集：对技能为空或过少的岗位，访问详情页补技能 **和 JD 正文**。

        五层反检测策略（系统性降低风控风险）：
        1. 数量上限：单次最多访问 MAX_DETAIL_PER_RUN 条详情页，避免大量访问
        2. 风控熔断：每条访问前检测是否被风控，触发则立即停止
        3. Referer 伪装：详情页 goto 时设置 Referer 为列表页，模拟用户点击进入
        4. 行为模拟：human_sleep + human_scroll + 随机鼠标动作（与列表页一致）
        5. 节奏控制：单页 3-6 秒 + 每 5 条插入 10-20 秒长停顿 + 偶尔返回列表页

        v2.5.1：正文与技能在同一次访问里一起取。**不额外发请求**，
        风控面保持不变；触发条件仍是「技能不足」，技能已够的岗位不会因
        缺正文而多跑一趟（那会让详情页访问量翻几倍）。
        """
        need_detail = [r for r in rows if not r.get("skills") or len(r["skills"].split(";")) < 2]
        if not need_detail:
            return

        # 第一层：数量上限
        if len(need_detail) > self.MAX_DETAIL_PER_RUN:
            print(f"[{self.platform_name}] 详情页需求 {len(need_detail)} 条，超出单次上限 {self.MAX_DETAIL_PER_RUN}，仅处理前 {self.MAX_DETAIL_PER_RUN} 条")
            need_detail = need_detail[:self.MAX_DETAIL_PER_RUN]

        print(f"[{self.platform_name}] {len(need_detail)} 条岗位需详情页补充信息")
        extracted = 0
        described = 0
        # 记录列表页 URL，用作详情页的 Referer（模拟用户从搜索结果点击进入）
        list_page_url = page.url

        for i, row in enumerate(need_detail):
            # 第二层：风控熔断检测
            if self._detect_risk_page(page):
                print(f"  ⚠️ 检测到风控页面，立即停止详情页访问（已处理 {i}/{len(need_detail)}）")
                break

            job_url = row.get("job_url", "")
            if not job_url:
                continue
            # 补全 URL
            if job_url.startswith("/"):
                job_url = f"https://www.liepin.com{job_url}"
            elif not job_url.startswith("http"):
                continue

            try:
                # 反检测：先随机停顿，模拟用户在搜索结果页停留
                self._human_sleep(1.0, 2.0)
                # 第三层：Referer 伪装（设置 referer 模拟从列表页点击进入）
                page.goto(job_url, wait_until="domcontentloaded", timeout=15000, referer=list_page_url)
                # 第四层：行为模拟（人类停留 + 滚动浏览 + 偶尔鼠标动作）
                self._human_sleep(2.0, 3.5)
                self._human_scroll(page, scrolls=2)
                if i % 3 == 0:
                    self._random_idle_actions(page)

                # 风控二次检测（goto 后立即检查）
                if self._detect_risk_page(page):
                    print(f"  ⚠️ 详情页访问后检测到风控，立即停止（已处理 {i+1}/{len(need_detail)}）")
                    break

                detail_skills = _extract_detail_skills_from_page(page)
                if detail_skills:
                    # 合并：保留原有 + 详情页新增
                    old = set(row.get("skills", "").split(";")) if row.get("skills") else set()
                    new = set(detail_skills.split(";")) if detail_skills else set()
                    merged = old | new - {""}
                    row["skills"] = ";".join(sorted(merged))
                    extracted += 1

                # 正文：同一次访问里顺手取回，不额外请求
                # 只在原本为空时写入，避免覆盖已有内容
                if not (row.get("description") or "").strip():
                    detail_text = _extract_detail_text_from_page(page)
                    if detail_text:
                        row["description"] = detail_text
                        described += 1

                if (i + 1) % 5 == 0:
                    print(f"  已处理 {i+1}/{len(need_detail)} 条，技能补充 {extracted} 条、正文 {described} 条")
                    # 第五层：每 5 条插入较长停顿（10-20 秒），模拟用户休息
                    self._human_sleep(10.0, 20.0)
                    # 偶尔返回列表页（模拟用户回到搜索结果继续浏览）
                    if i % 10 == 5:
                        try:
                            page.goto(list_page_url, wait_until="domcontentloaded", timeout=15000)
                            self._human_sleep(2.0, 4.0)
                            self._human_scroll(page, scrolls=1)
                        except Exception:
                            logger.debug("extract_detail_skills 处忽略异常", exc_info=True)
            except Exception:
                continue
            # 详情页之间的间隔（3-6 秒，接近真实浏览速度）
            self._human_sleep(3.0, 6.0)

        print(
            f"[{self.platform_name}] 详情页采集完成: 技能补充 {extracted} 条、"
            f"正文补充 {described} 条（共访问 {len(need_detail)} 条）"
        )


def _build_crawler(headless: bool = False) -> _LiepinCrawler:
    """构造猎聘的 PlaywrightCrawler 实例（DOM 模式 + 详情页技能提取）"""
    return _LiepinCrawler(
        platform_name=PLATFORM_NAME,
        cookie_file=str(COOKIE_FILE),
        search_url_template=SEARCH_URL_TEMPLATE,
        api_url_pattern="",
        parse_response=None,
        parse_dom=_liepin_parse_dom,
        login_url="https://www.liepin.com/",  # passport 子域已废弃，改用首页登录
        headless=headless,
        page_ready_selector=PAGE_READY_SELECTOR,
        encode_url_params=True,
        data_mode="dom",
    )


def crawl_liepin(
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
    猎聘采集入口（v1.3 迁移到 PlaywrightCrawler 基类, DOM 模式）。
    猎聘强制登录，建议先用 --login-only 保存登录态。
    """
    crawler = _build_crawler(headless=headless)
    if task_id is not None:
        crawler._set_checkpoint("data/checkpoint_liepin.json")

    if login_only:
        crawler.login_only()
        return []

    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if cities is None:
        cities = ["北京", "上海", "杭州", "深圳"]

    cities_dict = {c: CITY_CODES.get(c, "") for c in cities}

    return crawler.crawl(
        keywords=keywords,
        cities=cities_dict,
        target_count=target_count,
        cancel_event=cancel_event,
        task_id=task_id,
        page_interval=page_interval,
        max_pages=pages_per_keyword_city,
    )

