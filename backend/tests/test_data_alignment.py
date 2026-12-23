# -*- coding: utf-8 -*-
"""存量数据对齐（技能归一 + 同岗位合并）的守卫测试。

第 32/33 轮的对齐只覆盖「新写入」与「查询」，历史行不会自己变干净：
`skills` 还是「、」分隔、`Java开发` 与 `Java开发工程师` 各占一行。
迁移脚本必须满足三条：

1. 技能只做归一，**不无中生有**（原文没有的技能不能凭空多出来）；
2. 合并是「并数据」不是「删数据」——skills 取并集、JD 取最长、缺失薪资从被合并行补；
3. 可重复执行（幂等）：第二次跑应该 0 条待处理，且高级岗不会被并进普通岗。
"""
from datetime import datetime, timedelta

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import data_alignment

T0 = datetime(2026, 10, 20, 10, 0, 0)


@pytest.fixture
def db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(
        "services.rag.rag_service.delete_jobs_from_chroma", lambda ids: len(ids)
    )
    # 合并后重建 BM25 只告警不阻塞；测试必须打桩，否则内存库 1~2 条会覆盖真实索引
    monkeypatch.setattr(
        "services.job_service._rebuild_bm25_after_delete", lambda session: None
    )
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def db_fk(monkeypatch):
    """开启外键约束的 SQLite（模拟 MySQL NO ACTION 外键）。"""
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(conn, _record):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(
        "services.rag.rag_service.delete_jobs_from_chroma", lambda ids: len(ids)
    )
    monkeypatch.setattr(
        "services.job_service._rebuild_bm25_after_delete", lambda session: None
    )
    try:
        yield session
    finally:
        session.close()


def _job(title, skills="", created_at=None, **kw):
    return Job(
        platform=kw.pop("platform", "BOSS直聘"),
        job_title=title,
        company=kw.pop("company", "A公司"),
        city=kw.pop("city", "杭州"),
        skills=skills,
        created_at=created_at or T0,
        **kw,
    )


def test_collect_and_apply_skill_fixes(db):
    """「、」→「;」、k8s → Kubernetes；原文没有的技能不会凭空多出来。"""
    old = _job("后端开发", skills="Java、Spring Boot、k8s")
    clean = _job("后端开发", skills="Java;MySQL", created_at=T0 + timedelta(days=1))
    db.add_all([old, clean])
    db.commit()

    fixes = data_alignment.collect_skill_fixes(db)
    assert len(fixes) == 1
    assert "、" not in fixes[0].after
    assert "Kubernetes" in fixes[0].after
    assert data_alignment.apply_skill_fixes(db, fixes) == 1

    db.refresh(old)
    assert old.skills == "Java;Spring Boot;Kubernetes"
    # 幂等：再扫一遍没有待处理项
    assert data_alignment.collect_skill_fixes(db) == []


def test_merge_keeps_newest_and_unions_fields(db):
    """合并保留最新一行，skills 取并集，缺失字段从被合并行补。"""
    older = _job("Java开发（急招）", skills="Java;Spring Boot", created_at=T0,
                 salary_min=20000, salary_max=30000, description="短JD")
    newer = _job("Java开发工程师", skills="Java;MySQL", created_at=T0 + timedelta(days=1),
                 description="更长的JD内容，包含更多技能与职责描述")
    db.add_all([older, newer])
    db.commit()

    plans = data_alignment.collect_merge_plans(db)
    assert len(plans) == 1
    assert plans[0].keep_id == newer.id
    assert plans[0].drop_ids == [older.id]

    result = data_alignment.apply_merge_plans(db, plans)
    assert result["merged_groups"] == 1
    assert result["removed_rows"] == 1

    db.expire_all()
    remain = db.query(Job).all()
    assert len(remain) == 1
    kept = remain[0]
    assert set(kept.skills.split(";")) == {"Java", "MySQL", "Spring Boot"}
    assert kept.description.startswith("更长的JD")
    # 薪资从被合并行补（新行没有薪资字段）
    assert kept.salary_min == 20000 and kept.salary_max == 30000

    # 幂等：已经合并完，再扫没有待处理
    assert data_alignment.collect_merge_plans(db) == []


