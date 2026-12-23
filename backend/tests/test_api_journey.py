# -*- coding: utf-8 -*-
"""
接口旅程集成测试（需要 MySQL）。

覆盖两类历史事故：
  1. 路由前缀漂移：resume / recommendation 曾写成不带 /api 的前缀，前端全部 404
  2. 鉴权遗漏：新增接口忘加 Depends(get_current_user)，匿名即可消耗 LLM 额度
"""
import pytest
from fastapi.testclient import TestClient

PROTECTED_GET = [
    "/api/auth/me",
    "/api/resume/list",
    "/api/recommendation/daily",
    "/api/recommendation/profile",
    "/api/recommendation/collections",
    "/api/chat/conversations",
]


@pytest.fixture(scope="module")
def client():
    import main

    try:
        with TestClient(main.app) as c:
            yield c
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"MySQL 不可用，跳过集成测试：{exc}")


@pytest.mark.integration
def test_public_read_endpoints(client):
    """公开只读接口必须可用（无副作用，可重复执行）。"""
    assert client.get("/health").json()["status"] == "ok"

    r = client.post("/api/jobs/search", json={"page": 1, "page_size": 5})
    assert r.status_code == 200, r.text
    assert "items" in r.json()

    assert client.get("/api/jobs/filter-options").status_code == 200
    assert client.get("/api/jobs/stats/dashboard").status_code == 200
    assert client.get("/api/jobs/stats/platforms").status_code == 200


@pytest.mark.integration
@pytest.mark.parametrize("path", PROTECTED_GET)
def test_protected_endpoints_reject_anonymous(client, path):
    """受保护接口不接受匿名访问：漏加鉴权依赖时会立刻失败。"""
    resp = client.get(path)
    assert resp.status_code in (401, 403), f"{path} 未拦截匿名访问，返回 {resp.status_code}"


@pytest.mark.integration
@pytest.mark.parametrize("fmt", ["csv", "excel"])
def test_export_endpoints_require_auth(client, fmt):
    """守卫：导出接口曾可匿名调用，能直接拖走全量岗位数据。"""
    resp = client.post(f"/api/jobs/export/{fmt}", json={})
    assert resp.status_code in (401, 403), f"导出 {fmt} 未拦截匿名访问，返回 {resp.status_code}"


@pytest.mark.integration
def test_resume_and_recommendation_live_under_api_prefix(client):
    """锁定前缀漂移：这两个接口的 404 曾导致整个功能模块不可用。"""
    # 匿名访问应得到 401/403（说明路由存在），而不是 404（说明前缀错了）
    for path in ("/api/resume/list", "/api/recommendation/daily"):
        code = client.get(path).status_code
        assert code != 404, f"{path} 不存在，路由前缀可能又漂了"
