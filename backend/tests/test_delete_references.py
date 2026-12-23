# -*- coding: utf-8 -*-
"""删除路径的引用完整性守卫（第 39 轮）。

真实库取证（`information_schema.REFERENTIAL_CONSTRAINTS`）：

    match_results.job_id  → jobs.id   NO ACTION
    user_behaviors.job_id → jobs.id   NO ACTION
    user_behaviors.user_id→ users.id  NO ACTION

`NO ACTION` 在 InnoDB 里的实际行为等于 RESTRICT：被引用行删不掉。而删除路径
（批量清理 / 删采集任务 / 注销用户）都没有清这些引用行，于是：

- 批量清理岗位：只要有一个岗位被匹配过，DELETE 抛 1451，整批 500；
- 删采集任务：任务下只要有一个被匹配过的岗位，整个任务删不掉；
- 注销用户：只要产生过浏览/收藏行为，账号就删不掉。

这些在 SQLite 里默认测不出来（外键默认关闭），所以 fixture 显式开
`PRAGMA foreign_keys=ON` —— 不开启的话这组用例会「全绿但什么都没验证」。
"""
import pytest
from sqlalchemy import event
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from database.session import Base
from models.job import CrawlTask, Job
from models.resume import MatchResult, Resume
from models.user import User
from models.user_profile import UserBehavior, UserProfile
from schemas.job import JobBatchDeleteRequest
from services import job_service


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    # SQLite 默认不强制外键：不开这个 PRAGMA，下面的用例全部"通过"但验证不到东西
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _user(name="u1"):
    return User(username=name, password_hash="x", role="user")


def _job(title="Java开发", crawl_task_id=None):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company="A公司",
        city="杭州",
        crawl_task_id=crawl_task_id,
    )


def _resume(user_id):
    return Resume(
        user_id=user_id,
        filename="r.pdf",
        file_path="/tmp/r.pdf",
        file_type="pdf",
        status="parsed",
    )


def test_fk_is_actually_enforced(db):
    """反向验证：不做清理时外键确实会挡住删除。

    没有这条用例，上面三个「删除成功」的断言可能是假绿 ——
    如果 `PRAGMA foreign_keys` 没生效，无论代码怎么写都会通过。
    """
    from sqlalchemy.exc import IntegrityError

    user = _user()
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job()
    db.add_all([resume, job])
    db.commit()
    db.add(MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=80.0))
    db.commit()

    with pytest.raises(IntegrityError):
        db.query(Job).filter(Job.id == job.id).delete()
        db.commit()
    db.rollback()


def test_batch_delete_purges_match_results(db):
    """被匹配过的岗位必须能删掉：先清 match_results，再删 jobs。"""
    user = _user()
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job()
    db.add_all([resume, job])
    db.commit()

    db.add(MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=80.0))
    db.commit()

    result = job_service.delete_jobs_by_criteria(db, JobBatchDeleteRequest(job_ids=[job.id]))

    assert result["deleted_count"] == 1
    assert result["match_results_deleted"] == 1
    assert db.query(Job).count() == 0
    assert db.query(MatchResult).count() == 0


def test_batch_delete_purges_user_behaviors(db):
    """浏览/收藏行为同样引用 jobs.id，不清就删不动。"""
    user = _user()
    db.add(user)
    db.commit()
    job = _job()
    db.add(job)
    db.commit()

    db.add(UserBehavior(user_id=user.id, job_id=job.id, behavior_type="view"))
    db.commit()

    result = job_service.delete_jobs_by_criteria(db, JobBatchDeleteRequest(job_ids=[job.id]))

    assert result["deleted_count"] == 1
    assert result["user_behaviors_deleted"] == 1
    assert db.query(UserBehavior).count() == 0


def test_crawl_task_cascade_purges_references(db):
    """删采集任务连带删岗位时同样要先清引用。"""
    task = CrawlTask(
        platform="BOSS直聘",
        keywords='["Java"]',
        cities='["杭州"]',
        status="completed",
    )
    db.add(task)
    db.commit()

    user = _user()
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job(crawl_task_id=task.id)
    db.add_all([resume, job])
    db.commit()
    db.add(MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=70.0))
    db.commit()

    result = job_service.delete_crawl_task(db, task.id, cascade_jobs=True)

    assert result["jobs_deleted"] == 1
    assert result["match_results_deleted"] == 1
    assert db.query(CrawlTask).count() == 0
    assert db.query(Job).count() == 0


def test_delete_user_clears_profile_and_behaviors(db):
    """注销用户：画像与行为记录都有 user_id 外键，漏清就删不掉账号。"""
    from services.auth_service import delete_user

    admin = User(username="admin", password_hash="x", role="admin")
    victim = _user("victim")
    db.add_all([admin, victim])
    db.commit()

    job = _job()
    db.add(job)
    db.commit()
    db.add_all([
        UserProfile(user_id=victim.id),
        UserBehavior(user_id=victim.id, job_id=job.id, behavior_type="collect"),
    ])
    db.commit()

    result = delete_user(db, victim.id, current_user_id=admin.id)

    assert result["behaviors_deleted"] == 1
    assert db.query(User).filter(User.id == victim.id).count() == 0
    assert db.query(UserProfile).count() == 0
    assert db.query(UserBehavior).count() == 0
    # 岗位是公共资产，不该被连带删除
    assert db.query(Job).count() == 1


def test_single_delete_purges_references(db, monkeypatch):
    """单条删除（DELETE /api/jobs/{id}）同样要先清引用行，不能 500。"""
    from services.rag import rag_service

    monkeypatch.setattr(rag_service, "delete_job_from_chroma", lambda job_id: True)
    monkeypatch.setattr(job_service, "_rebuild_bm25_after_delete", lambda _db: None)

    user = _user()
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job()
    db.add_all([resume, job])
    db.commit()
    db.add_all([
        MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=80.0),
        UserBehavior(user_id=user.id, job_id=job.id, behavior_type="collect"),
    ])
    db.commit()

    assert job_service.delete_job(db, job.id) is True
    assert db.query(Job).count() == 0
    assert db.query(MatchResult).count() == 0
    assert db.query(UserBehavior).count() == 0


def test_delete_jobs_batch_service_purges_references(db, monkeypatch):
    """delete_jobs_batch 服务入口也要先清引用行。"""
    from services.rag import rag_service

    monkeypatch.setattr(rag_service, "delete_jobs_from_chroma", lambda ids: len(ids))
    monkeypatch.setattr(job_service, "_rebuild_bm25_after_delete", lambda _db: None)

    user = _user()
    db.add(user)
    db.commit()
    resume = _resume(user.id)
    job = _job()
    db.add_all([resume, job])
    db.commit()
    db.add_all([
        MatchResult(resume_id=resume.id, job_id=job.id, user_id=user.id, total_score=70.0),
        UserBehavior(user_id=user.id, job_id=job.id, behavior_type="view"),
    ])
    db.commit()

    assert job_service.delete_jobs_batch(db, [job.id]) == 1
    assert db.query(Job).count() == 0
    assert db.query(MatchResult).count() == 0
    assert db.query(UserBehavior).count() == 0
