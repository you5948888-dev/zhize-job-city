# -*- coding: utf-8 -*-
"""
BOSS直聘采集器
使用 DrissionPage 监听 joblist 接口，直接获取结构化数据。
"""
import time
import random
from services.crawlers.platform_config import BOSS_CONFIG
from core.logger import get_logger

logger = get_logger("crawler.boss")
from urllib.parse import quote
from typing import List
from collections import OrderedDict

# BOSS API 数字编码映射表
BOSS_DEGREE_MAP = {
    0: "学历不限", 1: "大专", 2: "本科", 3: "硕士", 4: "博士",
}
BOSS_EXPERIENCE_MAP = {
    0: "经验不限", 1: "应届生", 2: "1年以内", 3: "1-3年",
    4: "3-5年", 5: "5-10年", 6: "10年以上",
}

# 默认关键词 - AI/大模型方向
DEFAULT_KEYWORDS = [
    "大模型应用开发",
    "AI应用开发",
    "Agent开发",
    "智能体开发",
    "大模型算法工程师",
    "AI工程师",
    "大模型工程师",
    "RAG开发",
    "LangChain开发",
    "LLM应用开发",
    "AIGC开发",
    "Python开发",
]

# 城市编码映射
CITY_CODES = {
    "全国": "100010000",
    "北京": "101010100",
    "上海": "101020100",
    "广州": "101280100",
    "深圳": "101280600",
    "杭州": "101210100",
    "成都": "101270100",
    "南京": "101190100",
    "武汉": "101200100",
    "西安": "101110100",
    "苏州": "101190400",
    "长沙": "101250100",
    "天津": "101030100",
    "重庆": "101040100",
    "郑州": "101180100",
    "合肥": "101220100",
    "济南": "101120100",
    "青岛": "101120200",
    "大连": "101070200",
    "厦门": "101230200",
    "沈阳": "101070100",
    "昆明": "101290100",
    "福州": "101230100",
    "哈尔滨": "101050100",
    "珠海": "101280700",
    "佛山": "101280800",
    "东莞": "101281600",
}


def _clean_text(text) -> str:
    if not text:
        return ""
    return " ".join(str(text).replace("\n", " ").replace("\t", " ").split()).strip()


def _format_labels(labels) -> str:
    if isinstance(labels, list):
        return ";".join([_clean_text(x) for x in labels if _clean_text(x)])
    return _clean_text(labels)


def _build_skills(job: dict) -> str:
    """从接口返回的 job 对象中提取技能标签"""
    from services.skill_extractor import extract_skills

    # 合并所有可能包含技能信息的字段
    parts = [
        str(job.get("jobName", "")),
        str(job.get("skills", [])),
        str(job.get("brandIndustry", "")),
    ]
    # 技能标签列表
    for item in job.get("skills", []):
        if item:
            parts.append(str(item))

    full_text = " ".join(parts)
    return extract_skills(full_text)


def _boss_job_to_row(job: dict, city_name: str) -> dict:
    """将 Boss 接口返回的一条岗位转为统一格式"""
    # BOSS 2024+ 的 joblist 接口把自增 `jobId` 换成了加密串 `encryptJobId`，
    # 老接口才是 `jobId`。只读 `jobId` 会 100% 取空 —— 实测 643 条存量 `job_url` 全为空。
    # （v2.12 起 description 不再拼这条链接：job_url 已独立落库，重复域名对 embedding 是纯噪声）
    # 详情页 URL 用加密串同样能打开：https://www.zhipin.com/job_detail/<id>.html
    # ⚠️ 字段名未经本机实跑验证，多候选键是幂等的：都取不到仍返回空串，
    #    不会比现在更差；下次采集看 crawl_boss 收尾的「无 ID」统计即可确认。
    job_id = (
        job.get("encryptJobId")
        or job.get("encryptJobIdStr")
        or job.get("jobId")
        or ""
    )

    job_title = _clean_text(job.get("jobName", ""))
    company = _clean_text(job.get("brandName", ""))
    salary = _clean_text(job.get("salaryDesc", ""))

    # 学历（BOSS 返回数字编码，需映射）
    job_degree = job.get("jobDegree", "")
    try:
        degree_num = int(job_degree) if job_degree else 0
        education = BOSS_DEGREE_MAP.get(degree_num, str(job_degree))
    except (ValueError, TypeError):
        education = _clean_text(str(job_degree))

    # 经验（BOSS 返回数字编码，需映射）
    job_exp = job.get("jobExperience", "")
    try:
        exp_num = int(job_exp) if job_exp else 0
        experience = BOSS_EXPERIENCE_MAP.get(exp_num, str(job_exp))
    except (ValueError, TypeError):
        experience = _clean_text(str(job_exp))

    skills = _build_skills(job)

    # 描述信息
    desc_parts = [
        _clean_text(job.get("brandIndustry", "")),
        _clean_text(job.get("brandScaleName", "")),
        _clean_text(job.get("areaDistrict", "")),
        _clean_text(job.get("businessDistrict", "")),
        _format_labels(job.get("welfareList", [])),
    ]

    job_link = ""
    if job_id:
        job_link = f"https://www.zhipin.com/job_detail/{job_id}.html"

    # 不再把 job_link 拼进 description：
    # - 链接已单独写 `job_url`，下游（RAG 来源卡片 / 择居 jobdb / 导出）读的是那个字段；
    # - description 会进字段加权 embedding 与 BM25 文档文本，同一域名重复 900+ 次只会稀释语义；
    # - 原文里出现 `www.zhipin.com` / `detail` 这类词，看起来像「清洗漏了」，实际是这里拼的。
    description = " ".join([x for x in desc_parts if x])

    return {
        "platform": "BOSS直聘",
        "job_title": job_title,
        "company": company,
        "city": city_name,
        "district": _clean_text(job.get("areaDistrict", "")),
        "salary": salary,
        "education": education,
        "experience": experience,
        "skills": skills,
        "description": description,
        "job_url": job_link,
        "publish_date": "",
    }


