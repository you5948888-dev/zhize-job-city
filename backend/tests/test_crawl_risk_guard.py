# -*- coding: utf-8 -*-
"""
采集风控闸门守卫测试：并发上限 / 同平台冷却 / 风控异常不重试。

全部纯逻辑：用假 crawler 与临时改写模块级状态，不联网、不启浏览器、不连 MySQL。
"""
import threading
import time

import pytest

from services import crawl_service
from services.crawl_service import (
    CrawlRejected,
    call_crawler_with_retry,
    _is_risk_error,
    mark_platform_cooldown,
    precheck_admission,
)


@pytest.fixture(autouse=True)
def _isolate_gate_state(monkeypatch):
    """每个用例隔离闸门状态与配置，避免互相污染。"""
    monkeypatch.setattr(crawl_service, "_running_tasks", {})
    monkeypatch.setattr(crawl_service, "_platform_cooldown_until", {})
    monkeypatch.setattr(crawl_service.settings, "CRAWL_MAX_CONCURRENT", 2)
    monkeypatch.setattr(crawl_service.settings, "CRAWL_PLATFORM_COOLDOWN", 300)
    yield


# ===== 风控信号识别 =====

def test_is_risk_error_matches_keywords():
    assert _is_risk_error(RuntimeError("触发安全验证，请稍后重试")) is True
    assert _is_risk_error(Exception("Security Verification")) is True
    assert _is_risk_error(ValueError("429 Too Many Requests")) is True
    assert _is_risk_error(RuntimeError("页面结构变化")) is False


def test_risk_error_is_not_retried():
    """风控异常必须立刻抛出，不重试——越重试越容易被封。"""
    calls = []

    def blocked(**kwargs):
        calls.append(1)
        raise RuntimeError("访问过于频繁")

    with pytest.raises(RuntimeError, match="访问过于频繁"):
        call_crawler_with_retry(
            blocked, {}, threading.Event(), max_retries=5, backoff=0
        )
    assert len(calls) == 1, f"风控异常只应尝试 1 次，实际 {len(calls)} 次"


def test_non_risk_error_still_retries():
    """普通瞬时故障保持原有重试行为，不能被风控逻辑误伤。"""
    calls = []

    def flaky(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("网络抖动")
        return [{"job_title": "AI工程师"}]

    rows = call_crawler_with_retry(
        flaky, {}, threading.Event(), max_retries=3, backoff=0
    )
    assert len(calls) == 2
    assert rows == [{"job_title": "AI工程师"}]


# ===== 并发闸门 =====

def test_concurrency_gate_rejects_when_full():
    with crawl_service._task_lock:
        crawl_service._running_tasks[1] = threading.Event()
        crawl_service._running_tasks[2] = threading.Event()
    with pytest.raises(CrawlRejected, match="并发已满"):
        precheck_admission("BOSS直聘")


def test_concurrency_gate_allows_below_limit():
    with crawl_service._task_lock:
        crawl_service._running_tasks[1] = threading.Event()
    precheck_admission("BOSS直聘")  # 不抛异常


def test_concurrency_gate_disabled_when_zero(monkeypatch):
    monkeypatch.setattr(crawl_service.settings, "CRAWL_MAX_CONCURRENT", 0)
    with crawl_service._task_lock:
        for i in range(10):
            crawl_service._running_tasks[i] = threading.Event()
    precheck_admission("BOSS直聘")


# ===== 同平台冷却 =====

def test_cooldown_rejects_same_platform_only():
    mark_platform_cooldown("智联")
    with pytest.raises(CrawlRejected, match="冷却期"):
        precheck_admission("智联")
    precheck_admission("牛客")  # 其他平台不受影响


def test_cooldown_expires_after_window(monkeypatch):
    monkeypatch.setattr(crawl_service.settings, "CRAWL_PLATFORM_COOLDOWN", 30)
    with crawl_service._task_lock:
        crawl_service._platform_cooldown_until["智联"] = time.monotonic() - 1
    precheck_admission("智联")  # 已过期，放行


def test_cooldown_disabled_when_zero(monkeypatch):
    monkeypatch.setattr(crawl_service.settings, "CRAWL_PLATFORM_COOLDOWN", 0)
    assert mark_platform_cooldown("智联") == 0
    precheck_admission("智联")  # 关闭冷却后不打标、不拒绝
