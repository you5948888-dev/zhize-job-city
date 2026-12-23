# -*- coding: utf-8 -*-
"""
Playwright Stealth 集成模块
参考 playwright-stealth 项目（https://github.com/Matthrews/playwright-stealth），
为所有平台爬虫提供统一的反检测能力。

核心能力：
  1. 注入 evasion 脚本，覆盖 navigator.webdriver、chrome.runtime 等几十个检测点
  2. 提供真实设备画像（UA + viewport + 语言 + 时区 + WebGL 一致对齐）
  3. 自动应用 stealth 到 BrowserContext

依赖：playwright-stealth（pip install playwright-stealth）
若未安装则降级为手动注入基础 evasion 脚本，保证可用。
"""
import random
from typing import Optional

from core.logger import get_logger

logger = get_logger("stealth_helper")


# ===== 真实设备画像池 =====
# 每个 profile 的 UA / viewport / 语言 / 时区必须组合一致，避免指纹矛盾
DEVICE_PROFILES = [
    {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "viewport": {"width": 1920, "height": 1080},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "platform": "Win32",
        "webgl_vendor": "Google Inc. (NVIDIA)",
        "webgl_renderer": "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/130.0.0.0 Safari/537.36"
        ),
        "viewport": {"width": 1440, "height": 900},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "platform": "Win32",
        "webgl_vendor": "Google Inc. (Intel)",
        "webgl_renderer": "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "viewport": {"width": 1536, "height": 864},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "platform": "MacIntel",
        "webgl_vendor": "Google Inc. (Apple)",
        "webgl_renderer": "ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
    },
    {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
            "Gecko/20100101 Firefox/128.0"
        ),
        "viewport": {"width": 1366, "height": 768},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "platform": "Win32",
        "webgl_vendor": "Google Inc. (Intel)",
        "webgl_renderer": "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
]


# ===== 基础 evasion 脚本（playwright-stealth 不可用时的降级方案）=====
_BASE_EVASION_SCRIPT = """
// 隐藏 webdriver 标志
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// 伪造 plugins
Object.defineProperty(navigator, 'plugins', {
    get: () => [
        { name: 'PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chrome PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chromium PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Microsoft Edge PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'WebKit built-in PDF', filename: 'internal-pdf-viewer', description: 'Portable Document Format' }
    ]
});

// 伪造 languages
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en-US', 'en'] });

// 伪造 chrome.runtime
window.chrome = window.chrome || {};
window.chrome.runtime = window.chrome.runtime || {};

// 修复 permissions API
const originalQuery = window.navigator.permissions && window.navigator.permissions.query;
if (originalQuery) {
    window.navigator.permissions.query = (parameters) => (
        parameters.name === 'notifications'
            ? Promise.resolve({ state: Notification.permission })
            : originalQuery(parameters)
    );
}
"""


# ===== WebGL 指纹对齐脚本 =====
def _webgl_evasion_script(vendor: str, renderer: str) -> str:
    """注入 WebGL 厂商/渲染器，与其他指纹对齐"""
    return f"""
// 伪造 WebGL 厂商和渲染器
const getParameter = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(parameter) {{
    if (parameter === 37445) return '{vendor}';
    if (parameter === 37446) return '{renderer}';
    return getParameter.call(this, parameter);
}};
if (typeof WebGL2RenderingContext !== 'undefined') {{
    const getParameter2 = WebGL2RenderingContext.prototype.getParameter;
    WebGL2RenderingContext.prototype.getParameter = function(parameter) {{
        if (parameter === 37445) return '{vendor}';
        if (parameter === 37446) return '{renderer}';
        return getParameter2.call(this, parameter);
    }};
}}
"""


def get_random_profile() -> dict:
    """随机获取一个真实设备画像"""
    return random.choice(DEVICE_PROFILES)


def apply_stealth(context, profile: Optional[dict] = None) -> dict:
    """
    为 BrowserContext 应用 stealth 配置。
    优先使用 playwright-stealth 库；不可用时降级为手动注入 evasion 脚本。

    Args:
        context: Playwright BrowserContext
        profile: 指定设备画像，None 则随机选一个

    Returns:
        实际使用的 profile
    """
    if profile is None:
        profile = get_random_profile()

    # 注入基础 evasion 脚本（每个新页面加载时执行）
    base_script = _BASE_EVASION_SCRIPT + _webgl_evasion_script(
        profile.get("webgl_vendor", "Google Inc. (NVIDIA)"),
        profile.get("webgl_renderer", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660)"),
    )
    # 注入 platform 一致性
    base_script += f"\nObject.defineProperty(navigator, 'platform', {{ get: () => '{profile.get('platform', 'Win32')}' }});"

    context.add_init_script(base_script)

    # 尝试使用 playwright-stealth 库增强
    try:
        from playwright_stealth import Stealth

        stealth = Stealth()
        # playwright-stealth 1.0+ 提供 apply_stealth_sync / apply_stealth_async
        if hasattr(stealth, "apply_stealth_sync"):
            stealth.apply_stealth_sync(context)
        elif hasattr(stealth, "apply_stealth_async"):
            # 同步上下文调用 async 方法不可行，跳过
            pass
        else:
            # 旧版 API
            try:
                stealth.apply(context)
            except Exception:
                # 反检测没应用上 = 被封风险上升，属于「能用但变脆」，必须能在日志里看见
                logger.warning("playwright-stealth 应用失败，降级到基础 evasion", exc_info=True)
    except ImportError:
        # 降级到基础 evasion（add_init_script 注入），采集能跑但更容易被识别
        logger.warning("playwright-stealth 未安装，反检测降级为基础 evasion")
    except Exception:
        # 其他异常不阻断采集，但一定要留痕：这是「本轮采集可能更容易触发风控」的信号
        logger.warning("stealth 初始化异常，反检测能力可能不完整", exc_info=True)

    return profile


def get_launch_args() -> list:
    """
    返回 Chromium 启动参数，降低被检测概率。
    可直接传给 p.chromium.launch(args=...)
    """
    return [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-blink-features=AutomationControlled",
        "--disable-features=IsolateOrigins,site-per-process",
        "--disable-infobars",
        "--window-size=1920,1080",
        "--disable-extensions",
        "--disable-default-apps",
        "--no-first-run",
        "--disable-dev-shm-usage",
    ]


def build_context_options(profile: Optional[dict] = None) -> dict:
    """
    返回 new_context() 的参数字典。
    可直接传给 browser.new_context(**opts)
    """
    if profile is None:
        profile = get_random_profile()

    return {
        "user_agent": profile["user_agent"],
        "viewport": profile["viewport"],
        "locale": profile["locale"],
        "timezone_id": profile["timezone_id"],
        "java_script_enabled": True,
        "ignore_https_errors": True,
    }
