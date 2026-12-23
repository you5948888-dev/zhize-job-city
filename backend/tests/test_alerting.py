# -*- coding: utf-8 -*-
"""ERROR 告警通道（v2.10.1）的守卫测试。

痛点：改口径前 ERROR 只写 `app.log`，没人主动翻 = 不存在，真出事只能等用户说页面坏了。

这组用例钉住三条「否则告警系统自己会变成故障源」的约束：
  1. **聚合**：同一类错误在窗口内只落一条，带 count（否则一个循环能把表刷满）；
  2. **防递归**：`log_service` / `core.alerting` 自己的 ERROR 不进桶（写库失败 → 告警 → 又写库）；
  3. **不阻塞**：`emit()` 只往内存计数，落库在 flush 时做。
"""
import logging

import pytest

from core.alerting import AlertHandler


def _error(name: str, msg: str) -> logging.LogRecord:
    return logging.LogRecord(name, logging.ERROR, __file__, 1, msg, None, None)


@pytest.fixture()
def handler(monkeypatch):
    h = AlertHandler(window_s=300)
    persisted = []
    monkeypatch.setattr(h, "_persist", lambda bucket: persisted.append(bucket) or True)
    h.persisted = persisted
    return h


def test_same_error_is_aggregated_into_one_bucket(handler):
    for _ in range(5):
        handler.emit(_error("crawler.boss", "反爬触发，本次采集中断"))

    assert handler.pending() == 1
    handler.flush_due(force=True)

    assert len(handler.persisted) == 1
    assert handler.persisted[0]["count"] == 5
    assert handler.pending() == 0


def test_different_loggers_are_separate(handler):
    handler.emit(_error("crawler.boss", "反爬触发"))
    handler.emit(_error("rag.service", "反爬触发"))

    assert handler.pending() == 2
    handler.flush_due(force=True)
    assert len(handler.persisted) == 2


def test_self_loggers_do_not_feed_back(handler):
    """写库失败会 logger.error → 若不拦截，就会「告警触发告警」无限循环。"""
    handler.emit(_error("log_service", "告警落库失败"))
    handler.emit(_error("core.alerting", "flush 异常"))

    assert handler.pending() == 0


def test_busy_flag_blocks_recursive_emit(handler):
    """落库过程中的日志不能再进桶（线程内重入防护）。"""
    handler._local.busy = True
    try:
        handler.emit(_error("crawler.liepin", "boom"))
    finally:
        handler._local.busy = False

    assert handler.pending() == 0


def test_window_not_expired_keeps_bucket(handler):
    """窗口没结束不落库：否则「一个错误刷 5 分钟」会被拆成 5 条告警。"""
    handler.emit(_error("crawler.boss", "持续失败"))
    handler.flush_due(force=False)

    assert handler.persisted == []
    assert handler.pending() == 1


def test_only_error_level_is_captured():
    """WARNING 不进告警桶（handler 的 level 过滤在 `handle()` 里，`emit()` 是裸入口）。"""
    h = AlertHandler(window_s=300)
    h.handle(logging.LogRecord("crawler.boss", logging.WARNING, __file__, 1, "warn", None, None))
    assert h.pending() == 0

    h.handle(logging.LogRecord("crawler.boss", logging.ERROR, __file__, 1, "boom", None, None))
    assert h.pending() == 1
