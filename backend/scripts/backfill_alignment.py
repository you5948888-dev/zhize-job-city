# -*- coding: utf-8 -*-
"""存量数据对齐：把历史行迁移到当前口径（技能归一 + 同岗位合并）。

为什么需要它：第 32/33 轮的对齐只改了**写入与查询**路径，库里已有的行不会自动变。
不迁移的话，一个人用新爬虫采的 100 条是干净数据，另 1000 条旧数据仍是
「Java、Spring Boot」整串算一个技能、`Java开发` 与 `Java开发工程师` 各占一行。

用法（必须用项目环境，默认 dry-run，只打印清单不写库）：

    python scripts/backfill_alignment.py              # 预演：只报数量与样例
    python scripts/backfill_alignment.py --apply      # 真正落库
    python scripts/backfill_alignment.py --no-merge   # 只归技能，不合并重复行
    python scripts/backfill_alignment.py --no-skills  # 只合并重复行

安全约定：
- 默认预演，必须显式 `--apply` 才写库；
- 合并保留**最新入库**的一行，其余行的非空字段并进去（skills 并集、JD 取最长），
  不是简单删除；被删行的向量会同步从 ChromaDB 清理；
- 脚本可重复执行（幂等）：第二次跑应该报 0 条待处理。
"""
import argparse
import json
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

from database.session import SessionLocal  # noqa: E402
from services.data_alignment import run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="存量数据对齐（技能归一 + 同岗位合并）")
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只预演）")
    parser.add_argument("--no-skills", action="store_true", help="跳过技能归一")
    parser.add_argument("--no-merge", action="store_true", help="跳过同岗位合并")
    args = parser.parse_args()

    if args.no_skills and args.no_merge:
        print("两个步骤都被跳过，无事可做")
        return 1

    # 合并不可逆：先把被合并掉的整行落一份 JSON，事后可查「少的那条原来是什么」
    from datetime import datetime

    backup_path = None
    if args.apply and not args.no_merge:
        log_dir = os.path.join(BACKEND, "logs")
        os.makedirs(log_dir, exist_ok=True)
        backup_path = os.path.join(log_dir, f"merge_backup_{datetime.now():%Y%m%d_%H%M%S}.json")

    db = SessionLocal()
    try:
        report = run(
            db,
            do_skills=not args.no_skills,
            do_merge=not args.no_merge,
            apply=args.apply,
            backup_path=backup_path,
        )
    finally:
        db.close()

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"===== 存量对齐（{mode}）=====")
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    if not args.apply:
        print("\n预览完成：未写入数据库。确认无误后加 --apply 执行。")
    else:
        print("\n执行完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
