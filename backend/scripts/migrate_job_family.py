# -*- coding: utf-8 -*-
"""存量数据迁移：给 jobs 补 `job_family` 列并按标题回填岗位大类。

为什么需要它
------------
「按大类 × 城市统计薪资」要求大类是 SQL 里能过滤/分组的列，而 `family_of()` 是
Python 逻辑（长别名优先 + 括号去噪），SQL 表达不了。所以：

    入库时算一次（`crawl_service` 已接） → 存量行由本脚本回填

不迁移的后果很具体：新采集的几百条有大类，老的上千条是 NULL，
「大类 × 城市」统计会把它们整体漏掉，而且**不会报任何错**。

用法（必须用项目环境，默认 dry-run）：

    python scripts/migrate_job_family.py                 # 预演：只报分布与待更新数
    python scripts/migrate_job_family.py --apply         # 真正落库（加列 + 回填）
    python scripts/migrate_job_family.py --rebuild --apply   # 族规则变了，全量重算

**执行顺序：先跑 --apply，再启动后端。** `create_all` 只补缺失的**表**，不会给
已有表加列；在列建好之前，任何 `db.query(Job)` 都会 Unknown column 500。

安全约定：
- 默认预演，必须显式 `--apply` 才写库；
- 只回填 NULL（除非 `--rebuild`）：`job_family` 是全新列，旧值全是 NULL，
  覆盖不丢信息，所以不需要像 `migrate_job_dimensions` 那样落备份 JSON；
- 幂等：第二次跑应该报 0 条待更新。
"""
import argparse
import os
import sys
from collections import Counter

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

from sqlalchemy import inspect, text  # noqa: E402

from database.session import SessionLocal, engine  # noqa: E402
from services.job_family import FAMILIES, family_of  # noqa: E402

COLUMN = "job_family"
INDEX = "ix_jobs_job_family"

# 列不存在时不能 SELECT 它 —— 预演阶段就要能跑，否则「先看再决定」无从谈起
SCAN_WITH_COL = text(
    "SELECT id, job_title, job_family FROM jobs ORDER BY id LIMIT :limit OFFSET :offset"
)
SCAN_WITHOUT_COL = text(
    "SELECT id, job_title FROM jobs ORDER BY id LIMIT :limit OFFSET :offset"
)
UPDATE_SQL = text("UPDATE jobs SET job_family = :job_family WHERE id = :id")


def _schema_state() -> tuple[bool, bool]:
    insp = inspect(engine)
    has_col = COLUMN in {c["name"] for c in insp.get_columns("jobs")}
    has_idx = INDEX in {i["name"] for i in insp.get_indexes("jobs")}
    return has_col, has_idx


def ensure_column(apply: bool) -> bool:
    """补列与索引。返回「是否本来缺列」。"""
    has_col, has_idx = _schema_state()
    if has_col and has_idx:
        print(f"[schema] jobs.{COLUMN} 与索引 {INDEX} 均存在，跳过")
        return False

    ddl_col = (
        f"ALTER TABLE jobs ADD COLUMN {COLUMN} VARCHAR(32) NULL "
        "COMMENT '岗位大类 key（services/job_family.FAMILIES）'"
    )
    ddl_idx = f"CREATE INDEX {INDEX} ON jobs ({COLUMN})"

    if not has_col:
        print(f"[schema] 待执行：{ddl_col}")
    if not has_idx:
        print(f"[schema] 待执行：{ddl_idx}")
    if not apply:
        return not has_col

    with engine.begin() as conn:
        if not has_col:
            conn.execute(text(ddl_col))
        if not has_idx:
            conn.execute(text(ddl_idx))
    print("[schema] 已执行")
    return not has_col


def family_label(key: str | None) -> str:
    """key → 中文名，终端里看分布比看 backend/llm_app 直观。"""
    if not key:
        return "（未归类）"
    return (FAMILIES.get(key) or {}).get("name") or key


def main() -> int:
    parser = argparse.ArgumentParser(description="回填 jobs.job_family（岗位大类）")
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只预演）")
    parser.add_argument("--rebuild", action="store_true",
                        help="已有值也重算（族规则调整后使用；默认只填 NULL）")
    parser.add_argument("--batch-size", type=int, default=500, help="每批处理行数")
    parser.add_argument("--samples", type=int, default=5, help="未归类样例条数")
    args = parser.parse_args()

    print("=" * 68)
    print("岗位大类回填（APPLY）" if args.apply else "岗位大类回填（dry-run）")
    print("=" * 68)

    had_col = ensure_column(args.apply)
    if not args.apply and had_col:
        print("[scan] 列尚未创建，本轮按「全表待回填」试算\n")

    db = SessionLocal()
    pending = 0
    unchanged = 0
    dist: Counter = Counter()
    unclassified: list[tuple[int, str]] = []

    try:
        total = db.execute(text("SELECT COUNT(*) FROM jobs")).scalar() or 0
        print(f"[scan] 共 {total} 行")

        scan = SCAN_WITH_COL if (_schema_state()[0]) else SCAN_WITHOUT_COL
        offset = 0
        while offset < total:
            rows = db.execute(scan, {"limit": args.batch_size, "offset": offset}).fetchall()
            if not rows:
                break

            for row in rows:
                current = getattr(row, COLUMN, None)
                target = family_of(row.job_title)
                dist[target] += 1
                if target is None and len(unclassified) < args.samples:
                    unclassified.append((row.id, row.job_title or ""))

                need = args.rebuild or not current
                if not need or current == target:
                    unchanged += 1
                    continue

                pending += 1
                if args.apply:
                    db.execute(UPDATE_SQL, {"id": row.id, "job_family": target})

            if args.apply:
                db.commit()
            offset += args.batch_size

        print("-" * 68)
        print(f"待更新行数 : {pending}")
        # 这里包含两种「不写」：已经是同一个值，以及未归类（写 NULL 等于没写）
        print(f"无需写入   : {unchanged}")
        print("-" * 68)
        print("回填后大类分布（前 12）：")
        for key, count in dist.most_common(12):
            print(f"  {family_label(key):<12}{count:>6}")
        unclassified_n = dist.get(None, 0)
        if unclassified_n:
            share = unclassified_n / total * 100 if total else 0
            print(f"  {'（未归类）':<12}{unclassified_n:>6}  占 {share:.1f}%")
            for job_id, title in unclassified:
                print(f"    #{job_id} {title[:48]}")
            print("  未归类不去猜：族是「技能栈能不能互换」，硬塞会让大类统计失去意义")

        if not args.apply:
            print("\n这是预演。确认无误后加 --apply 真正写库。")
        else:
            print("\n回填完成。大类统计（family 参数）现在可用。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
