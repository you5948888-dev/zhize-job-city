# -*- coding: utf-8 -*-
"""推荐偏好写入校验守卫（第 46 轮，差距 #57）。

前端能拦住「下限 > 上限」，但直接调 `PUT /api/recommendation/profile` 仍可写入
下限 30K、上限 20K 或负数的期望薪资 —— 接口校验必须在后端。
partial update 只传一端时，要拿库里已有的另一端合并后再判。
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401  # 注册全部 ORM 表
from api.routes.recommendation import update_user_profile
from database.session import Base
from schemas.recommendation import UserProfileUpdate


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


def test_salary_min_greater_than_max_rejected(db, user):
    with pytest.raises(HTTPException) as exc:
        update_user_profile(
            UserProfileUpdate(salary_min=30000, salary_max=20000),
            db=db,
            current_user=user,
        )
    assert exc.value.status_code == 400
    assert "下限不能高于上限" in exc.value.detail


def test_negative_salary_rejected(db, user):
    for payload in (
        UserProfileUpdate(salary_min=-1),
        UserProfileUpdate(salary_max=-100),
    ):
        with pytest.raises(HTTPException) as exc:
            update_user_profile(payload, db=db, current_user=user)
        assert exc.value.status_code == 400
        assert "不能为负数" in exc.value.detail


def test_partial_update_merges_stored_other_bound(db, user):
    saved = update_user_profile(
        UserProfileUpdate(salary_min=10000, salary_max=20000),
        db=db,
        current_user=user,
    )
    assert saved.salary_min == 10000 and saved.salary_max == 20000

    # 只改下限到 30000，库里上限仍是 20000 -> 必须拒绝，不能只看本次请求的两个字段
    with pytest.raises(HTTPException) as exc:
        update_user_profile(
            UserProfileUpdate(salary_min=30000, salary_max=None),
            db=db,
            current_user=user,
        )
    assert exc.value.status_code == 400

    # 同时把上限抬到 35000 就合法
    saved = update_user_profile(
        UserProfileUpdate(salary_min=30000, salary_max=35000),
        db=db,
        current_user=user,
    )
    assert saved.salary_min == 30000 and saved.salary_max == 35000
