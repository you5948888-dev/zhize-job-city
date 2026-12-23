# -*- coding: utf-8 -*-
"""从 `logs/merge_backup_*.json` 恢复被合并删除的岗位。

为什么要有它：第 34 轮第一次合并把「实习/校招」与「社招」误并（`canonical_title`
当时缺聘用类型维度），29 行被删。备份里有整行快照，可以原样插回。

用法（默认预演）：

    python scripts/restore_merge_backup.py logs/merge_backup_20261024_230125.json
    python scripts/restore_merge_backup.py logs/merge_backup_20261024_230125.json --apply

注意：
- 保留原 `id`（这样 ChromaDB 的向量 id 能对上，重新同步时不会重复）；
- 备份来自 `Job.to_dict()`，含 `district` / `salary_months` / `work_mode` / `job_family`；
  旧版备份缺这些键时恢复为 NULL/默认；
- `crawl_task_id` 若指向已删除的任务，置 NULL（否则外键插入失败）；
- 已存在的 id 直接跳过，可重复执行。
"""
import argparse
import json
import os
import sys
from datetime import datetime

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

from database.session import SessionLocal  # noqa: E402
from models.job import CrawlTask, Job  # noqa: E402

_TEXT_FIELDS = (
    "platform", "job_title", "company", "city", "district", "salary", "salary_unit",
    "job_type", "work_mode", "job_family", "education", "experience", "company_size",
    "skills", "description", "job_url", "publish_date",
)
_NUM_FIELDS = ("salary_min", "salary_max", "salary_months")


def _parse_dt(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def restore(db, path: str, apply: bool = False) -> dict:
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    existing = {row[0] for row in db.query(Job.id).all()}
    task_ids = {row[0] for row in db.query(CrawlTask.id).all()}

    prepared, skipped = [], 0
    for row in rows:
        job_id = row.get("id")
        if job_id in existing:
            skipped += 1
            continue
        job = Job(id=job_id)
        for name in _TEXT_FIELDS:
            setattr(job, name, row.get(name))
        for name in _NUM_FIELDS:
            setattr(job, name, row.get(name))
        task_id = row.get("crawl_task_id")
        job.crawl_task_id = task_id if task_id in task_ids else None
        job.created_at = _parse_dt(row.get("created_at")) or datetime.now()
        prepared.append(job)

    if apply and prepared:
        db.add_all(prepared)
        db.commit()

    return {"source": path, "in_backup": len(rows), "restored": len(prepared),
            "skipped_existing": skipped, "applied": apply}


def main() -> int:
    parser = argparse.ArgumentParser(description="恢复被合并删除的岗位")
    parser.add_argument("backup", help="logs/merge_backup_xxx.json 路径")
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只预演）")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = restore(db, args.backup, apply=args.apply)
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not args.apply:
        print("\n预览完成：未写入。确认后加 --apply。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
