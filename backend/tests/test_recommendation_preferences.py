# -*- coding: utf-8 -*-
"""个性化推荐偏好生效守卫（第 47 轮，差距 #58）。

页面上「期望薪资」与「启用推荐」以前只写入 `user_profiles`，推荐服务从不读取：
- 设了 20-25K 仍推 10K 或 40K 的岗位；
- 关掉「启用推荐」每日推荐照旧返回。
本文件钉住三件事：
1. 薪资过滤按「月等效」（月基薪 × 年发薪月数 ÷ 12），与统计口径同一公式；
2. 面议（薪资未知）不因薪资被排除；0 / None 表示不限；
3. 关闭开关后服务返回空，接口 `enabled=False` 让前端能区分「已关闭」与「暂无推荐」。
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from api.routes.recommendation import get_daily_recommendation
from database.session import Base
from models.job import Job
from services.recommendation_service import (
    get_daily_recommendations,
    get_or_create_profile,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user():
    return SimpleNamespace(id=1)


def _job(title, salary_min=None, salary_max=None, months=12):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company="A公司",
        city="杭州",
        salary=f"{salary_min}-{salary_max}" if salary_min is not None else "面议",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_months=months,
        created_at=datetime.now() - timedelta(days=1),
    )


def _profile(db, user_id=1, **fields):
    profile = get_or_create_profile(db, user_id)
    for key, value in fields.items():
        setattr(profile, key, value)
    db.commit()
    return profile


def _titles(recs):
    return {rec["job_title"] for rec in recs}


def test_salary_filter_uses_monthly_equivalent_and_keeps_negotiable(db):
    _profile(db, salary_min=20000, salary_max=25000)
    db.add_all([
        _job("A 20-25K 12薪", 20000, 25000, 12),
        # 19K·13薪 月等效 20583：若按基薪比较会被 20K 下限错杀
        _job("B 19K 13薪", 19000, 19000, 13),
        # 18K·13薪 月等效 19500，低于 20K 下限，应排除
        _job("C 18K 13薪", 18000, 18000, 13),
        _job("D 10-15K", 10000, 15000, 12),
        _job("E 30-40K", 30000, 40000, 12),
        _job("F 面议", None, None, None),
    ])
    db.commit()

    recs = get_daily_recommendations(db, 1, top_k=10)
    titles = _titles(recs)

    assert "A 20-25K 12薪" in titles
    assert "B 19K 13薪" in titles, "13 薪 19K 的月等效是 20583，应按月等效进入 20-25K 区间"
    assert "C 18K 13薪" not in titles
    assert "D 10-15K" not in titles
    assert "E 30-40K" not in titles
    assert "F 面议" in titles, "薪资未知（面议）不能臆断不匹配被排除"


def test_salary_filter_upper_bound_uses_monthly_equivalent(db):
    # 只设上限 21000：20K·13薪 月等效 21667 > 21000 应排除（按基薪 20000 会误留）
    _profile(db, salary_min=None, salary_max=21000)
    db.add_all([
        _job("H 20K 13薪", 20000, 20000, 13),
        _job("I 19K 12薪", 19000, 19000, 12),
    ])
    db.commit()

    titles = _titles(get_daily_recommendations(db, 1, top_k=10))
    assert "I 19K 12薪" in titles
    assert "H 20K 13薪" not in titles


def test_salary_filter_zero_means_unlimited(db):
    _profile(db, salary_min=0, salary_max=0)
    db.add_all([
        _job("低薪", 5000, 6000, 12),
        _job("高薪", 50000, 60000, 12),
    ])
    db.commit()

    titles = _titles(get_daily_recommendations(db, 1, top_k=10))
    assert {"低薪", "高薪"} <= titles, "0 表示不限，不是「上限 0 元」"


def test_disabled_recommendation_returns_empty_and_route_reports_disabled(db, user):
    _profile(db, enable_recommendation=False)
    db.add(_job("A 20-25K", 20000, 25000, 12))
    db.commit()

    assert get_daily_recommendations(db, 1, top_k=10) == []

    resp = get_daily_recommendation(top_k=10, db=db, current_user=user)
    assert resp.enabled is False
    assert resp.recommendations == []
    assert resp.total == 0


def test_enabled_recommendation_route_reports_enabled(db, user):
    _profile(db, enable_recommendation=True)
    db.add(_job("A 20-25K", 20000, 25000, 12))
    db.commit()

    resp = get_daily_recommendation(top_k=10, db=db, current_user=user)
    assert resp.enabled is True
    assert resp.total == len(resp.recommendations)
    assert resp.total >= 1
