# -*- coding: utf-8 -*-
"""按日期 / 日期范围批量删除岗位的守卫测试。

岗位有时效性：过期的 JD 会让「岗位数 / 薪资样本量 / 技能词频」一起虚高，
所以删除入口必须支持按入库日期与日期范围清理——但这也是最危险的操作，
因此三条铁律必须有测试守着：

1. 没有任何条件时**必须拒绝**（否则前端少传参数 = 清空全表）；
2. 日期范围倒置、`N 天前` 与日期范围混用都必须拒绝（两种口径叠加算不清删了哪批）；
3. 预览与执行必须用同一套 Query（预览 3 条、实际删 30 条是不可接受的）。
"""
from datetime import datetime, timedelta

import pytest

import models  # noqa: F401  确保所有 ORM 模型注册到 metadata
from database.session import Base
from models.job import Job
from schemas.job import JobBatchDeleteRequest
from services import job_service

# 不能硬编码日期：`older_than_days` 与「今天/昨天」的用例依赖运行当天的日期
TODAY = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)


@pytest.fixture
def db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    # 删除会联动清理向量库；单测里不打真实 ChromaDB
    monkeypatch.setattr(
        "services.rag.rag_service.delete_jobs_from_chroma", lambda ids: len(ids)
    )
    # v2.6.0 起删除后还会重建 BM25 索引。这里必须打桩：否则会用本 fixture
    # 造的那两三条假数据覆盖真实的 sparse_index/bm25_index.pkl，
    # 表现为「跑完测试后 RAG 稀疏召回只剩 2 篇」，且下一条用例才炸。
    monkeypatch.setattr(job_service, "_rebuild_bm25_after_delete", lambda _db: None)
    try:
        yield session
    finally:
        session.close()


def _seed(db):
    rows = [
        Job(platform="BOSS直聘", job_title="Java开发", company="A公司", city="杭州",
            created_at=TODAY, salary_min=20000, salary_max=30000),
        Job(platform="BOSS直聘", job_title="后端开发", company="B公司", city="杭州",
            created_at=TODAY - timedelta(days=1)),
        Job(platform="智联招聘", job_title="大模型应用开发", company="C公司", city="北京",
            created_at=TODAY - timedelta(days=30)),
    ]
    db.add_all(rows)
    db.commit()
    return rows


def test_older_than_days_only_hits_expired_rows(db):
    _seed(db)
    criteria = JobBatchDeleteRequest(older_than_days=7)
    assert job_service.preview_delete(db, criteria)["count"] == 1
    assert job_service.delete_jobs_by_criteria(db, criteria)["deleted_count"] == 1
    assert db.query(Job).count() == 2


def test_single_day_deletes_that_day_only(db):
    _seed(db)
    criteria = JobBatchDeleteRequest(created_from=TODAY.date(), created_to=TODAY.date())
    assert job_service.preview_delete(db, criteria)["count"] == 1
    job_service.delete_jobs_by_criteria(db, criteria)
    assert [j.job_title for j in db.query(Job).all()] == ["后端开发", "大模型应用开发"]


def test_date_range_includes_both_ends(db):
    _seed(db)
    criteria = JobBatchDeleteRequest(
        created_from=(TODAY - timedelta(days=1)).date(), created_to=TODAY.date()
    )
    assert job_service.preview_delete(db, criteria)["count"] == 2


def test_no_condition_is_rejected(db):
    """没有条件就是「删全表」，必须拒绝。"""
    from core.exceptions import BadRequestException

    with pytest.raises(BadRequestException):
        job_service.validate_delete_criteria(JobBatchDeleteRequest())


def test_inverted_range_rejected():
    from core.exceptions import BadRequestException

    criteria = JobBatchDeleteRequest(
        created_from=TODAY.date(), created_to=(TODAY - timedelta(days=3)).date()
    )
    with pytest.raises(BadRequestException):
        job_service.validate_delete_criteria(criteria)


def test_older_than_days_and_range_conflict():
    from core.exceptions import BadRequestException

    criteria = JobBatchDeleteRequest(older_than_days=7, created_from=TODAY.date())
    with pytest.raises(BadRequestException):
        job_service.validate_delete_criteria(criteria)


def test_platform_filter_combines_with_date(db):
    _seed(db)
    criteria = JobBatchDeleteRequest(platform="BOSS直聘", older_than_days=2)
    # BOSS 两条都在 2 天以内（今天/昨天），删除 0 条；智联那条虽过期但平台不符
    assert job_service.preview_delete(db, criteria)["count"] == 0
    criteria = JobBatchDeleteRequest(platform="智联招聘", older_than_days=7)
    assert job_service.preview_delete(db, criteria)["count"] == 1


def test_job_ids_take_priority(db):
    """勾选删除优先于其他条件（前端勾选后不会再带日期）。"""
    rows = _seed(db)
    criteria = JobBatchDeleteRequest(job_ids=[rows[0].id], older_than_days=365)
    assert job_service.preview_delete(db, criteria)["count"] == 1


def test_city_filter_normalizes_and_includes_district_suffix(db):
    """城市条件与岗位筛选同一口径：归一城市名并覆盖「北京·朝阳区」存量写法。"""
    db.add_all([
        Job(platform="BOSS直聘", job_title="A", company="A公司", city="北京"),
        Job(platform="BOSS直聘", job_title="B", company="B公司", city="北京·朝阳区"),
        Job(platform="BOSS直聘", job_title="C", company="C公司", city="上海"),
    ])
    db.commit()

    assert job_service.preview_delete(db, JobBatchDeleteRequest(city="北京"))["count"] == 2
    result = job_service.delete_jobs_by_criteria(db, JobBatchDeleteRequest(city="北京市"))
    assert result["deleted_count"] == 2
    assert [j.job_title for j in db.query(Job).all()] == ["C"]