def test_merge_writes_backup_of_dropped_rows(db, tmp_path):
    """合并不可逆：被合并掉的整行必须先落一份备份，否则事后无法回答「少的是哪条」。"""
    import json

    db.add_all([
        _job("Java开发", skills="Java", created_at=T0),
        _job("Java开发工程师", skills="MySQL", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()

    plans = data_alignment.collect_merge_plans(db)
    backup = tmp_path / "merge_backup.json"
    data_alignment.apply_merge_plans(db, plans, backup_path=str(backup))

    rows = json.loads(backup.read_text(encoding="utf-8"))
    assert len(rows) == 1
    assert rows[0]["job_title"] == "Java开发"
    assert rows[0]["id"] == plans[0].drop_ids[0]
    # 保留行的「合并前」快照也要在，否则并错时被污染字段无法还原
    assert rows[0]["_kept_before"]["job_title"] == "Java开发工程师"


def test_intern_not_merged_with_fulltime(db):
    """实习岗与社招岗规范名不同（带聘用类型），不能互相覆盖。"""
    db.add_all([
        _job("大模型应用开发工程师", created_at=T0),
        _job("大模型应用开发实习生", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()
    assert data_alignment.collect_merge_plans(db) == []


def test_qualifier_conflict_not_merged(db):
    """同族同 canonical 但方向不同（移动端 vs 通用端）不能合并。"""
    db.add_all([
        _job("大模型应用开发工程师", created_at=T0),
        _job("核心AI部门 移动端大模型应用开发工程师", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()
    assert data_alignment.collect_merge_plans(db) == []


def test_different_level_is_not_merged(db):
    """高级岗与普通岗规范名不同，不能被合并。"""
    db.add_all([
        _job("Java开发", created_at=T0),
        _job("高级Java开发", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()
    assert data_alignment.collect_merge_plans(db) == []


def test_different_platform_is_not_merged(db):
    """同一岗位在不同平台是独立薪资样本，不合并。"""
    db.add_all([
        _job("Java开发", platform="BOSS直聘"),
        _job("Java开发工程师", platform="智联招聘"),
    ])
    db.commit()
    assert data_alignment.collect_merge_plans(db) == []


def test_run_dry_run_reports_without_writing(db):
    """dry-run 必须只出报告、不改库。"""
    db.add_all([_job("Java开发", skills="Java、MySQL")])
    db.commit()

    report = data_alignment.run(db, apply=False)
    assert report["skill_fixes"] == 1
    assert report["apply"] is False
    db.expire_all()
    assert db.query(Job).first().skills == "Java、MySQL"   # 未被修改


def test_merge_purges_referenced_rows_before_delete(db_fk):
    """#189：被合并行有匹配结果/行为记录时，外键会挡住 DELETE，必须先清引用行。"""
    from models.resume import MatchResult, Resume
    from models.user import User
    from models.user_profile import UserBehavior

    user = User(username="merge_ref_user", password_hash="x")
    db_fk.add(user)
    db_fk.flush()
    older = _job("Java开发", skills="Java", created_at=T0)
    newer = _job("Java开发工程师", skills="MySQL", created_at=T0 + timedelta(days=1))
    db_fk.add_all([older, newer])
    db_fk.flush()
    resume = Resume(user_id=user.id, filename="a.pdf", file_path="p", file_type="pdf")
    db_fk.add(resume)
    db_fk.flush()
    db_fk.add_all([
        MatchResult(resume_id=resume.id, job_id=older.id, user_id=user.id, total_score=80),
        UserBehavior(user_id=user.id, job_id=older.id, behavior_type="view"),
    ])
    db_fk.commit()

    plans = data_alignment.collect_merge_plans(db_fk)
    assert len(plans) == 1
    result = data_alignment.apply_merge_plans(db_fk, plans)

    assert result["removed_rows"] == 1
    assert result["references_purged"] == {"match_results": 1, "user_behaviors": 1}
    db_fk.expire_all()
    assert db_fk.query(Job).count() == 1
    assert db_fk.query(MatchResult).count() == 0
    assert db_fk.query(UserBehavior).count() == 0


def test_merge_does_not_drop_new_dimension_fields(db):
    """#190：合并时 keep 为空的新增维度字段要从被合并行补齐，不能丢 13 薪/工作方式/大类。"""
    from sqlalchemy import text

    older = _job(
        "大模型应用开发", created_at=T0, salary_min=20000, salary_max=30000,
        salary_months=13, work_mode="远程", job_family="llm_app",
    )
    newer = _job(
        "大模型应用开发工程师", created_at=T0 + timedelta(days=1),
        salary_min=22000, salary_max=32000,
    )
    db.add_all([older, newer])
    db.commit()
    # 模拟旧行未回填：新增列在库里是 NULL（ORM 默认值不会自动补存量行）
    db.execute(
        text("UPDATE jobs SET salary_months=NULL, work_mode=NULL, job_family=NULL WHERE id=:i"),
        {"i": newer.id},
    )
    db.commit()

    plans = data_alignment.collect_merge_plans(db)
    data_alignment.apply_merge_plans(db, plans)
    db.expire_all()
    kept = db.query(Job).one()
    assert kept.salary_months == 13
    assert kept.work_mode == "远程"
    assert kept.job_family == "llm_app"


def test_restore_merge_backup_preserves_new_fields(db, tmp_path):
    """#190：备份包含 district/salary_months/work_mode/job_family，恢复不能落空。"""
    import json

    from scripts.restore_merge_backup import restore

    backup = tmp_path / "merge_backup.json"
    backup.write_text(
        json.dumps(
            [{
                "id": 4242,
                "platform": "BOSS直聘",
                "job_title": "Java开发",
                "company": "A公司",
                "city": "杭州",
                "district": "西湖区",
                "salary_months": 15,
                "work_mode": "混合",
                "job_family": "backend",
                "created_at": str(T0),
            }],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    report = restore(db, str(backup), apply=True)
    assert report["restored"] == 1
    job = db.query(Job).filter(Job.id == 4242).one()
    assert job.salary_months == 15
    assert job.work_mode == "混合"
    assert job.job_family == "backend"
    assert job.district == "西湖区"


def test_merge_rebuilds_bm25_after_deleting_removed_jobs(db, monkeypatch):
    """#191：合并删除后必须重建 BM25，否则稀疏召回继续返回已删岗位（幽灵 id）。"""
    bm25_calls = []
    chroma_calls = []
    monkeypatch.setattr(
        "services.job_service._rebuild_bm25_after_delete",
        lambda session: bm25_calls.append(session),
    )
    monkeypatch.setattr(
        "services.rag.rag_service.delete_jobs_from_chroma",
        lambda ids: chroma_calls.append(list(ids)) or len(ids),
    )
    db.add_all([
        _job("Python开发", skills="Python", created_at=T0),
        _job("Python开发工程师", skills="FastAPI", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()

    plans = data_alignment.collect_merge_plans(db)
    drop_ids = plans[0].drop_ids
    data_alignment.apply_merge_plans(db, plans)

    assert chroma_calls == [drop_ids]
    assert len(bm25_calls) == 1


def test_merge_backup_write_failure_rolls_back_before_commit(db, tmp_path):
    """#192：备份写盘失败必须在提交前回滚，不能删了行却没有备份。"""
    db.add_all([
        _job("Go开发", skills="Go", created_at=T0),
        _job("Go开发工程师", skills="Gin", created_at=T0 + timedelta(days=1)),
    ])
    db.commit()
    plans = data_alignment.collect_merge_plans(db)
    assert len(plans) == 1

    bad_backup = tmp_path / "no_such_dir" / "merge_backup.json"
    with pytest.raises(OSError):
        data_alignment.apply_merge_plans(db, plans, backup_path=str(bad_backup))

    db.expire_all()
    assert db.query(Job).count() == 2, "备份失败后删除已提交"
    assert not bad_backup.exists()

    # 事务已回滚干净，随后正常合并仍可成功
    result = data_alignment.apply_merge_plans(db, plans)
    assert result["removed_rows"] == 1
    assert db.query(Job).count() == 1
