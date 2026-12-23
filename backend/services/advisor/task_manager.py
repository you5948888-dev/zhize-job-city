# -*- coding: utf-8 -*-
"""城市择居后台任务管理器：把「执行」与「观察」彻底拆开。

以前的形状是 `POST /research` 直接返回 SSE，研究跑在这次 HTTP 响应里：
浏览器一刷新、一关标签、一断网，Starlette 就取消流式任务，
`graph.stream` 在下一个节点边界停住 —— 两三分钟和二十来次搜索额度白费。

现在：
    POST /research            → 立刻返回 202 + task_id，后台线程开跑
    GET  /research/stream     → 订阅进度（带 since 游标，可重放）
    GET  /research/status     → 不订阅也能知道跑到哪、跑完没有
    POST /research/{id}/cancel→ 节点边界停止

三条边界（都已定稿）：
1. **单实例、进程内**：任务表与事件缓冲都在本进程；抽 `start/subscribe/status/cancel`
   这一层接口，将来换 Redis 只替换本文件实现，路由与前端不动。
2. **完成态保留 `ADVISOR_TASK_RETENTION_S`（默认 600s）**：报告本身已进
   research_reports，内存只给「刚跑完那一下」的重放兜底。
3. **全局最多 `ADVISOR_MAX_CONCURRENT_TASKS`（默认 4）个任务**：一次研究要打
   20 多次搜索 + 十几次 LLM，不限并发等于把额度交给用户的手指。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterator, Optional

from services.advisor.cancel import TaskCancelled, check_cancelled
from services.advisor.config import env_int, get_env

logger = logging.getLogger(__name__)

RETENTION_S = env_int("ADVISOR_TASK_RETENTION_S", 600)
MAX_CONCURRENT = env_int("ADVISOR_MAX_CONCURRENT_TASKS", 4)
# 事件缓冲上限：一次研究实际只推十几个 progress，500 足够覆盖重放；
# 超出后丢最旧的，订阅方按 since 落到缓冲区起点继续，不会卡死
MAX_EVENTS = 500
# 无新事件时的心跳间隔：中间最长有 1 分多钟没有任何事件，
# 不发送心跳的话，浏览器/反代会把空闲连接当成死连接掐掉
HEARTBEAT_S = 15.0


class TaskBusy(RuntimeError):
    """同一用户已有任务在跑。"""


class TooManyTasks(RuntimeError):
    """全局并发已满。"""


class TaskNotFound(RuntimeError):
    """任务不存在，或不属于当前用户。"""


@dataclass
class Task:
    id: int
    user_id: int
    question: str
    status: str = "running"                 # running / succeeded / failed / cancelled
    started: float = field(default_factory=time.monotonic)
    started_at: datetime = field(default_factory=datetime.now)
    finished: Optional[float] = None
    events: deque = field(default_factory=lambda: deque(maxlen=MAX_EVENTS))
    seq: int = 0
    snapshot: dict = field(default_factory=dict)
    report_id: Optional[int] = None
    error: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)
    cond: threading.Condition = field(default_factory=threading.Condition)


_lock = threading.Lock()
_tasks: dict[int, Task] = {}
_user_running: dict[int, int] = {}          # user_id -> task_id（仅运行中）
_user_latest: dict[int, int] = {}           # user_id -> 最近一次任务（保留期内）
_fallback_id = 0


# ============================================================ 对外：生命周期

def start(user_id: int, question: str) -> Task:
    """登记任务并起后台线程。拒绝时抛 TaskBusy / TooManyTasks。"""
    global _fallback_id

    with _lock:
        if user_id in _user_running:
            # 注意：这里已经持锁，提示文案必须用「不加锁」的版本，否则死锁
            raise TaskBusy(_busy_hint_locked(_user_running[user_id]))
        running = sum(1 for t in _tasks.values() if t.status == "running")
        if running >= MAX_CONCURRENT:
            raise TooManyTasks(
                f"当前已有 {running} 个研究在跑（上限 {MAX_CONCURRENT}），请稍后再发起"
            )
        _fallback_id -= 1
        task_id = _db_create(user_id, question) or _fallback_id
        task = Task(id=task_id, user_id=user_id, question=question)
        _tasks[task.id] = task
        _user_running[user_id] = task.id

    threading.Thread(
        target=_run, args=(task,), name=f"advisor-task-{task.id}", daemon=True
    ).start()
    logger.info(f"[task] 研究任务已提交 id={task.id} user={user_id}")
    return task


def cancel(task_id: int, user_id: int) -> dict:
    """置取消位；真正的停止发生在下一个节点边界。"""
    task = _owned(task_id, user_id)
    if task.status != "running":
        return {"cancelled": False, "status": task.status, "task_id": task.id}

    task.cancel_event.set()
    # 立即回一帧「正在停止」：当前节点可能还要跑几十秒，
    # 不给反馈的话用户会以为按钮没生效，然后再点几次
    _emit(task, "cancelling", {"message": "正在停止（等当前步骤跑完）"})
    return {"cancelled": True, "status": "cancelling", "task_id": task.id}


def status(user_id: int) -> dict:
    """当前/最近一次任务的进度快照。没有任务时回 {running: False}。"""
    with _lock:
        task = _pick_task(user_id)

    if task is None:
        last = _db_last_task(user_id)
        if not last:
            return {"running": False}
        # 进程重启后内存是空的，但库里留着上一条 running 的痕迹（启动时已改标 interrupted）
        return {
            "running": False,
            "task_id": last.get("id"),
            "status": last.get("status"),
            "question": last.get("question"),
            "last_status": last.get("status"),
        }

    # 先铺进度快照，再写权威字段：快照里的 elapsed_ms 是「上次推事件时」的值，
    # 直接 update 会把它盖在实时耗时上，前端看到的秒数就会冻在上一帧
    data = dict(task.snapshot or {})
    data.update({
        "running": task.status == "running",
        "task_id": task.id,
        "status": task.status,
        "question": task.question,
        "last_seq": task.seq,
        "elapsed_ms": int(((task.finished or time.monotonic()) - task.started) * 1000),
    })
    if task.report_id:
        data["report_id"] = task.report_id
    if task.error:
        data["error"] = task.error
    return data


def subscribe(task_id: int, user_id: int, since: int = 0) -> Iterator[str]:
    """订阅某个任务：先重放 seq > since 的历史帧，再跟着新帧走。

    任务已结束且历史播完就自然返回 —— 前端拿到 done/cancelled 后正常收流。
    归属校验**立即执行**（不在生成器内部）：否则 404 会在响应头发出之后才炸，
    前端只能看到一条断流，分不清是任务过期还是服务出错。
    """
    task = _owned(task_id, user_id)
    return _iter_events(task, max(0, int(since or 0)))


def _iter_events(task: Task, cursor: int) -> Iterator[str]:
    while True:
        with task.cond:
            pending = [(s, f) for s, f in task.events if s > cursor]
            done = task.status != "running"
            if not pending and not done:
                task.cond.wait(HEARTBEAT_S)
                pending = [(s, f) for s, f in task.events if s > cursor]
                done = task.status != "running"

        if not pending:
            if done:
                return
            yield ": ping\n\n"        # SSE 注释帧：只为保活，前端解析时自动跳过
            continue

        for seq, frame in pending:
            cursor = seq
            yield frame
        # 循环回去再看一眼是否已经结束（结束后可能还有最后一帧没取完）


def latest_task_id(user_id: int) -> Optional[int]:
    with _lock:
        task = _pick_task(user_id)
    return task.id if task else None


# ============================================================ 对外：重启恢复

def recover_stale() -> int:
    """启动时把库里遗留的 running 标成 interrupted，返回处理条数。

    为什么必须有：任务跑在进程内存里，服务一重启线程就没了，
    但库里那行还是 running —— 不清理的话「上次研究」永远显示进行中。
    """
    try:
        from database.session import SessionLocal
        from models.research_task import ResearchTask

        with SessionLocal() as db:
            rows = db.query(ResearchTask).filter(ResearchTask.status == "running").all()
            for row in rows:
                row.status = "interrupted"
                row.finished_at = datetime.now()
                row.error = "服务重启，任务已中断"
            if rows:
                db.commit()
            return len(rows)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[task] 回收中断任务失败（不影响启动）: {type(e).__name__}: {e}")
        return 0


def reset() -> None:
    """仅供测试：清空进程内登记（不影响库）。"""
    with _lock:
        _tasks.clear()
        _user_running.clear()
        _user_latest.clear()


# ============================================================ 内部：执行

def _run(task: Task) -> None:
    """后台线程主体：跑图、推事件、收尾。任何异常都不能把线程带崩。"""
    started = time.monotonic()
    last_step = -2
    last_state: Optional[dict] = None

    try:
        # 导入与 trace 设置同样在 try 内：任一失败若不收尾，
        # _user_running 槽位永远占着，该用户后续所有研究都会被 TaskBusy 拒绝
        from services.advisor.graph.builder import graph

        # 线程级 trace：contextvar 不跨线程，不设的话整段研究日志都是 "-"。
        # 用 adv{任务id} 而不是随机串：运维看见这一行就知道属于哪个任务。
        # 线程是「一任务一线程」，随任务结束销毁，不需要复位。
        from core.trace import set_trace_id

        set_trace_id(f"adv{task.id}")

        state = _new_state(task.question, task.cancel_event)
        for snap in graph.stream(
            state,
            config={
                "recursion_limit": int(get_env("RECURSION_LIMIT", "50")),
                "configurable": {"review": False},
            },
            stream_mode="values",
        ):
            last_state = snap
            # 节点之间也可能刚被取消：节点入口已经查过一次，这里再兜一次，
            # 避免「取消后仍推了一帧进度」这种观感问题
            check_cancelled(snap)

            if (snap.get("intent") or "") == "chat":
                _emit(task, "intent", {"intent": "chat", "reply": snap.get("chat_reply", "")})
                _finish(task, "succeeded")
                return

            current = snap.get("current_step", -1)
            if current != last_step and (snap.get("plan") or current >= 0):
                last_step = current
                payload = _snapshot(snap)
                task.snapshot = payload
                _emit(task, "progress", payload)

        if last_state is None:
            _emit(task, "error", {"message": "研究流程未产生任何输出"})
            _finish(task, "failed", error="流程未产生输出")
            return

        duration_ms = int((time.monotonic() - started) * 1000)
        from services.advisor.report_store import save_report

        report_id = save_report(task.user_id, last_state, duration_ms=duration_ms)

        _emit(task, "done", {
            "report_id": report_id,
            "duration_ms": duration_ms,
            "report": last_state.get("final_report") or "",
            "summary": last_state.get("report_summary") or {},
            "report_path": last_state.get("report_path") or "",
            "citations": last_state.get("citations") or [],
            **_snapshot(last_state),
        })
        _finish(task, "succeeded", report_id=report_id)

    except TaskCancelled:
        logger.info(f"[task] 研究已取消 id={task.id}")
        _emit(task, "cancelled", {"message": "已停止本次研究", "duration_ms": _elapsed_ms(task)})
        _finish(task, "cancelled")
    except Exception as exc:  # noqa: BLE001
        logger.error(f"[task] 研究流程异常 id={task.id}: {exc}", exc_info=True)
        _emit(task, "error", {"message": "研究流程执行失败，请稍后重试"})
        _finish(task, "failed", error=f"{type(exc).__name__}: {exc}"[:200])


def _emit(task: Task, event: str, payload: dict) -> None:
    """追加一帧事件并唤醒所有订阅者。帧格式与旧 SSE 完全一致。"""
    with task.cond:
        task.seq += 1
        frame = _sse(event, {**payload, "task_id": task.id, "seq": task.seq})
        task.events.append((task.seq, frame))
        task.cond.notify_all()


def _finish(task: Task, status: str, report_id: Optional[int] = None, error: str = "") -> None:
    """收尾：改状态、落库、释放用户槽位、安排过期清理。"""
    with _lock:
        task.status = status
        task.finished = time.monotonic()
        task.report_id = report_id
        task.error = error
        _user_running.pop(task.user_id, None)
        _user_latest[task.user_id] = task.id

    with task.cond:
        task.cond.notify_all()

    # 落库放在锁外：这是 IO，持着全局锁写库会卡住所有 status/start
    _db_finish(task.id, status, report_id, error)

    # 完成后保留一段时间供「切回来重放」；报告已落库，过期只清内存
    timer = threading.Timer(RETENTION_S, _retire, args=(task.id,))
    timer.daemon = True
    timer.start()
    logger.info(f"[task] 任务结束 id={task.id} status={status} 耗时={_elapsed_ms(task)}ms")


def _retire(task_id: int) -> None:
    with _lock:
        task = _tasks.get(task_id)
        if task is None or task.status == "running":
            return
        _tasks.pop(task_id, None)
        if _user_latest.get(task.user_id) == task_id:
            _user_latest.pop(task.user_id, None)


def _pick_task(user_id: int) -> Optional[Task]:
    """运行中的任务优先；否则返回保留期内的最近一次（调用方需持锁）。"""
    tid = _user_running.get(user_id) or _user_latest.get(user_id)
    return _tasks.get(tid) if tid else None


def _owned(task_id: int, user_id: int) -> Task:
    with _lock:
        task = _tasks.get(int(task_id))
    if task is None:
        raise TaskNotFound("研究任务不存在或已过期")
    if task.user_id != int(user_id):
        # 不区分「不存在」与「不是你的」：后者会泄漏别人的任务 id 存在性
        raise TaskNotFound("研究任务不存在或已过期")
    return task


def _busy_hint_locked(task_id: int) -> str:
    """调用方必须已持 `_lock`（start 里就是这么用的）。"""
    task = _tasks.get(task_id)
    if task is None:
        return "已有一个研究任务在进行中，请等它结束再发起"
    step = (task.snapshot or {}).get("current_step", -1)
    hint = f"（正在第 {step + 1} 步）" if step >= 0 else ""
    return f"已有一个研究任务在进行中{hint}，请等它结束再发起，或先点「停止研究」"


def _elapsed_ms(task: Task) -> int:
    return int(((task.finished or time.monotonic()) - task.started) * 1000)


# ============================================================ 内部：序列化

def _sse(event: str, payload: dict) -> str:
    return "data: " + json.dumps({"type": event, **payload}, ensure_ascii=False) + "\n\n"


def _dump(obj):
    return obj.model_dump() if hasattr(obj, "model_dump") else obj


def _snapshot(state: dict) -> dict:
    """state → 可 JSON 序列化的进度快照（字段与旧实现保持一致）。"""
    from services.advisor.agents.reporter import confidence_payload

    started = state.get("started_monotonic") or time.monotonic()
    return {
        "current_step": state.get("current_step", -1),
        "plan": [_dump(s) for s in (state.get("plan") or [])],
        "logs": (state.get("logs") or [])[-3:],
        "jobs": [_dump(j) for j in (state.get("jobs") or [])],
        "costs": [_dump(c) for c in (state.get("costs") or [])],
        "incomes": [_dump(i) for i in (state.get("incomes") or [])],
        "confidence": confidence_payload(state),
        "gate_result": state.get("gate_result") or [],
        "self_score": state.get("self_score") or 0.0,
        "duration_ms": state.get("duration_ms") or 0,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


def _new_state(question: str, cancel_event=None) -> dict:
    from services.advisor.budget import Budget

    return {
        "question": question,
        "intent": "", "chat_reply": "", "job": "", "city_a": "", "city_b": "",
        "identity": "社招",
        "plan": [], "current_step": -1,
        "jobs": [], "costs": [], "incomes": [],
        "salary_stats": {},
        "citations": [], "final_report": "", "report_path": "", "logs": [],
        "report_summary": {},
        "duration_ms": 0, "self_score": 0.0, "gate_result": [],
        "started_monotonic": time.monotonic(),
        "budget": Budget(), "budget_exhausted": "",
        "decision_type": "", "decision_note": "", "comparability": {},
        "cancel_event": cancel_event,
    }


# ============================================================ 内部：落库

def _db_create(user_id: int, question: str) -> Optional[int]:
    try:
        from database.session import SessionLocal
        from models.research_task import ResearchTask

        with SessionLocal() as db:
            row = ResearchTask(user_id=int(user_id), question=question[:255], status="running")
            db.add(row)
            db.commit()
            db.refresh(row)
            return row.id
    except Exception as e:  # noqa: BLE001
        # 落库失败不能让研究起不来：退化成负的自增 id，进度与报告都不受影响
        logger.warning(f"[task] 任务落库失败，改用内存 id: {type(e).__name__}: {e}")
        return None


def _db_finish(task_id: int, status: str, report_id: Optional[int], error: str) -> None:
    if task_id < 0:
        return
    try:
        from database.session import SessionLocal
        from models.research_task import ResearchTask

        with SessionLocal() as db:
            row = db.get(ResearchTask, task_id)
            if row is None:
                return
            row.status = status
            row.report_id = report_id
            row.error = (error or "")[:255]
            row.finished_at = datetime.now()
            db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[task] 任务状态落库失败 id={task_id}: {type(e).__name__}: {e}")


def _db_last_task(user_id: int) -> Optional[dict]:
    """查最近一天内的任务：页面 idle 时用它显示「上次被重启打断」这类信息。"""
    try:
        from database.session import SessionLocal
        from models.research_task import ResearchTask

        with SessionLocal() as db:
            row = (
                db.query(ResearchTask)
                .filter(
                    ResearchTask.user_id == int(user_id),
                    ResearchTask.started_at >= datetime.now() - timedelta(days=1),
                )
                .order_by(ResearchTask.id.desc())
                .first()
            )
            return row.to_dict() if row else None
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[task] 查询最近任务失败: {type(e).__name__}: {e}")
        return None
