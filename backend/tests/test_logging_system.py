# -*- coding: utf-8 -*-
"""日志规范（v2.9.2）的守卫测试。

改造前的事实：`log_entries` 20400 行里 16294 行（79.9%）是 `request` 流水，
真正的操作审计被埋掉；`logs/` 21 个文件 19.3MB 只增不减；异常响应里的 trace_id
在日志里根本搜不到（日志没有这个字段，异常自己 uuid 现造）。

这组用例钉住四条不可回退的约定：
  1. 一个请求一个 trace_id，且「响应头 = 响应体 = 请求带进来的」；
  2. 请求流水只在 4xx/5xx/慢请求/采样时才入库，审计类全留；
  3. 落库前脱敏（键名命中 + 正则）；
  4. 文件日志按「天数 + 总量」清理，且绝不碰正在写的 app.log。
"""
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.redact import MASK, redact_dict, redact_text
from core.trace import (
    EMPTY_TRACE,
    TraceIdFilter,
    adopt_or_new,
    current_trace_id,
    new_trace_id,
    set_trace_id,
    trace_scope,
)
from api.middleware.logging import _should_persist


# ============================================================ trace_id


def test_new_trace_id_is_short_hex():
    tid = new_trace_id()
    assert len(tid) == 16
    int(tid, 16)  # 必须是十六进制，否则日志里不好对


def test_adopt_valid_header_and_reject_junk():
    assert adopt_or_new("abcdef1234567890") == "abcdef1234567890"
    # 超长/非十六进制一律丢弃重造：外部塞进来的串会污染日志与 VARCHAR(32) 字段
    assert adopt_or_new("x" * 100) != "x" * 100
    assert adopt_or_new("../../etc/passwd") != "../../etc/passwd"
    assert adopt_or_new(None) and adopt_or_new("") != ""


def test_trace_id_filter_injects_field():
    record = logging.LogRecord("t", logging.INFO, "f", 1, "hello", None, None)
    with trace_scope() as tid:
        TraceIdFilter().filter(record)
    assert record.trace_id == tid


def test_trace_scope_restores_after_exit():
    with trace_scope() as tid:
        assert current_trace_id() == tid
    assert current_trace_id() == EMPTY_TRACE


@pytest.fixture()
def client(monkeypatch):
    """不写真实日志表的 TestClient（否则每跑一次测试就往库里塞一条）。"""
    from core.config import settings

    monkeypatch.setattr(settings, "LOG_DB_ENABLED", False, raising=False)
    import main

    return TestClient(main.app)


def test_response_trace_matches_request_header(client):
    """响应头/响应体/请求头必须是同一个 id，否则「用户报 id 我们搜日志」这条链路断。"""
    tid = "abcdef1234567890"
    r = client.get(
        "/api/advisor/research/status",
        headers={"Authorization": "Bearer bogus", "X-Trace-Id": tid},
    )
    assert r.status_code == 401
    assert r.headers.get("X-Trace-Id") == tid
    assert r.json()["trace_id"] == tid, "异常处理器没用请求的 trace，用户报上来的 id 在日志里搜不到"


def test_response_trace_generated_when_absent(client):
    r = client.get("/api/advisor/research/status", headers={"Authorization": "Bearer bogus"})
    tid = r.headers.get("X-Trace-Id")
    assert tid and len(tid) == 16
    assert r.json()["trace_id"] == tid


# ============================================================ 入库口径


def test_request_traffic_is_not_persisted_by_default(monkeypatch):
    """200 的普通请求 = 噪音：改造前 79.9% 的行都是它。"""
    from core.config import settings

    # 默认有 1% 采样，不固定为 0 时这条断言约 1% 概率随机失败
    monkeypatch.setattr(settings, "LOG_SAMPLE_RATE", 0.0, raising=False)
    assert _should_persist("request", 200, 10, "info") is False


