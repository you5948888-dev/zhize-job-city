# -*- coding: utf-8 -*-
"""
实习僧采集器 - 基于 PlaywrightCrawler 基类 (v1.3 重构, DOM 模式)
  - 数据获取：DOM 解析（SSR 渲染）
  - 翻页：纯滚动加载
  - 无需登录
业务解析逻辑（_parse_job_card）保留不变。
"""
import re
from io import BytesIO
from pathlib import Path
from typing import List

import requests
from fontTools.ttLib import TTFont

from services.skill_extractor import extract_skills
from services.crawlers.playwright_base import PlaywrightCrawler

from core.logger import get_logger

logger = get_logger("shixiseng_crawler")

PLATFORM_NAME = "实习僧"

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

DEFAULT_KEYWORDS = [
    "大模型", "人工智能", "AI", "机器学习", "深度学习",
    "NLP", "算法", "Agent", "AIGC", "Python开发",
]

COOKIE_FILE = Path(__file__).resolve().parent.parent.parent.parent / "data" / "shixiseng_cookies.json"

SEARCH_URL_TEMPLATE = "https://www.shixiseng.com/interns?keyword={keyword}&city={city_code}"
PAGE_READY_SELECTOR = ".intern-wrap, .intern-item, .interns-point"


def _clean(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


# 实习僧字体反爬映射缓存（每次请求重建）
_font_mapping_cache = {}


def _build_font_mapping(page):
    """从页面提取 woff 字体并建立加密字符到真实字符的映射表

    实习僧字体反爬机制（2026 实测）：
    - 页面 <style> 中定义 @font-face { font-family: myFont; src: url(/interns/iconfonts/file?rand=0.xxx); }
    - 字体 URL 无 .woff 后缀，是动态接口 /interns/iconfonts/file?rand=xxx
    - 每次请求 rand 不同，返回不同的 woff 字体文件
    - 页面加密字符用 <span class="font"> 包裹，inner_text() 返回 Unicode 私有区字符
    """
    global _font_mapping_cache
    try:
        html = page.content()
        html_len = len(html)
        print(f"  🔤 实习僧字体反爬解析中，HTML 长度: {html_len}")

        font_url = None

        # 方案1（实习僧专用）：匹配 font-family: myFont 的 @font-face，提取 src url
        # 实习僧字体 URL 是 /interns/iconfonts/file?rand=0.xxx，无 .woff 后缀
        myfont_match = re.search(
            r"@font-face\s*\{[^}]*font-family\s*:\s*myFont[^}]*src\s*:\s*url\(['\"]?([^'\")\s]+)['\"]?\)",
            html,
            re.IGNORECASE | re.DOTALL
        )
        if myfont_match:
            font_url = myfont_match.group(1)
            print(f"  🔤 匹配到 myFont 字体 URL: {font_url}")

        # 方案2（通用）：匹配任意 @font-face 中的 .woff/.woff2 URL
        if not font_url:
            woff_urls = re.findall(
                r"url\(['\"]?([^'\")\s]+\.woff2?)['\"]?\)",
                html,
                re.IGNORECASE
            )
            if woff_urls:
                font_url = woff_urls[0]
                print(f"  🔤 匹配到 woff URL: {font_url}")

        # 方案3：匹配 base64 内嵌字体
        if not font_url:
            print("  🔤 未匹配到字体 URL，尝试 base64 内嵌字体")
            base64_match = re.search(
                r"url\(data:font/woff2?;base64,([A-Za-z0-9+/=]+)\)",
                html,
                re.IGNORECASE
            )
            if base64_match:
                import base64
                font_data = base64.b64decode(base64_match.group(1))
                print(f"  🔤 发现 base64 内嵌字体，大小: {len(font_data)} bytes")
                mapping = _parse_font_data(font_data)
                _font_mapping_cache = mapping
                return mapping

        if not font_url:
            # 调试：打印 HTML 中所有 @font-face
            fontface_matches = re.findall(r"@font-face[^}]*\}", html, re.IGNORECASE)
            print(f"  ⚠️ 未找到字体 URL，HTML 中 @font-face 出现 {len(fontface_matches)} 次")
            for i, ff in enumerate(fontface_matches[:3]):
                print(f"    样本{i+1}: {ff[:200]}")
            return {}

        # 补全 URL 协议
        if not font_url.startswith("http"):
            if font_url.startswith("//"):
                font_url = "https:" + font_url
            else:
                font_url = "https://www.shixiseng.com" + font_url

        # 下载字体文件（实习僧字体接口返回的是 woff 格式二进制数据）
        print(f"  🔤 下载字体: {font_url}")
        resp = requests.get(font_url, timeout=10, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.shixiseng.com/",
        })
        resp.raise_for_status()
        font_data = resp.content
        print(f"  🔤 字体下载完成，大小: {len(font_data)} bytes")

        mapping = _parse_font_data(font_data)
        _font_mapping_cache = mapping
        return mapping
    except Exception as e:
        print(f"⚠️ 实习僧字体解析失败: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return {}


def _parse_font_data(font_data: bytes) -> dict:
    """解析 woff 字体数据，建立加密字符到真实字符的映射表"""
    mapping = {}
    try:
        font = TTFont(BytesIO(font_data))
        cmap = font.getBestCmap()
        if not cmap:
            print("  ⚠️ 字体无 cmap 表")
            return mapping

        print(f"  🔤 cmap 表共 {len(cmap)} 个字符映射")

        # 字形名到真实字符的映射（英文名）
        GLYPH_NAME_TO_CHAR = {
            "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
            "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
            "period": ".", "comma": ",", "colon": ":", "semicolon": ";",
            "hyphen": "-", "minus": "-", "slash": "/", "space": " ",
            "a": "a", "b": "b", "c": "c", "d": "d", "e": "e", "f": "f",
            "g": "g", "h": "h", "i": "i", "j": "j", "k": "k", "l": "l",
            "m": "m", "n": "n", "o": "o", "p": "p", "q": "q", "r": "r",
            "s": "s", "t": "t", "u": "u", "v": "v", "w": "w", "x": "x",
            "y": "y", "z": "z",
        }

        # 统计字形名格式
        uni_count = 0
        name_count = 0
        other_count = 0

        for encrypted_code, glyph_name in cmap.items():
            # 跳过 ASCII 可见字符（0x20-0x7E），这些不加密
            if 0x20 <= encrypted_code <= 0x7E:
                continue
            # 跳过常见非加密区段
            if encrypted_code < 0xE000:
                continue

            real_char = None

            # 方案1：uniXXXX 格式
            if glyph_name and glyph_name.lower().startswith("uni"):
                try:
                    real_code = int(glyph_name[3:], 16)
                    real_char = chr(real_code)
                    uni_count += 1
                except (ValueError, OverflowError):
                    logger.debug("_parse_font_data 处忽略异常", exc_info=True)

            # 方案2：英文字形名（zero/one/period 等）
            if real_char is None and glyph_name and glyph_name.lower() in GLYPH_NAME_TO_CHAR:
                real_char = GLYPH_NAME_TO_CHAR[glyph_name.lower()]
                name_count += 1

            # 方案3：直接是单字符名
            if real_char is None and glyph_name and len(glyph_name) == 1:
                real_char = glyph_name
                name_count += 1

            if real_char is None:
                other_count += 1

            if real_char:
                mapping[chr(encrypted_code)] = real_char

        print(f"  🔤 字形名解析: uni格式={uni_count}, 英文名={name_count}, 其他={other_count}, 成功映射={len(mapping)}")
        return mapping
    except Exception as e:
        print(f"⚠️ 字体数据解析失败: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return mapping


def _decrypt_text(text: str, font_mapping: dict) -> str:
    """用字体映射表解密文本

    Args:
        text: 加密的文本（含 Unicode 私有区字符）
        font_mapping: 字体映射表

    Returns:
        str: 解密后的明文
    """
    if not text or not font_mapping:
        return text
    return "".join(font_mapping.get(ch, ch) for ch in text)


def _has_pua_chars(text: str) -> bool:
    """检测文本是否含 Unicode 私有区字符（字体反爬未解密标志）

    私有区范围：U+E000..U+F8FF（BMP PUA）、U+F0000..U+FFFFD/U+100000..U+10FFFD（补充 PUA）
    """
    if not text:
        return False
    for ch in text:
        code = ord(ch)
        if 0xE000 <= code <= 0xF8FF:
            return True
        if 0xF0000 <= code <= 0xFFFFD:
            return True
        if 0x100000 <= code <= 0x10FFFD:
            return True
    return False


def _sanitize_field(text: str, font_mapping: dict = None) -> str:
    """字段容错处理：解密 + 私有区字符清理

    处理流程：
    1. 若有字体映射表，先尝试解密
    2. 解密后仍含私有区字符（映射表不完整）→ 清空字段（返回空字符串）
    3. 正常文本 → 原样返回

    Args:
        text: 原始文本
        font_mapping: 字体映射表（可选）

    Returns:
        str: 解密后的明文，若仍含私有区字符则返回空字符串
    """
    if not text:
        return ""
    # 尝试解密
    if font_mapping:
        text = _decrypt_text(text, font_mapping)
    # 检测私有区字符（解密失败）
    if _has_pua_chars(text):
        return ""
    return text


def _parse_job_card(card, font_mapping: dict = None) -> dict:
    """
    从实习僧岗位卡片提取数据。
    DOM 结构（2025 版）：
      div.intern-wrap
        div.intern-detail__job
          p > a.title.ellipsis.font (岗位名) + span.day.font (日薪)
          p.tip > span.city (城市) + span.font (天/周 + 个月)
        div.intern-detail__company
          p > a.title.ellipsis (公司名)
          p.tip > span.ellipsis (行业) + span.font (规模)
        div.advantage-wrap > span.intern-label (福利标签)

    Args:
        card: Playwright Element
        font_mapping: 字体反爬映射表（可选）
    """
    try:
        # 岗位名 + 日薪
        title_el = card.query_selector(".intern-detail__job a.title, a.title.ellipsis.font, .title.ellipsis")
        job_title = _sanitize_field(_clean(title_el.inner_text()) if title_el else "", font_mapping)

        salary_el = card.query_selector(".intern-detail__job .day, span.day.font, .day")
        salary = _sanitize_field(_clean(salary_el.inner_text()) if salary_el else "", font_mapping)

        # 城市在 tip 行第一个 span
        city_el = card.query_selector(".intern-detail__job .tip .city, .tip .city.ellipsis, .city.ellipsis")
        city = _clean(city_el.inner_text()) if city_el else ""

        # 经验（天/周、几个月）
        tip_spans = card.query_selector_all(".intern-detail__job .tip span.font")
        experience_parts = [_clean(s.inner_text()) for s in tip_spans]
        experience = _sanitize_field(" ".join(experience_parts), font_mapping)

        # 公司
        company_el = card.query_selector(
            ".intern-detail__company a.title.ellipsis, .intern-detail__company a.title"
        )
        company = _clean(company_el.inner_text()) if company_el else ""

        # 行业 / 规模（公司 tip 行）
        company_tip_spans = card.query_selector_all(".intern-detail__company .tip span")
        industry = ""
        company_size = ""
        if company_tip_spans:
            texts = [_clean(s.inner_text()) for s in company_tip_spans]
            industry = texts[0] if texts else ""
            if len(texts) > 1:
                company_size = texts[-1]
            if font_mapping:  # ★ 字体反爬解密（公司规模通常加密）
                company_size = _sanitize_field(company_size, font_mapping)

        # 福利标签
        label_els = card.query_selector_all(".advantage-wrap .intern-label, .intern-label")
        labels = [_clean(el.inner_text()) for el in label_els]

        # 详情链接
        link_el = card.query_selector(".intern-detail__job a[href*='/intern/'], a[href*='intern']")
        job_url = ""
        if link_el:
            href = link_el.get_attribute("href") or ""
            if href:
                job_url = href if href.startswith("http") else f"https://www.shixiseng.com{href}"

        # 技能提取
        full_text = f"{job_title} {company} {industry} {' '.join(labels)}"
        skills = extract_skills(full_text)

        # ★ 字段容错：岗位名解密失败则跳过该卡片（无法识别的岗位无意义）
        if not job_title:
            return {}

        # ★ 字段容错：薪资/经验解密失败 → 空值由入库层统一兜底
        # 此处保留空字符串，由 crawl_service 的 _sanitize_row 做最终降级

        return {
            "platform": PLATFORM_NAME,
            "job_title": job_title,
            "company": company or "未知公司",  # ★ 爬虫层兜底
            "city": city or "全国",
            "district": "",
            "salary": salary,
            "education": "",  # 实习僧通常不要求学历，由入库层降级为"不限"
            "experience": experience,
            "skills": skills,
            "description": "",
            "job_url": job_url,
            "publish_date": "",
        }
    except Exception:
        return {}


def _shixiseng_parse_dom(page, city_name: str) -> List[dict]:
    """基类回调：从实习僧页面 DOM 解析岗位列表"""
    # 滚动加载（内容加载，反检测节奏由基类 crawl() 主流程负责）
    try:
        for _ in range(3):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2000)
    except Exception:
        logger.debug("_shixiseng_parse_dom 处忽略异常", exc_info=True)

    # ★ 新增：建立字体反爬映射表
    font_mapping = _build_font_mapping(page)
    if font_mapping:
        print(f"🔤 实习僧字体反爬已激活，映射表 {len(font_mapping)} 个字符")

    try:
        cards = page.query_selector_all(
            ".intern-wrap.interns-point, .intern-wrap.intern-item, "
            ".intern-wrap, [data-intern-id]"
        )
    except Exception:
        cards = []

    rows = []
    for card in cards:
        row = _parse_job_card(card, font_mapping)  # ← 传入映射表
        if row and row.get("job_title"):
            rows.append(row)
    return rows


class ShixisengCrawler(PlaywrightCrawler):
    """实习僧爬虫子类：扩展详情页技能采集

    继承基类的反检测策略（人类行为模拟、随机延迟、风控熔断），
    重写 extract_detail_skills 实现详情页深度采集。
    """

    def __init__(self, headless: bool = False):
        super().__init__(
            platform_name=PLATFORM_NAME,
            cookie_file=str(COOKIE_FILE),
            search_url_template=SEARCH_URL_TEMPLATE,
            api_url_pattern="",
            parse_response=None,
            parse_dom=_shixiseng_parse_dom,
            login_url="https://www.shixiseng.com/user/login",
            headless=headless,
            page_ready_selector=PAGE_READY_SELECTOR,
            encode_url_params=True,
            data_mode="dom",
        )
        # 启用详情页技能提取
        self.detail_skill_enabled = True

    def extract_detail_skills(self, page, rows: list, task_id=None):
        """详情页技能提取（基类钩子重写）

        策略：
        1. 仅对有 job_url 的岗位进详情页
        2. 每条详情页之间加 2-5 秒随机延迟（反检测）
        3. 详情页字体反爬：重新建立映射表（每页字体可能不同）
        4. 提取"岗位描述/任职要求"作为 description
        5. 从 description 重新提取 skills（覆盖列表页的浅提取）
        6. 失败兜底：保持原 skills 不变
        """
        total = len(rows)
        success = 0
        failed = 0
        skipped = 0
        print(f"  📄 详情页采集开始，共 {total} 条岗位")

        for i, row in enumerate(rows):
            # 任务取消检查
            if hasattr(self, '_cancel_event') and self._cancel_event and self._cancel_event.is_set():
                print(f"  ⚠️ 详情页采集被取消（已完成 {success}/{total}）")
                break

            job_url = row.get("job_url", "")
            if not job_url:
                skipped += 1
                continue

            try:
                # 反检测：随机延迟（2-5 秒）
                self._human_sleep(2, 5)

                # 访问详情页
                page.goto(job_url, wait_until="domcontentloaded", timeout=30000)
                self._human_sleep(1, 2)  # 等待页面渲染

                # 风控熔断检测
                if self._detect_risk_page(page):
                    print(f"  🚨 详情页风控触发，停止详情页采集（已完成 {success}）")
                    break

                # 滚动加载详情内容（模拟人类阅读）
                try:
                    for _ in range(2):
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                        page.wait_for_timeout(1500)
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(1500)
                except Exception:
                    logger.debug("extract_detail_skills 处忽略异常", exc_info=True)

                # 详情页字体反爬：重新建立映射表
                detail_font_mapping = _build_font_mapping(page)

                # 提取岗位描述（实习僧详情页 DOM 结构）
                description = ""
                desc_el = page.query_selector(
                    ".job-detail, .job_content, .describe, "
                    ".intern-detail__job-desc, .job-desc, "
                    "[class*='detail'], [class*='describe']"
                )
                if desc_el:
                    description = _sanitize_field(_clean(desc_el.inner_text()), detail_font_mapping)

                # 兜底：尝试多个可能的描述选择器
                if not description:
                    desc_els = page.query_selector_all(
                        ".job-detail p, .job_content p, .describe p, "
                        ".intern-detail__job-desc p, .job-desc p"
                    )
                    if desc_els:
                        parts = [_sanitize_field(_clean(el.inner_text()), detail_font_mapping) for el in desc_els]
                        description = " ".join(p for p in parts if p)

                if description:
                    row["description"] = description
                    # 从详情页重新提取技能（覆盖列表页浅提取）
                    new_skills = extract_skills(f"{row.get('job_title', '')} {description}")
                    if new_skills:
                        row["skills"] = new_skills
                    success += 1
                    if (i + 1) % 5 == 0:
                        print(f"  📄 详情页进度: {i + 1}/{total}（成功 {success}, 失败 {failed}）")
                else:
                    failed += 1

            except Exception as e:
                failed += 1
                # 单条失败不影响整体流程
                if (i + 1) % 10 == 0:
                    print(f"  ⚠️ 详情页 {i + 1}/{total} 异常: {type(e).__name__}: {e}")

        print(f"  📄 详情页采集完成: 成功 {success}, 失败 {failed}, 跳过 {skipped}, 总计 {total}")


def _build_crawler(headless: bool = False) -> ShixisengCrawler:
    """构造实习僧爬虫实例（DOM 模式 + 详情页技能采集）"""
    return ShixisengCrawler(headless=headless)


def crawl_shixiseng(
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
    实习僧采集入口（v1.3 迁移到 PlaywrightCrawler 基类, DOM 模式）。
    """
    crawler = _build_crawler(headless=headless)
    if task_id is not None:
        crawler._set_checkpoint("data/checkpoint_shixiseng.json")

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

