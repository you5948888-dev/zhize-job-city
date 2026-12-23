# -*- coding: utf-8 -*-
"""简历匹配服务守卫（第 79 轮，差距 #149/#150）。

- RAG 检索异常直接冒泡会让 POST /api/resume/{id}/match 变成 500，
  且原有的「无结果降级最新岗位」路径走不到；
- 路由 top_k 无上下界，非正数会落到负 limit / 空候选；服务入口也需挡非正 top_k。
"""
import inspect
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from api.routes.resume import match_resume_to_jobs
from database.session import Base
from models.job import Job
from services import matching_service as ms
from services.rag import rag_service


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _job(title, days=0):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company="A公司",
        city="杭州",
        salary="20-25K",
        salary_min=20000,
        salary_max=25000,
        salary_months=12,
        skills="Python;MySQL",
        education="本科",
        experience="3-5年",
        job_type="社招",
        created_at=datetime.now() - timedelta(days=days),
    )


def _resume():
    return SimpleNamespace(
        id=1,
        current_position="Python后端",
        skills=["Python"],
        expected_cities=["杭州"],
        experience_years=3,
        education="本科",
        expected_salary_min=None,
        expected_salary_max=None,
    )


def test_find_matching_jobs_falls_back_when_rag_raises(db, monkeypatch):
    db.add_all([_job("Python后端", days=0), _job("Java开发", days=1)])
    db.commit()

    def boom(query, top_k=10):
        raise RuntimeError("chroma unavailable")

    monkeypatch.setattr(rag_service, "search_relevant_jobs", boom)
    results = ms.find_matching_jobs(db, _resume(), top_k=5)

    assert {r["job_title"] for r in results} == {"Python后端", "Java开发"}


def test_find_matching_jobs_keeps_rag_order_before_score_tie(db, monkeypatch):
    first = _job("同分A")
    second = _job("同分B")
    db.add_all([first, second])
    db.commit()

    monkeypatch.setattr(
        rag_service, "search_relevant_jobs",
        lambda q, top_k=10: [second.id, first.id],
    )
    results = ms.find_matching_jobs(db, _resume(), top_k=5)

    assert [r["job_title"] for r in results] == ["同分B", "同分A"]


def test_match_top_k_bounded_and_non_positive_returns_empty(db):
    default = inspect.signature(match_resume_to_jobs).parameters["top_k"].default
    metas = getattr(default, "metadata", [])
    ge = next((getattr(m, "ge", None) for m in metas if getattr(m, "ge", None) is not None), None)
    le = next((getattr(m, "le", None) for m in metas if getattr(m, "le", None) is not None), None)
    assert (ge, le) == (1, 50)
    assert ms.find_matching_jobs(db, _resume(), top_k=0) == []
