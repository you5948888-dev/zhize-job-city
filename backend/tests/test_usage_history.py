# -*- coding: utf-8 -*-
"""用量看板与匹配历史的守卫（第 37 轮，差距 #11）。

这两张表「只写不读」了很久：`token_usages` 在 chat.py 落库后没人查，
`match_results` 每次匹配无条件 `db.add`。本轮补读侧并修掉重复插入。

钉住四件事：
1. 用量只统计窗口内、且严格按 user 隔离（不能串号）；
2. 不返回金额 —— `estimated_cost` 从未赋值，给个 0 元的「成本」比不给更误导；
3. 同一 (简历, 岗位) 反复匹配不新增行（原来点三次 = 三倍行数）；
4. 匹配历史按「简历 × 岗位」去重，且只返回本人数据。
"""
from datetime import datetime, timedelta

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from models.resume import MatchResult, Resume
from models.token_usage import TokenUsage
from models.user import User
from services import usage_service
from services.matching_service import save_match_results


@pytest.fixture
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _user(name, role="user"):
    return User(username=name, password_hash="x", role=role)


def _resume(user_id, filename="resume.pdf"):
    return Resume(
        user_id=user_id,
        filename=filename,
        file_path=f"/tmp/{filename}",  # 该列 NOT NULL
        file_type="pdf",
        status="parsed",
    )


def _job(title="Java开发"):
    return Job(platform="BOSS直聘", job_title=title, company="A公司", city="杭州")


def _usage(user_id, model="mimo-v2.5", tokens=100, days_ago=0, call_type="chat"):
    return TokenUsage(
        user_id=user_id,
        model_name=model,
        prompt_tokens=tokens // 2,
        completion_tokens=tokens - tokens // 2,
        total_tokens=tokens,
        duration_ms=1000,
        call_type=call_type,
        created_at=datetime.now() - timedelta(days=days_ago),
    )


# ==================== 用量看板 ====================

def test_usage_summary_is_scoped_to_user(db):
    """普通用户只能看到自己的用量：串号就是隐私事故。"""
    db.add_all([_usage(1, tokens=100), _usage(2, tokens=900)])
    db.commit()

    mine = usage_service.usage_summary(db, user_id=1, days=30)
    assert mine["scope"] == "self"
    assert mine["total"]["requests"] == 1
    assert mine["total"]["total_tokens"] == 100

    site = usage_service.usage_summary(db, user_id=None, days=30)
    assert site["scope"] == "all"
    assert site["total"]["total_tokens"] == 1000


def test_usage_summary_respects_window(db):
    """窗口外的旧数据不能算进来，否则「近 7 天」永远是全量。"""
    db.add_all([_usage(1, tokens=100, days_ago=1), _usage(1, tokens=500, days_ago=30)])
    db.commit()

    week = usage_service.usage_summary(db, user_id=1, days=7)
    assert week["total"]["total_tokens"] == 100


def test_usage_summary_groups(db):
    db.add_all([
        _usage(1, model="mimo-v2.5", tokens=100, call_type="chat"),
        _usage(1, model="mimo-v2.5", tokens=200, call_type="chat"),
        _usage(1, model="bge-rerank", tokens=50, call_type="rerank"),
    ])
    db.commit()

    data = usage_service.usage_summary(db, user_id=1, days=30)

    by_model = {m["model"]: m for m in data["by_model"]}
    assert by_model["mimo-v2.5"]["requests"] == 2
    assert by_model["mimo-v2.5"]["total_tokens"] == 300
    assert by_model["bge-rerank"]["total_tokens"] == 50
    # 按 token 降序：最费钱的模型排最前
    assert data["by_model"][0]["model"] == "mimo-v2.5"

    by_type = {c["call_type"]: c for c in data["by_call_type"]}
    assert by_type["chat"]["requests"] == 2

    assert len(data["by_day"]) == 1


def test_usage_summary_never_reports_money(db):
    """`estimated_cost` 字段从未赋值，接口不能拿它编一个「成本」。"""
    db.add(_usage(1, tokens=100))
    db.commit()

    data = usage_service.usage_summary(db, user_id=1, days=30)

    assert "cost" not in data["total"]
    assert all("cost" not in item for item in data["by_model"])
    # 但必须声明 token 是估算口径，否则前端会当账单展示
    assert "估算" in data["token_note"]


# ==================== 匹配历史 ====================

def test_save_match_results_is_idempotent_per_job(db):
    """同一 (简历, 岗位) 反复匹配不新增行 —— 原来点三次就是三倍行数。"""
    user = _user("u1")
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job()
    db.add_all([resume, job])
    db.commit()

    payload = [{"job_id": job.id, "total_score": 80.0}]
    save_match_results(db, user.id, resume.id, payload)
    save_match_results(db, user.id, resume.id, payload)
    save_match_results(db, user.id, resume.id, [{"job_id": job.id, "total_score": 91.5}])

    rows = db.query(MatchResult).all()
    assert len(rows) == 1, "同一对反复匹配不该追加新行"
    assert rows[0].total_score == 91.5, "分数应以最后一次为准"


def test_match_history_dedupes_and_isolates(db):
    """历史按「简历 × 岗位」去重，且只返回本人数据。"""
    u1, u2 = _user("u1"), _user("u2")
    db.add_all([u1, u2])
    db.commit()

    resume = _resume(u1.id)
    job_a, job_b = _job("Java开发"), _job("前端开发")
    db.add_all([resume, job_a, job_b])
    db.commit()

    # 模拟历史遗留的重复行（旧版无条件插入留下的）
    for score in (70.0, 80.0):
        db.add(MatchResult(resume_id=resume.id, job_id=job_a.id, user_id=u1.id, total_score=score))
    db.add(MatchResult(resume_id=resume.id, job_id=job_b.id, user_id=u1.id, total_score=60.0))
    db.add(MatchResult(resume_id=resume.id, job_id=job_a.id, user_id=u2.id, total_score=99.0))
    db.commit()

    history = usage_service.match_history(db, u1.id, limit=10)
    keys = [(h["resume_id"], h["job_id"]) for h in history]

    assert len(keys) == len(set(keys)), "结果里不该出现重复的（简历, 岗位）"
    assert len(history) == 2
    assert all(h["job_title"] in ("Java开发", "前端开发") for h in history)
    assert all(h["resume_name"] == "resume.pdf" for h in history)


def test_match_history_limit_applies_after_dedupe(db):
    """先 limit 再去重会少给（20 条重复只凑出 1 条），必须先归并再截断。"""
    user = _user("u1")
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    db.add(resume)
    db.commit()

    jobs = [_job(f"岗位{i}") for i in range(3)]
    db.add_all(jobs)
    db.commit()

    for job in jobs:
        for _ in range(3):  # 每个岗位三条重复行
            db.add(MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=80.0))
    db.commit()

    history = usage_service.match_history(db, user.id, limit=2)
    assert len(history) == 2
