# -*- coding: utf-8 -*-
"""研究任务状态接口的守卫测试（v2.9）。

研究跑在后台线程里，用户可能在任意页面：切走、刷新、关标签都不该让进度消失。
`/research/status` 必须能回答三件事：
  1. 现在有没有任务在跑；
  2. 跑到第几步、已经跑了多久；
  3. 事件游标走到哪（`last_seq`）—— 前端据此续播，不重复也不丢帧。
"""
import time

import pytest

from services.advisor import task_manager


class _User:
    def __init__(self, uid: int):
        self.id = uid


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    task_manager.reset()
    # 内存为空时会去库里捞「最近一天的任务」，单测不该依赖数据库
    monkeypatch.setattr(task_manager, "_db_last_task", lambda uid: None)
    yield
    task_manager.reset()


def _register_running(uid: int, task_id: int = -1) -> task_manager.Task:
    task = task_manager.Task(id=task_id, user_id=uid, question="做后端开发，去杭州还是郑州")
    task.snapshot = {
        "current_step": 1,
        "plan": [{"index": 1, "title": "采集岗位", "status": "done"}],
        "logs": ["[job] 杭州 命中 3 条"],
        "jobs": [{"city": "杭州", "company": "A"}],
        "costs": [],
        "incomes": [],
    }
    with task_manager._lock:
        task_manager._tasks[task.id] = task
        task_manager._user_running[uid] = task.id
    return task


def test_status_returns_false_when_idle():
    assert task_manager.status(990002) == {"running": False}


def test_status_reports_progress_of_running_task():
    uid = 990001
    task = _register_running(uid)
    task.started -= 5.0  # 模拟已经跑了 5 秒

    data = task_manager.status(uid)

    assert data["running"] is True
    assert data["current_step"] == 1
    assert data["question"].startswith("做后端开发")
    assert data["jobs"][0]["city"] == "杭州"
    assert data["elapsed_ms"] >= 5000
    # 断线重连要用的游标
    assert data["last_seq"] == task.seq
    # 内部计时用的单调时钟不能漏给前端
    assert "started_monotonic" not in data


def test_status_carries_report_id_after_finish():
    """跑完之后仍能在保留期内查到终态与 report_id，页面回来看得见结果。"""
    uid = 990003
    task = _register_running(uid)
    task.status = "succeeded"
    task.finished = time.monotonic()
    task.report_id = 4321
    task.seq = 7

    data = task_manager.status(uid)

    assert data["running"] is False
    assert data["status"] == "succeeded"
    assert data["report_id"] == 4321
    assert data["last_seq"] == 7


def test_second_request_is_rejected_with_step_hint():
    """
    并发发起时不能只说「请求太频繁」：用户明明只点了一次。
    真实原因是有个后台任务在跑，错误信息必须把这一点和当前进度说清楚。
    """
    uid = 990004
    _register_running(uid)

    with pytest.raises(task_manager.TaskBusy) as exc:
        task_manager.start(uid, "做后端开发，去北京还是上海")

    message = str(exc.value)
    assert "进行中" in message
    assert "第 2 步" in message, "错误信息应带上当前步骤，才能解释用户为什么被拒"


def test_check_cancelled_only_fires_when_event_is_set():
    """取消是「节点边界」生效：没有 cancel_event 的调用（CLI/单测）必须完全无感。"""
    import threading

    from services.advisor.cancel import TaskCancelled, check_cancelled

    event = threading.Event()
    check_cancelled({})                      # 无字段：空操作
    check_cancelled({"cancel_event": None})  # None：空操作
    check_cancelled({"cancel_event": event}) # 未置位：空操作

    event.set()
    with pytest.raises(TaskCancelled):
        check_cancelled({"cancel_event": event})


def test_run_setup_failure_releases_slot(monkeypatch):
    """#193：导入/trace 等前置步骤异常也必须收尾，不能让用户槽位永久泄漏。"""
    uid = 990005
    task = _register_running(uid)

    def boom(_tid):
        raise RuntimeError("trace setup boom")

    monkeypatch.setattr("core.trace.set_trace_id", boom)
    monkeypatch.setattr(task_manager, "_db_finish", lambda *a, **k: None)

    task_manager._run(task)

    data = task_manager.status(uid)
    assert data["running"] is False
    assert data["status"] == "failed"
    assert "trace setup boom" in data["error"]
    assert uid not in task_manager._user_running
    assert any("error" in frame for _seq, frame in task.events)
