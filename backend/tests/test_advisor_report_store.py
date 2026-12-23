# -*- coding: utf-8 -*-
"""研究报告落库的守卫测试。

锁三件事：
  1. 存进去的能原样读出来（结构化字段不能退化成字符串）
  2. 用户之间互相看不见（不能靠前端过滤）
  3. 存库失败不能让整次研究失败
"""
import random
import time

import pytest

from services.advisor import report_store


def _uid() -> int:
    """随机用户 id：研究报告表没有外键约束，用临时 id 避免污染真实用户的历史。"""
    return random.randint(100_000_000, 999_999_999)


def _state(**overrides) -> dict:
    base = {
        "question": "做后端开发，去杭州还是郑州",
        "job": "后端开发",
        "city_a": "杭州",
        "city_b": "郑州",
        "final_report": "# 择居研究报告\n\n杭州可支配收入高于郑州。",
        "report_path": "/tmp/report.md",
        "incomes": [{"city": "杭州", "conservative": 5200, "optimistic": 8100}],
        "costs": [{"city": "杭州", "rent": 3500, "living": 2500}],
        "jobs": [{"city": "杭州", "company": "A", "title": "后端开发"}],
        "citations": [{"title": "杭州租金", "url": "https://example.com/a"}],
    }
    base.update(overrides)
    return base


def test_save_and_get_roundtrip():
    uid = _uid()
    report_id = report_store.save_report(uid, _state(), duration_ms=1234)

    assert report_id, "保存成功应返回 id"

    detail = report_store.get_report(uid, report_id)
    assert detail is not None
    assert detail["job"] == "后端开发"
    assert (detail["city_a"], detail["city_b"]) == ("杭州", "郑州")
    assert "择居研究报告" in detail["report"]
    assert detail["duration_ms"] == 1234

    # 结构化字段必须是可用的 list[dict]，不能是一坨字符串
    assert detail["incomes"][0]["conservative"] == 5200
    assert detail["costs"][0]["rent"] == 3500
    assert detail["jobs"][0]["company"] == "A"
    assert detail["citations"][0]["url"] == "https://example.com/a"


def test_save_skips_empty_report():
    """没生成正文就不该入库，否则历史列表里全是点开为空的记录。"""
    assert report_store.save_report(_uid(), _state(final_report="   ")) is None


def test_list_reports_is_isolated_by_user():
    alice, bob = _uid(), _uid()
    report_store.save_report(alice, _state(question="alice 的问题"))

    mine = report_store.list_reports(alice)
    others = report_store.list_reports(bob)

    assert mine["total"] >= 1
    assert others["total"] == 0, "不同用户的历史必须互相隔离"
    assert any(item["question"] == "alice 的问题" for item in mine["items"])


def test_get_report_hides_other_users_report():
    """别人的报告当作不存在，不返回 403 —— 避免通过状态码判断 id 是否存在。"""
    alice, bob = _uid(), _uid()
    report_id = report_store.save_report(alice, _state())

    assert report_store.get_report(bob, report_id) is None


def test_list_reports_pagination_bounds():
    uid = _uid()
    for i in range(3):
        report_store.save_report(uid, _state(question=f"问题 {i}"))

    data = report_store.list_reports(uid, page=1, page_size=2)
    assert len(data["items"]) == 2
    assert data["total"] >= 3

    # 非法参数不能炸，要被夹到安全区间
    weird = report_store.list_reports(uid, page=0, page_size=999)
    assert weird["page"] == 1
    assert weird["page_size"] <= 50


def test_update_report_renames_and_notes():
    uid = _uid()
    report_id = report_store.save_report(uid, _state())

    updated = report_store.update_report(uid, report_id, title="杭州 vs 郑州（终版）", note="给朋友看的")

    assert updated is not None
    assert updated["title"] == "杭州 vs 郑州（终版）"
    assert updated["note"] == "给朋友看的"

    detail = report_store.get_report(uid, report_id)
    assert detail["title"] == "杭州 vs 郑州（终版）"
    # 原始提问不能被改名覆盖掉 —— 它是研究记录的一部分
    assert detail["question"] == "做后端开发，去杭州还是郑州"


