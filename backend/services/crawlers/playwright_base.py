# -*- coding: utf-8 -*-
"""
通用 Playwright 采集器基类（重构版）
参考 Scrapling / CloakBrowser / playwright-stealth 的最佳实践：
  1. 集成 playwright-stealth 反检测 + 真实设备画像
  2. 人类行为模拟（鼠标轨迹、滚动节奏、停留时长）
  3. Cookie 池健康检查（多账号轮换）
  4. 断点续爬抽象（checkpoint 持久化）
  5. 统一 API 响应拦截 + DOM 解析 fallback
"""
import time
import json
import random
from pathlib import Path
from typing import List, Optional, Callable, Dict
from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page

from services.crawlers.anti_crawl import get_random_ua, get_random_viewport
from services.crawlers.stealth_helper import (
    apply_stealth,
    get_launch_args,
    build_context_options,
    get_random_profile,
)
from services.crawlers.platform_config import PlatformAntiDetectConfig, get_platform_config
from services.crawlers.human_behavior import (
    human_sleep,
    human_scroll,
    human_click_with_delay,
    random_action_batch,
)

from core.logger import get_logger

logger = get_logger("playwright_base")


class PlaywrightCrawler:
    """
    Playwright 采集器基类（重构版）

    子类需提供：
      - platform_name: 平台名
      - cookie_file: Cookie 持久化路径
      - search_url_template: 搜索 URL 模板（含 {keyword} {city_code}）
      - api_url_pattern: 要拦截的 API URL 关键词
      - parse_response: 解析拦截响应的回调 (response_json, city_name) -> List[dict]
    """

    def __init__(
        self,
        platform_name: str,
        cookie_file: str,
        search_url_template: str,
        api_url_pattern: str,
        parse_response: Optional[Callable] = None,
        login_url: str = "",
        headless: bool = False,
        enable_stealth: bool = True,
        enable_human_behavior: bool = True,
        # v1.3 扩展：允许子类定制翻页选择器、URL 编码、DOM 解析模式
        next_page_selector: str = "button.btn-next, li.next, .pager_next:not(.disabled)",
        encode_url_params: bool = True,
        data_mode: str = "api",  # "api": 拦截响应; "dom": 解析页面 DOM
        parse_dom: Optional[Callable] = None,
        page_ready_selector: str = "",
        # v1.3 持久化 context：登录态/localStorage/IndexedDB 跨次复用，解决反爬设备指纹
        use_persistent_context: bool = True,
        profile_dir: str = "",
        # v2.2 平台级反检测配置
        platform_config: Optional[PlatformAntiDetectConfig] = None,
    ):
        self.platform_name = platform_name
        self.cookie_file = Path(cookie_file)
        self.search_url_template = search_url_template
        self.api_url_pattern = api_url_pattern
        self.parse_response = parse_response
        self.login_url = login_url
        self.headless = headless
        self.enable_stealth = enable_stealth
        self.enable_human_behavior = enable_human_behavior
        # v2.1 详情页技能提取（子类开启）
        self.detail_skill_enabled = False
        # v1.3 扩展属性
        self.next_page_selector = next_page_selector
        self.encode_url_params = encode_url_params
        self.data_mode = data_mode
        self.parse_dom = parse_dom
        self.page_ready_selector = page_ready_selector
        # v1.3 持久化 context
        self.use_persistent_context = use_persistent_context
        # v2.2 平台级反检测配置
        self.platform_config = platform_config or get_platform_config(platform_name)
        # 每个平台独立 profile 目录，避免 cookie 互相污染
        if profile_dir:
            self.profile_dir = Path(profile_dir)
        else:
            safe_name = platform_name.replace("/", "_").replace("\\", "_")
            self.profile_dir = self.cookie_file.parent / "browser_profiles" / safe_name
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        # Cookie 池：主 Cookie + 备用 Cookie 列表
        self._cookie_pool: List[Dict[str, str]] = []
        # 断点续爬 checkpoint 文件
        self._checkpoint_file: Optional[Path] = None

    def extract_detail_skills(self, page, rows: list, task_id=None):
        """
        详情页技能提取 hook。子类重写此方法实现详情页深度爬取。
        默认空实现（不影响现有爬虫）。
        """
        pass

    # ===== Cookie 管理 =====

    def _save_cookies(self, context: BrowserContext):
        """保存 Cookie（主 + 备用池）"""
        try:
            cookies = context.cookies()
        except Exception as e:
            print(f"  ⚠️ 读取 cookie 失败（浏览器可能已关闭）: {type(e).__name__}")
            return 0
        try:
            self.cookie_file.parent.mkdir(parents=True, exist_ok=True)
            cookie_dict = {c["name"]: c["value"] for c in cookies}
            with open(self.cookie_file, "w", encoding="utf-8") as f:
                json.dump(cookie_dict, f, ensure_ascii=False, indent=2)
            print(f"  Cookie 已保存: {len(cookie_dict)} 个 -> {self.cookie_file}")
            return len(cookie_dict)
        except Exception as e:
            print(f"  ⚠️ cookie 写入文件失败: {e}")
            return 0

    def _load_cookies(self, context: BrowserContext) -> bool:
        """加载 Cookie，返回是否成功"""
        if not self.cookie_file.exists():
            return False
        try:
            with open(self.cookie_file, "r", encoding="utf-8") as f:
                cookies = json.load(f)
            cookie_list = [
                {"name": k, "value": v, "domain": f".{self._extract_domain()}", "path": "/"}
                for k, v in cookies.items()
            ]
            context.add_cookies(cookie_list)
            print(f"  已加载 {len(cookie_list)} 个 Cookie")
            return True
        except Exception as e:
            print(f"  Cookie 加载失败: {e}")
            return False

    def _check_cookie_health(self, page: Page) -> bool:
        """
        Cookie 健康检查：访问测试页，若被重定向到登录页或风控页则视为失效。
        子类可重写以实现更精确的检测逻辑。
        """
        current_url = page.url.lower()
        # 检查是否被重定向到登录/风控页
        login_keywords = ["login", "signin", "passport", "verify", "captcha", "safe-check"]
        if any(kw in current_url for kw in login_keywords):
            return False
        # 检查页面是否包含风控提示（采样前 500 字）
        try:
            body_text = page.evaluate("() => document.body ? document.body.innerText.slice(0, 500) : ''") or ""
            risk_words = ["安全验证", "验证码", "滑块", "请登录", "登录失效", "账号异常"]
            if body_text and any(w in body_text for w in risk_words):
                return False
        except Exception:
            logger.debug("_check_cookie_health 处忽略异常", exc_info=True)
        return True

    def _detect_risk_page(self, page) -> bool:
        """
        风控熔断检测：检查当前页面是否被风控拦截。
        使用平台级配置的风险关键词。
        返回 True 表示已被风控，应立即停止采集。
        """
        try:
            current_url = (page.url or "").lower()
            # URL 检测
            if any(kw in current_url for kw in self.platform_config.risk_url_keywords):
                print(f"  ⚠️ 检测到风控 URL: {current_url}")
                return True
            # 页面文本检测
            try:
                body_text = page.evaluate(
                    f"() => document.body ? document.body.innerText.slice(0, {self.platform_config.risk_sample_length}) : ''"
                ) or ""
                if body_text and any(w in body_text for w in self.platform_config.risk_page_text):
                    print(f"  ⚠️ 检测到风控页面文本")
                    return True
            except Exception:
                logger.debug("_detect_risk_page 处忽略异常", exc_info=True)
        except Exception:
            logger.debug("_detect_risk_page 处忽略异常", exc_info=True)
        return False

    def _extract_domain(self) -> str:
        """从 URL 提取域名"""
        from urllib.parse import urlparse
        url = self.search_url_template.replace("{keyword}", "").replace("{city_code}", "")
        parsed = urlparse(url)
        domain = parsed.netloc.replace("www.", "")
        return domain

    def _build_search_url(self, keyword: str, city_code: str) -> str:
        """根据模板构造搜索 URL，可选择对 keyword/city_code 做 URL 编码"""
        from urllib.parse import quote
        kw = quote(keyword) if self.encode_url_params else keyword
        cc = quote(str(city_code)) if self.encode_url_params else str(city_code)
        return self.search_url_template.format(keyword=kw, city_code=cc)

    def _parse_one_response(self, data, city_name: str) -> List[dict]:
        """
        解析单个拦截到的响应数据 -> 行列表。
        api 模式调用 self.parse_response；子类可重写做字段过滤。
        """
        if not self.parse_response:
            return []
        try:
            rows = self.parse_response(data, city_name) or []
        except Exception as e:
            print(f"  parse_response 异常: {e}")
            rows = []
        return rows

    def _wait_page_ready(self, page):
        """等待页面关键选择器出现（若配置了 page_ready_selector）"""
        if not self.page_ready_selector:
            return
        try:
            page.wait_for_selector(self.page_ready_selector, timeout=15000)
        except Exception:
            print(f"  ⚠️ page_ready_selector 未出现: {self.page_ready_selector}")

    def _wait_first_page_data(self, page, intercepted_data: list):
        """首屏数据触发：滚动 + 等待 API 响应/DOM 就绪"""
        wait_count = 0
        while not intercepted_data and wait_count < 5:
            self._human_scroll(page)
            self._human_sleep(2, 4)
            wait_count += 1
        if intercepted_data:
            print(f"  ✅ 拦截到 {len(intercepted_data)} 个 API 响应")
        elif self.data_mode == "api":
            print(f"  ⚠️ 未拦截到 API 数据，将尝试解析页面 DOM")

    def _collect_page_rows(self, page, intercepted_data: list, city_name: str, collected_urls: set) -> List[dict]:
        """
        收集当前页数据为去重后的行列表。
        - api 模式：解析 intercepted_data；若拦截为空且配了 parse_dom，自动降级到 DOM
        - dom 模式：调用 self.parse_dom(page, city_name)
        """
        # api 模式：先确保等到了拦截数据
        if self.data_mode == "api":
            wait_count = 0
            while not intercepted_data and wait_count < 5:
                self._human_scroll(page)
                self._human_sleep(2, 4)
                wait_count += 1

        raw_rows: List[dict] = []
        if self.data_mode == "dom" and self.parse_dom:
            try:
                raw_rows = self.parse_dom(page, city_name) or []
            except Exception as e:
                print(f"  parse_dom 异常: {e}")
                raw_rows = []
        elif self.data_mode == "api" and intercepted_data:
            # api 模式且有拦截数据：解析拦截到的 JSON
            for data in intercepted_data:
                raw_rows.extend(self._parse_one_response(data, city_name))
            if not raw_rows:
                # 拦到了但解析不出行：多半是响应结构变了（字段改名 / 多包一层）
                print(
                    f"  ⚠️ 拦截到 {len(intercepted_data)} 个响应但解析出 0 行，"
                    f"检查 {self.platform_name} 的 parse_response 与当前接口结构是否一致"
                )
        elif self.parse_dom:
            # api 模式但拦截失败：降级到 DOM 解析（前提是子类配了 parse_dom）
            # 降级成功 ≠ 数据完整：DOM 卡片通常不含 JD 正文与发布时间。
            # 智联/牛客库里 description 全空就是这个原因，所以把「拦截失败」
            # 连同 pattern 和页面地址一起打出来，便于定位是接口改了还是没触发。
            sample_url = ""
            try:
                sample_url = (page.url or "")[:100]
            except Exception:
                logger.debug("_collect_page_rows 处忽略异常", exc_info=True)
            print(
                f"  ⚠️ API 拦截失败（pattern={self.api_url_pattern or '未配置'}，页面={sample_url}），"
                f"降级到 DOM 解析 —— DOM 卡片通常不含 JD 正文/发布时间，description 会偏短"
            )
            try:
                raw_rows = self.parse_dom(page, city_name) or []
            except Exception as e:
                print(f"  parse_dom 降级异常: {e}")
                raw_rows = []

        # 去重
        page_rows = []
        for row in raw_rows:
            row_key = f"{row.get('job_title', '')}|{row.get('company', '')}"
            if row_key and row_key not in collected_urls:
                collected_urls.add(row_key)
                page_rows.append(row)
        return page_rows

    def _goto_next_page(self, page) -> bool:
        """
        点击下一页按钮。返回是否点击成功。
        优先用人类点击 self.next_page_selector，失败则滚动触发。
        """
        click_ok = self._human_click(page, self.next_page_selector, timeout=3000)
        if not click_ok:
            self._human_scroll(page)
        return click_ok

    # ===== 登录等待 =====

    def _wait_for_login(self, page: Page, timeout: int = 180, is_background: bool = False) -> bool:
        """
        等待用户手动登录（v2 修复：避免首页弹窗登录立刻误判成功）。
        - 先记录稳定后的 initial_url；
        - 必须出现「已登录标识」或「登录页跳转到非登录页」才算成功；
        - 纯首页 URL 不含 login 关键词但未登录的情况，不再误判。
        """
        LOGIN_MARK_SELECTORS = (
            "[class*='user-info']:not([class*='unlogin'])",
            "[class*='user-avatar']:not([class*='default'])",
            "[class*='header-user']",
            "[class*='user-nav']",
            "[class*='nav-figure']",
            "img[class*='avatar']",
            "img[class*='user']",
        )

        if is_background:
            print(f"⚠️  {self.platform_name} 检测到需要登录，请先调用 /crawl/login 端点预热登录")
            return False

        print("\n" + "=" * 50)
        print(f"⚠️  {self.platform_name} 需要登录")
        print("请在弹出的浏览器中手动登录")
        print(f"登录成功后自动继续（等待最多 {timeout} 秒）")
        print("=" * 50 + "\n")

        # 先等 5 秒让页面稳定，并记录稳定后的 initial_url
        try:
            page.wait_for_timeout(5000)
        except Exception:
            logger.debug("_wait_for_login 处忽略异常", exc_info=True)
        initial_url = ""
        try:
            initial_url = page.url
        except Exception:
            logger.debug("_wait_for_login 处忽略异常", exc_info=True)
        had_login_in_initial = False
        login_kws = ["login", "signin", "passport", "verify", "captcha"]
        if initial_url:
            had_login_in_initial = any(k in initial_url.lower() for k in login_kws)

        start = time.time()
        while time.time() - start < timeout:
            try:
                current_url = ""
                try:
                    current_url = page.url
                except Exception:
                    logger.debug("_wait_for_login 处忽略异常", exc_info=True)

                # 1) 页面中出现了已登录标识 → 成功
                mark_found = False
                for sel in LOGIN_MARK_SELECTORS:
                    try:
                        if page.query_selector(sel):
                            mark_found = True
                            break
                    except Exception:
                        continue
                if mark_found:
                    print("  ✅ 检测到已登录标识（头像/用户菜单）")
                    time.sleep(2)
                    return True

                # 2) 初始 URL 含有 login 关键词，现在不含了 → 登录页跳转成功
                if had_login_in_initial and current_url:
                    not_login_now = not any(k in current_url.lower() for k in login_kws)
                    base_init = initial_url.split("#")[0].split("?")[0].rstrip("/")
                    base_cur  = current_url.split("#")[0].split("?")[0].rstrip("/")
                    if not_login_now and base_init != base_cur:
                        print(f"  ✅ 登录成功，URL 跳转到: {current_url}")
                        time.sleep(2)
                        return True

            except Exception:
                break
            time.sleep(2)

        print(f"  ❌ 登录等待超时（{timeout}秒）")
        return False

    # ===== 断点续爬 =====

    def _set_checkpoint(self, checkpoint_path: Optional[str]):
        """启用断点续爬：设置 checkpoint 文件路径"""
        if checkpoint_path:
            self._checkpoint_file = Path(checkpoint_path)
            self._checkpoint_file.parent.mkdir(parents=True, exist_ok=True)

    def _load_checkpoint(self) -> Dict:
        """加载断点"""
        if not self._checkpoint_file or not self._checkpoint_file.exists():
            return {}
        try:
            with open(self._checkpoint_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_checkpoint(self, state: Dict):
        """保存断点"""
        if not self._checkpoint_file:
            return
        try:
            with open(self._checkpoint_file, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2)
        except Exception:
            logger.debug("_save_checkpoint 处忽略异常", exc_info=True)

    def _clear_checkpoint(self):
        """完成全部采集后清除断点"""
        if self._checkpoint_file and self._checkpoint_file.exists():
            try:
                self._checkpoint_file.unlink()
            except Exception:
                logger.debug("_clear_checkpoint 处忽略异常", exc_info=True)

    # ===== 行为模拟辅助 =====

    def _human_sleep(self, min_sec: float = 1.0, max_sec: float = 3.0):
        """人类停留（仅当 enable_human_behavior 开启时生效）"""
        if self.enable_human_behavior:
            human_sleep(min_sec, max_sec)
        else:
            time.sleep(random.uniform(min_sec, max_sec))

    def _human_scroll(self, page, scrolls: int = None):
        """人类滚动"""
        if self.enable_human_behavior:
            human_scroll(page, scrolls)
        else:
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                logger.debug("_human_scroll 处忽略异常", exc_info=True)

    def _human_click(self, page, selector: str, timeout: int = 5000) -> bool:
        """人类点击（移动鼠标到元素附近再点击）"""
        if self.enable_human_behavior:
            return human_click_with_delay(page, selector, timeout)
        try:
            el = page.wait_for_selector(selector, timeout=timeout)
            if el:
                el.click()
                return True
        except Exception:
            logger.debug("_human_click 处忽略异常", exc_info=True)
        return False

    def _random_idle_actions(self, page):
        """采集间隔的随机动作"""
        if self.enable_human_behavior:
            random_action_batch(page)
        else:
            time.sleep(random.uniform(0.5, 1.5))

    # ===== 浏览器上下文创建 =====

    def _create_context(self, p) -> tuple:
        """
        创建带 stealth 的 BrowserContext。
        - 持久化模式（默认）：launch_persistent_context，登录态/localStorage/IndexedDB 跨次复用
        - 临时模式：browser.launch + new_context（旧行为，兼容用）
        返回 (browser_or_None, context, profile)
        """
        launch_args = get_launch_args() if self.enable_stealth else []

        profile = None
        if self.enable_stealth:
            profile = get_random_profile()
            context_options = build_context_options(profile)
        else:
            context_options = {
                "viewport": get_random_viewport(),
                "user_agent": get_random_ua(),
            }

        if self.use_persistent_context:
            # 持久化 context：登录态、localStorage、IndexedDB、缓存全部保存到 profile_dir
            # 首次需手动登录，之后跨次复用，设备指纹一致，避免触发滑块
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=self.headless,
                args=launch_args,
                **context_options,
            )
            if self.enable_stealth:
                apply_stealth(context, profile)
            return None, context, profile

        # 临时 context（旧行为）
        browser = p.chromium.launch(
            headless=self.headless,
            args=launch_args,
        )
        context = browser.new_context(**context_options)
        if self.enable_stealth:
            apply_stealth(context, profile)
        return browser, context, profile

    # ===== 主采集入口 =====

    def crawl(
        self,
        keywords: List[str],
        cities: dict,  # {城市名: 城市编码}
        target_count: int = 100,
        cancel_event=None,
        task_id: int = None,
        page_interval: float = 3.0,
        max_pages: int = 5,
    ) -> List[dict]:
        """
        通用采集入口。

        Args:
            keywords: 关键词列表
            cities: 城市名→编码映射
            target_count: 目标数量
            cancel_event: 取消事件
            task_id: 任务ID
            page_interval: 翻页间隔
            max_pages: 每组合最大页数

        Returns:
            岗位数据列表
        """
        all_rows = []
        collected_urls = set()

        # 断点恢复
        # ★ 2026-12 修复：断点文件按平台固定命名（checkpoint_{平台}.json），跨任务复用。
        # 旧任务若被取消会在「关键词#N」处留下断点；下一个任务关键词更少时，
        # range(N, len) 为空 → 一条都不采、却显示「检测到断点」后静默 0 条。
        # 因此断点必须与「本次任务的关键词/城市列表」一致才恢复，否则忽略并清除。
        checkpoint = self._load_checkpoint()
        start_keyword_idx = checkpoint.get("keyword_idx", 0)
        start_city_idx = checkpoint.get("city_idx", 0)
        if start_keyword_idx or start_city_idx:
            ck_keywords = checkpoint.get("keywords")
            ck_cities = checkpoint.get("cities")
            same_task = False
            if ck_keywords is not None and ck_cities is not None:
                try:
                    same_task = (
                        list(ck_keywords) == list(keywords)
                        and list(ck_cities) == list(cities.keys())
                    )
                except Exception:
                    same_task = False
            if not same_task:
                print(
                    f"[{self.platform_name}] 忽略不匹配的旧断点"
                    f"（关键词#{start_keyword_idx} 城市#{start_city_idx}），本次任务重新开始"
                )
                start_keyword_idx = 0
                start_city_idx = 0
                try:
                    self._clear_checkpoint()
                except Exception:
                    logger.debug("crawl 清除旧断点失败", exc_info=True)
            else:
                print(f"[{self.platform_name}] 检测到断点：从关键词#{start_keyword_idx} 城市#{start_city_idx} 恢复")

        with sync_playwright() as p:
            browser, context, _ = self._create_context(p)

            try:
                # 加载 Cookie
                # 持久化 Context 已自动加载 profile_dir 中的 Cookie/localStorage/IndexedDB
                # 仅在非持久化模式下从 JSON 文件加载
                has_cookies = False
                if not self.use_persistent_context:
                    has_cookies = self._load_cookies(context)
                else:
                    print(f"  持久化 Context 模式，Cookie 从 profile_dir 自动加载: {self.profile_dir}")
                page = context.new_page()

                # 拦截 API 响应
                intercepted_data = []

                def handle_response(response):
                    url = response.url
                    if self.api_url_pattern in url:
                        try:
                            data = response.json()
                            intercepted_data.append(data)
                        except Exception:
                            logger.debug("handle_response 处忽略异常", exc_info=True)

                page.on("response", handle_response)

                # 测试页：确认 Cookie 是否有效
                test_keyword = keywords[0] if keywords else "大模型"
                test_city = list(cities.keys())[0] if cities else "全国"
                test_code = cities.get(test_city, "")

                test_url = self._build_search_url(test_keyword, test_code)
                print(f"\n[{self.platform_name}] 打开测试页: {test_url}")
                page.goto(test_url, wait_until="domcontentloaded", timeout=30000)
                self._human_sleep(2, 4)

                # 登录检测 + Cookie 健康检查
                if not self._check_cookie_health(page):
                    if self._wait_for_login(page):
                        self._save_cookies(context)
                        page.goto(test_url, wait_until="domcontentloaded", timeout=30000)
                        self._human_sleep(2, 4)

                # 触发首屏数据
                self._wait_first_page_data(page, intercepted_data)

                # 正式采集
                keyword_list = list(keywords)
                city_items = list(cities.items())
                for ki in range(start_keyword_idx, len(keyword_list)):
                    if cancel_event and cancel_event.is_set():
                        self._save_checkpoint({
                            "keyword_idx": ki, "city_idx": 0,
                            "keywords": keyword_list, "cities": list(cities.keys()),
                        })
                        break

                    keyword = keyword_list[ki]
                    # 跳过当前关键词已完成的城市
                    city_start = start_city_idx if ki == start_keyword_idx else 0
                    start_city_idx = 0  # 仅对起始关键词生效

                    for ci in range(city_start, len(city_items)):
                        if cancel_event and cancel_event.is_set():
                            self._save_checkpoint({
                                "keyword_idx": ki, "city_idx": ci,
                                "keywords": keyword_list, "cities": list(cities.keys()),
                            })
                            break
                        if len(all_rows) >= target_count:
                            break

                        city_name, city_code = city_items[ci]
                        intercepted_data.clear()

                        url = self._build_search_url(keyword, city_code)

                        try:
                            page.goto(url, wait_until="domcontentloaded", timeout=30000)
                            self._human_sleep(2, 4)
                            self._wait_page_ready(page)
                            
                            # 风控熔断检测
                            if self._detect_risk_page(page):
                                print(f"  🚨 检测到风控，停止采集")
                                break

                            # 获取当前页数据
                            page_rows = self._collect_page_rows(
                                page, intercepted_data, city_name, collected_urls
                            )

                            all_rows.extend(page_rows)
                            print(
                                f"[任务{task_id}] {self.platform_name} | {keyword} | {city_name} "
                                f"-> {len(page_rows)}条, 累计{len(all_rows)}条"
                            )

                            # 翻页
                            if page_rows:
                                for pg in range(2, max_pages + 1):
                                    if cancel_event and cancel_event.is_set():
                                        break
                                    if len(all_rows) >= target_count:
                                        break

                                    intercepted_data.clear()
                                    click_ok = self._goto_next_page(page)
                                    # 使用平台配置的翻页间隔
                                    page_delay = self.platform_config.get_page_interval()
                                    self._human_sleep(page_delay * 0.5, page_delay)

                                    new_rows = self._collect_page_rows(
                                        page, intercepted_data, city_name, collected_urls
                                    )
                                    # 翻页失败且无新数据 -> 早停
                                    if not click_ok and not new_rows:
                                        print(f"  第{pg}页: 已到最后一页，停止翻页")
                                        break
                                    all_rows.extend(new_rows)
                                    print(f"  第{pg}页: +{len(new_rows)}条")

                                    # 长停顿逻辑
                                    if self.platform_config.should_long_pause(pg):
                                        pause_duration = self.platform_config.get_long_pause_duration()
                                        print(f"  💤 第{pg}页后长停顿 {pause_duration:.1f}秒")
                                        self._human_sleep(pause_duration, pause_duration + 2)

                            # 城市切换延迟
                            city_delay = self.platform_config.get_city_switch_delay()
                            self._human_sleep(city_delay, city_delay + 2)

                            # 随机闲置动作
                            if self.platform_config.should_idle_action():
                                self._random_idle_actions(page)

                        except Exception as e:
                            print(f"[任务{task_id}] {self.platform_name} | {keyword} | {city_name} | 异常: {e}")
                            continue

                    # 关键词切换延迟
                    keyword_delay = self.platform_config.get_keyword_switch_delay()
                    self._human_sleep(keyword_delay, keyword_delay + 2)

                    if len(all_rows) >= target_count:
                        break

                # 详情页技能提取（子类可重写 extract_detail_skills）
                if self.detail_skill_enabled and all_rows:
                    self.extract_detail_skills(page, all_rows, task_id)

                # 保存 Cookie（即使浏览器已关闭也不应影响已采集的数据）
                try:
                    self._save_cookies(context)
                except Exception as e:
                    print(f"  ⚠️ _save_cookies 异常（不影响已采集数据）: {type(e).__name__}")

                # 全部完成，清除断点
                if not (cancel_event and cancel_event.is_set()):
                    self._clear_checkpoint()

            finally:
                # 持久化模式无 browser，直接关 context（会保存状态到 profile_dir）
                # 临时模式关 browser（会连带关闭 context）
                try:
                    if browser is not None:
                        browser.close()
                    else:
                        context.close()
                except Exception:
                    logger.debug("crawl 处忽略异常", exc_info=True)

        result = all_rows[:target_count]
        print(f"[{self.platform_name}] 采集完成: {len(result)}条")
        return result
    # ===== 预热登录的登录态判据 =====
    # 为什么不再用 class 选择器：登录后的 DOM 各平台完全不同，写死一组选择器只能命中
    # 其中一两个。智联首页是「站内弹窗登录」，实测那组选择器一个都没命中，每次都只能
    # 等满 300 秒超时（日志里只有「已到等待时限」，没有一次「✅ 检测到已登录标识」）。
    # 页面文案与平台无关：登录后是「退出登录 / 我的简历」，未登录是「登录/注册」。
    # 只放「登录后才可能出现」的强信号：像「个人中心」「账号设置」这种页脚/未登录页也会有的
    # 词，一旦收进来就会误判成已登录 → 窗口被提前关掉，比漏判更糟
    login_text_marks: tuple = ("退出登录", "切换账号", "我的简历", "我的申请")
    login_absent_marks: tuple = ("登录/注册", "立即登录", "手机号登录", "扫码登录", "密码登录")
    # 平台登录票据的 cookie 名（大小写不敏感子串）。只在页面文案给不出结论时兜底：
    # cookie 名未经真机校验，宁可漏判，也不能误判成「已登录」把浏览器提前关掉。
    login_cookie_marks: tuple = ()

    @staticmethod
    def _is_closed_error(exc: Exception) -> bool:
        """浏览器/页面已被关闭类异常：用户手动关窗口时必须立刻收尾，不能继续空转。"""
        msg = str(exc).lower()
        return any(
            k in msg
            for k in ("has been closed", "target closed", "browser closed", "page closed", "connection closed")
        )

    @staticmethod
    def _browser_gone(page, context) -> bool:
        """
        浏览器是否已被用户关掉（关窗口 / 关标签 / 进程退出）。

        ★ 判据不能只看本地状态。v2.13 实测（scripts 探针，附 tests）：
          - `Page.url` 读的是本地缓存（_main_frame.url -> _initializer["url"]），
            浏览器关掉后仍返回最后已知 URL，**永远不抛异常**；
          - `page.is_closed()` / `context.pages` 也是本地镜像，靠 CDP 事件更新，
            硬杀进程后 12 秒仍是 False / 页面数不变；
        所以早期「在 page.url 上等异常」那段是死代码，用户关窗后只能空转到
        120 秒超时 —— 这就是「手动关闭浏览器，预热不结束」。

        ★ 可靠的是主动往返：浏览器断开后 `page.evaluate` 立即抛
        TargetClosedError（实测 0.01s）。用一次极轻的 `() => 1` 当探针，
        每秒一次的开销可以忽略，也不会影响用户在登录页上的输入。

        辅助判据（page 已关 / 无标签页 / browser 断开）保留：单独出现时
        即已关闭，成本为零，且能覆盖 evaluate 尚未抛错的瞬间。
        """
        if page is None:
            return True
        try:
            if page.is_closed():
                return True
        except Exception:
            return True
        try:
            if not context.pages:
                return True
        except Exception:
            return True
        try:
            browser = context.browser
        except Exception:
            browser = None
        if browser is not None:
            try:
                if not browser.is_connected():
                    return True
            except Exception:
                return True

        # 主判据：主动往返
        try:
            page.evaluate("() => 1")
        except Exception as exc:
            return PlaywrightCrawler._is_closed_error(exc)
        return False

    def _login_signal(self, page, context) -> str:
        """
        当前是否已登录：返回 "in" / "out" / ""（拿不到结论）。

        主判据是**页面可见文案**，不是 class 选择器 —— 选择器换个平台就全废，
        而「退出登录」「登录/注册」这类文案每个平台都有。文案读不出来（例如登录后
        跳到空白页）时才退回 cookie 票据名。
        """
        text = ""
        try:
            text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
        except Exception as exc:
            if self._is_closed_error(exc):
                raise
        if text:
            if any(m in text for m in self.login_text_marks):
                return "in"
            if any(m in text for m in self.login_absent_marks):
                return "out"
        if self.login_cookie_marks:
            try:
                names = " ".join(str(c.get("name", "")) for c in context.cookies()).lower()
            except Exception:
                names = ""
            if names and any(m.lower() in names for m in self.login_cookie_marks):
                return "in"
        return ""

    def login_only(self) -> bool:
        """
        仅打开浏览器让用户手动登录，不采集。
        登录态自动保存到 profile_dir（持久化 context 模式）或 cookie_file。

        v2.9.1 修复（智联实测卡满 5 分钟）：
          1. 判据从「写死的 class 选择器」改为「页面文案 + cookie 票据」；
          2. 上限 300s → 120s：等满 5 分钟对用户就是「卡住」；
          3. 用户手动关掉浏览器立即收尾（此前异常被 except pass 吞掉，循环会空转到超时）。
        """
        MIN_WAIT_SECONDS = 20   # ★ 给用户最少 20 秒操作时间（扫码/输密码）
        CHECK_TIMEOUT = 120     # 最长 2 分钟，超时自动保存并关闭

        print(f"\n[{self.platform_name}] 登录模式")
        print("  浏览器即将打开，请手动完成登录")
        print(f"  ★ 最少需要 {MIN_WAIT_SECONDS} 秒操作，登录成功后自动检测并保存登录态\n")

        with sync_playwright() as p:
            browser, context, _ = self._create_context(p)
            try:
                page = context.new_page()
                target_url = self.login_url or self._build_search_url("登录", "")
                try:
                    page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                except Exception:
                    logger.debug("login_only 处忽略异常", exc_info=True)
                # 等 5 秒让页面稳定（重定向、弹窗、懒加载）
                try:
                    page.wait_for_timeout(5000)
                except Exception:
                    logger.debug("login_only 处忽略异常", exc_info=True)
                # 记录稳定后的初始 URL
                initial_url = ""
                try:
                    initial_url = page.url
                except Exception:
                    logger.debug("login_only 处忽略异常", exc_info=True)
                print(f"  已打开: {initial_url or target_url}")
                print(f"  ⏳ 最少等待 {MIN_WAIT_SECONDS} 秒，请开始操作...")

                start = time.time()
                login_detected = False
                closed_by_user = False
                tip_countdown = -1
                tip_waiting = -1
                while time.time() - start < CHECK_TIMEOUT:
                    elapsed = time.time() - start

                    # ★ 关闭检测放最前面，且必须在最小等待阶段就生效：
                    # 用户常常是打开浏览器看一眼就关掉，若等满 MIN_WAIT_SECONDS
                    # 才判定，他会白等 20 秒。判据见 _browser_gone 的说明 ——
                    # 不依赖异常，因为 page.url 在浏览器关闭后不抛错。
                    if self._browser_gone(page, context):
                        closed_by_user = True
                        print("  ⚠️ 检测到浏览器已关闭，立即结束预热")
                        break

                    try:
                        current_url = page.url
                    except Exception as exc:
                        # 兜底：个别关闭方式仍可能在这里抛 closed 类异常
                        if self._is_closed_error(exc):
                            closed_by_user = True
                            break
                        current_url = ""

                    # ===== 1. 最小等待时间内只倒计时，不做判定 =====
                    if elapsed < MIN_WAIT_SECONDS:
                        remaining = int(MIN_WAIT_SECONDS - elapsed)
                        if remaining % 5 == 0 and remaining != tip_countdown:
                            tip_countdown = remaining
                            print(f"  ⏳ 倒计时 {remaining} 秒... (请扫码/输密码登录)")
                        time.sleep(1)
                        continue

                    # ===== 2. 文案 + cookie 判定（平台无关）=====
                    try:
                        signal = self._login_signal(page, context)
                    except Exception as exc:
                        if self._is_closed_error(exc):
                            closed_by_user = True
                            break
                        signal = ""

                    if signal == "in":
                        print("  ✅ 检测到已登录（页面出现「退出登录 / 我的简历」等文案）")
                        login_detected = True
                        break

                    # ===== 3. URL 从独立登录页跳走（对「跳转到 /login」的平台仍有效）=====
                    if initial_url and current_url:
                        base_init = initial_url.split("#")[0].split("?")[0].rstrip("/")
                        base_cur = current_url.split("#")[0].split("?")[0].rstrip("/")
                        if base_init and base_cur and base_init != base_cur:
                            login_kws = ["login", "signin", "passport", "verify", "captcha"]
                            had_login = any(k in initial_url.lower() for k in login_kws)
                            not_login_now = not any(k in current_url.lower() for k in login_kws)
                            if had_login and not_login_now:
                                print(f"  ✅ 登录成功，URL 从登录页跳转到: {current_url}")
                                login_detected = True
                                break

                    # 每 10 秒给一次提示
                    secs = int(elapsed)
                    if secs % 10 == 0 and secs != tip_waiting:
                        tip_waiting = secs
                        print(f"  ⏳ 等待登录中... 还剩约 {int(CHECK_TIMEOUT - elapsed)} 秒超时")
                    # 1 秒一轮（原来是 2 秒）：关窗后最迟 1 秒内收尾
                    time.sleep(1)

                if not closed_by_user:
                    # 检测到登录后只等 1 秒让 cookie 落地（原来固定等 3 秒，纯属拖延收尾）
                    try:
                        page.wait_for_timeout(1000)
                    except Exception:
                        logger.debug("login_only 处忽略异常", exc_info=True)
                    # 保存 cookie（持久化模式已自动保存到 profile_dir，这里额外存一份兼容旧逻辑）
                    try:
                        self._save_cookies(context)
                    except Exception:
                        logger.debug("login_only 处忽略异常", exc_info=True)

                if login_detected:
                    print("  ✅ 检测到登录成功，登录态已保存")
                    return True

                # ★ 失败必须如实上报：此前无论是否登录成功都 return True，
                # API 层据此回「登录态已保存」，用户以为成功、实际无票据，
                # 采集时全量 0 条且任务标 completed —— 静默失败最难排查。
                # 已从 core.exceptions 导入，避免循环依赖： crawler 层只依赖 core。
                from core.exceptions import ExceptionFactory

                if closed_by_user:
                    reason = "浏览器已关闭，但未检测到登录成功标识，登录态可能未保存"
                    print(f"  ⚠️ {reason}")
                else:
                    reason = (
                        f"等待 {CHECK_TIMEOUT} 秒仍未检测到登录成功标识，"
                        "请在浏览器中完成登录（页面出现「退出登录 / 我的简历」等文案）后重试"
                    )
                    print(f"  ⚠️ {reason}")
                raise ExceptionFactory.login_not_detected(
                    platform=self.platform_name, reason=reason
                )
            finally:
                try:
                    if browser is not None:
                        browser.close()
                    else:
                        context.close()
                except Exception:
                    logger.debug("login_only 处忽略异常", exc_info=True)












