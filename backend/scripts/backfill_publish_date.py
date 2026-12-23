# -*- coding: utf-8 -*-
"""从详情页正文回填 `jobs.publish_date`（默认 dry-run，只读）。

## 为什么需要

差距 #47：`jobs.publish_date` 覆盖率长期极低，但并不是所有平台都没给日期 ——
实习僧详情页正文头部实测形如：

    大客户代表实习生 2023-11-15 19:10:04 刷新 250-300/天 杭州 ...

爬虫把页面正文存进了 `description`，却没把这个「刷新时间」映射到 `publish_date`，
导致库内 20 条有正文的实习僧岗位 20/20 含时间戳、`publish_date` 却全是空串。

提取逻辑只有一处：`services.publish_date.extract_publish_date_from_text()`；
入库路径（`crawl_service._sanitize_row`）与本脚本共用它，不另写一套正则。

## 用法

    # 预演：看会补多少条、按平台分布、示例
    conda run -n jobai python scripts/backfill_publish_date.py

    # 写库（只补空值；已有 publish_date 的行绝不覆盖）
    conda run -n jobai python scripts/backfill_publish_date.py --apply

    # 只看某个平台
    conda run -n jobai python scripts/backfill_publish_date.py --platform 实习僧
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from database.session import SessionLocal
from services.publish_date import extract_publish_date_from_text

SCAN_SQL = (
    "SELECT id, platform, publish_date, description FROM jobs "
    "WHERE (publish_date IS NULL OR publish_date = '') "
    "AND description IS NOT NULL AND description <> '' ORDER BY id"
)
SCAN_SQL_PLATFORM = (
    "SELECT id, platform, publish_date, description FROM jobs "
    "WHERE platform = :platform "
    "AND (publish_date IS NULL OR publish_date = '') "
    "AND description IS NOT NULL AND description <> '' ORDER BY id"
)


def backfill(db, apply: bool = False, platform: str = None, limit: int = 8) -> dict:
    """扫描空 publish_date 的行，按正文里的明确时间回填。

    返回统计：scanned / filled / by_platform / examples / applied。
    写库带 `publish_date` 为空的条件，重复执行幂等，也不会覆盖已有值。
    """
    if platform:
        rows = db.execute(text(SCAN_SQL_PLATFORM), {"platform": platform}).fetchall()
    else:
        rows = db.execute(text(SCAN_SQL)).fetchall()

    filled = 0
    by_platform = Counter()
    examples = []
    for row_id, plat, _old, description in rows:
        found = extract_publish_date_from_text(description)
        if not found:
            continue
        filled += 1
        by_platform[plat] += 1
        if len(examples) < limit:
            examples.append((row_id, plat, found))
        if apply:
            db.execute(
                text(
                    "UPDATE jobs SET publish_date = :d WHERE id = :id "
                    "AND (publish_date IS NULL OR publish_date = '')"
                ),
                {"d": found, "id": row_id},
            )
    if apply:
        db.commit()

    return {
        "scanned": len(rows),
        "filled": filled,
        "by_platform": dict(by_platform),
        "examples": examples,
        "applied": apply,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="从详情页正文回填发布日期（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真正写库")
    parser.add_argument("--platform", help="只处理某个平台")
    parser.add_argument("--limit", type=int, default=8, help="示例条数（默认 8）")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        res = backfill(db, apply=args.apply, platform=args.platform, limit=args.limit)
    finally:
        db.close()

    mode = "已写库" if res["applied"] else "预演（未写库，加 --apply 生效）"
    print(f"扫描空 publish_date 且有正文的行：{res['scanned']} 条")
    print(f"可从正文提取明确日期：{res['filled']} 条（{mode}）")
    if res["by_platform"]:
        print("按平台分布：" + "，".join(
            f"{k} {v}" for k, v in sorted(res["by_platform"].items(), key=lambda kv: -kv[1])
        ))
    for row_id, plat, found in res["examples"]:
        print(f"  示例 #{row_id} [{plat}] → {found}")
    if not res["filled"]:
        print("没有可回填的行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
