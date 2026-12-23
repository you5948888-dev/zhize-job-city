# -*- coding: utf-8 -*-
"""简历上传解析错误文案守卫（第 80 轮，差距 #151）。

`parse_resume` 对「内容过少/无法提取文本」抛的是可行动校验错误，
但 `upload_resume` 内层 `except Exception` 统一转成 500「简历解析失败，请稍后重试」，
用户无法区分扫描件/内容过少与真正的服务故障。未知异常仍必须保持通用 500 且不泄露细节。
"""
import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from api.routes import resume as resume_routes
from database.session import Base
from models.resume import Resume
from services.resume_service import ResumeContentError, parse_resume


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _upload():
    return UploadFile(filename="resume.txt", file=io.BytesIO(b"hello world"))


def _user():
    return SimpleNamespace(id=1)


def _stub_save(monkeypatch):
    def fake_save(content, filename, user_id):
        return "/tmp/fake-resume.txt", "txt"

    monkeypatch.setattr(resume_routes, "save_uploaded_file", fake_save)


def test_parse_resume_short_content_raises_user_facing_error(tmp_path):
    p = tmp_path / "short.txt"
    p.write_text("太短", encoding="utf-8")
    with pytest.raises(ResumeContentError):
        parse_resume(str(p), "txt")


def test_parse_content_error_returns_400_with_reason(db, monkeypatch):
    _stub_save(monkeypatch)

    def boom(path, ftype):
        raise ResumeContentError("简历内容过少或无法提取文本")

    monkeypatch.setattr(resume_routes, "parse_resume", boom)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(resume_routes.upload_resume(file=_upload(), db=db, current_user=_user()))

    assert exc.value.status_code == 400
    assert "内容过少" in exc.value.detail
    row = db.query(Resume).first()
    assert row is not None and row.status == "failed"
    assert "内容过少" in (row.parse_error or "")


def test_unknown_parse_error_still_500_without_leaking_detail(db, monkeypatch):
    _stub_save(monkeypatch)

    def boom(path, ftype):
        raise RuntimeError("/secret/path/key")

    monkeypatch.setattr(resume_routes, "parse_resume", boom)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(resume_routes.upload_resume(file=_upload(), db=db, current_user=_user()))

    assert exc.value.status_code == 500
    assert "secret" not in exc.value.detail
    assert exc.value.detail == "简历解析失败，请稍后重试"
