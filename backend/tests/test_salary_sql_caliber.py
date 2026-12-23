# -*- coding: utf-8 -*-
"""SQL 侧薪资口径（月等效）的守卫测试。

折算有两处实现，一处失守都会静默出偏差：

- **Python 侧** `salary_stats.aggregate`：拉回内存算分位（统计页）
- **SQL 侧** `job_service._month_equiv`：分组/分桶/求均值交给数据库（看板）

两处公式不一致时，同一页应用里「看板的平均薪资」和「统计页的中位数」
会是两个薪资体系，而且都不会报错 —— 只是数字对不上，没人能一眼看出是谁错。
"""
from datetime import datetime

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import job_service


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


def _job(lo, hi, months, platform="BOSS直聘", city="杭州"):
    return Job(
        platform=platform,
        job_title="后端开发工程师",
        company=f"{lo}-{months}薪",
        city=city,
        job_type="社招",
        salary_min=lo,
        salary_max=hi,
        salary_months=months,
        created_at=datetime(2026, 10, 28, 10, 0, 0),
    )


def test_platform_avg_uses_month_equivalent(db):
    """13 薪的平台不能因为月基薪低就被判成「给得少」。

    用月基薪平均时，同一个年包的 13 薪岗（20K）反而比 12 薪岗（21.7K）看起来更低，
    结论直接读反。
    """
    db.add_all([
        _job(20000, 30000, 15, platform="BOSS直聘"),
        _job(20000, 30000, 12, platform="BOSS直聘"),
        _job(10000, 10000, 12, platform="牛客"),
    ])
    db.commit()

    rows = {r["platform"]: r for r in job_service.get_platform_comparison(db)}

    # BOSS：(20000×15/12 + 20000×12/12) / 2 = (25000 + 20000) / 2 = 22500
    assert rows["BOSS直聘"]["avg_salary_min"] == 22500
    assert rows["BOSS直聘"]["avg_salary_max"] == 33750      # (37500 + 30000) / 2
    assert rows["牛客"]["avg_salary_min"] == 10000, "12 薪不受影响"


def test_dashboard_bucket_uses_month_equivalent(db):
    """15K·16薪 = 20K 月等效，必须落进 15K-25K 而不是 10K-15K。

    按月基薪分桶会让 25% 的岗位整体左移一档，看板读出来的「主流薪资带」偏低。
    """
    db.add_all([
        _job(15000, 15000, 16),                 # 15000×16/12 = 20000 → 15K-25K
        _job(14000, 14000, 12),
        _job(14000, 14000, 12),
    ])
    db.commit()

    dist = {
        d["range"]: d["count"]
        for d in job_service.get_dashboard_stats(db)["salary_distribution"]
    }

    assert dist["15K-25K"] == 1
    assert dist["10K-15K"] == 2, "12 薪的 14000 不该被折算挪档"


def test_sql_and_python_caliber_agree(db):
    """同一批数据，SQL 侧均值与 Python 侧中点必须对得上。

    这里故意只用一条，避开「均值 vs 中位数」的差异 —— 目的只是确认
    两边乘的是同一个 `months/12`，而不是一边漏乘。
    """
    db.add_all([_job(24000, 24000, 18)])       # 24000×18/12 = 36000
    db.commit()

    rows = {r["platform"]: r for r in job_service.get_platform_comparison(db)}
    stat = job_service.get_salary_stats(db, min_samples=1)[0]

    assert rows["BOSS直聘"]["avg_salary_min"] == 36000
    assert stat.median == 36000
    assert stat.months_adjusted == 1


def test_out_of_range_months_fallback_to_12_on_both_sides(db):
    """越界月数（6薪/60薪）SQL 与 Python 都必须回落 12。

    只做 coalesce 时 SQL 侧会按月数原值折算：60 薪放大 5 倍、6 薪腰斩，
    而 Python 侧 `months_of` 越界回落 12 —— 平台均价/看板分桶与统计页再次分叉。
    """
    db.add_all([
        _job(12000, 12000, 60, platform="BOSS直聘"),
        _job(12000, 12000, 6, platform="BOSS直聘"),
    ])
    db.commit()

    row = {r["platform"]: r for r in job_service.get_platform_comparison(db)}["BOSS直聘"]
    dist = {
        d["range"]: d["count"]
        for d in job_service.get_dashboard_stats(db)["salary_distribution"]
    }
    stat = job_service.get_salary_stats(db, min_samples=1)[0]

    assert row["avg_salary_min"] == 12000
    assert row["avg_salary_max"] == 12000
    assert dist["10K-15K"] == 2, "60 薪不能把 12000 推进 40K+"
    assert stat.median == 12000


def test_platform_avg_excludes_dirty_floor_and_incomplete_rows(db):
    """平台均价必须与统计页同口径：排除 <3000 脏值，且要求薪资上下限齐全。

    旧实现只判 salary_min 非空：1500-2500 的脏岗进均价，缺 salary_max 的行
    只进下限不进上限，会算出 avg_min > avg_max 的倒挂区间。
    """
    db.add_all([
        _job(20000, 30000, 12, platform="BOSS直聘"),
        _job(1500, 2500, 12, platform="BOSS直聘"),
        _job(50000, None, 12, platform="BOSS直聘"),
    ])
    db.commit()

    row = {r["platform"]: r for r in job_service.get_platform_comparison(db)}["BOSS直聘"]

    assert row["avg_salary_min"] == 20000
    assert row["avg_salary_max"] == 30000
    assert row["avg_salary_min"] <= row["avg_salary_max"]

