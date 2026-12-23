# -*- coding: utf-8 -*-
"""预热登录端到端：中途关掉浏览器，预热必须立刻结束而不是转到超时。

这是用户实际报告的路径：「点预热登录 → 浏览器弹出来 → 手动关掉 →
请求一直不结束」。前面的单测只钉判据，这里钉**整条 login_only** 的收尾耗时。
"""
import threading
import time

import pytest

from core.exceptions import AppException
from services.crawlers.playwright_base import PlaywrightCrawler


def _make_crawler(profile_dir: str, cookie_file: str) -> PlaywrightCrawler:
    return PlaywrightCrawler(
        platform_name="回放平台",
        cookie_file=cookie_file,
        search_url_template="data:text/html,<h1>search</h1>",
        api_url_pattern="",
        login_url="data:text/html,<h1>请登录</h1>",
        headless=False,
        enable_stealth=False,
        enable_human_behavior=False,
        use_persistent_context=True,
        profile_dir=profile_dir,
    )


def _match_by_profile(profile: str) -> list:
    """找出 cmdline 里带本用例唯一 profile 路径的 Chromium 根进程。"""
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
    return targets


def _kill_by_profile(profile: str) -> int:
    killed = 0
    for proc in _match_by_profile(profile):
        try:
            proc.terminate()
            killed += 1
        except psutil.NoSuchProcess:
            continue
    return killed


def _chromium_available() -> bool:
    """探测本机能否启动 Playwright Chromium（无 GUI / 未装浏览器则 False）。"""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            browser.close()
        return True
    except Exception:
        return False


def test_login_only_returns_right_after_browser_closed(tmp_path):
    pytest.importorskip("psutil")
    # 真浏览器 e2e：无头/无 GUI 的 CI 上 Chromium 起不来，此时跳过而不是判红。
    # 有浏览器时全程照常跑，判据不变。
    if not _chromium_available():
        pytest.skip("本机无可用 Chromium，跳过真浏览器关窗 e2e")

    profile = str(tmp_path / "prof")
    crawler = _make_crawler(profile, str(tmp_path / "cookies.json"))

    result = {}

    def _run():
        started = time.time()
        try:
            crawler.login_only()
            result["outcome"] = "returned_true"
        except AppException as exc:  # 预期：如实上报未检测到登录
            result["outcome"] = "app_exception"
            result["message"] = exc.message
            result["code"] = exc.code
        except Exception as exc:  # 不该走到这里
            result["outcome"] = f"unexpected:{type(exc).__name__}: {exc}"
        result["elapsed"] = time.time() - started

    t = threading.Thread(target=_run, daemon=True)
    t.start()

    # 等浏览器进程出现（启动耗时不定，不能靠固定 sleep 猜）
    deadline = time.time() + 30
    while time.time() < deadline and not _match_by_profile(profile):
        time.sleep(0.3)
    assert _match_by_profile(profile), "浏览器没起来，无法测关窗收尾"

    # 等 goto + 5 秒页面稳定结束、真正进入登录轮询：
    # 太早杀会把 launch_persistent_context 打断，测到的就不是轮询收尾了
    time.sleep(8)
    killed = _kill_by_profile(profile)
    assert killed, "关窗时没匹配到浏览器进程"

    killed_at = time.time()
    t.join(timeout=45)
    assert not t.is_alive(), "关掉浏览器后 login_only 仍未结束（还在空转）"

    elapsed_after_close = time.time() - killed_at
    assert result["outcome"] == "app_exception", (
        f"关窗后应如实抛登录失败，实际：{result}"
    )
    assert "浏览器已关闭" in result.get("message", ""), (
        f"提示语应说明浏览器已关闭，实际：{result.get('message')}"
    )
    # 关窗到返回：判据 1 秒一轮 + 收尾，给 8 秒余量（远小于 120 秒超时）
    assert elapsed_after_close < 8, (
        f"关窗后用了 {elapsed_after_close:.1f}s 才返回，用户体验仍是「卡住」"
    )
