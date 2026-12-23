# -*- coding: utf-8 -*-
"""个性化推荐服务端链路守卫（第 77 轮，差距 #142/#143/#144）。

1. 技能匹配按拆分后的技能整词比较，打分与推荐理由同一口径；
2. 用户显式设置的偏好优先，行为推断只填补未设置的维度；
3. 相似岗位保持 RAG 相似度顺序，RAG 异常或失效 id 时回退同城/同公司补齐。
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import recommendation_service as rec_service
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


def _job(title, city="杭州", company="A公司", skills=None, job_type="社招", days=1):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company=company,
        city=city,
        salary="20-25K",
        salary_min=20000,
        salary_max=25000,
        salary_months=12,
        skills=skills,
        job_type=job_type,
        created_at=datetime.now() - timedelta(days=days),
    )


def _profile(db, user_id=1, **fields):
    profile = rec_service.get_or_create_profile(db, user_id)
    for key, value in fields.items():
        setattr(profile, key, value)
    db.commit()
    return profile


# ---------- #142 技能整词匹配 ----------

def test_skill_match_is_exact_token_not_substring(db):
    _profile(db, preferred_cities=[], preferred_job_types=[], preferred_skills=["Go", "Java"])
    db.add_all([
        _job("Python后端", skills="Django;Python"),
        _job("Go后端", skills="Go;Docker"),
    ])
    db.commit()

    recs = rec_service.get_content_based_recommendations(db, 1, top_k=10)
    by_title = {rec["job_title"]: rec for rec in recs}

    python_rec = by_title["Python后端"]
    assert python_rec["recommendation_score"] == 65, (
        "Go 不应命中 Django，Java 不应命中 JavaScript；只应拿基础分 50 + 最近发布 15"
    )
    assert "技能匹配" not in (python_rec["recommendation_reason"] or "")

    go_rec = by_title["Go后端"]
    assert go_rec["recommendation_score"] == 70
    assert "技能匹配：Go" in go_rec["recommendation_reason"]


def test_skill_reason_uses_same_exact_match_as_score(db):
    _profile(db, preferred_cities=[], preferred_job_types=[], preferred_skills=["Java"])
    db.add(_job("前端", skills="JavaScript;Vue"))
    db.commit()

    recs = rec_service.get_content_based_recommendations(db, 1, top_k=10)
    assert recs[0]["recommendation_score"] == 65
    assert "技能匹配" not in (recs[0]["recommendation_reason"] or "")


# ---------- #143 显式偏好优先 ----------

def test_explicit_profile_preferences_win_over_behavior_analysis(db):
    _profile(db, preferred_cities=["北京"], preferred_job_types=[], preferred_skills=[])
    beijing = _job("北京岗位", city="北京")
    hangzhou = _job("杭州岗位", city="杭州")
    db.add_all([beijing, hangzhou])
    db.commit()
    rec_service.record_behavior(db, 1, job_id=hangzhou.id, behavior_type="view")

    profile = rec_service.get_or_create_profile(db, 1)
    assert profile.preferred_cities == ["北京"], "行为分析不能覆盖用户显式设置的偏好城市"

    recs = rec_service.get_content_based_recommendations(db, 1, top_k=10)
    titles = {rec["job_title"] for rec in recs}
    assert titles == {"北京岗位"}
    assert "城市偏好：北京" in recs[0]["recommendation_reason"]


def test_behavior_preferences_used_when_profile_has_no_explicit_preference(db):
    _profile(db, preferred_cities=[], preferred_skills=[], preferred_job_types=[])
    beijing = _job("北京岗位", city="北京")
    hangzhou = _job("杭州岗位", city="杭州")
    db.add_all([beijing, hangzhou])
    db.commit()
    rec_service.record_behavior(db, 1, job_id=hangzhou.id, behavior_type="view")

    recs = rec_service.get_content_based_recommendations(db, 1, top_k=10)
    titles = {rec["job_title"] for rec in recs}
    assert titles == {"杭州岗位"}
    assert rec_service.get_or_create_profile(db, 1).preferred_cities == ["杭州"]


# ---------- #144 相似岗位：保序、降级、补齐 ----------

def test_similar_jobs_keep_rag_rank_order(db, monkeypatch):
    current = _job("当前岗位", city="杭州")
    j1, j2, j3 = _job("岗位1"), _job("岗位2", city="上海"), _job("岗位3")
    db.add_all([current, j1, j2, j3])
    db.commit()

    monkeypatch.setattr(rag_service, "search_relevant_jobs", lambda q, top_k=10: [j3.id, current.id, j1.id])
    recs = rec_service.get_similar_job_recommendations(db, current.id, top_k=2)

    assert [rec["job_id"] for rec in recs] == [j3.id, j1.id]


def test_similar_jobs_fallback_when_rag_raises(db, monkeypatch):
    current = _job("当前岗位", city="杭州", company="A公司")
    same_city = _job("同城岗位", city="杭州", company="B公司")
    same_company = _job("同公司岗位", city="上海", company="A公司")
    db.add_all([current, same_city, same_company])
    db.commit()

    def boom(query, top_k=10):
        raise RuntimeError("chroma unavailable")

    monkeypatch.setattr(rag_service, "search_relevant_jobs", boom)
    recs = rec_service.get_similar_job_recommendations(db, current.id, top_k=5)

    ids = {rec["job_id"] for rec in recs}
    assert ids == {same_city.id, same_company.id}


def test_similar_jobs_backfill_when_rag_ids_stale(db, monkeypatch):
    current = _job("当前岗位", city="杭州", company="A公司")
    other = _job("同城岗位", city="杭州", company="A公司")
    db.add_all([current, other])
    db.commit()

    monkeypatch.setattr(rag_service, "search_relevant_jobs", lambda q, top_k=10: [9999])
    recs = rec_service.get_similar_job_recommendations(db, current.id, top_k=3)

    assert [rec["job_id"] for rec in recs] == [other.id]
