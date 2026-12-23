# -*- coding: utf-8 -*-
"""岗位两个正交维度（用工身份 / 工作方式）与城市归一的守卫测试。

第 35 轮之前，`job_type` 一个字段装了 9 个取值，其中「远程」「合同工」
「劳务派遣」并不属于「用工身份」这一维度：

- 「远程实习」只能二选一 —— 判成实习就丢掉远程，判成远程就丢掉实习；
- 饼图上有「外包」和「合同工」两个语义相同的扇区；
- 筛选项写死 3 个值，而统计图画的是库里全部取值，图上能看到的类型下拉里选不到。

现在拆成：
    job_type  实习 / 校招 / 社招 / 兼职 / 外包      ← 回答「什么身份」
    work_mode 现场 / 混合 / 远程                    ← 回答「在哪上班」

本文件守住四件事：
1. 两个维度互不吞并（远程实习 = 实习 + 远程）；
2. 旧取值在**判定、筛选、统计**三处都要归一，不能只在写入时归；
3. 弱的合同类关键词（「短期」「临时」）不得触发外包误判；
4. 城市写法差异在筛选项与统计里合并，「全国」这类不删数据但不进城市维度。
"""
import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from schemas.job import JobFilter
from services import job_service
from services.salary_parser import (
    JOB_TYPES,
    WORK_MODES,
    canonical_job_type,
    detect_job_type,
    detect_work_mode,
    is_city_value,
    normalize_city,
)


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


def _job(title, city="杭州", description="", **kw):
    return Job(
        platform=kw.pop("platform", "BOSS直聘"),
        job_title=title,
        company=kw.pop("company", "A公司"),
        city=city,
        description=description,
        **kw,
    )


# ==================== 1. 两个维度互不吞并 ====================

def test_remote_intern_keeps_both_dimensions():
    """「远程实习」真实答案是「实习 + 远程」，不是二选一。"""
    title = "大模型应用开发实习生（可远程）"
    assert detect_job_type(title) == "实习"
    assert detect_work_mode(title) == "远程"


def test_remote_not_a_job_type():
    """远程是工作方式，不许再出现在身份枚举里。"""
    assert "远程" not in JOB_TYPES
    assert "远程" in WORK_MODES
    assert detect_job_type("远程 Java 开发工程师") == "社招"
    assert detect_work_mode("远程 Java 开发工程师") == "远程"


def test_hybrid_is_separate_from_remote():
    """混合办公 ≠ 全职远程，别把 hybrid 压成 remote。"""
    assert detect_work_mode("后端开发（混合办公，每周到岗 3 天）") == "混合"
    assert detect_work_mode("后端开发") == "现场"


# ==================== 2. 旧取值归一（判定 / 筛选 / 统计三处一致） ====================

def test_legacy_values_collapse_to_five():
    """9 个旧值收敛到 5 个：全职→社招，合同工/劳务派遣→外包，远程→社招。"""
    assert canonical_job_type("全职") == "社招"
    assert canonical_job_type("合同工") == "外包"
    assert canonical_job_type("劳务派遣") == "外包"
    assert canonical_job_type("远程") == "社招"
    # 未知值原样返回：真脏数据要能看见，不能悄悄并进「社招」
    assert canonical_job_type("神秘类型") == "神秘类型"


def test_contract_worker_detected_as_outsourcing():
    assert detect_job_type("Java开发（劳务派遣）") == "外包"
    assert detect_job_type("前端开发工程师（合同制）") == "外包"


def test_weak_contract_keywords_do_not_trigger_outsourcing():
    """「短期内快速迭代」「临时方案」在正常 JD 里到处都是，不能判成外包。"""
    text = "负责核心系统开发，短期内快速迭代，临时方案需评审"
    assert detect_job_type("后端开发工程师", text) == "社招"


def test_keyword_body_does_not_override_identity():
    """JD 正文提到「外包团队协作」不代表这个岗位是外包岗 ——
    但关键词判定只认命中，这里记录当前口径：命中即外包（标题优先由排序保证）。"""
    assert detect_job_type("Java开发（外包驻场）") == "外包"


# ==================== 3. 筛选：规范名要能命中存量写法 ====================

