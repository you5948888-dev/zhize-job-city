# -*- coding: utf-8 -*-
"""发布日期解析与「时间口径」守卫（第 38 轮，差距 #45）。

先看清楚这个缺口的真实形状：真实库 636 行里 **只有 28 行（4.4%）** 有
`publish_date`，且现有值全是标准 `YYYY-MM-DD`。所以问题不是「格式太乱解析不了」，
而是「绝大多数岗位根本没采到发布日期」——按发布日清理等于放弃 96% 的岗位。

本文件钉住三件事：
1. 解析器只认确定格式，认不出返回 `None`（`None` = 不知道，不是「很久以前」）；
2. 缺日期时清理回退到入库时间，且这个口径要能下发给前端；
3. 覆盖率统计反映真实情况（4.4% 不能被四舍五入成「5% 差不多」）。
"""
from datetime import date, datetime, timedelta

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services.job_service import preview_delete, publish_date_coverage
from services.publish_date import (
    extract_publish_date_from_text,
    format_publish_date,
    parse_publish_date,
)

TODAY = date(2026, 10, 24)


# ==================== 解析器 ====================

@pytest.mark.parametrize("raw, expected", [
    ("2026-07-01", date(2026, 7, 1)),
    ("2026/7/1", date(2026, 7, 1)),
    ("2026.07.01", date(2026, 7, 1)),
    ("2026年7月1日", date(2026, 7, 1)),
    ("2026-07-01 10:30:00", date(2026, 7, 1)),
])
def test_parse_iso_like_formats(raw, expected):
    """各平台常见的「带年份」写法都要认。"""
    assert parse_publish_date(raw, today=TODAY) == expected


def test_parse_relative_dates():
    assert parse_publish_date("今天", today=TODAY) == TODAY
    assert parse_publish_date("刚刚", today=TODAY) == TODAY
    assert parse_publish_date("昨天", today=TODAY) == TODAY - timedelta(days=1)
    assert parse_publish_date("3天前", today=TODAY) == TODAY - timedelta(days=3)
    # 小时/分钟前仍是今天
    assert parse_publish_date("5小时前", today=TODAY) == TODAY


def test_parse_month_day_without_year():
    assert parse_publish_date("7月1日", today=TODAY) == date(2026, 7, 1)
    assert parse_publish_date("07-01", today=TODAY) == date(2026, 7, 1)


def test_month_day_in_future_belongs_to_last_year():
    """1 月看到「12月20日」指的是去年 —— 否则会出现「未来发布」的岗位。"""
    assert parse_publish_date("12月20日", today=date(2026, 1, 5)) == date(2025, 12, 20)


@pytest.mark.parametrize("raw", ["", "   ", "面议", "不限", "长期有效", "招满即止", "-", "未知", None])
def test_placeholder_values_return_none(raw):
    """占位文案不是日期，必须返回 None，不能脑补成今天。"""
    assert parse_publish_date(raw, today=TODAY) is None


def test_unknown_format_returns_none_instead_of_guessing():
    """「上个月」「近期」这类相对说法不猜：猜错会删掉有效岗位，
    而「不知道」的代价只是回退到入库时间。"""
    for raw in ["上个月", "近期", "上一周", "待定", "长期招聘中"]:
        assert parse_publish_date(raw, today=TODAY) is None


def test_invalid_calendar_date_returns_none():
    assert parse_publish_date("2026-02-30", today=TODAY) is None


def test_format_publish_date():
    assert format_publish_date("2026年7月1日", today=TODAY) == "2026-07-01"
    assert format_publish_date("面议", today=TODAY) is None


# ==================== 覆盖率与清理口径 ====================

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


def _job(title, publish_date=None, created_at=None):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company="A公司",
        city="杭州",
        publish_date=publish_date,
        created_at=created_at or datetime.now(),
    )


def test_coverage_counts_parsable_not_just_nonempty(db):
    """覆盖率要按「能解析」算，不能按「字段非空」算：脏值填了也等于没有。"""
    db.add_all([
        _job("A", publish_date="2026-07-01"),
        _job("B", publish_date="7月20日"),
        _job("C", publish_date="面议"),      # 非空但不可解析
        _job("D", publish_date=None),
        _job("E", publish_date=""),
    ])
    db.commit()

    coverage = publish_date_coverage(db)
    assert coverage["total"] == 5
    # None 与空串都被 SQL 过滤，只剩 A/B/C 三条非空
    assert coverage["with_publish_date"] == 3
    # 其中只有 A、B 能解析 —— 覆盖率按「能解析」算，不是按「非空」算
    assert coverage["parsable"] == 2
    assert coverage["coverage_percent"] == 40.0
    assert coverage["basis"] == "created_at"


def test_coverage_note_states_the_fallback(db):
    db.add_all([_job("A", publish_date="2026-07-01"), _job("B")])
    db.commit()

    note = publish_date_coverage(db)["note"]
    assert "入库时间" in note
    assert "50.0%" in note


def test_preview_delete_exposes_date_basis(db):
    """删除不可逆：预览必须告诉调用方「按什么时间口径删」。"""
    db.add_all([
        _job("A", created_at=datetime.now() - timedelta(days=60)),
        _job("B", created_at=datetime.now() - timedelta(days=90)),
    ])
    db.commit()

    from schemas.job import JobBatchDeleteRequest

    criteria = JobBatchDeleteRequest(older_than_days=30)
    preview = preview_delete(db, criteria)

    assert preview["count"] == 2
    assert preview["date_basis"]["basis"] == "created_at"
    assert "note" in preview["date_basis"]


