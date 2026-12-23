# -*- coding: utf-8 -*-
"""岗位字段标准化的守卫（第 90 轮，差距 #181/#182/#183）。

历史事故：
- `salary_parser.normalize_experience` 只取第一个数字，"1-3年" 被归成
  "1年以下"、"3-5年" 归成 "1-3年"、"5-10年" 归成 "3-5年"、"10年以上" 归成
  "5-10年" —— 经验分布整体下移一档，库里 "10年以上" 甚至为 0；
- `skill_extractor._SPLIT_RE` 把斜杠当分隔符，`CI/CD` 落库变成 `CI;CD`
  两个生词，词频与筛选都点不中；
- 筛选项写死 6 个经验枚举，漏了落库值里真实存在的「在校」。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import job_service
from services.field_normalizer import normalize_experience as field_normalize_experience
from services.salary_parser import normalize_experience
from services.skill_extractor import (
    canonical_skill,
    extract_skills,
    normalize_skills,
    split_skills,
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


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("在校", "在校"),
        ("应届生", "应届"),
        ("经验不限", "应届"),
        ("1年以内", "1年以下"),
        ("1-3年", "1-3年"),
        ("3-5年", "3-5年"),
        ("5-10年", "5-10年"),
        ("10年以上", "10年以上"),
        ("10-15年", "10年以上"),
        ("3年", "1-3年"),
        ("5年以上", "5-10年"),
    ],
)
def test_salary_parser_experience_buckets(raw, expected):
    """区间按上界分桶、下限语义按门槛落桶，不能再按首个数字下移。"""
    assert normalize_experience(raw) == expected


def test_experience_normalizers_agree_and_keep_empty_contract():
    """写入侧（salary_parser）与展示侧（field_normalizer）分桶必须一致。"""
    samples = ["1-3年", "3-5年", "5-10年", "10年以上", "1年以内", "应届生", "在校"]
    for raw in samples:
        assert normalize_experience(raw) == field_normalize_experience(raw), raw
    assert normalize_experience("") == ""
    assert field_normalize_experience("") == "不限"


def test_split_skills_keeps_slash_skill_intact():
    """CI/CD 是规范词表里的单个技能，不能被斜杠分隔规则拆成 CI 和 CD。"""
    assert split_skills("CI/CD;Python") == ["CI/CD", "Python"]
    assert split_skills("ci / cd、Python") == ["CI/CD", "Python"]
    assert split_skills("持续集成；CI/CD") == ["持续集成", "CI/CD"]
    assert normalize_skills("Python;CI/CD") == "Python;CI/CD"
    assert canonical_skill("CI / CD") == "CI/CD"
    # 真正的多值分隔仍要拆
    assert split_skills("Java/Spring Boot") == ["Java", "Spring Boot"]


def test_extract_then_split_roundtrip_for_ci_cd():
    """extract_skills 抽出的 CI/CD 经过 split_skills 后仍是一个词。"""
    extracted = extract_skills("有持续集成与 CI/CD 落地经验")
    assert "CI/CD" in extracted.split(";")
    assert split_skills(extracted) == ["CI/CD"]


def test_filter_options_cover_in_school_experience(db):
    """库里有「在校」岗位，筛选项就必须给「在校」，否则该经验维度永远筛不到。"""
    db.add(Job(
        platform="BOSS直聘", job_title="后端开发实习",
        company="A公司", city="杭州", experience="在校",
    ))
    db.commit()

    options = job_service.get_filter_options(db)
    assert options["experiences"] == [
        "在校", "应届", "1年以下", "1-3年", "3-5年", "5-10年", "10年以上",
    ]
    assert "在校" in options["experiences"]
