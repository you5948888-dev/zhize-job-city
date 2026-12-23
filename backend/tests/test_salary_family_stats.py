# -*- coding: utf-8 -*-
"""「大类 × 城市」薪资统计的守卫测试。

为什么单独一个文件：这一层的风险不是算错，而是**静默漏样本**——
`job_family` 是后加的列，存量行没回填时全是 NULL，按大类过滤会把它们整体漏掉，
不报错、不告警。所以既要测「过滤生效」，也要测「不过滤时一条都不许丢」。
"""
from datetime import datetime

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import job_service
from services.job_family import family_of

T0 = datetime(2026, 10, 28, 10, 0, 0)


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


def _job(title, company, family, city="杭州", lo=15000, hi=20000, job_type="社招"):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company=company,
        city=city,
        job_type=job_type,
        job_family=family,
        salary_min=lo,
        salary_max=hi,
        created_at=T0,
    )


def test_family_key_exists_for_chinese_name():
    """中文名必须能转成 key —— 前端下拉给中文名，接口内部按 key 过滤。"""
    assert family_of("后端开发"), "「后端开发」必须在族表里，否则大类过滤永远查空"


def test_family_filter_accepts_key_and_chinese_name(db):
    key = family_of("后端开发")
    db.add_all([
        _job("后端开发工程师", "A公司", key, lo=20000, hi=30000),
        _job("Java 后端开发", "B公司", key, lo=22000, hi=32000),
        _job("Python 后端", "C公司", key, lo=18000, hi=26000),
        _job("大模型应用开发工程师", "D公司", "llm_app", lo=30000, hi=50000),
        _job("大模型应用开发", "E公司", "llm_app", lo=28000, hi=45000),
    ])
    db.commit()

    by_key = job_service.get_salary_stats(db, family=key)
    by_name = job_service.get_salary_stats(db, family="后端开发")

    assert by_key and by_name
    assert by_key[0].city == "杭州"
    assert by_key[0].count == 3, "只应统计该大类的 3 条"
    assert by_name[0].count == 3, "中文名与 key 必须等价"
    assert by_key[0].median == by_name[0].median


def test_no_family_filter_keeps_everything(db):
    """不传大类时不能漏样本：这是「全市场口径」的默认行为。"""
    db.add_all([
        _job("后端开发工程师", "A公司", family_of("后端开发")),
        _job("大模型应用开发", "D公司", "llm_app"),
        _job("某种没人认识的岗位", "E公司", None),   # 未归类（回填前全是这种）
    ])
    db.commit()

    stat = job_service.get_salary_stats(db)[0]
    assert stat.count == 3, "未归类行也必须计入全量口径"


def test_small_family_bucket_is_dropped_not_faked(db):
    """族内样本不足 3 条时不出该城市 —— 不能用 2 条冒充一个分布。"""
    db.add_all([
        _job("大模型应用开发", "D公司", "llm_app"),
        _job("大模型应用开发工程师", "E公司", "llm_app"),
    ])
    db.commit()

    assert job_service.get_salary_stats(db, family="llm_app") == []


def test_family_overview_only_lists_families_with_samples(db):
    """下拉只列「有薪资样本」的族：否则 30 个选项里一多半是空图。"""
    db.add_all([
        _job("后端开发工程师", "A公司", family_of("后端开发"), lo=20000, hi=30000),
        _job("后端开发工程师", "B公司", family_of("后端开发"), lo=18000, hi=26000),
        _job("大模型应用开发", "C公司", "llm_app", lo=30000, hi=50000),
        # 面议（无薪资）不该让这个族出现在下拉里
        _job("前端开发", "D公司", "frontend", lo=None, hi=None),
        # 未归类但有薪资：单独计数，不混进 family 列表
        _job("某种没人认识的岗位", "E公司", None),
    ])
    db.commit()

    overview = job_service.get_salary_family_stats(db)
    keys = [f["key"] for f in overview["families"]]

    assert "backend" in keys and "llm_app" in keys
    assert "frontend" not in keys, "没有薪资样本的族不能出现在下拉里"
    assert overview["unclassified"] == 1
    # count 是原始行数（未去重），backend 两条不同公司 → 2
    assert next(f["count"] for f in overview["families"] if f["key"] == "backend") == 2
    assert overview["total"] == 4, "total 应含未归类，才能算「排除了多少」"


def test_family_overview_respects_job_type(db):
    """族清单也要随用工身份收窄，否则选了「校招」会出现只有社招样本的族。"""
    db.add_all([
        _job("后端开发工程师", "A公司", family_of("后端开发"), job_type="社招"),
        _job("大模型应用开发", "B公司", "llm_app", job_type="校招"),
    ])
    db.commit()

    campus = job_service.get_salary_family_stats(db, job_type="校招")

    assert [f["key"] for f in campus["families"]] == ["llm_app"]
    assert campus["total"] == 1


def test_family_and_job_type_combine(db):
    """大类与用工身份是正交维度，两个条件必须能叠加。"""
    db.add_all([
        _job("后端开发工程师", "A公司", family_of("后端开发"), job_type="社招"),
        _job("后端开发工程师", "B公司", family_of("后端开发"), job_type="社招"),
        _job("后端开发工程师", "C公司", family_of("后端开发"), job_type="社招"),
        _job("后端开发校招", "D公司", family_of("后端开发"), job_type="校招"),
    ])
    db.commit()

    social = job_service.get_salary_stats(db, job_type="社招", family="后端开发")
    # 校招只剩 1 条：默认展示门槛（3 条）会把它挡掉，这正是交叉后样本变小的真实后果；
    # 想看到它必须显式放宽门槛，而不是让接口「顺便」返回一个 n=1 的分布
    assert job_service.get_salary_stats(db, job_type="校招", family="后端开发") == []

    campus = job_service.get_salary_stats(
        db, job_type="校招", family="后端开发", min_samples=1
    )

    assert social[0].count == 3
    assert campus[0].count == 1
    # 1 条样本不给分位，只给代表值
    assert campus[0].p25 is None and campus[0].p75 is None
