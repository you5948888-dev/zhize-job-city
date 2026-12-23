# -*- coding: utf-8 -*-
"""接口与统计的「业界标准」守卫：分页稳定性、桶统计口径、中位数。

第 36 轮盘点发现的四类问题，都是「跑得通但结论不可信」：

1. 排序只有单列 —— `created_at` 在同批采集里大量重复，MySQL 不保证稳定序，
   offset 翻页会重复或漏行；
2. `page` 没有上界 —— `?page=1000000` 让数据库扫千万行再丢弃；
3. 薪资分布逐桶 `COUNT(*)` —— 6 个区间 6 次全表扫；
4. 只给均值不给中位数 —— 均值被少数高薪岗拉偏，读者会以为「这个城市普遍 30K」。
"""
from datetime import datetime

import pytest
from pydantic import ValidationError

import models  # noqa: F401
from database.session import Base
from models.job import Job
from schemas.job import JobFilter
from services import job_service

T0 = datetime(2026, 10, 24, 10, 0, 0)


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


def _job(title, **kw):
    return Job(
        platform=kw.pop("platform", "BOSS直聘"),
        job_title=title,
        company=kw.pop("company", "A公司"),
        city=kw.pop("city", "杭州"),
        created_at=kw.pop("created_at", T0),
        **kw,
    )


# ==================== 分页 ====================

def test_page_has_upper_bound():
    """深分页必须挡在参数校验层，不能交给数据库硬扛。"""
    with pytest.raises(ValidationError):
        JobFilter(page=1001)
    assert JobFilter(page=1000).page == 1000


def test_pagination_is_stable_when_sort_values_tie(db):
    """三条岗位的 created_at 完全相同：没有唯一键兜底时翻页会重复/漏行。"""
    db.add_all([
        _job("A岗", salary_min=10000),
        _job("B岗", salary_min=10000),
        _job("C岗", salary_min=10000),
    ])
    db.commit()

    page1 = job_service.query_jobs(db, JobFilter(page=1, page_size=2))
    page2 = job_service.query_jobs(db, JobFilter(page=2, page_size=2))

    titles = [j.job_title for j in page1.items] + [j.job_title for j in page2.items]
    assert len(titles) == 3
    assert sorted(titles) == ["A岗", "B岗", "C岗"], "同值排序下翻页出现重复或漏行"


# ==================== 统计口径 ====================

def test_salary_buckets_match_legacy_ranges(db):
    """CASE WHEN 分桶必须与原来的 [low, high) 口径完全一致。"""
    db.add_all([
        _job("A", salary_min=0),
        _job("B", salary_min=4999),
        _job("C", salary_min=5000),   # 边界：应落 5K-10K
        _job("D", salary_min=40000),  # 边界：应落 40K+
        _job("E", salary_min=999999),
        _job("F", salary_min=None),   # 面议：不计入任何桶
    ])
    db.commit()

    dist = {d["range"]: d["count"] for d in job_service.get_dashboard_stats(db)["salary_distribution"]}
    assert dist["0-5K"] == 2
    assert dist["5K-10K"] == 1
    assert dist["40K+"] == 2
    assert sum(dist.values()) == 5, "面议岗位不该被算进任何薪资区间"


def test_salary_stats_reports_median_and_sample_size(db):
    """中位数与样本量必须下传：只给均值等于给一个不存在的岗位。"""
    db.add_all([
        _job("普通岗1", salary_min=10000, salary_max=15000),
        _job("普通岗2", salary_min=12000, salary_max=16000),
        _job("普通岗3", salary_min=11000, salary_max=14000),
        _job("异常高薪", salary_min=100000, salary_max=120000),
    ])
    db.commit()

    stat = job_service.get_salary_stats(db)[0]
    assert stat.count == 4
    # 中点：12500 / 14000 / 12500 / 110000 → 中位数 (12500+14000)/2 = 13250
    # 分位统一取整到百元（services/salary_stats 的 unit）：P25/P50/P75 必须同源，
    # 单独让 P50 保留到个位，就会出现「P25=12500、P50=13250、P75=…」这种不同精度的组合
    assert stat.median == pytest.approx(13200.0)
    assert stat.p25 is not None and stat.p75 is not None, "4 条样本必须出分位"
    # 均值被那条高薪拉高到 3 万以上，中位数才是「典型岗位」
    assert (stat.avg_min + stat.avg_max) / 2 > stat.median


def test_salary_stats_skips_small_samples(db):
    """样本不足 3 条的城市不出统计值，避免拿 1 条岗位代表一座城。"""
    db.add_all([
        _job("A", city="杭州", salary_min=10000, salary_max=15000),
        _job("B", city="杭州", salary_min=11000, salary_max=15000),
        _job("C", city="杭州", salary_min=12000, salary_max=15000),
        _job("D", city="郑州", salary_min=8000, salary_max=9000),
    ])
    db.commit()

    cities = [s.city for s in job_service.get_salary_stats(db)]
    assert cities == ["杭州"]