def test_update_report_rejects_other_user():
    alice, bob = _uid(), _uid()
    report_id = report_store.save_report(alice, _state())

    assert report_store.update_report(bob, report_id, title="越权") is None
    assert report_store.get_report(alice, report_id)["title"] != "越权"


def test_delete_report():
    uid = _uid()
    report_id = report_store.save_report(uid, _state())

    assert report_store.delete_report(uid, report_id) is True
    assert report_store.get_report(uid, report_id) is None
    # 重复删除不该报错，只是返回 False
    assert report_store.delete_report(uid, report_id) is False


def test_delete_report_rejects_other_user():
    alice, bob = _uid(), _uid()
    report_id = report_store.save_report(alice, _state())

    assert report_store.delete_report(bob, report_id) is False
    assert report_store.get_report(alice, report_id) is not None


def test_markdown_export_is_self_contained():
    """
    导出件要能单独看懂：正文、对比表、引用都得在，
    否则发给别人就是一份「只有结论没有依据」的文档。
    """
    uid = _uid()
    report_id = report_store.save_report(uid, _state())
    detail = report_store.get_report(uid, report_id)

    md = report_store.to_markdown(detail)

    assert "# 做后端开发，去杭州还是郑州" in md
    assert "杭州" in md and "郑州" in md
    assert "可支配收入对比" in md
    assert "| 城市 |" in md
    assert "https://example.com/a" in md
    assert "估值" in md, "必须保留估值口径说明，否则读者无法判断数据可信度"


def test_save_report_never_raises(monkeypatch):
    """
    守卫：存库失败必须吞掉。

    报告已经生成好了、用户等了 3 分钟，这时候因为数据库抖动让整次请求失败，
    是最不划算的失败方式。这里直接把 SessionLocal 打坏来模拟。
    """
    class _Boom:
        def __init__(self, *a, **k):
            raise RuntimeError("db down")

    monkeypatch.setattr(report_store, "SessionLocal", _Boom)

    assert report_store.save_report(_uid(), _state()) is None


def test_summary_column_retries_after_transient_failure(monkeypatch):
    """#194：摘要列补齐首次失败后仍应可重试，不能永久关闭摘要保存/展示。"""
    executed = []
    state = {"fail": True}

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, stmt):
            executed.append(str(stmt))
            return self

        def commit(self):
            pass

    class _FakeEngine:
        def connect(self):
            return _FakeConn()

    class _FakeInspector:
        def get_columns(self, _name):
            return []

    def _fake_inspect(conn):
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("db temporarily busy")
        return _FakeInspector()

    monkeypatch.setattr(report_store, "_summary_checked", False)
    monkeypatch.setattr(report_store, "inspect", _fake_inspect)
    monkeypatch.setattr(report_store, "engine", _FakeEngine())

    report_store._ensure_summary_column()
    assert report_store._summary_checked is False
    assert executed == []

    report_store._ensure_summary_column()
    assert report_store._summary_checked is True
    assert any("ALTER TABLE" in sql for sql in executed)

    report_store._ensure_summary_column()
    assert len(executed) == 1, "补齐成功后不应重复执行 DDL"


# ==================== 接口层 ====================

@pytest.fixture()
def client():
    import main
    from fastapi.testclient import TestClient

    return TestClient(main.app)


@pytest.fixture()
def auth(client):
    uname = f"advreport{int(time.time() * 1000) % 10_000_000}"
    r = client.post("/api/auth/register", json={"username": uname, "password": "test123456"})
    if r.status_code != 200:
        pytest.skip(f"注册失败，跳过：{r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user_id"]


def test_reports_require_auth(client):
    assert client.get("/api/advisor/reports").status_code == 401


def test_reports_list_and_detail_via_api(client, auth):
    headers, uid = auth
    report_id = report_store.save_report(uid, _state(question="接口层问题"))

    listing = client.get("/api/advisor/reports", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["total"] >= 1

    detail = client.get(f"/api/advisor/reports/{report_id}", headers=headers)
    assert detail.status_code == 200
    assert "择居研究报告" in detail.json()["report"]


def test_report_detail_404_for_missing(client, auth):
    headers, _ = auth
    assert client.get("/api/advisor/reports/999999999", headers=headers).status_code == 404
