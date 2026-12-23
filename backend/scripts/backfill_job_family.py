# -*- coding: utf-8 -*-
"""岗位大类（job_family）回填（默认 dry-run，只读）。

## 为什么需要回填

`jobs.job_family` 是**入库时**用 `family_of(title)` 算一次存下来的（统计要在 SQL 里
GROUP BY，不能每行现算）。族规则一改，存量行的族就停在旧规则上：

- 旧规则认不出的 → `NULL`，而统计页对 NULL 的策略是**直接排除**（只提示「已排除 N 条」），
  等于这部分样本静默消失，且用户看不出少了什么；
- 旧规则的误归 → 不会显示为错误，只会让某族的中位数偏一块。

## 用法

    # 预演：看能补回多少、仍认不出多少、按族分布
    conda run -n jobai python scripts/backfill_job_family.py

    # 只补 NULL（绝不覆盖已有值），最安全
    conda run -n jobai python scripts/backfill_job_family.py --apply

    # 全量重算（含「已有值与当前规则不一致」的行）——会覆盖人工填过的值，务必先看预演
    conda run -n jobai python scripts/backfill_job_family.py --rebuild --apply

## 判定口径

一律以 `services.job_family.family_of(title)` 为准，不在脚本里另写一套映射：
脚本和入库各算一套，就是「同一岗位在库里和在阈值里是两个族」的经典事故。
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from database.session import engine
from services.job_family import family_name, family_of

SCAN_SQL = "SELECT id, platform, job_title, job_family FROM jobs ORDER BY id"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="岗位大类回填（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真正写库")
    parser.add_argument("--rebuild", action="store_true",
                        help="已有值也按当前规则重算（会覆盖不一致的行）")
    parser.add_argument("--platform", help="只处理某个平台")
    parser.add_argument("--limit", type=int, default=8, help="示例条数（默认 8）")
    args = parser.parse_args(argv)

    sql = SCAN_SQL
    params = {}
    if args.platform:
        sql = "SELECT id, platform, job_title, job_family FROM jobs WHERE platform = :platform ORDER BY id"
        params = {"platform": args.platform}

    total = 0
    fill_count = 0
    fix_count = 0
    still_none = 0
    dist: Counter[str] = Counter()
    fix_examples: list[tuple] = []
    none_examples: list[tuple] = []
    updates: list[tuple[int, str]] = []

    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()

        for row in rows:
            total += 1
            current = (row.job_family or "").strip() or None
            target = family_of(row.job_title)

            if target is None:
                if current is None:
                    still_none += 1
                    if len(none_examples) < args.limit:
                        none_examples.append((row.id, row.platform, row.job_title))
                continue

            if current is None:
                fill_count += 1
                dist[target] += 1
                updates.append((row.id, target))
            elif current != target and args.rebuild:
                fix_count += 1
                dist[target] += 1
                updates.append((row.id, target))
                if len(fix_examples) < args.limit:
                    fix_examples.append((row.id, row.job_title, current, target))

    print(f"[scan] 扫描 {total} 条（{'仅 ' + args.platform if args.platform else '全表'}）")
    print(f"  待补 NULL      : {fill_count}")
    print(f"  规则不一致     : {fix_count}{'' if args.rebuild else '（需 --rebuild 才会改）'}")
    print(f"  仍然认不出     : {still_none}（保留 NULL，统计页会计入「已排除」）")

    if dist:
        print("\n[分布] 将写入的族")
        for key, cnt in dist.most_common():
            print(f"  {family_name(key):<12} {key:<14} {cnt:>4}")

    if fix_examples:
        print("\n[示例] 已有值与当前规则不一致")
        for jid, title, old, new in fix_examples:
            print(f"  #{jid} {old} → {new}（{family_name(new)}）| {str(title)[:34]}")

    if none_examples:
        print("\n[示例] 仍认不出（方向不明，宁缺毋滥）")
        for jid, platform, title in none_examples:
            print(f"  #{jid} {platform} {str(title)[:40]}")

    if not updates:
        print("\n没有需要写入的行。")
        return 0

    if not args.apply:
        print(f"\n这是预演：将写入 {len(updates)} 行。确认后加 --apply 真正写库。")
        return 0

    # 非 rebuild 时 WHERE 里必须再带 `job_family IS NULL`：
    # 扫描到写入之间可能有人（或采集任务）刚写好一条，条件重校验避免覆盖新值
    update_sql = text(
        "UPDATE jobs SET job_family = :f WHERE id = :id"
        if args.rebuild else
        "UPDATE jobs SET job_family = :f WHERE id = :id AND job_family IS NULL"
    )
    with engine.begin() as conn:
        for jid, family in updates:
            conn.execute(update_sql, {"f": family, "id": jid})

    print(f"\n回填完成：写入 {len(updates)} 行。")
    print("接着跑一次薪酬统计页确认「已排除 N 条」下降；族规则再改就重跑本脚本。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
