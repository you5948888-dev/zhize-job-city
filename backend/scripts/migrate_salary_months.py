# -*- coding: utf-8 -*-
"""存量迁移：给 jobs 补 `salary_months` 列，并从 `jobs.salary` 原文回填年发薪月数。

为什么能回填
------------
`jobs.salary` 保存的是**逐字原文**（`'30-50K·13薪'`、`'13-26K·20薪'`、`'85-110K·16薪'`），
而 `salary_min/max` 里只有月基薪。所以 13/14/15 薪的信息一直还在，只是入库时被
`parse_salary` 丢掉了（历史缺陷）。实测 303/1192 条（25.4%）原文带 `N薪`，
其中 301 条 ≥13 薪 —— 这些岗位此前被系统性低估 8%~100%。

为什么必须回填，不能「只对新数据生效」
--------------------------------------
`jobs` 是历史累积表，新旧数据混在一起统计。只让新数据带月数，等于同一张图里
一半岗位按 12 薪、一半按 15 薪，而且**没有任何标记能区分**，比全都不折算更糟。

用法（默认 dry-run，在 `backend/` 下执行；环境固定 conda `jobai`）：

    conda run -n jobai python scripts/migrate_salary_months.py            # 预演：只报分布与待更新数
    conda run -n jobai python scripts/migrate_salary_months.py --apply    # 加列 + 回填月数
    conda run -n jobai python scripts/migrate_salary_months.py --fix-null --apply   # 顺带补 min/max 空值

    # 已有月数但怀疑不对（例如列被 `DEFAULT 12` 预填过）：全量重算
    conda run -n jobai python scripts/migrate_salary_months.py --rebuild --apply

`--fix-null` 修的是「6000-8000元·13薪」这类此前的解析盲区：min/max 为 NULL 意味着
整条岗位进不了任何薪资统计（不是差一点，是彻底消失）。补的是**空值**，
不覆盖任何已有数字。

**执行顺序：先跑 --apply，再启动后端。** `create_all` 不会给已有表加列。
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
from services.salary_parser import parse_salary  # noqa: E402

COLUMN = "salary_months"

SCAN_WITH_COL = text(
    "SELECT id, salary, salary_months, salary_min, salary_max "
    "FROM jobs ORDER BY id LIMIT :limit OFFSET :offset"
)
SCAN_WITHOUT_COL = text(
    "SELECT id, salary, salary_min, salary_max "
    "FROM jobs ORDER BY id LIMIT :limit OFFSET :offset"
)
UPDATE = text(
    "UPDATE jobs SET salary_months = :months, "
    "salary_min = COALESCE(salary_min, :lo), salary_max = COALESCE(salary_max, :hi) "
    "WHERE id = :id"
)


def _has_column() -> bool:
    return COLUMN in {c["name"] for c in inspect(engine).get_columns("jobs")}


def ensure_column(apply: bool) -> tuple[bool, bool]:
    """返回 `(列是否存在, 是否本次新建)`。

    ⚠️ DDL **不能带 `DEFAULT 12`**：那会把存量行一次性填成 12，而 12 同时是
    「合法值」和「未知值的缺省」，回填逻辑的 `current is None` 判据当场失效 ——
    实测踩过：加列后 1192 行全变 12，301 条带 N薪 的岗位一条都没回填，
    报告里的月等效折算等于没做，且 `--fix-null` 之外的 dry-run 全在骗自己。
    要「未知」就留 NULL，缺省 12 由读取侧（`models/job.Job.to_dict`）与
    统计侧（`salary_months.months_of`）兜住。
    """
    if _has_column():
        print(f"[schema] jobs.{COLUMN} 已存在，跳过")
        return True, False
    ddl = (
        f"ALTER TABLE jobs ADD COLUMN {COLUMN} INT NULL "
        "COMMENT '年发薪月数，默认 12'"
    )
    print(f"[schema] 待执行：{ddl}")
    if not apply:
        return False, False
    with engine.begin() as conn:
        conn.execute(text(ddl))
    print("[schema] 已执行")
    return True, True


def main() -> int:
    parser = argparse.ArgumentParser(description="回填 jobs.salary_months（年发薪月数）")
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只预演）")
    parser.add_argument("--rebuild", action="store_true",
                        help="已有月数也重算（解析规则调整后使用；默认只填 NULL）")
    parser.add_argument("--fix-null", action="store_true",
                        help="顺带补 salary_min/max 为空、但原文能解析的行")
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    print("=" * 68)
    print("发薪月数回填（APPLY）" if args.apply else "发薪月数回填（dry-run）")
    print("=" * 68)

    has_col, created = ensure_column(args.apply)
    if created:
        # 新建的列全是 NULL，本来就会被判为「待回填」；这里显式置位是为了
        # 兜住「别的机器上 DDL 带了 DEFAULT 12」的历史库，让本次一定真回填
        args.rebuild = True
    if not args.apply and not has_col:
        print("[scan] 列尚未创建，本轮按「全表待回填」试算\n")

    db = SessionLocal()
    pending_months = 0
    pending_salary = 0
    dist: Counter = Counter()
    fixes: list[tuple[int, str]] = []

    try:
        total = db.execute(text("SELECT COUNT(*) FROM jobs")).scalar() or 0
        print(f"[scan] 共 {total} 行")

        scan = SCAN_WITH_COL if _has_column() else SCAN_WITHOUT_COL
        offset = 0
        while offset < total:
            rows = db.execute(scan, {"limit": args.batch_size, "offset": offset}).fetchall()
            if not rows:
                break

            for row in rows:
                current = getattr(row, COLUMN, None)
                lo, hi, _unit, months = parse_salary(row.salary or "")
                dist[months] += 1

                need_months = args.rebuild or current is None or current == 0
                fix_salary = args.fix_null and row.salary_min is None and lo is not None
                if not need_months and not fix_salary:
                    continue
                if need_months:
                    pending_months += 1
                if fix_salary:
                    pending_salary += 1
                    if len(fixes) < 5:
                        fixes.append((row.id, row.salary or ""))

                if args.apply:
                    db.execute(UPDATE, {
                        "id": row.id,
                        "months": months if need_months else (current or 12),
                        "lo": lo,
                        "hi": hi,
                    })

            if args.apply:
                db.commit()
            offset += args.batch_size

        print("-" * 68)
        print(f"待回填月数 : {pending_months}")
        if args.fix_null:
            print(f"待补 min/max: {pending_salary}")
            for job_id, raw in fixes:
                print(f"    #{job_id} {raw[:48]}")
        print("-" * 68)
        print("原文月数分布：")
        for months, count in sorted(dist.items()):
            print(f"  {months:>3} 薪{count:>7}")
        named = sum(c for m, c in dist.items() if m != 12)
        if total:
            print(f"  带 N薪 标记：{named} 条（{named / total * 100:.1f}%），其余按 12 薪计")

        # 「原文有 N薪、却一条都不用改」只有一种解释：列被 DEFAULT 12 预填过，
        # 12 被当成了「已知值」。不提示的话，跑完会以为回填成功
        if named and not pending_months:
            print("\n⚠️ 原文里有 N薪，但没有任何一行待回填 —— 月数很可能被"
                  "\n   `ADD COLUMN ... DEFAULT 12` 预填过。请加 --rebuild 重算。")

        if not args.apply:
            print("\n这是预演。确认无误后加 --apply 真正写库。")
        else:
            print("\n回填完成。统计（salary_stats.aggregate）现在会折算月等效。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
