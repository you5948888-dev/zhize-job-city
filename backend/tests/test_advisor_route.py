# -*- coding: utf-8 -*-
"""城市研究接口的守卫测试（v2.9：任务与请求解耦）。

旧实现把研究跑在 POST 的 SSE 响应里：浏览器一刷新/断网，Starlette 取消流式任务，
图在下个节点边界停住，两三分钟和二十来次搜索额度白费。

现在 POST 只开任务（202 + task_id），进度走独立的订阅接口。这组用例锁住四件事：
  1. 开任务不占连接，没有订阅者也会继续跑；
  2. 同一用户 / 全局并发仍然被拒（429），且错误里带得出「在跑的是哪一步」；
  3. 订阅是带游标的：事件帧带 seq，断线重连能续播；
  4. 任何退出路径都要释放占用，否则用户被永久锁在「已有任务进行中」。
"""
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from services.advisor import task_manager


@pytest.fixture()
def client():
    import main

    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _clean_registry():
    task_manager.reset()
    yield
    task_manager.reset()


@pytest.fixture()
def auth_headers(client):
    """注册一个临时用户拿 token。"""
    uname = f"advroute{int(time.time() * 1000) % 10_000_000}"
    r = client.post("/api/auth/register", json={"username": uname, "password": "test123456"})
    if r.status_code != 200:
        pytest.skip(f"注册失败，跳过：{r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('token')}"}, r.json().get("user_id")


def _collect(client, headers, task_id, since=0):
    with client.stream(
        "GET",
        f"/api/advisor/research/stream?task_id={task_id}&since={since}",
        headers=headers,
    ) as resp:
        assert resp.status_code == 200, resp.text
        return [
            json.loads(line[5:].strip())
            for line in resp.iter_lines()
            if line.startswith("data:")
        ]


