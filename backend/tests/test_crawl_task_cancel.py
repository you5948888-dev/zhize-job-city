# -*- coding: utf-8 -*-
"""采集任务「取消」与「僵尸任务回收」的守卫测试。

背景：采集跑在**后台线程**里，线程随进程退出而消失，但 DB 里的
`pending`/`running` 不会跟着变。历史事故：task #75 停在 running 5 天，
点「取消」接口返回 200、刷新后照旧是 running —— 因为旧实现以
「进程内有没有这个任务」为准，没有就什么都不做。

现在锁定三条契约：
  1. 取消以**数据库状态**为准，只要还是 pending/running 就必须落库终结；
  2. 真在跑的线程要同时收到停止信号（不能只改状态让它继续跑）；
  3. 启动时把「DB 说在跑、进程里没有」的行收成中断，且幂等、不碰已终结状态。

全部用 SQLite 内存库 + 假线程注册表：不联网、不启动浏览器、不依赖 MySQL。
"""
import json
import threading
from datetime import datetime

import pytest

from database.session import Base
from models.job import CrawlTask
from models.user import User
from services import crawl_service


@pytest.fixture
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def clean_registry():
    """运行态注册表是模块级全局变量，不清理会串味到其他用例。"""
    with crawl_service._task_lock:
        crawl_service._running_tasks.clear()
    yield
    with crawl_service._task_lock:
        crawl_service._running_tasks.clear()


def _task(db, status="running", **kw):
    task = CrawlTask(
        platform="BOSS直聘",
        keywords=json.dumps(["大模型应用"], ensure_ascii=False),
        cities=json.dumps(["杭州"], ensure_ascii=False),
        target_count=50,
        status=status,
        **kw,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _admin():
    return User(username="admin", password_hash="x", role="admin")


# ==================== 取消：以 DB 状态为准 ====================

def test_cancel_orphan_running_task_marks_cancelled(db):
    """线程已不在（重启后）也必须落库为 cancelled，否则按钮永远是「取消」。"""
    from api.routes.jobs import cancel_crawl_task

    task = _task(db, status="running", finished_at=None)

    result = cancel_crawl_task(task.id, user=_admin(), db=db)

    db.refresh(task)
    assert result["status"] == "cancelled"
    assert result["was_running"] is False, "进程内没有线程，必须如实告知前端"
    assert task.status == "cancelled"
    assert task.finished_at is not None, "不写 finished_at，任务列表会显示「采集中，耗时未知」"
    assert "线程已退出" in (task.error_message or ""), "必须说明是「只改了状态」，不是真的停下了"


def test_cancel_pending_task_is_allowed(db):
    """排队中（pending）同样该能停：旧前端只给 running 显示取消，pending 只能干等。"""
    from api.routes.jobs import cancel_crawl_task

    task = _task(db, status="pending")

    result = cancel_crawl_task(task.id, user=_admin(), db=db)

    db.refresh(task)
    assert result["status"] == "cancelled"
    assert task.status == "cancelled"


def test_cancel_alive_task_sets_stop_signal(db):
    """真在跑时必须同时发停止信号，否则状态显示已取消、后台还在开浏览器采集。"""
    from api.routes.jobs import cancel_crawl_task

    task = _task(db, status="running")
    event = threading.Event()
    with crawl_service._task_lock:
        crawl_service._running_tasks[task.id] = event

    result = cancel_crawl_task(task.id, user=_admin(), db=db)

    assert result["was_running"] is True
    assert event.is_set(), "取消必须真的通知到后台线程"
    db.refresh(task)
    assert task.status == "cancelled"


def test_cancel_terminal_task_is_noop(db):
    """已终结的任务不改状态、不覆盖 finished_at，返回「无需取消」。"""
    from api.routes.jobs import cancel_crawl_task

    done_at = datetime(2026, 10, 20, 9, 0, 0)
    task = _task(db, status="completed", finished_at=done_at, collected_count=12)

    result = cancel_crawl_task(task.id, user=_admin(), db=db)

    db.refresh(task)
    assert result["status"] == "completed"
    assert "无需取消" in result["message"]
    assert task.finished_at == done_at, "已完成的任务不能被取消操作改写"
    assert task.collected_count == 12


def test_cancel_missing_task_raises_not_found(db):
    from api.routes.jobs import cancel_crawl_task
    from core.exceptions import NotFoundException

    with pytest.raises(NotFoundException):
        cancel_crawl_task(999999, user=_admin(), db=db)


# ==================== 启动回收 ====================

def test_recover_marks_orphans_as_interrupted(db):
    """重启后 DB 说在跑、进程里没有的行，必须收敛成中断。"""
    running = _task(db, status="running", started_at=datetime(2026, 10, 19, 8, 0, 0))
    pending = _task(db, status="pending")

    fixed = crawl_service.recover_stale_tasks(db)

    assert fixed == 2
    for task in (running, pending):
        db.refresh(task)
        assert task.status == "failed"
        assert task.finished_at is not None
        assert "已退出" in (task.error_message or "")


def test_recover_skips_task_with_live_thread(db):
    """当前进程里真在跑的任务不能误伤 —— 否则热重载会把正常采集判成失败。"""
    task = _task(db, status="running")
    with crawl_service._task_lock:
        crawl_service._running_tasks[task.id] = threading.Event()

    fixed = crawl_service.recover_stale_tasks(db)

    assert fixed == 0
    db.refresh(task)
    assert task.status == "running"


def test_recover_keeps_terminal_states_and_is_idempotent(db):
    """已完成/已取消/已失败一律不动；再跑一次必须一条都不改。"""
    completed = _task(db, status="completed", finished_at=datetime(2026, 10, 21, 9, 0, 0))
    cancelled = _task(db, status="cancelled", finished_at=datetime(2026, 10, 22, 9, 0, 0))

    assert crawl_service.recover_stale_tasks(db) == 0
    assert crawl_service.recover_stale_tasks(db) == 0

    db.refresh(completed)
    db.refresh(cancelled)
    assert completed.status == "completed"
    assert cancelled.status == "cancelled"
