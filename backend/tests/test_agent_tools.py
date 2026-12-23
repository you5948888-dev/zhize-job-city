# -*- coding: utf-8 -*-
"""Agent 工具口径与边界（第 82 轮，gap-list #157/#158/#159）。

- #157 薪资统计工具没按「月等效 + 薪资下限」口径，13/14 薪岗位被低估；
- #158 搜索工具 limit 无下限，负数在 SQLite 变成不限量，突破「最多 30 条」；
- #159 城市分组未归一，`北京` / `北京·朝阳区` 分裂，还把「全国」当城市输出。
"""
from datetime import datetime

import pytest
import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import agent_service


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


def _job(title, city, lo, hi, months=12, company=None, job_type="社招"):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company=company or f"{city}-{title}公司",
        city=city,
        job_type=job_type,
        salary_min=lo,
        salary_max=hi,
        salary_months=months,
        created_at=datetime(2026, 12, 1, 10, 0, 0),
    )


def test_agent_salary_stats_city_uses_month_equiv_and_salary_floor(db):
    db.add_all([
        _job("后端A", "北京", 10000, 20000, months=24, company="A"),
        _job("后端B", "北京", 10000, 20000, months=12, company="B"),
        _job("后端C", "北京·朝阳区", 20000, 30000, months=12, company="C"),
        # 脏值低于 MIN_SALARY，不能参与均值
        _job("数控", "北京", 1500, 2500, months=12, company="D"),
        # 非单一城市值，聚合里必须排除（哪怕样本 >= 2）
        _job("外地1", "全国", 90000, 120000, company="E"),
        _job("外地2", "全国", 90000, 120000, company="F"),
        # 归一后样本不足 2 条，按原 having count >= 2 口径不出
        _job("独立", "上海", 50000, 60000, company="G"),
    ])
    db.commit()

    out = agent_service._tool_salary_stats(db, group_by="city")
    assert out["tool"] == "salary_stats"
    assert [s["name"] for s in out["stats"]] == ["北京"]
    bj = out["stats"][0]
    assert bj["count"] == 3
    # (10000×24/12 + 10000 + 20000) / 3 = 16666.67 → 16667
    assert bj["avg_min"] == 16667
    # (20000×24/12 + 20000 + 30000) / 3 = 30000
    assert bj["avg_max"] == 30000


def test_agent_salary_stats_job_type_uses_month_equiv(db):
    db.add_all([
        _job("A", "北京", 10000, 20000, months=24, company="A"),
        _job("B", "上海", 10000, 20000, months=12, company="B"),
        _job("C", "北京", 1500, 2500, months=12, company="C"),
    ])
    db.commit()

    out = agent_service._tool_salary_stats(db, group_by="job_type")
    assert len(out["stats"]) == 1
    row = out["stats"][0]
    assert row["name"] == "社招"
    assert row["count"] == 2
    assert row["avg_min"] == 15000      # (20000 + 10000) / 2
    assert row["avg_max"] == 30000      # (40000 + 20000) / 2


def test_agent_count_jobs_city_merges_aliases_and_drops_non_city(db):
    db.add_all([
        _job("A", "北京", 10000, 20000, company="A"),
        _job("B", "北京·朝阳区", 10000, 20000, company="B"),
        _job("C", "北京市", 10000, 20000, company="C"),
        _job("D", "全国", 10000, 20000, company="D"),
        _job("E", "上海", 10000, 20000, company="E"),
    ])
    db.commit()

    out = agent_service._tool_count_jobs(db, group_by="city")
    assert out["total_groups"] == 2
    assert out["groups"] == [
        {"name": "北京", "count": 3},
        {"name": "上海", "count": 1},
    ]


def test_agent_search_jobs_limit_clamped(db):
    for i in range(35):
        db.add(_job(f"岗位{i}", "上海", 10000, 20000, company=f"C{i}"))
    db.commit()

    assert agent_service._tool_search_jobs(db, limit=-1)["count"] == 1
    assert agent_service._tool_search_jobs(db, limit=999)["count"] == 30
    assert agent_service._tool_search_jobs(db, limit=0)["count"] == 1
    assert agent_service._tool_search_jobs(db, limit=None)["count"] == 10
    assert agent_service._tool_search_jobs(db, limit="bad")["count"] == 10