def _is_valid_row(row: dict) -> bool:
    """过滤无效数据"""
    title = row.get("job_title", "")
    if not title:
        return False

    bad_titles = [
        "AI简历", "智能简历生成", "互联网/AI", "上传简历",
        "登录", "注册", "推荐职位", "热门职位",
    ]
    if title in bad_titles:
        return False

    if not row.get("salary"):
        return False

    return True


# 预热登录的时间口径：
#  - 总等待 180 秒，与页面上的提示一致；
#  - 前 20 秒**不允许**判定「已登录」。登录页自己会跳转（?ka=header-login → /web/user/），
#    只认 URL 的话跳转瞬间就成立，用户可能还没点登录 —— 窗口被提前关掉，
#    存下来的 cookie 是未登录态，采集端表现为「有 cookie 但一条都采不到」。
BOSS_LOGIN_TIMEOUT_S = 180
BOSS_LOGIN_MIN_WAIT = 20

# 登录后才会出现的文案；未登录页面是「登录/注册」。两套都要有，否则「读到了文案
# 但两边都不命中」时会把判断交回 URL，白等一轮。
_BOSS_LOGIN_TEXT_IN = ("退出登录", "我的简历", "个人中心")
_BOSS_LOGIN_TEXT_OUT = ("登录/注册", "立即登录", "注册/登录")


def _boss_page_text(page) -> str:
    """尽量取页面可见文案；取不到返回空串（判据降级到 URL，不影响主流程）。"""
    try:
        body = page.ele("tag:body", timeout=1)
        return (body.text or "") if body else ""
    except Exception:
        logger.debug("_boss_page_text 取页面文案失败", exc_info=True)
        return ""


def _boss_login_signal(page, initial_url: str = "") -> str:
    """
    BOSS 登录态判定：**文案优先、URL 兜底**，返回 "in" / "out" / ""。

    为什么不再只认 URL（见 AGENTS §4.3「预热登录防误判」）：BOSS 登录页是前端路由，
    URL 变化不等于登录完成；而「退出登录 / 我的简历」只在真正登录后才渲染。
    """
    text = _boss_page_text(page)
    if text:
        if any(k in text for k in _BOSS_LOGIN_TEXT_IN):
            return "in"
        if any(k in text for k in _BOSS_LOGIN_TEXT_OUT):
            return "out"

    try:
        url = (page.url or "").lower()
    except Exception:
        logger.debug("_boss_login_signal 读 URL 失败", exc_info=True)
        return ""

    if not url:
        return ""
    if "login" in url or "signin" in url or "user" in url:
        return "out"
    if initial_url and url != initial_url.lower():
        return "in"
    return ""


