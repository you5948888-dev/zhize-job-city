# -*- coding: utf-8 -*-
"""推荐接口输入校验守卫（第 78 轮，差距 #145）。

此前 `behavior_type` 是任意字符串，非法值也入库并返回「行为已记录」但画像不更新；
`recommendation_frequency` 无枚举校验；`/daily`、`/similar/{job_id}` 的 `top_k`
无范围约束，负数会落到 SQL LIMIT。
"""
import inspect

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from api.routes.recommendation import get_daily_recommendation, get_similar_jobs
from database.session import Base
from schemas.recommendation import BehaviorRecord, UserProfileUpdate
from services import recommendation_service as rec_service


def test_behavior_type_rejects_unknown_value():
    for value in ("view", "apply", "collect", "search"):
        assert BehaviorRecord(behavior_type=value).behavior_type == value
    with pytest.raises(ValidationError):
        BehaviorRecord(behavior_type="hack")


def test_recommendation_frequency_must_be_known_enum():
    for value in ("daily", "weekly", "manual"):
        assert UserProfileUpdate(recommendation_frequency=value).recommendation_frequency == value
    assert UserProfileUpdate().recommendation_frequency is None
    with pytest.raises(ValidationError):
        UserProfileUpdate(recommendation_frequency="hourly")


def _range_of(fn, name):
    default = inspect.signature(fn).parameters[name].default
    metas = getattr(default, "metadata", [])
    ge = next((getattr(m, "ge", None) for m in metas if getattr(m, "ge", None) is not None), None)
    le = next((getattr(m, "le", None) for m in metas if getattr(m, "le", None) is not None), None)
    return ge, le


def test_top_k_query_params_are_bounded():
    for fn in (get_daily_recommendation, get_similar_jobs):
        assert _range_of(fn, "top_k") == (1, 50)


def test_content_recommendations_non_positive_top_k_returns_empty():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        assert rec_service.get_content_based_recommendations(db, 1, top_k=0) == []
        assert rec_service.get_content_based_recommendations(db, 1, top_k=-3) == []
    finally:
        db.close()