# ==================== 正文里的发布日期提取（第 45 轮，差距 #47） ====================

@pytest.mark.parametrize("text, expected", [
    # 实习僧详情页正文头部（库里 20/20 条有正文的实习僧岗位都长这样）
    ("大客户代表实习生 2023-11-15 19:10:04 刷新 250-300/天 杭州", "2023-11-15"),
    ("AI应用开发实习生 2026-07-27 13:07:04 刷新 300-400/天", "2026-07-27"),
    ("岗位描述\n2026-05-08 09:30 刷新\n负责后端开发", "2026-05-08"),
    # 显式标签
    ("岗位职责：...\n发布时间：2026-05-08\n", "2026-05-08"),
    ("发布于 2026年5月8日", "2026-05-08"),
    ("更新于：2026/5/8", "2026-05-08"),
    ("更新日期: 2026.05.08", "2026-05-08"),
    ("刷新时间：2026-05-08", "2026-05-08"),
])
def test_extract_publish_date_from_text_positive(text, expected):
    assert extract_publish_date_from_text(text) == expected


@pytest.mark.parametrize("text", [
    None,
    "",
    "   ",
    # 截止日期不是发布日期
    "截止日期：2026-09-30\n岗位职责：...",
    # 正文里随口提到的日期 / 时间段，没有刷新/发布关键字就不是发布日期
    "实习时间：2026-07-01 至 2026-08-31",
    "2026-05-08 09:29:52",
    # 日历上不存在的日期不脑补
    "2026-02-30 09:29:52 刷新",
    "刷新时间：待定",
])
def test_extract_publish_date_from_text_negative(text):
    assert extract_publish_date_from_text(text) is None


def _full_job(platform="实习僧", title="测试岗", publish_date="", description=""):
    return Job(
        platform=platform,
        job_title=title,
        company="A公司",
        city="杭州",
        description=description,
        publish_date=publish_date,
        created_at=datetime.now(),
    )


def test_sanitize_row_fills_empty_publish_date_from_description():
    from services.crawl_service import _sanitize_row

    row = {
        "job_title": "AI应用开发实习生",
        "company": "A公司",
        "city": "杭州",
        "salary": "300-400/天",
        "education": "本科",
        "experience": "",
        "company_size": "20-99人",
        "skills": "Python",
        "description": "AI应用开发实习生 2026-07-27 13:07:04 刷新 300-400/天",
        "publish_date": "",
    }
    out = _sanitize_row(row)
    assert out["publish_date"] == "2026-07-27"


def test_sanitize_row_keeps_existing_publish_date():
    """爬虫给的正式字段优先，正文里别的日期不能覆盖它。"""
    from services.crawl_service import _sanitize_row

    row = {
        "job_title": "后端开发",
        "description": "后端开发 2026-07-27 13:07:04 刷新",
        "publish_date": "2026-01-01",
    }
    out = _sanitize_row(row)
    assert out["publish_date"] == "2026-01-01"


def test_sanitize_row_publish_date_stays_empty_when_no_date():
    from services.crawl_service import _sanitize_row

    row = {
        "job_title": "后端开发",
        "description": "岗位职责：负责后端开发\n截止日期：2026-09-30",
        "publish_date": None,
    }
    out = _sanitize_row(row)
    assert out["publish_date"] == ""


# ==================== 回填脚本 ====================

def test_backfill_publish_date_dry_run_then_apply_is_idempotent(db):
    from scripts.backfill_publish_date import backfill

    db.add_all([
        _full_job(title="A", publish_date="",
                  description="岗位A 2026-05-08 09:29:52 刷新 薪资"),
        _full_job(title="B", publish_date="2026-01-01",
                  description="岗位B 2026-07-27 13:07:04 刷新 薪资"),
        _full_job(title="C", publish_date="",
                  description="岗位职责：负责后端开发"),
        _full_job(title="D", publish_date=None,
                  description="截止日期：2026-09-30"),
    ])
    db.commit()

    preview = backfill(db, apply=False)
    assert preview["scanned"] == 3
    assert preview["filled"] == 1
    assert preview["applied"] is False
    assert preview["by_platform"] == {"实习僧": 1}
    assert db.query(Job).filter(Job.job_title == "A").one().publish_date == ""

    applied = backfill(db, apply=True)
    assert applied["filled"] == 1
    assert applied["applied"] is True
    assert db.query(Job).filter(Job.job_title == "A").one().publish_date == "2026-05-08"
    # 已有值不被覆盖；认不出日期的不乱填
    assert db.query(Job).filter(Job.job_title == "B").one().publish_date == "2026-01-01"
    assert db.query(Job).filter(Job.job_title == "C").one().publish_date == ""
    assert db.query(Job).filter(Job.job_title == "D").one().publish_date in (None, "")

    # 再跑一次：没有新的可回填行（幂等）
    again = backfill(db, apply=True)
    assert again["filled"] == 0
    assert again["by_platform"] == {}


def test_backfill_publish_date_platform_filter(db):
    from scripts.backfill_publish_date import backfill

    db.add_all([
        _full_job(platform="实习僧", title="A", publish_date="",
                  description="岗位A 2026-05-08 09:29:52 刷新"),
        _full_job(platform="BOSS直聘", title="B", publish_date="",
                  description="岗位B 2026-07-27 13:07:04 刷新"),
    ])
    db.commit()

    res = backfill(db, apply=False, platform="实习僧")
    assert res["scanned"] == 1
    assert res["filled"] == 1
    assert res["examples"][0][1] == "实习僧"