def _boss_page_alive(page) -> bool:
    """
    BOSS 页面是否还活着（用户关窗口 / 关标签 / 浏览器进程退出）。

    ★ 必须单独判，不能指望判定函数抛异常：`_boss_login_signal` 在页面关闭后
    会抛 PageDisconnectedError，而 `_wait_for_boss_login` 的 except 把它当成
    「暂时读不到文案」安静吞掉、继续 sleep —— 于是用户关掉浏览器后要空转到
    180 秒超时才收尾，表现就是「手动关闭浏览器，预热不结束」。

    `page.states.is_alive` 是主动探测（走一次 CDP Page.getLayoutMetrics），
    页面断开时内部捕获 PageDisconnectedError 返回 False，比信本地标志可靠。
    取不到 states 时按「活着」处理，避免老版本 DrissionPage 直接判定已关闭。
    """
    if page is None:
        return False
    try:
        states = getattr(page, "states", None)
        if states is not None:
            alive = getattr(states, "is_alive", None)
            if alive is not None:
                return bool(alive)
    except Exception:
        return False
    try:
        browser = getattr(page, "browser", None)
        if browser is not None:
            bstates = getattr(browser, "states", None)
            if bstates is not None:
                alive = getattr(bstates, "is_alive", None)
                if alive is not None:
                    return bool(alive)
    except Exception:
        return False
    return True


def _wait_for_boss_login(
    page,
    initial_url: str,
    timeout: float = BOSS_LOGIN_TIMEOUT_S,
    min_wait: float = BOSS_LOGIN_MIN_WAIT,
    sleep=time.sleep,
    clock=time.time,
) -> str:
    """
    轮询等待登录完成，返回三态："in" / "timeout" / "closed"。

    三态而不是 bool：用户关窗（closed）与等满超时（timeout）是两件事，
    提示语完全不同 —— 关窗要提示「若已登录可试采集」，超时要提示去登录。

    `sleep` / `clock` 可注入：登录判定全是时间逻辑，真等 180 秒没法写测试。
    """
    start = clock()
    while clock() - start < timeout:
        # ★ 每轮先查存活：关窗后立即收尾，1 轮内返回（原来要空转到 timeout）
        if not _boss_page_alive(page):
            print("  ⚠️ 检测到浏览器已关闭，立即结束预热")
            return "closed"

        signal = ""
        try:
            signal = _boss_login_signal(page, initial_url)
        except Exception:
            logger.debug("_wait_for_boss_login 判定异常", exc_info=True)

        elapsed = clock() - start
        # 最小等待之后再认「in」：跳转类信号在前 20 秒里不可信
        if signal == "in" and elapsed >= min_wait:
            print(f"  ✅ 检测到登录成功（{int(elapsed)}s）")
            return "in"

        sleep(2)
    return "timeout"