def test_filter_by_job_type_hits_legacy_alias(db):
    """下拉里只有「外包」，存量数据却写着「合同工」——筛选必须能查到它。"""
    db.add_all([
        _job("Java开发", job_type="合同工"),
        _job("前端开发", job_type="外包"),
        _job("后端开发", job_type="社招"),
    ])
    db.commit()

    result = job_service.query_jobs(db, JobFilter(job_type="外包"))
    titles = sorted(j.job_title for j in result.items)
    assert titles == ["Java开发", "前端开发"]


def test_filter_by_work_mode_is_orthogonal(db):
    """筛「远程」不应把实习岗排除掉，两个条件是叠加而不是互斥。"""
    db.add_all([
        _job("大模型实习生", job_type="实习", work_mode="远程"),
        _job("Java开发", job_type="社招", work_mode="现场"),
    ])
    db.commit()

    assert job_service.query_jobs(db, JobFilter(work_mode="远程")).total == 1
    assert job_service.query_jobs(db, JobFilter(job_type="实习")).total == 1
    both = job_service.query_jobs(db, JobFilter(job_type="实习", work_mode="远程"))
    assert [j.job_title for j in both.items] == ["大模型实习生"]


# ==================== 4. 城市归一 ====================

def test_normalize_city_formats():
    assert normalize_city("北京市·朝阳区") == ("北京", "朝阳区")
    assert normalize_city("上海-浦东新区") == ("上海", "浦东新区")
    assert normalize_city("杭州") == ("杭州", "")
    # 不做前缀联想：「南京路」不能变成「南京」
    assert normalize_city("南京路")[0] == "南京路"


def test_non_city_values_kept_but_excluded_from_stats():
    """「全国」是真岗位，数据要留；但它没有单一城市归属，统计与下拉要排除。"""
    assert normalize_city("全国")[0] == "全国"
    assert is_city_value("全国") is False
    assert is_city_value("远程") is False
    assert is_city_value("北京") is True


def test_filter_options_merges_city_variants(db):
    db.add_all([
        _job("Java开发", city="北京"),
        _job("前端开发", city="北京"),
        _job("后端开发", city="北京市·朝阳区"),
        _job("算法工程师", city="全国"),
    ])
    db.commit()

    options = job_service.get_filter_options(db)
    assert options["cities"] == ["北京"]
    assert options["city_counts"]["北京"] == 3
    # 全国不进下拉，但库里那行还在
    assert "全国" not in options["cities"]
    assert db.query(Job).filter(Job.city == "全国").count() == 1


def test_filter_by_city_hits_dirty_variant(db):
    """图表点「北京」跳到岗位库，存量「北京·朝阳区」的行不能漏。"""
    db.add_all([
        _job("Java开发", city="北京"),
        _job("后端开发", city="北京·朝阳区"),
        _job("前端开发", city="上海"),
    ])
    db.commit()

    result = job_service.query_jobs(db, JobFilter(city="北京"))
    assert result.total == 2


# ==================== 5. 统计：饼图只该有 5 个扇区 ====================

def test_dashboard_type_stats_canonicalized(db):
    db.add_all([
        _job("Java开发", job_type="合同工"),
        _job("前端开发", job_type="外包"),
        _job("算法工程师", job_type="远程"),
        _job("数据分析", job_type="社招"),
        _job("实习生", job_type="实习", work_mode="远程"),
    ])
    db.commit()

    stats = job_service.get_dashboard_stats(db)
    type_stats = stats["type_stats"]

    # 旧值不再单独成扇区
    assert "合同工" not in type_stats
    assert "远程" not in type_stats
    assert type_stats["外包"] == 2          # 合同工 + 外包
    assert type_stats["社招"] == 2           # 远程（旧值兜底） + 社招
    assert type_stats["实习"] == 1
    assert set(type_stats) <= set(JOB_TYPES)

    # 工作方式单独统计
    assert stats["work_mode_stats"]["远程"] == 1


def test_filter_options_use_single_source(db):
    """下拉枚举来自后端唯一真源，前端不该再维护第二份。"""
    db.add(_job("Java开发", job_type="社招"))
    db.commit()

    options = job_service.get_filter_options(db)
    assert options["job_types"] == list(JOB_TYPES)
    assert options["work_modes"] == list(WORK_MODES)
