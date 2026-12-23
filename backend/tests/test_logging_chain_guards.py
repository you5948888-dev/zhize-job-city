# -*- coding: utf-8 -*-
"""请求日志/脱敏/trace 链路的守卫测试（第 89 轮，gap-list #178/#179/#180）。

三个缺陷都只在特定上下文出现：
- 中文紧贴手机号/邮箱/身份证时 `\\b` 不成立，脱敏正则漏掉整段；
- 告警 `_persist` 直接写 `log_service.add_log`，而 `add_log` 落库前未统一脱敏；
- 隔夜日志归档失败时 handler 流已关闭却未重新打开，之后文件日志空转。
"""
import logging
import logging.handlers
import os
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from core.alerting import AlertHandler
from core.redact import redact_dict, redact_text
from models.log import LogEntry
from services import log_service


def test_pii_adjacent_to_chinese_is_masked():
    """#178：中文属于 \\w，紧贴中文的 PII 不能用 \\b 判定边界。"""
    cases = [
        ("手机号13800138000请查收", "13800138000", "138****8000"),
        ("邮箱zhangsan@example.com已注册", "zhangsan@example.com", "z***@example.com"),
        ("身份证11010519491231002X丢失", "11010519491231002X", "110105********002X"),
        ("用户token=abcdefghijklmnopqrstuvwxyz123456结束", "abcdefghijklmnopqrstuvwxyz123456", "token ***"),
        ("授权Bearer abcdefghijklmnopqrstuvwxyz123456完成", "abcdefghijklmnopqrstuvwxyz123456", "Bearer ***"),
    ]
    for text, raw, masked in cases:
        out = redact_text(text)
        assert raw not in out, f"未脱敏: {text!r} -> {out!r}"
        assert masked in out, f"掩码形状不对: {text!r} -> {out!r}"

    nested = redact_dict({
        "message": "联系手机13800138000",
        "nested": {"note": "邮箱a@b.com"},
    })
    assert "13800138000" not in str(nested)
    assert "a@b.com" not in str(nested)


def _sqlite_log_db():
    engine = create_engine("sqlite://")
    LogEntry.__table__.create(engine)
    return engine, sessionmaker(bind=engine)


def test_add_log_redacts_message_error_and_params_before_db(monkeypatch):
    """#179：add_log 是唯一落库出口，message/error_detail/request_params 都要脱敏。"""
    from core.config import settings as cfg

    monkeypatch.setattr(cfg, "LOG_DB_ENABLED", True)
    engine, Session = _sqlite_log_db()
    db = Session()
    try:
        log_service.add_log(
            db,
            "user_delete",
            message="删除用户 手机13800138000 邮箱zhangsan@example.com",
            error_detail="身份证11010519491231002X token=abcdefghijklmnopqrstuvwxyz123456",
            request_params={
                "q": "手机13800138000",
                "password": "secret123",
                "fields": [{"mobile": "13800138000"}],
            },
        )
        db.expire_all()
        row = db.query(LogEntry).filter(LogEntry.operation_type == "user_delete").first()
        assert row is not None
        assert "13800138000" not in (row.message or "")
        assert "zhangsan@example.com" not in (row.message or "")
        assert "138****8000" in (row.message or "")
        assert "z***@example.com" in (row.message or "")
        assert "11010519491231002X" not in (row.error_detail or "")
        assert "abcdefghijklmnopqrstuvwxyz123456" not in (row.error_detail or "")
        assert "13800138000" not in (row.request_params or "")
        assert "secret123" not in (row.request_params or "")
    finally:
        db.close()


def test_alert_persist_redacts_error_message(monkeypatch):
    """#179：ERROR 原文进告警桶后落库，message 与 error_detail 都不能留原值。"""
    import database.session as db_session
    from core.config import settings as cfg

    engine, Session = _sqlite_log_db()
    monkeypatch.setattr(db_session, "SessionLocal", Session)
    monkeypatch.setattr(cfg, "LOG_DB_ENABLED", True)

    h = AlertHandler(window_s=300)
    h.emit(logging.LogRecord(
        "crawler.boss", logging.ERROR, __file__, 1,
        "绑定手机13800138000失败 邮箱zhangsan@example.com", None, None,
    ))
    persisted = h.flush_due(force=True)
    assert len(persisted) == 1

    with Session() as db:
        row = db.query(LogEntry).filter(LogEntry.operation_type == "alert").first()
        assert row is not None
        assert "13800138000" not in (row.message or "")
        assert "13800138000" not in (row.error_detail or "")
        assert "zhangsan@example.com" not in (row.message or "")
        assert "138****8000" in (row.error_detail or "")


def test_archive_overnight_reopens_stream_when_rename_fails(tmp_path, monkeypatch):
    """#180：归档重命名失败后必须重新打开原文件流，否则之后所有文件日志写不出去。"""
    import core.logger as clog

    monkeypatch.setattr(clog, "LOG_DIR", tmp_path)
    base = tmp_path / "app.log"
    base.write_text("old log\n", encoding="utf-8")
    old = (datetime.now() - timedelta(days=1)).timestamp()
    os.utime(base, (old, old))

    handler = logging.handlers.TimedRotatingFileHandler(
        base, when="midnight", backupCount=0, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    # 文件 mtime 是昨天，TimedRotatingFileHandler 初始化会据此算出已过期的
    # rolloverAt；固定到未来，避免 emit 时自行 doRollover 干扰断言。
    handler.rolloverAt = time.time() + 3600
    try:
        def boom(*_args, **_kwargs):
            raise PermissionError("locked")

        monkeypatch.setattr(clog.os, "rename", boom)
        clog._archive_overnight_log(handler)

        assert handler.stream is not None, "重命名失败后 stream 为 None，后续日志会全部丢失"
        assert not handler.stream.closed

        lg = logging.getLogger("test.archive.fail")
        lg.setLevel(logging.INFO)
        lg.propagate = False
        lg.addHandler(handler)
        try:
            lg.info("after failure")
            handler.flush()
        finally:
            lg.removeHandler(handler)

        content = base.read_text(encoding="utf-8")
        assert "old log" in content
        assert "after failure" in content, "重新打开后文件日志仍写不进去"
    finally:
        handler.close()


def test_archive_overnight_still_archives_on_success(tmp_path, monkeypatch):
    """对照：重命名成功时旧文件被归档、新 app.log 可继续写。"""
    import core.logger as clog

    monkeypatch.setattr(clog, "LOG_DIR", tmp_path)
    base = tmp_path / "app.log"
    base.write_text("old log\n", encoding="utf-8")
    old_dt = datetime.now() - timedelta(days=1)
    os.utime(base, (old_dt.timestamp(), old_dt.timestamp()))

    handler = logging.handlers.TimedRotatingFileHandler(
        base, when="midnight", backupCount=0, encoding="utf-8"
    )
    try:
        clog._archive_overnight_log(handler)
        archive = tmp_path / f"app.log.{old_dt.strftime('%Y-%m-%d')}"
        assert archive.exists() and "old log" in archive.read_text(encoding="utf-8")
        assert base.exists() and base.read_text(encoding="utf-8") == ""
        assert handler.stream is not None and not handler.stream.closed
    finally:
        handler.close()
