# -*- coding: utf-8 -*-
"""存量数据对齐（第 34 轮）。

第 32/33 轮把技能归一与岗位族对齐做进了**写入与查询**路径，但库里已有的行不会自动变：

- `skills` 还是「、」分隔、`k8s` 没归一 → 统计时把「Java、Spring Boot」算成一条；
- 同一岗位的多种写法各占一行（`Java开发` / `Java开发工程师`）→ 岗位数、薪资样本量被放大。

本模块只做两件事，且都能先 dry-run 看清单：

1. `collect_skill_fixes`   —— skills 归一（分隔符 + 别名 + 去重），**不无中生有**
2. `collect_merge_plans`   —— 按 `(platform, company, canonical_title)` 找出重复行

合并不是「删数据」而是「并数据」：保留最新入库的一行，其余行的非空字段向它合并
（skills 并集、description 取最长、缺失的薪资与链接从其他行补），再删除多余行并清理向量。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from sqlalchemy.orm import Session

from models.job import Job
from services.job_family import canonical_title, conflicting_qualifier
from services.skill_extractor import normalize_skills, split_skills

# 合并时「空则补」的文本字段（keep 为空才用 other 的值）
_FILL_TEXT_FIELDS = (
    "salary", "salary_unit", "education", "experience", "job_type",
    "work_mode", "job_family", "company_size", "district", "city",
)
# 合并时「取更长」的字段（JD 越长，RAG 检索信息越足）
_LONGEST_FIELDS = ("description",)


@dataclass
class SkillFix:
    job_id: int
    before: str
    after: str


@dataclass
class MergePlan:
    keep_id: int
    drop_ids: list[int] = field(default_factory=list)
    job_title: str = ""
    canonical: str = ""
    company: str = ""

    @property
    def dropped(self) -> int:
        return len(self.drop_ids)


def collect_skill_fixes(db: Session) -> list[SkillFix]:
    """扫描 skills 需要归一的存量行（只比较，不写库）。"""
    fixes: list[SkillFix] = []
    rows = db.query(Job.id, Job.skills).filter(Job.skills.isnot(None), Job.skills != "").all()
    for job_id, skills in rows:
        after = normalize_skills(skills)
        if after != (skills or ""):
            fixes.append(SkillFix(job_id=job_id, before=skills or "", after=after))
    return fixes


def apply_skill_fixes(db: Session, fixes: Iterable[SkillFix]) -> int:
    """落库归一转义结果，返回实际更新行数。"""
    changed = 0
    for fix in fixes:
        job = db.query(Job).filter(Job.id == fix.job_id).first()
        if not job or job.skills == fix.after:
            continue
        job.skills = fix.after
        changed += 1
    db.commit()
    return changed


def _pick_keeper(rows: list[tuple]) -> tuple:
    """保留哪一行：入库时间最新；没有时间戳时取 id 最大（后入优先）。"""
    from datetime import datetime

    def key(row):
        job_id, _platform, _company, _title, created_at = row
        return (created_at or datetime.min, job_id)

    return max(rows, key=key)


def collect_merge_plans(db: Session) -> list[MergePlan]:
    """找出「同一岗位多种写法」的重复行（只出清单，不写库）。

    分组键 = 平台 + 公司 + 规范标题。不同平台不合并（同一岗位在不同平台是
    独立的薪资样本，用户比对时还要看平台差异）。
    """
    rows = db.query(Job.id, Job.platform, Job.company, Job.job_title, Job.created_at).all()

    groups: dict[tuple, list[tuple]] = {}
    for row in rows:
        job_id, platform, company, title, created_at = row
        canon = canonical_title(title)
        if not canon:
            continue
        groups.setdefault((platform or "", company or "", canon), []).append(row)

    plans: list[MergePlan] = []
    for (_platform, company, canon), members in groups.items():
        if len(members) < 2:
            continue
        # 同一 canonical 里仍可能住着**同族不同岗**（移动端 vs 通用端、Java vs Python），
        # 方向限定词冲突的不并，先按「无冲突」连边做连通分量
        for component in _components(members):
            if len(component) < 2:
                continue
            keeper = _pick_keeper(component)
            plans.append(MergePlan(
                keep_id=keeper[0],
                drop_ids=[m[0] for m in component if m[0] != keeper[0]],
                job_title=keeper[3],
                canonical=canon,
                company=company,
            ))
    return plans


def _components(rows: list[tuple]) -> list[list[tuple]]:
    """按「标题方向限定词不冲突」把同 canonical 的行分成若干组（并查集）。"""
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if not conflicting_qualifier(rows[i][3], rows[j][3]):
                parent[find(i)] = find(j)

    buckets: dict[int, list[tuple]] = {}
    for i, row in enumerate(rows):
        buckets.setdefault(find(i), []).append(row)
    return list(buckets.values())


def _absorb(keep: Job, other: Job) -> None:
    """把 other 的信息并进 keep（空则补 / 长则取 / skills 并集）。"""
    keep.skills = normalize_skills(split_skills(keep.skills) + split_skills(other.skills))
    for name in _FILL_TEXT_FIELDS:
        if not getattr(keep, name, None) and getattr(other, name, None):
            setattr(keep, name, getattr(other, name))
    for name in _LONGEST_FIELDS:
        if len(getattr(other, name, "") or "") > len(getattr(keep, name, "") or ""):
            setattr(keep, name, getattr(other, name))
    if keep.salary_min is None and other.salary_min is not None:
        keep.salary_min = other.salary_min
    if keep.salary_max is None and other.salary_max is not None:
        keep.salary_max = other.salary_max
    # 年发薪月数只能从原文提取，合并时丢了无法从 min/max 反推（13 薪会被读成 12 薪）
    if keep.salary_months is None and other.salary_months is not None:
        keep.salary_months = other.salary_months
    if not keep.job_url and other.job_url:
        keep.job_url = other.job_url
    if (other.publish_date or "") > (keep.publish_date or ""):
        keep.publish_date = other.publish_date


def apply_merge_plans(
    db: Session, plans: Iterable[MergePlan], backup_path: str | None = None
) -> dict:
    """执行合并，返回统计。删除的行会同步清理 ChromaDB 向量。

    `backup_path` 给了就把**被合并掉的整行**先落一份 JSON——合并是不可逆操作，
    没有原始行谁也没法回答「少的这条原来是什么」。schema 级留痕（`merged_from`）
    尚未做（gap-list 工程水准 #35），文件备份是过渡方案。
    """
    import json

    from services.job_service import _rebuild_bm25_after_delete, purge_job_references
    from services.rag.rag_service import delete_jobs_from_chroma

    merged = 0
    removed = 0
    dropped_rows: list[dict] = []
    removed_ids: list[int] = []
    purged = {"match_results": 0, "user_behaviors": 0}
    try:
        for plan in plans:
            keep = db.query(Job).filter(Job.id == plan.keep_id).first()
            if not keep:
                continue
            # 合并会改写 keep 的 skills / description / 薪资，备份里同时存一份 keep 的**合并前**快照，
            # 否则一旦并错（第 34 轮实习岗误并正式岗就是这么发生的），保留行被污染的字段无法还原
            keep_before = keep.to_dict()
            for drop_id in plan.drop_ids:
                other = db.query(Job).filter(Job.id == drop_id).first()
                if not other:
                    continue
                dropped_rows.append({**other.to_dict(), "_kept_id": keep.id, "_kept_before": keep_before})
                # 被合并行可能已被简历匹配或被行为记录引用：外键是 NO ACTION，
                # 直接删除会抛 IntegrityError 1451 中断整次合并，必须先清引用行
                counts = purge_job_references(db, [other.id])
                for key in purged:
                    purged[key] += counts.get(key, 0)
                _absorb(keep, other)
                db.delete(other)
                removed_ids.append(other.id)
                removed += 1
            merged += 1
        # 备份必须先于提交：commit 后再写盘，写失败时删除已不可逆且无备份可还原
        if backup_path and dropped_rows:
            with open(backup_path, "w", encoding="utf-8") as fh:
                json.dump(dropped_rows, fh, ensure_ascii=False, indent=2, default=str)
        db.commit()
    except Exception:
        db.rollback()
        raise

    if removed_ids:
        delete_jobs_from_chroma(removed_ids)   # 清向量失败只告警，不影响 MySQL
        # BM25 是独立 pickle，不感知 MySQL 删除；不重建会继续召回已删岗位（幽灵 id）
        _rebuild_bm25_after_delete(db)
    return {
        "merged_groups": merged,
        "removed_rows": removed,
        "references_purged": purged,
        "backup_path": backup_path if dropped_rows else None,
    }


def run(
    db: Session,
    do_skills: bool = True,
    do_merge: bool = True,
    apply: bool = False,
    backup_path: str | None = None,
) -> dict:
    """一次性跑完两件事，供 CLI 与测试共用。"""
    report: dict = {"apply": apply, "skill_fixes": 0, "skill_examples": [], "merge_plans": 0,
                    "merged_groups": 0, "removed_rows": 0, "merge_examples": []}

    if do_skills:
        fixes = collect_skill_fixes(db)
        report["skill_fixes"] = len(fixes)
        report["skill_examples"] = [
            {"job_id": f.job_id, "before": f.before, "after": f.after} for f in fixes[:5]
        ]
        if apply and fixes:
            report["skill_fixes_applied"] = apply_skill_fixes(db, fixes)

    if do_merge:
        # 技能归一先落库，合并后的 skills 才是干净的
        plans = collect_merge_plans(db)
        report["merge_plans"] = len(plans)
        report["merge_examples"] = [
            {"keep_id": p.keep_id, "drop_ids": p.drop_ids[:3], "title": p.job_title,
             "canonical": p.canonical, "dropped": p.dropped} for p in plans[:5]
        ]
        if apply and plans:
            report.update(apply_merge_plans(db, plans, backup_path=backup_path))

    return report
