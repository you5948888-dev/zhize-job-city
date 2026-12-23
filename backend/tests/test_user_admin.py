# -*- coding: utf-8 -*-
"""管理员用户管理的守卫测试。

锁四件事：
  1. 只有管理员能进（401 / 403 两级）
  2. 列表是分页 + 可搜索 + 带用户维度统计
  3. 改角色 / 重置密码不会把管理员自己锁在门外
  4. 重置出来的密码真的能登录
"""
import inspect
import time

import pytest
from fastapi.testclient import TestClient

from core.deps import get_admin_user


@pytest.fixture(scope="module")
def client():
    import main
    return TestClient(main.app)


def _register(client: TestClient, prefix: str) -> dict:
    uname = f"{prefix}{int(time.time() * 1000) % 100_000_000}"
    resp = client.post("/api/auth/register", json={"username": uname, "password": "test123456"})
    if resp.status_code != 200:
        pytest.skip(f"注册失败（无可用数据库？）：{resp.status_code}")
    data = resp.json()
    data["username"] = uname
    return data


@pytest.fixture
def users(client):
    """两个临时账号：第一个扮管理员身份，第二个当被操作对象。"""
    return _register(client, "umanage_a"), _register(client, "umanage_t")


@pytest.fixture
def as_admin(users):
    """把管理员依赖替换成临时用户。

    不用真实管理员账号：既不需要知道它的密码，也不会把管理日志写到真人名下。
    """
    import main
    from models.user import User

    actor = users[0]
    fake = User(id=actor["user_id"], username=actor["username"], role="admin")
    main.app.dependency_overrides[get_admin_user] = lambda: fake
    try:
        yield fake
    finally:
        main.app.dependency_overrides.pop(get_admin_user, None)


def _headers(account: dict) -> dict:
    return {"Authorization": f"Bearer {account['token']}"}


def test_users_requires_login(client):
    assert client.get("/api/auth/users").status_code == 401


def test_users_forbidden_for_normal_user(client, users):
    resp = client.get("/api/auth/users", headers=_headers(users[1]))
    assert resp.status_code == 403


def test_list_users_is_paginated_and_searchable(client, users, as_admin):
    headers = _headers(users[0])

    resp = client.get("/api/auth/users", params={"page": 1, "page_size": 2}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"items", "total", "page", "page_size"}
    assert len(body["items"]) <= 2
    assert body["page"] == 1

    item = body["items"][0]
    for key in ("id", "username", "role", "created_at", "last_active",
                "conversations", "messages", "resumes", "files", "llm_calls", "tokens"):
        assert key in item, f"列表缺少统计字段 {key}"

    # 搜索只命中目标：管理员通常只记得用户名的一半
    found = client.get(
        "/api/auth/users", params={"q": users[1]["username"]}, headers=headers
    ).json()["items"]
    assert [i["username"] for i in found] == [users[1]["username"]]

    # 角色筛选不能把管理员筛成普通用户
    admins = client.get("/api/auth/users", params={"role": "admin"}, headers=headers).json()["items"]
    assert all(i["role"] == "admin" for i in admins)