def crawl_boss(
    keywords: List[str] = None,
    cities: List[str] = None,
    target_count: int = 100,
    cancel_event=None,
    task_id: int = None,
    page_interval: float = 2.0,
    pages_per_keyword_city: int = 5,
    headless: bool = False,
    login_only: bool = False,
    **kwargs,
) -> List[dict]:
    """
    BOSS直聘采集入口函数。

    Args:
        keywords: 搜索关键词列表
        cities: 城市名称列表
        target_count: 目标采集数量
        cancel_event: 取消事件 (threading.Event)
        task_id: 任务ID（用于日志）
        page_interval: 翻页间隔秒数
        pages_per_keyword_city: 每个关键词+城市组合采集页数
        headless: 是否无头模式（BOSS 反爬强，不建议 headless）
        login_only: 仅打开登录页保存登录态，不采集

    Returns:
        岗位数据列表
    """
    if keywords is None:
        keywords = DEFAULT_KEYWORDS
    if cities is None:
        cities = ["北京", "上海", "杭州", "深圳"]

    try:
        from DrissionPage import ChromiumPage, ChromiumOptions
    except ImportError:
        raise RuntimeError("未安装 DrissionPage，请执行: pip install DrissionPage")

    # 启动浏览器
    co = ChromiumOptions()
    co.set_argument("--start-maximized")
    if headless:
        co.headless(True)

    # ★ 使用持久化 user_data_path 复用登录态
    # 类似 Playwright 的 launch_persistent_context，避免每次新浏览器实例
    from pathlib import Path
    import os
    boss_profile_dir = str(Path("data/.boss_profile").absolute())
    Path(boss_profile_dir).mkdir(parents=True, exist_ok=True)

    # ★ 清理上次异常退出遗留的锁文件（避免 PageDisconnectedError）
    # Chromium 异常退出后会在 profile 目录留下 SingletonLock 等锁文件，
    # 下次启动时检测到锁文件会导致浏览器连接异常
    for lock_file in ["SingletonLock", "SingletonCookie", "SingletonSocket"]:
        lock_path = Path(boss_profile_dir) / lock_file
        try:
            if lock_path.exists():
                lock_path.unlink()
                print(f"  🧹 清理锁文件: {lock_file}")
        except Exception:
            logger.debug("crawl_boss 处忽略异常", exc_info=True)

    co.set_user_data_path(boss_profile_dir)
    co.auto_port()  # 自动分配端口，避免端口冲突

    print(f"[任务{task_id}] 启动浏览器（profile: {boss_profile_dir}）...")
    page = None
    try:
        page = ChromiumPage(co)
    except Exception as e:
        # profile 可能损坏，删除整个 profile 目录后重试
        print(f"  ⚠️ 浏览器启动失败（{e}），清理 profile 目录后重试...")
        try:
            import shutil
            shutil.rmtree(boss_profile_dir, ignore_errors=True)
            Path(boss_profile_dir).mkdir(parents=True, exist_ok=True)
            page = ChromiumPage(co)
        except Exception as e2:
            raise RuntimeError(f"浏览器启动失败（已重试）: {e2}")

    # 仅登录模式：打开登录页，等待检测登录成功，保存 cookie
    if login_only:
        print("[BOSS直聘] 登录模式")
        print("  浏览器即将打开登录页，请手动完成登录")
        print("  登录成功后会自动检测并保存登录态")
        print()
        try:
            # ★ 先打开登录页（而不是首页），这样 URL 含 login 关键词
            page.get("https://www.zhipin.com/web/user/?ka=header-login")
            print("🌐 已打开登录页，请在浏览器中完成登录（最多等待 180 秒）...")

            # 记录初始 URL（登录页 URL）
            login_initial_url = page.url
            print(f"  当前登录页 URL: {login_initial_url}")

            status = _wait_for_boss_login(page, login_initial_url)

            # 保存 cookie（检测到登录就存，避免误判时丢失 profile 里已有的登录态）
            # ★ 浏览器已关闭时跳过：DrissionPage 取 cookie 会抛 PageDisconnectedError，
            # 那会变成一个和「没登录成功」无关的 500，把真实原因盖掉。
            # profile 目录里的登录态由浏览器自身落盘，关窗不影响。
            if status == "closed":
                print("  ⚠️ 浏览器已关闭，跳过 cookie 落盘（profile 中的登录态可能已保留）")
            else:
                cookie_file = "data/boss_cookies.json"
                count = _save_cookies(page, cookie_file)
                print(f"  Cookie 已保存: {count} 个 -> {cookie_file}")

            if status == "in":
                print("  ✅ 登录态已保存（cookie + profile 双重持久化）")
            else:
                # ★ 如实上报：此前未登录也静默 return []，API 回「登录态已保存」误导用户。
                if status == "closed":
                    reason = (
                        "浏览器已关闭，未检测到登录成功标识。"
                        "若你确认刚才已登录成功（关窗太快没赶上检测），"
                        "可直接试采集：profile 里的登录态通常还在；"
                        "否则请重新预热并在页面出现「我的简历 / 退出登录」后等待自动收尾"
                    )
                else:
                    reason = (
                        f"登录等待超时（{BOSS_LOGIN_TIMEOUT_S}秒），未检测到登录成功标识，"
                        "请在浏览器中完成登录后重试"
                    )
                print(f"  ⚠️ {reason}")
                from core.exceptions import ExceptionFactory
                raise ExceptionFactory.login_not_detected(
                    platform="BOSS直聘", reason=reason
                )
        finally:
            try:
                page.quit()
            except Exception:
                logger.debug("crawl_boss 处忽略异常", exc_info=True)
        return []

    # ★ 不依赖 profile 持久化，无条件加载 cookie 文件恢复登录态
    # DrissionPage 的 set_user_data_path 在以下场景不会真正复用 profile：
    #   1. 系统中已有 Chrome 实例运行（DrissionPage 可能接管已有实例）
    #   2. auto_port 分配新端口时启动的是全新浏览器
    #   3. profile 锁残留清理后，profile 目录可能被重置
    #   4. Windows 下 Chromium profile 跨实例复用不稳定
    # cookie 文件是 JSON 格式，可以明确控制加载和保存，最可靠
    cookie_file = "data/boss_cookies.json"
    from pathlib import Path

    all_rows = []        # 边采边去重，这里存的就是「唯一岗位」
    seen_keys = set()    # 去重键：job_title|company（与原来的结尾去重保持一致）
    raw_total = 0        # 原始条数（含重复），用来解释唯一数为什么小于原始数
    first_run = True

    def _extend_unique(new_rows) -> int:
        """边采边去重，返回新增条数。

        停止条件必须和返回值同口径：原来按「含重复的累计」判断 target，最后却
        返回去重结果，于是 target=1000 只拿到 446，而界面上看不出任何异常 ——
        两个口径之间隔着一个只存在于终端的 print。
        """
        added = 0
        for row in new_rows:
            key = f"{row.get('job_title', '')}|{row.get('company', '')}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            all_rows.append(row)
            added += 1
        return added

    def _is_logged_in(page) -> bool:
        """检测页面是否真正已登录（通过登录后独有的元素判断）"""
        try:
            # 未登录标志1: 存在"登录/注册"按钮
            login_btn = page.ele(
                "css:.btn-login, css:[class*='login-btn'], css:[class*='sign-in'], "
                "css:.sign-in, css:[class*='btn-signin']",
                timeout=2
            )
            if login_btn:
                return False
            # 未登录标志2: URL 含 login/signin
            current_url = (page.url or "").lower()
            if "login" in current_url or "signin" in current_url or "/user/?" in current_url:
                return False
            # 已登录标志1: 页头用户头像/用户菜单
            avatar = page.ele(
                "css:.user-nav, css:[class*='user-info'], css:[class*='user-avatar'], "
                "css:.nav-figure, css:[class*='nav-figure'], "
                "css:[class*='header-user'], css:[class*='user-head']",
                timeout=2
            )
            if avatar:
                return True
            # 已登录标志2: 存在"退出登录"或"我的主页"等已登录菜单项
            my_menu = page.ele("text:我的主页", timeout=1) or page.ele("text:退出登录", timeout=1)
            if my_menu:
                return True
            # 兜底：无法确定时返回 False（触发 cookie 加载，避免误判为已登录）
            return False
        except Exception:
            return False  # 检测异常时视为未登录，触发 cookie 加载

    try:
        # ★ 登录态检测也包在 try-finally 中，确保异常时浏览器被关闭
        page.get("https://www.zhipin.com/")
        time.sleep(3)

        # 无条件加载 cookie 文件（即使 profile 已保存登录态，加载 cookie 也是幂等的）
        if Path(cookie_file).exists():
            print(f"  📥 加载 cookie 文件恢复登录态: {cookie_file}")
            loaded = _load_cookies(page, cookie_file)
            if loaded:
                # 重新导航让 cookie 生效（refresh 可能不够，用 get 强制重新加载）
                page.get("https://www.zhipin.com/")
                time.sleep(3)
                if _is_logged_in(page):
                    print(f"  ✅ Cookie 恢复登录态成功")
                else:
                    print(f"  ⚠️ Cookie 加载后仍未登录，可能 cookie 已过期")
                    print(f"  💡 请重新调用 /crawl/login 预热登录（BOSS直聘）")
                    return []
            else:
                print("  ❌ Cookie 文件加载失败，请先调用 /crawl/login 预热登录")
                return []
        else:
            # 没有 cookie 文件，尝试依赖 profile 持久化
            if _is_logged_in(page):
                print("  ✅ profile 登录态有效（无 cookie 文件）")
            else:
                print("  ❌ 未找到 cookie 文件且 profile 未保存登录态")
                print(f"  💡 请先调用 /crawl/login 预热登录（BOSS直聘），cookie 将保存到 {cookie_file}")
                return []

        for keyword in keywords:
            if cancel_event and cancel_event.is_set():
                print(f"[任务{task_id}] 任务被取消")
                break

            pages_per_city = pages_per_keyword_city
            if keyword in ["大模型应用开发", "AI应用开发", "Agent开发", "智能体开发", "大模型算法工程师"]:
                pages_per_city = pages_per_keyword_city + 2

            for city_name in cities:
                if cancel_event and cancel_event.is_set():
                    break

                if len(all_rows) >= target_count:
                    print(f"[任务{task_id}] 已达到目标数量 {target_count}，停止")
                    break

                city_code = CITY_CODES.get(city_name, CITY_CODES["全国"])

                try:
                    rows = _crawl_keyword_city(
                        page=page,
                        keyword=keyword,
                        city_name=city_name,
                        city_code=city_code,
                        pages=pages_per_city,
                        page_interval=page_interval,
                        cancel_event=cancel_event,
                    )

                    # 第一次采集可能因为登录导致 0 条，重试一次
                    if not rows and first_run:
                        print(f"[任务{task_id}] 首次采集 0 条，可能刚完成登录，重试...")
                        time.sleep(2)
                        rows = _crawl_keyword_city(
                            page=page,
                            keyword=keyword,
                            city_name=city_name,
                            city_code=city_code,
                            pages=pages_per_city,
                            page_interval=page_interval,
                            cancel_event=cancel_event,
                        )

                    first_run = False
                    raw_total += len(rows)
                    added = _extend_unique(rows)
                    print(
                        f"[任务{task_id}] {keyword} | {city_name} -> 有效 {len(rows)} 条，"
                        f"新增唯一 {added} 条，累计唯一 {len(all_rows)} 条"
                    )

                except Exception as e:
                    print(f"[任务{task_id}] 采集失败: {keyword} | {city_name} | {e}")
                    continue

            if len(all_rows) >= target_count:
                break

    finally:
        # ★ 确保浏览器被关闭（避免 profile 目录被锁）
        try:
            page.quit()
        except Exception:
            logger.debug("_is_logged_in 处忽略异常", exc_info=True)

    # all_rows 已经是去重后的结果（边采边去重），这里不再重算 —— 重算会让
    # 「停止条件」和「最终产物」重新变成两套口径，正是这次问题的成因
    unique_rows = all_rows
    if raw_total:
        dup_rate = (1 - len(unique_rows) / raw_total) * 100
        summary = (
            f"[任务{task_id}] BOSS采集完成：唯一 {len(unique_rows)} 条 / 目标 {target_count}"
            f"（原始累计 {raw_total} 条，重复率 {dup_rate:.0f}%）"
        )
    else:
        summary = f"[任务{task_id}] BOSS采集完成：唯一 0 条 / 目标 {target_count}（一条都没采到）"
    print(summary)
    logger.info(summary)

    # job_url 是下游硬需求（RAG 来源卡片跳转、城市研究的「链接可追溯」），
    # 一旦接口字段改名就会静默全空，所以在这里显式报出来。
    missing_url = sum(1 for r in unique_rows if not r.get("job_url"))
    if missing_url:
        warn = (f"[任务{task_id}] ⚠️ {missing_url}/{len(unique_rows)} 条无 job_url："
                f"joblist 接口未返回可识别的岗位 ID（已尝试 encryptJobId/jobId）")
        print(warn)
        logger.warning(warn)

    return unique_rows[:target_count]