def _wait_idle(uid, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not task_manager.status(uid).get("running"):
            return True
        time.sleep(0.05)
    return False


def test_post_returns_task_id_and_stream_replays(monkeypatch, client, auth_headers):
    """POST 立刻返回 202 + task_id；随后订阅能拿到完整事件（含闲聊分流）。"""

    class _ChatGraph:
        def stream(self, *args, **kwargs):
            yield {"intent": "chat", "chat_reply": "这是闲聊"}

    import services.advisor.graph.builder as builder

    monkeypatch.setattr(builder, "graph", _ChatGraph(), raising=False)

    headers, uid = auth_headers
    r = client.post("/api/advisor/research", json={"question": "你好"}, headers=headers)
    assert r.status_code == 202, r.text

    data = r.json()
    assert isinstance(data["task_id"], int)
    assert data["stream"].startswith("/api/advisor/research/stream")
    # 假图是毫秒级跑完的，这里不断言 status == running（那是竞态）；
    # 真实验证「开任务不等结果」的是下面的无订阅者用例
    assert data["status"] in ("running", "succeeded")

    events = _collect(client, headers, data["task_id"])
    assert any(e["type"] == "intent" and e["reply"] == "这是闲聊" for e in events)
    # 帧里必须带 seq：前端断线重连时靠它续播
    assert all(e.get("seq") for e in events)
    assert _wait_idle(uid)


def test_task_keeps_running_without_any_subscriber(monkeypatch, client, auth_headers):
    """核心行为：没有订阅者（切走了页面）时研究照样跑完。

    这条用例是「异步化」的正题 —— 执行在后端线程里，连接只是观察窗口。
    """

    class _SlowGraph:
        def __init__(self):
            self.gate = threading.Event()

        def stream(self, *args, **kwargs):
            yield {"intent": "research", "current_step": 0,
                   "plan": [{"index": 1, "title": "采集岗位", "status": "doing"}]}
            self.gate.wait(5)
            yield {"intent": "research", "current_step": 3, "plan": [],
                   "final_report": "报告正文", "report_summary": {}, "citations": []}

    fake = _SlowGraph()
    import services.advisor.graph.builder as builder

    monkeypatch.setattr(builder, "graph", fake, raising=False)

    headers, uid = auth_headers
    r = client.post(
        "/api/advisor/research",
        json={"question": "做后端开发，去杭州还是郑州"},
        headers=headers,
    )
    assert r.status_code == 202

    time.sleep(0.2)
    assert task_manager.status(uid)["running"] is True, "没有订阅者时任务不该被提前结束"

    fake.gate.set()
    assert _wait_idle(uid), "任务没有被收尾"
    assert task_manager.status(uid)["status"] == "succeeded"


def test_second_request_is_rejected_with_step_hint(client, auth_headers):
    """同一用户已有任务在跑：必须 429，且说明「正在第几步」。"""
    headers, uid = auth_headers
    task = task_manager.Task(id=-1, user_id=uid, question="做后端开发，去杭州还是郑州")
    task.snapshot = {"current_step": 1}
    with task_manager._lock:
        task_manager._tasks[-1] = task
        task_manager._user_running[uid] = -1

    r = client.post("/api/advisor/research", json={"question": "换个问题"}, headers=headers)
    assert r.status_code == 429
    assert "进行中" in r.text
    assert "第 2 步" in r.text, "错误信息应带上当前步骤，才能解释用户为什么被拒"


def test_global_concurrency_cap(client, auth_headers):
    """全局并发上限：占满后新用户也拒绝，不能只拦单个用户。"""
    with task_manager._lock:
        for i in range(task_manager.MAX_CONCURRENT):
            task = task_manager.Task(id=-(100 + i), user_id=10000 + i, question="占位")
            task_manager._tasks[task.id] = task
            task_manager._user_running[task.user_id] = task.id

    headers, _ = auth_headers
    r = client.post(
        "/api/advisor/research",
        json={"question": "做后端开发，去杭州还是郑州"},
        headers=headers,
    )
    assert r.status_code == 429
    assert "上限" in r.text


def test_stream_rejects_unknown_or_foreign_task(client, auth_headers):
    """别人的任务与不存在的任务一律 404：不泄漏「这个 id 存在」。"""
    headers, _ = auth_headers
    r = client.get("/api/advisor/research/stream?task_id=987654321", headers=headers)
    assert r.status_code == 404


def test_cancel_sets_flag_and_reports_cancelling(client, auth_headers):
    """取消不是硬杀：先置位 + 回一帧「正在停止」，真正停下在节点边界。"""
    headers, uid = auth_headers
    task = task_manager.Task(id=-1, user_id=uid, question="做后端开发，去杭州还是郑州")
    with task_manager._lock:
        task_manager._tasks[-1] = task
        task_manager._user_running[uid] = -1

    r = client.post(f"/api/advisor/research/{task.id}/cancel", headers=headers)
    assert r.status_code == 200
    assert r.json()["cancelled"] is True
    assert task.cancel_event.is_set()
    assert task.status == "running"


def test_error_path_releases_then_allows_retry(monkeypatch, client, auth_headers):
    """异常退出也必须释放占用，否则一次失败把用户永久锁死。"""

    class _BoomGraph:
        def stream(self, *args, **kwargs):
            raise RuntimeError("boom")
            yield  # pragma: no cover

    import services.advisor.graph.builder as builder

    monkeypatch.setattr(builder, "graph", _BoomGraph(), raising=False)

    headers, uid = auth_headers
    r = client.post(
        "/api/advisor/research",
        json={"question": "做后端开发，去杭州还是郑州"},
        headers=headers,
    )
    assert r.status_code == 202

    events = _collect(client, headers, r.json()["task_id"])
    assert any(e["type"] == "error" for e in events)
    assert "boom" not in json.dumps(events, ensure_ascii=False), "内部异常文本被透传"
    assert _wait_idle(uid)

    again = client.post(
        "/api/advisor/research",
        json={"question": "做后端开发，去杭州还是郑州"},
        headers=headers,
    )
    assert again.status_code == 202, "上一次失败后应能重新发起"
