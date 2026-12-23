# -*- coding: utf-8 -*-
"""预热登录「手动关闭浏览器」的收尾守卫。

问题（v2.13 实测）：点「预热登录」后手动关掉浏览器窗口，请求一直转到
120 秒超时才返回。

探针实测（本机 Playwright 1.45 / Chromium 1124）：
  - 硬杀 Chromium 进程后 12 秒，`page.is_closed()` 仍是 False、
    `context.pages` 仍是 2 —— 本地状态靠 CDP 事件更新，不可依赖；
  - `Page.url` 读的是本地缓存，关掉后仍返回旧 URL，**永远不抛异常**；
  - 唯一可靠的是主动往返：`page.evaluate` 立即抛 TargetClosedError（0.01s）。

所以 `_browser_gone` 以「主动往返」为主判据，本地状态只当零成本辅助。
这组用例钉住这个结论，防止有人把判据改回 page.url 或 is_closed。
"""
import time

import pytest

from services.crawlers.playwright_base import PlaywrightCrawler


class _Closed(Exception):
    """伪造 Playwright 的 TargetClosedError 文案（判定靠关键字，不靠类型）。"""


class _FakePage:
    def __init__(self, closed=False, eval_error=None):
        self._closed = closed
        self._eval_error = eval_error
        self.eval_calls = 0

    def is_closed(self) -> bool:
        return self._closed

    def evaluate(self, *_a, **_k):
        self.eval_calls += 1
        if self._eval_error:
            raise self._eval_error
        return 1


class _FakeBrowser:
    def __init__(self, connected=True):
        self._connected = connected

    def is_connected(self) -> bool:
        return self._connected


class _FakeContext:
    def __init__(self, pages=None, browser=None):
        self.pages = pages if pages is not None else []

    # browser 属性：持久化 context 下为 None
        self.browser = browser


def test_open_page_is_not_gone():
    page = _FakePage()
    ctx = _FakeContext(pages=[page], browser=_FakeBrowser(connected=True))
    assert PlaywrightCrawler._browser_gone(page, ctx) is False
    assert page.eval_calls == 1, "应通过主动往返探测一次"


def test_closed_page_is_gone():
    assert PlaywrightCrawler._browser_gone(_FakePage(closed=True), _FakeContext()) is True


def test_no_pages_is_gone():
    """标签全关（进程还驻留）：pages 为空即判关闭。"""
    page = _FakePage()
    ctx = _FakeContext(pages=[], browser=_FakeBrowser(connected=True))
    assert PlaywrightCrawler._browser_gone(page, ctx) is True


def test_disconnected_browser_is_gone():
    page = _FakePage()
    ctx = _FakeContext(pages=[page], browser=_FakeBrowser(connected=False))
    assert PlaywrightCrawler._browser_gone(page, ctx) is True


def test_page_none_is_gone():
    assert PlaywrightCrawler._browser_gone(None, _FakeContext()) is True


def test_state_probe_error_counts_as_gone():
    """状态探测本身抛错（驱动已断）不能当成「还活着」。"""

    class _BoomPage:
        def is_closed(self):
            raise RuntimeError("Target page, context or browser has been closed")

    assert PlaywrightCrawler._browser_gone(_BoomPage(), _FakeContext()) is True


def test_target_closed_from_evaluate_is_gone():
    """主判据：evaluate 抛 TargetClosedError 即为已关闭（硬杀进程后的真实表现）。"""
    page = _FakePage(
        eval_error=_Closed("Page.evaluate: Target page, context or browser has been closed")
    )
    assert PlaywrightCrawler._browser_gone(page, _FakeContext(pages=[page])) is True


def test_navigation_error_does_not_mean_gone():
    """
    evaluate 因「页面正在导航」抛错不算关闭 —— 否则用户点登录跳转的瞬间
    就会被判成关窗，预热直接失败。
    """
    page = _FakePage(
        eval_error=_Closed("Execution context was destroyed, most likely because of a navigation")
    )
    assert PlaywrightCrawler._browser_gone(page, _FakeContext(pages=[page])) is False


def test_real_close_is_detected(tmp_path):
    """真机：杀掉 Chromium 进程后，判据必须在 10 秒内翻转为「已关闭」。"""
    pytest.importorskip("psutil")
    from playwright.sync_api import sync_playwright

    profile = str(tmp_path / "preheat_profile")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=profile,
            headless=True,
            args=["--no-first-run", "--no-default-browser-check"],
        )
        page = ctx.new_page()
        page.goto("data:text/html,<h1>preheat</h1>", wait_until="domcontentloaded")
        assert PlaywrightCrawler._browser_gone(page, ctx) is False

        url_before = page.url
        _kill_chromium_of(profile)

        deadline = time.time() + 10
        while time.time() < deadline:
            if PlaywrightCrawler._browser_gone(page, ctx):
                break
            time.sleep(0.2)
        else:
            pytest.fail("关掉浏览器后 _browser_gone 仍未判出关闭，预热会空转到超时")

        # 钉住 page.url 的真相：关闭后仍返回旧值（这就是它不能当判据的原因）
        try:
            assert page.url == url_before
        except Exception:
            pytest.fail(
                "page.url 关闭后改为抛异常了？判据仍应保留主动往返，"
                "因为本地状态在硬杀场景下不会更新"
            )


def _kill_chromium_of(profile: str) -> None:
    """杀掉指定 profile 的 Chromium 根进程，等价于用户点窗口的 ×。

    ★ 只杀 cmdline 里带**本用例唯一 profile 路径**的 chromium，且跳过
    `--type=` 子进程。profile 为空时直接失败，绝不「杀所有 chrome」——
    那会连用户自己开的浏览器一起关掉。
    """
    import psutil

    assert profile, "profile 路径不能为空，否则会误杀无关浏览器"
    targets = []
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name not in ("chromium.exe", "chrome.exe", "headless_shell.exe"):
                continue
            cmd = " ".join(proc.info.get("cmdline") or [])
            if profile not in cmd or "--type=" in cmd:
                continue
            targets.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    assert targets, f"没找到 profile={profile} 的 Chromium 进程，无法模拟关闭"
    for proc in targets:
        try:
            proc.terminate()
        except psutil.NoSuchProcess:
            pass