def _load_cookies(page, cookie_file: str) -> bool:
    """从 JSON 文件加载 cookie 到 DrissionPage（复用登录态）

    DrissionPage set.cookies 要求字段名为 expiry（不是 expires），
    这里做兼容转换，支持旧版 cookie 文件。
    """
    import json
    from pathlib import Path

    p = Path(cookie_file)
    if not p.exists():
        return False

    try:
        cookies = json.loads(p.read_text(encoding="utf-8"))
        if not cookies:
            return False

        # 规范化字段名：expires → expiry（DrissionPage 要求）
        normalized = []
        for c in cookies:
            item = {
                "name": c.get("name", ""),
                "value": c.get("value", ""),
                "domain": c.get("domain", ""),
                "path": c.get("path", "/"),
                "httpOnly": c.get("httpOnly", False),
                "secure": c.get("secure", False),
                "sameSite": c.get("sameSite", "Lax"),
            }
            # 优先用 expiry，兼容旧文件的 expires 字段
            expiry = c.get("expiry", c.get("expires", -1))
            if isinstance(expiry, (int, float)) and expiry > 0:
                item["expiry"] = int(expiry)
            normalized.append(item)

        # 只保留 BOSS 域名的 cookie（避免其他域名 cookie 干扰）
        boss_cookies = [c for c in normalized if "zhipin.com" in (c.get("domain") or "")]
        if not boss_cookies:
            print(f"  ⚠️ cookie 文件中未找到 zhipin.com 域名的 cookie")
            return False

        print(f"  📦 加载 {len(boss_cookies)} 个 BOSS cookie")
        page.set.cookies(boss_cookies)
        return True
    except Exception as e:
        print(f"  ⚠️ 加载 cookie 失败: {e}")
        return False


