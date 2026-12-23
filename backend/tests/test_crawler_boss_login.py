# -*- coding: utf-8 -*-
"""BOSS 预热登录的登录态判定守卫。

取证（第 41 轮）：`crawl_boss(login_only=True)` 原来**只认 URL** ——
「URL 变了且不含 login/signin/user」即判定登录成功，且没有任何最小等待。
BOSS 登录页是前端路由（`/web/user/?ka=header-login`），页面自己就会跳转，
于是跳转瞬间就「成功」，窗口被提前关掉、存下来的 cookie 是未登录态；
采集端表现为「cookie 有、岗位一条也采不到」，而终端还打印「登录态已保存」。

与 AGENTS §4.3「预热登录防误判」的要求对齐后：**文案优先（退出登录/我的简历 vs
登录/注册）、URL 兜底、前 20 秒不认「已登录」**。这组用例钉住这四条。
"""
import pytest

from services.crawlers import boss_crawler as bc

LOGIN_URL = "https://www.zhipin.com/web/user/?ka=header-login"
HOME_URL = "https://www.zhipin.com/"


class _Body:
    def __init__(self, text):
        self.text = text


class _Page:
    """DrissionPage 的最小替身：只提供 ele() 与 url。"""

    def __init__(self, text="", url=LOGIN_URL, broken=False):
        self._text = text
        self.url = url
        self._broken = broken

    def ele(self, *_a, **_k):
        if self._broken:
            raise RuntimeError("页面已关闭")
        return _Body(self._text) if self._text else None


class _Clock:
    """可注入的假时钟：真等 180 秒没法写测试。"""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_text_marker_wins_over_url():
    """文案说已登录，URL 还停在登录页 —— 必须判 in（前端路由不换 URL 也要认）。"""
    assert bc._boss_login_signal(_Page("我的简历 消息 退出登录", LOGIN_URL), LOGIN_URL) == "in"


def test_logged_out_text_beats_inviting_url():
    """文案说未登录时，URL 看起来再像首页也不能判 in —— 否则提前关窗。"""
    page = _Page("首页 登录/注册 立即登录", HOME_URL)
    assert bc._boss_login_signal(page, LOGIN_URL) == "out"


def test_url_is_the_fallback_when_text_unreadable():
    """文案读不出来（iframe / 弹层）时回落到 URL 判据，不能直接崩。"""
    assert bc._boss_login_signal(_Page("", HOME_URL), LOGIN_URL) == "in"
    assert bc._boss_login_signal(_Page("", LOGIN_URL), LOGIN_URL) == "out"


def test_ele_exception_does_not_break_detection():
    """取文案抛异常（页面被关）也必须安静降级到 URL，而不是让整个登录流程炸掉。"""
    assert bc._boss_login_signal(_Page(broken=True, url=HOME_URL), LOGIN_URL) == "in"


def test_min_wait_blocks_premature_success():
    """
    前 20 秒即使信号是 in 也不能收工：那是页面自己跳转造成的假阳性。
    20 秒之后才允许判定成功。
    """
    clock = _Clock()
    page = _Page("退出登录", HOME_URL)

    assert bc._wait_for_boss_login(
        page, LOGIN_URL, sleep=clock.sleep, clock=clock.time
    ) == "in"
    assert clock.t >= bc.BOSS_LOGIN_MIN_WAIT, (
        f"在 {clock.t}s 就判定登录成功，小于最小等待 {bc.BOSS_LOGIN_MIN_WAIT}s"
    )
    assert clock.t < bc.BOSS_LOGIN_TIMEOUT_S


def test_never_logged_in_times_out():
    """一直未登录：等满超时返回 timeout，由调用方保存 cookie 并给出可排查的提示。"""
    clock = _Clock()
    page = _Page("登录/注册", LOGIN_URL)

    assert bc._wait_for_boss_login(
        page, LOGIN_URL, sleep=clock.sleep, clock=clock.time
    ) == "timeout"
    assert clock.t >= bc.BOSS_LOGIN_TIMEOUT_S


class _DeadPage(_Page):
    """模拟「用户手动关掉浏览器」：DrissionPage 的 states.is_alive 变 False。"""

    class _States:
        is_alive = False

    def __init__(self):
        super().__init__("", LOGIN_URL)
        self.states = self._States()


def test_closed_browser_ends_immediately():
    """
    关掉浏览器必须立刻收尾。

    回归：原来 `_wait_for_boss_login` 没有任何存活检测，页面关闭后
    `_boss_login_signal` 抛的 PageDisconnectedError 被 except 静默吞掉，
    循环继续 sleep 到 180 秒超时 —— 用户看到的是「关了浏览器，预热还在转」。
    """
    clock = _Clock()
    status = bc._wait_for_boss_login(
        _DeadPage(), LOGIN_URL, sleep=clock.sleep, clock=clock.time
    )
    assert status == "closed"
    assert clock.t == 0, f"关窗后还空等了 {clock.t}s 才收尾"


def test_states_error_treated_as_closed():
    """存活探测本身抛异常（驱动已断）也必须判为已关闭，而不是当成「还活着」。"""

    class _BoomStates:
        @property
        def is_alive(self):
            raise RuntimeError("PageDisconnectedError: 连接已断开")

    page = _Page("", LOGIN_URL)
    page.states = _BoomStates()
    clock = _Clock()
    assert bc._wait_for_boss_login(
        page, LOGIN_URL, sleep=clock.sleep, clock=clock.time
    ) == "closed"
    assert clock.t == 0


def test_login_only_uses_the_wait_helper():
    """守卫：登录分支必须走 `_wait_for_boss_login`，退回内联 URL 循环就是又一次误判。"""
    import inspect

    src = inspect.getsource(bc.crawl_boss)
    assert "_wait_for_boss_login" in src
    assert 'login" not in current_url' not in src, "内联 URL 判定又回来了"
