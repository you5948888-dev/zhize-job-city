# -*- coding: utf-8 -*-
"""预热登录的登录态判定（v2.9.1）。

为什么要有这组用例：旧实现拿一组**写死的 class 选择器**判定「已登录」，而那组选择器
只对 BOSS / 猎聘的 DOM 成立。智联首页是**站内弹窗登录**，URL 不含 login、DOM 也对不上，
实测两次预热登录都只走到「已到等待时限」（等满 300 秒），日志里一次「检测到已登录」都没有 ——
用户感受就是「卡在预热登录，浏览器不自己关」。

现在判据改成「页面可见文案 + cookie 票据兜底」，这组用例钉住四条：
  1. 登录后的文案（退出登录 / 我的简历）必须判定为已登录；
  2. 未登录文案（登录/注册）必须判定为未登录；
  3. cookie 只能在**文案给不出结论**时兜底，不能把「明显未登录」翻成已登录；
  4. 页面被用户关掉时必须抛出来，让 login_only 立刻收尾（不能空转到超时）。
"""
import pytest

from services.crawlers.playwright_base import PlaywrightCrawler


class _Page:
    def __init__(self, text="", closed=False):
        self._text = text
        self._closed = closed

    def evaluate(self, _script):
        if self._closed:
            # Playwright 关闭后的真实异常文案，login_only 靠它识别「用户关窗」
            raise Exception("Target page, context or browser has been closed")
        return self._text


class _Context:
    def __init__(self, names=()):
        self._names = list(names)

    def cookies(self):
        return [{"name": n, "value": "x"} for n in self._names]


def _crawler(**attrs):
    """只测判定逻辑，不走 __init__（那会建 profile 目录、依赖真实路径）。"""
    c = PlaywrightCrawler.__new__(PlaywrightCrawler)
    for k, v in attrs.items():
        setattr(c, k, v)
    return c


def test_login_detected_by_page_text():
    c = _crawler()
    assert c._login_signal(_Page("我的简历 消息 退出登录"), _Context()) == "in"


def test_logged_out_detected_by_page_text():
    c = _crawler()
    assert c._login_signal(_Page("首页 登录/注册 立即登录"), _Context()) == "out"


def test_cookie_is_only_a_fallback():
    """文案说得清就不看 cookie；文案说未登录时，cookie 命中也不能翻盘。"""
    c = _crawler(login_cookie_marks=("zp_login",))
    assert c._login_signal(_Page(""), _Context(["zp_login_token"])) == "in"
    assert c._login_signal(_Page("登录/注册"), _Context(["zp_login_token"])) == "out"


def test_no_signal_returns_empty():
    c = _crawler()
    assert c._login_signal(_Page("随便一个页面，没有任何登录相关文案"), _Context()) == ""


def test_closed_page_raises_for_early_exit():
    """用户手动关窗：必须抛出，login_only 据此立刻收尾（旧实现 except pass 吞掉了）。"""
    c = _crawler()
    with pytest.raises(Exception) as exc:
        c._login_signal(_Page(closed=True), _Context())
    assert PlaywrightCrawler._is_closed_error(exc.value)


def test_closed_error_matching():
    assert PlaywrightCrawler._is_closed_error(Exception("Target page, context or browser has been closed"))
    assert PlaywrightCrawler._is_closed_error(Exception("Browser has been closed"))
    assert not PlaywrightCrawler._is_closed_error(Exception("Timeout 30000ms exceeded"))


def test_zhilian_registers_its_own_cookie_marks():
    """智联必须带上自己的兜底票据名，否则只能靠文案（首页文案有时会被弹窗整页盖住）。"""
    from services.crawlers.zhilian_crawler import _build_crawler

    crawler = _build_crawler(headless=True)
    assert crawler.login_cookie_marks, "智联没配 cookie 兜底票据"
    assert crawler.login_url.startswith("https://www.zhaopin.com"), "智联登录是站内弹窗，入口必须是主页"