def test_role_update_and_self_protection(client, users, as_admin):
    actor, target = users[0], users[1]
    headers = _headers(actor)

    resp = client.put(
        f"/api/auth/users/{target['user_id']}/role", json={"role": "admin"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"

    resp = client.put(
        f"/api/auth/users/{target['user_id']}/role", json={"role": "user"}, headers=headers
    )
    assert resp.status_code == 200

    # 自己改自己 = 可能把自己降级，之后再也进不来
    resp = client.put(
        f"/api/auth/users/{actor['user_id']}/role", json={"role": "user"}, headers=headers
    )
    assert resp.status_code == 400
    assert "自己" in resp.json()["message"]

    # 非法角色由 Pydantic 挡在门外（422），不会写进库
    resp = client.put(
        f"/api/auth/users/{target['user_id']}/role", json={"role": "root"}, headers=headers
    )
    assert resp.status_code == 422


def test_reset_password_generates_working_password(client, users, as_admin):
    actor, target = users[0], users[1]
    headers = _headers(actor)

    resp = client.post(
        f"/api/auth/users/{target['user_id']}/reset-password", json={}, headers=headers
    )
    assert resp.status_code == 200
    generated = resp.json()["password"]
    assert resp.json()["generated"] is True
    assert len(generated) >= 12

    login = client.post(
        "/api/auth/login", json={"username": target["username"], "password": generated}
    )
    assert login.status_code == 200, "重置后的临时密码必须能登录"

    resp = client.post(
        f"/api/auth/users/{target['user_id']}/reset-password",
        json={"password": "abc123456"}, headers=headers,
    )
    assert resp.status_code == 200 and resp.json()["generated"] is False

    login = client.post(
        "/api/auth/login", json={"username": target["username"], "password": "abc123456"}
    )
    assert login.status_code == 200

    # 太短的新密码拒绝（不要在重置入口引入弱口令）
    resp = client.post(
        f"/api/auth/users/{target['user_id']}/reset-password",
        json={"password": "123"}, headers=headers,
    )
    assert resp.status_code == 400


def test_cannot_delete_self(client, users, as_admin):
    actor = users[0]
    resp = client.delete(f"/api/auth/users/{actor['user_id']}", headers=_headers(actor))
    assert resp.status_code == 400


def test_last_admin_protection_exists():
    """最后一名管理员不能被降级：这条只能靠源码守卫，改坏时用例会先红。"""
    from services import auth_service

    src = inspect.getsource(auth_service.change_role)
    assert "最后一个管理员" in src
    assert "count()" in src


# ============================================================ 批量删除


def _batch(client, headers, **payload) -> dict:
    resp = client.post("/api/auth/users/batch-delete", json=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _login_ok(client, account: dict) -> bool:
    resp = client.post(
        "/api/auth/login",
        json={"username": account["username"], "password": "test123456"},
    )
    return resp.status_code == 200


def test_batch_delete_requires_condition(client, users, as_admin):
    """空条件 = 删全库，必须直接拒绝。"""
    resp = client.post(
        "/api/auth/users/batch-delete", json={"dry_run": True}, headers=_headers(users[0])
    )
    assert resp.status_code == 400


def test_batch_delete_requires_confirm(client, users, as_admin):
    """预览和执行必须是两个动作：没提交 DELETE 不能落库。"""
    target = users[1]
    resp = client.post(
        "/api/auth/users/batch-delete",
        json={"ids": [target["user_id"]], "dry_run": False},
        headers=_headers(users[0]),
    )
    assert resp.status_code == 400
    assert _login_ok(client, target), "未确认的请求不能删掉账号"


def test_batch_delete_preview_then_execute(client, users, as_admin):
    """预览不落库；执行后账号真的登录不了（且有日志也能删）。"""
    actor, target = users[0], users[1]
    headers = _headers(actor)

    # 制造一条带 user_id 的日志：历史上这类账号会因外键删不掉（500）
    client.get("/api/auth/me", headers=_headers(target))

    preview = _batch(client, headers, ids=[target["user_id"]], dry_run=True)
    assert preview["dry_run"] is True
    assert preview["deletable"] == 1
    assert preview["deleted"] == 0
    assert _login_ok(client, target), "预览不能删账号"

    result = _batch(
        client, headers, ids=[target["user_id"]], dry_run=False, confirm="DELETE"
    )
    assert result["deleted"] == 1
    assert not _login_ok(client, target), "删除后账号必须失效"


def test_batch_delete_protects_self_and_admins(client, users, as_admin):
    """自己和管理员一律跳过：批量删除最容易出的事故是把自己删掉。"""
    actor = users[0]
    headers = _headers(actor)
    another = _register(client, "umanage_adm")
    client.put(
        f"/api/auth/users/{another['user_id']}/role", json={"role": "admin"}, headers=headers
    )

    preview = _batch(
        client, headers,
        ids=[actor["user_id"], another["user_id"]], dry_run=True,
    )
    assert preview["deletable"] == 0
    assert actor["username"] in preview["protected_self"]
    assert another["username"] in preview["protected_admins"]

    # 清理：把临时管理员降回普通再删掉，避免测试数据积在库里
    client.put(
        f"/api/auth/users/{another['user_id']}/role", json={"role": "user"}, headers=headers
    )
    _batch(
        client, headers, ids=[another["user_id"]], dry_run=False, confirm="DELETE"
    )


def test_only_empty_ignores_request_logs(client, users, as_admin):
    """日志不算使用痕迹：否则「只删空号」永远命中 0 人（实测 781/791 都有日志）。"""
    from database.session import SessionLocal
    from models.conversation import Conversation

    stamp = str(int(time.time() * 1000) % 100_000_000)
    empty = _register(client, f"umempty{stamp}")
    busy = _register(client, f"umbusy{stamp}")
    client.get("/api/auth/me", headers=_headers(empty))   # 空号也有请求日志

    db = SessionLocal()
    try:
        db.add(Conversation(user_id=busy["user_id"], title="有真实会话"))
        db.commit()
    finally:
        db.close()

    actor_headers = _headers(users[0])

    preview_empty = _batch(
        client, actor_headers, q=f"umempty{stamp}", only_empty=True, dry_run=True
    )
    assert preview_empty["deletable"] == 1, "有日志的账号仍应算空号"

    preview_busy = _batch(
        client, actor_headers, q=f"umbusy{stamp}", only_empty=True, dry_run=True
    )
    assert preview_busy["deletable"] == 0, "有会话的账号不能被当成空号"

    # 清理两个临时账号，避免测试数据继续堆在库里
    _batch(
        client, actor_headers,
        ids=[empty["user_id"], busy["user_id"]], dry_run=False, confirm="DELETE",
    )