def test_errors_and_slow_requests_always_persisted():
    assert _should_persist("request", 500, 10, "error") is True
    assert _should_persist("request", 404, 10, "warn") is True
    assert _should_persist("request", 429, 10, "warn") is True
    assert _should_persist("request", 200, 5000, "info") is True


def test_audit_operations_always_persisted():
    for op in ("login", "user_delete", "crawl_start", "chat", "user_role"):
        assert _should_persist(op, 200, 5, "info") is True


def test_successful_requests_are_sampled(monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "LOG_SAMPLE_RATE", 1.0, raising=False)
    assert _should_persist("request", 200, 10, "info") is True
    monkeypatch.setattr(settings, "LOG_SAMPLE_RATE", 0.0, raising=False)
    assert _should_persist("request", 200, 10, "info") is False


# ============================================================ 脱敏


def test_sensitive_keys_are_masked():
    out = redact_dict({"username": "zhang", "password": "123456", "access_token": "abc"})
    assert out["username"] == "zhang"
    assert out["password"] == MASK
    assert out["access_token"] == MASK


def test_pii_in_free_text_is_masked():
    text = "客户 13812345678 邮箱 zhang.san@example.com 身份证 110101199001011234"
    out = redact_text(text)
    assert "13812345678" not in out
    assert "zhang.san@example.com" not in out
    assert "110101199001011234" not in out


def test_bearer_token_is_masked():
    assert "abcdefghijklmnop" not in redact_text("Authorization: Bearer abcdefghijklmnop")


def test_nested_and_long_values():
    out = redact_dict({"user": {"password": "x", "phone": "13800001111"}})
    assert out["user"]["password"] == MASK
    assert "13800001111" not in str(out)
    assert len(redact_text("a" * 500)) <= 210


# ============================================================ 保留与清理


def _touch(path: Path, days_ago: float, size: int = 1024) -> None:
    path.write_bytes(b"x" * size)
    ts = time.time() - days_ago * 86400
    os.utime(path, (ts, ts))


def test_prune_old_files_and_keep_active_log(tmp_path):
    from core.log_retention import prune_log_files

    _touch(tmp_path / "app.log", days_ago=100, size=2048)          # 正在写的文件
    _touch(tmp_path / "app.log.2026-01-01", days_ago=300)
    _touch(tmp_path / "app.log.2026-11-01", days_ago=1)

    stats = prune_log_files(keep_days=14, max_mb=10, log_dir=tmp_path)

    assert stats["deleted"] == 1
    assert (tmp_path / "app.log").exists(), "正在写的日志被删了"
    assert (tmp_path / "app.log.2026-11-01").exists()
    assert not (tmp_path / "app.log.2026-01-01").exists()


def test_prune_respects_total_size_limit(tmp_path):
    from core.log_retention import prune_log_files

    for i in range(5):
        _touch(tmp_path / f"app.log.2026-10-0{i + 1}", days_ago=5 - i * 0.1, size=600 * 1024)

    stats = prune_log_files(keep_days=999, max_mb=1, log_dir=tmp_path)

    assert stats["deleted"] >= 3, "总量超限时应该从最旧的开始删"
    assert stats["remaining_mb"] <= 1


def _sqlite_log_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.log import LogEntry

    engine = create_engine("sqlite://")
    LogEntry.__table__.create(engine)
    return sessionmaker(bind=engine)()


def test_query_logs_filters_by_trace_prefix():
    """trace_id 是首选检索键：用户可能只截到前 8 位，所以要支持前缀匹配。"""
    from models.log import LogEntry
    from services.log_service import query_logs

    db = _sqlite_log_db()
    db.add_all([
        LogEntry(operation_type="login", trace_id="abcdef1234567890", message="a"),
        LogEntry(operation_type="login", trace_id="abcdef1234567890", message="b"),
        LogEntry(operation_type="login", trace_id="ffffffffffffffff", message="c"),
    ])
    db.commit()

    total, items = query_logs(db, trace_id="abcdef12")
    assert total == 2
    assert {i["message"] for i in items} == {"a", "b"}

    total_full, _ = query_logs(db, trace_id="abcdef1234567890")
    assert total_full == 2


