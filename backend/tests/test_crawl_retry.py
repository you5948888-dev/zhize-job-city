# -*- coding: utf-8 -*-
"""
采集失败重试的守卫测试。

全部使用假 crawler：不联网、不启动浏览器、不依赖 MySQL。
重试逻辑被抽成纯函数正是因为这一点——真实爬虫失败场景不可控且不可复现。
"""
import threading

import pytest

from services.crawl_service import CrawlCancelled, call_crawler_with_retry


def test_retry_recovers_on_second_attempt():
    """瞬时故障（反爬拦截/网络抖动）重试一次即可成功。"""
    calls = []

    def flaky(**kwargs):
        calls.append(kwargs.get("platform"))
        if len(calls) == 1:
            raise RuntimeError("反爬拦截")
        return [{"job_title": "大模型开发"}]

    rows = call_crawler_with_retry(
        flaky, {"platform": "BOSS直聘"}, threading.Event(), max_retries=3, backoff=0
    )

    assert rows == [{"job_title": "大模型开发"}]
    assert len(calls) == 2
    assert calls[0] == "BOSS直聘", "重试必须带上原参数"


def test_retry_exhausts_and_raises_last_error():
    """持续失败必须在上限处停手，不能无限重试。"""
    calls = []

    def always_fail(**kwargs):
        calls.append(1)
        raise RuntimeError("页面结构变化")

    with pytest.raises(RuntimeError, match="页面结构变化"):
        call_crawler_with_retry(
            always_fail, {}, threading.Event(), max_retries=3, backoff=0
        )

    assert len(calls) == 3, f"应恰好尝试 3 次，实际 {len(calls)} 次"


def test_single_attempt_when_max_retries_is_one():
    """max_retries=1 等价于关闭重试。"""
    calls = []

    def fail(**kwargs):
        calls.append(1)
        raise ValueError("boom")

    with pytest.raises(ValueError):
        call_crawler_with_retry(fail, {}, threading.Event(), max_retries=1, backoff=0)

    assert len(calls) == 1


def test_cancel_before_first_attempt_skips_crawler():
    """已取消的任务不该再启动爬虫（避免多开一个浏览器窗口）。"""
    called = []
    cancel = threading.Event()
    cancel.set()

    def crawler(**kwargs):
        called.append(1)
        return []

    with pytest.raises(CrawlCancelled):
        call_crawler_with_retry(crawler, {}, cancel, max_retries=3, backoff=0)

    assert called == []


def test_cancel_during_backoff_stops_retry():
    """退避等待期间取消，应立即中止而不是傻等完再重试。"""
    cancel = threading.Event()
    calls = []

    def fail_once(**kwargs):
        calls.append(1)
        threading.Timer(0.05, cancel.set).start()
        raise RuntimeError("网络抖动")

    with pytest.raises(CrawlCancelled):
        call_crawler_with_retry(fail_once, {}, cancel, max_retries=5, backoff=0.5)

    assert len(calls) == 1, "取消之后不应再发起重试"


def test_backoff_is_progressive():
    """退避应递增（backoff*1、backoff*2…），避免固定间隔把目标站点打得更狠。"""
    waits = []
    cancel = threading.Event()

    class FakeEvent(threading.Event):
        def wait(self, timeout=None):
            waits.append(round(timeout, 3))
            return False

    def fail(**kwargs):
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        call_crawler_with_retry(fail, {}, FakeEvent(), max_retries=3, backoff=2.0)

    assert waits == [2.0, 4.0], f"退避序列不符合预期：{waits}"