def _save_cookies(page, cookie_file: str) -> int:
    """保存 DrissionPage 的 cookie 到 JSON 文件

    统一用 expiry 字段名（DrissionPage 标准），兼容旧版 expires 字段读取。
    """
    import json
    from pathlib import Path

    try:
        cookies = page.cookies(all_domains=True)
        cookie_list = []
        for c in cookies:
            # 只保存 BOSS 域名的 cookie（减少文件大小，避免干扰）
            domain = c.get("domain", "")
            if "zhipin.com" not in domain:
                continue
            item = {
                "name": c.get("name", ""),
                "value": c.get("value", ""),
                "domain": domain,
                "path": c.get("path", "/"),
                "expiry": c.get("expiry", c.get("expires", -1)),
                "httpOnly": c.get("httpOnly", False),
                "secure": c.get("secure", False),
                "sameSite": c.get("sameSite", "Lax"),
            }
            cookie_list.append(item)
        Path(cookie_file).parent.mkdir(parents=True, exist_ok=True)
        Path(cookie_file).write_text(json.dumps(cookie_list, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(cookie_list)
    except Exception as e:
        print(f"  ⚠️ 保存 cookie 失败: {e}")
        return 0


def _wait_for_login(page, timeout: int = 120, is_background: bool = False):
    """
    检测是否需要登录，等待用户手动完成登录。
    返回 True 表示登录成功或无需登录，False 表示超时。
    当 is_background=True 且检测到需要登录时，立即返回 False，不阻塞等待。
    """
    current_url = page.url

    # 检查是否在登录页
    if "login" in current_url or "signin" in current_url:
        if is_background:
            print("⚠️ 检测到需要登录，后台任务不等待，请先调用 /crawl/login 预热登录")
            return False

        print("\n" + "=" * 50)
        print("⚠️  BOSS 直聘要求登录")
        print("请在弹出的浏览器中手动登录")
        print("登录成功后会自动继续采集")
        print("=" * 50 + "\n")

        # 等待用户登录完成（URL 变为非登录页）
        start = time.time()
        while time.time() - start < timeout:
            time.sleep(2)
            current_url = page.url
            if "login" not in current_url and "signin" not in current_url:
                print("✅ 登录成功，继续采集...")
                time.sleep(2)
                return True

        print("❌ 登录超时")
        return False

    # 检查页面是否有登录弹窗（仅检查登录弹窗/modal，不检查页面导航文字）
    # BOSS 页头始终有"登录"文字，用 text:登录 会误判 → 改用弹窗专用选择器
    try:
        login_modal = page.ele(
            "css:.login-modal, css:.login-popup, css:.dialog-login, "
            "css:[class*='login-dialog'], css:[class*='login-modal'], "
            "css:.guide-login, css:.boss-login",
            timeout=2
        )
        if login_modal:
            if is_background:
                print("⚠️ 检测到登录弹窗，后台任务不等待，请先调用 /crawl/login 预热登录")
                return False
            print("\n⚠️  检测到登录弹窗，请手动登录...")
            start = time.time()
            while time.time() - start < timeout:
                time.sleep(2)
                # 检查弹窗是否消失
                try:
                    still_login = page.ele(
                        "css:.login-modal, css:.login-popup, css:.dialog-login, "
                        "css:[class*='login-dialog'], css:[class*='login-modal']",
                        timeout=1
                    )
                    if not still_login:
                        print("✅ 登录成功，继续采集...")
                        time.sleep(2)
                        return True
                except Exception:
                    print("✅ 登录成功，继续采集...")
                    time.sleep(2)
                    return True
    except Exception:
        pass  # 没有登录弹窗，正常

    return True  # 无需登录



def _detect_risk_page(page) -> bool:
    """
    风控熔断检测：检查当前页面是否被 BOSS 风控拦截。
    返回 True 表示已被风控，应立即停止采集。
    """
    try:
        current_url = (page.url or "").lower()
        if any(kw in current_url for kw in BOSS_CONFIG.risk_url_keywords):
            return True
        try:
            body_text = page.run_js(f"() => document.body ? document.body.innerText.slice(0, {BOSS_CONFIG.risk_sample_length}) : ''") or ""
            if body_text and any(kw in body_text for kw in BOSS_CONFIG.risk_page_text):
                return True
        except Exception:
            logger.debug("_detect_risk_page 处忽略异常", exc_info=True)
    except Exception:
        logger.debug("_detect_risk_page 处忽略异常", exc_info=True)
    return False


# BOSS 列表页的分页器：结果多时才出现「下一页」箭头，结果少时干脆没有
_PAGER_NEXT_SELECTORS = (
    "css:.options-pages .ui-icon-arrow-right",
    "css:.options-pages a:last-child",
    "css:.pager-next",
    "css:a[ka*='page-next']",
)

# 等一页接口响应的上限。原来是 30 秒：翻页一旦失效，每个组合要白等 4 次，
# 40 个组合就是 80 分钟纯浪费，而日志里只会留下一个「采集完成」。
PAGE_WAIT_TIMEOUT = 15


def _goto_next_page(page) -> str:
    """翻到下一页，返回实际采用的方式；找不到任何入口时返回空串。

    不能只靠滚动：首屏数据少的时候页面根本不够高，`scroll.to_bottom()`
    不会触发任何新请求，监听器只能干等到超时 —— 这正是「每个组合只出
    首屏一页、target=1000 只回 446」的现场。所以先找分页器，再退回滚动。
    """
    for selector in _PAGER_NEXT_SELECTORS:
        try:
            btn = page.ele(selector, timeout=1)
            if btn and btn.states.is_enabled:
                btn.click()
                return "分页按钮"
        except Exception:
            continue

    try:
        page.scroll.to_bottom()
        time.sleep(0.6)
        # 补一次滚轮：首屏条数少时，一次性滚到底可能不触发懒加载
        page.scroll.down(600)
        return "滚动"
    except Exception:
        return ""


def _crawl_keyword_city(
    page, keyword: str, city_name: str, city_code: str,
    pages: int, page_interval: float, cancel_event=None,
) -> List[dict]:
    """采集单个关键词+城市的组合"""
    rows = []
    encoded_keyword = quote(keyword)

    url = (
        f"https://www.zhipin.com/web/geek/jobs"
        f"?query={encoded_keyword}&city={city_code}"
    )

    # 确保监听器启动
    try:
        page.listen.start("joblist")
    except Exception:
        try:
            page.listen.stop()
            page.listen.start("joblist")
        except Exception:
            logger.debug("_crawl_keyword_city 处忽略异常", exc_info=True)

    page.get(url)
    time.sleep(3)

    # 检测登录
    if not _wait_for_login(page, is_background=True):
        print(f"登录失败，跳过: {keyword} | {city_name}")
        return rows

    # 登录后重新导航（BOSS 登录后可能跳转到首页）
    current_url = page.url
    if "geek/jobs" not in current_url:
        print("登录后重新导航到搜索页...")
        try:
            page.listen.stop()
            page.listen.start("joblist")
        except Exception:
            logger.debug("_crawl_keyword_city 处忽略异常", exc_info=True)
        page.get(url)
        time.sleep(3)

    pages_done = 0
    raw_count = 0
    end_reason = "页数用尽"

    for page_num in range(1, pages + 1):
        if cancel_event and cancel_event.is_set():
            end_reason = "任务取消"
            break

        # 采集前检测风控
        if _detect_risk_page(page):
            end_reason = f"第{page_num}页命中风控"
            break

        try:
            resp = page.listen.wait(timeout=PAGE_WAIT_TIMEOUT)
        except Exception:
            # 等不到新响应 = 翻页没触发。继续等下一轮只会白烧时间，
            # 而且会让「每组合只出 1 页」这件事完全静默。
            end_reason = f"第{page_num}页无响应（{PAGE_WAIT_TIMEOUT}s 超时）"
            break

        try:
            job_list = resp.response.body.get("zpData", {}).get("jobList", [])
        except Exception as exc:
            end_reason = f"第{page_num}页解析失败：{type(exc).__name__}"
            break

        if not job_list:
            end_reason = f"第{page_num}页返回空列表"
            break

        pages_done = page_num
        raw_count += len(job_list)
        for job in job_list:
            row = _boss_job_to_row(job, city_name)
            if _is_valid_row(row):
                rows.append(row)

        print(f"第{page_num}页: 原始 {len(job_list)} 条，有效累计 {len(rows)} 条")

        if page_num >= pages:
            break

        # 长停顿
        if BOSS_CONFIG.should_long_pause(page_num):
            pause_duration = BOSS_CONFIG.get_long_pause_duration()
            print(f"  ... 已采集 {page_num} 页，休息 {pause_duration:.1f}秒 ...")
            time.sleep(pause_duration)

        how = _goto_next_page(page)
        if not how:
            end_reason = f"第{page_num}页后找不到翻页入口"
            break
        time.sleep(BOSS_CONFIG.get_page_interval())

    # 这一行是「为什么只采到 N 条」的唯一答案来源，必须同时进日志：
    # print 只活在启动后端的那个终端窗口里，关掉就查不到了
    summary = (
        f"[BOSS] {keyword} | {city_name}: {pages_done} 页，"
        f"原始 {raw_count} 条 → 有效 {len(rows)} 条 | 结束原因：{end_reason}"
    )
    print(summary)
    logger.info(summary)

    return rows