def test_alert_summary_counts_only_alerts():
    from datetime import datetime, timedelta

    from models.log import LogEntry
    from services.log_service import alert_summary

    db = _sqlite_log_db()
    now = datetime.now()
    db.add_all([
        LogEntry(operation_type="alert", level="error", message="近的", created_at=now),
        LogEntry(operation_type="alert", level="error", message="48h 前", created_at=now - timedelta(hours=48)),
        LogEntry(operation_type="request", level="error", message="普通错误", created_at=now),
    ])
    db.commit()

    data = alert_summary(db, hours=24)
    assert data["count"] == 1
    assert data["hours"] == 24
    assert data["items"][0]["message"] == "近的"


def test_json_formatter_is_parseable():
    """`LOG_FORMAT=json` 的输出必须能被采集端直接解析。"""
    import json as _json

    from core.logger import JsonFormatter

    record = logging.LogRecord("crawler.boss", logging.WARNING, __file__, 1, "反爬触发", None, None)
    record.trace_id = "abcdef1234567890"
    payload = _json.loads(JsonFormatter().format(record))

    assert payload["level"] == "WARNING"
    assert payload["trace_id"] == "abcdef1234567890"
    assert payload["msg"] == "反爬触发"
    assert payload["logger"] == "crawler.boss"


def test_delete_logs_by_retention_splits_by_type():
    """请求流水按短保留期、审计类按长保留期，不能一刀切。"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.log import LogEntry

    engine = create_engine("sqlite://")
    LogEntry.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    now = datetime.now()
    db.add_all([
        LogEntry(operation_type="request", created_at=now - timedelta(days=40)),   # 该删
        LogEntry(operation_type="request", created_at=now - timedelta(days=5)),    # 该留
        LogEntry(operation_type="user_delete", created_at=now - timedelta(days=40)),  # 该留（审计）
        LogEntry(operation_type="user_delete", created_at=now - timedelta(days=400)),  # 该删
    ])
    db.commit()

    from services.log_service import delete_logs_by_retention

    stats = delete_logs_by_retention(db, request_days=30, other_days=180)

    assert stats == {"request": 1, "other": 1}
    left = {e.operation_type: e.operation_type for e in db.query(LogEntry).all()}
    assert len(left) == 2
    assert db.query(LogEntry).filter(LogEntry.operation_type == "user_delete").count() == 1


def test_query_logs_rejects_invalid_date_and_reversed_range():
    """gap-list #152：非法日期/倒置区间必须 400，不能静默忽略后返回全量日志。"""
    from core.exceptions import BadRequestException
    from services.log_service import query_logs

    db = _sqlite_log_db()
    with pytest.raises(BadRequestException):
        query_logs(db, start_date="2026-13-99")
    with pytest.raises(BadRequestException):
        query_logs(db, end_date="not-a-date")
    with pytest.raises(BadRequestException):
        query_logs(db, start_date="2026-12-22", end_date="2026-12-21")


def test_query_logs_date_range_includes_whole_end_day():
    """结束日期应覆盖到当天最后一微秒，23:59:59.x 的日志不能漏。"""
    from models.log import LogEntry
    from services.log_service import query_logs

    db = _sqlite_log_db()
    db.add_all([
        LogEntry(
            operation_type="login",
            message="当天最后一秒",
            created_at=datetime(2026, 12, 21, 23, 59, 59, 500000),
        ),
        LogEntry(
            operation_type="login",
            message="次日零点",
            created_at=datetime(2026, 12, 22, 0, 0, 0),
        ),
    ])
    db.commit()

    total, items = query_logs(db, start_date="2026-12-21", end_date="2026-12-21")
    assert total == 1
    assert items[0]["message"] == "当天最后一秒"
