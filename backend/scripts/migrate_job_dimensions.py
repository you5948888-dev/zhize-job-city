# -*- coding: utf-8 -*-
"""存量数据迁移：job_type 收敛为 5 类 + 新拆 work_mode + 城市归一。

为什么需要它
------------
第 35 轮把「用工身份」和「工作方式」拆成两个正交字段：

    job_type  实习 / 校招 / 社招 / 兼职 / 外包
    work_mode 现场 / 混合 / 远程

旧的 9 值 job_type 把「远程」「合同工」「劳务派遣」混进了身份字段，同一个
「远程实习」只能二选一。判定函数已经改了，但**库里的行不会自己变**：

    - 「远程」现在不再是 job_type 的合法值 → 保留会让饼图多出幽灵扇区
    - work_mode 是新增列 → `create_all` 只补缺失的**表**，不会给已有表加列，
      不加这一列后端所有查询都会炸 Unknown column

用法（必须用项目环境，默认 dry-run，只打印清单不写库）:

    python scripts/migrate_job_dimensions.py            # 预演：只报数量与样例
    python scripts/migrate_job_dimensions.py --apply    # 真正落库

顺序要求：**先跑 --apply，再启动后端**。加列前任何一条 `Job.work_mode`
查询都会失败。

实现说明：全程走原生 SQL，不碰 ORM 实体。`db.query(Job)` 会把 work_mode
一起 SELECT 出来，而这一列恰恰就是本次要加的 —— 用 ORM 连预演都跑不起来。

安全约定：
- 默认预演，必须显式 `--apply` 才写库；
- 写库前把每一行的旧值（job_type / work_mode / city / district）落一份 JSON，
  路径见终端输出 —— 迁移是**不可逆**的（「远程」被拆成「社招 + 远程」后，
  原文没写实习/兼职就只能回到「社招」），备份是唯一退路；
- 幂等：第二次跑应该报 0 条待处理。
"""
import argparse
import json
import os
import sys
from datetime import datetime

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

from sqlalchemy import inspect, text  # noqa: E402

from database.session import SessionLocal, engine  # noqa: E402
from services.salary_parser import (  # noqa: E402
    canonical_job_type,
    detect_job_type,
    detect_work_mode,
    normalize_city,
)

WORK_MODE_COLUMN = "work_mode"

# 只取判定需要的列：不 SELECT *，避免依赖还没建的 work_mode
SCAN_SQL = text(
    """
    SELECT id, job_title, description, salary, experience, job_type, city, district
    FROM jobs
    ORDER BY id
    LIMIT :limit OFFSET :offset
    """
)

UPDATE_SQL = text(
    """
    UPDATE jobs
    SET job_type = :job_type,
        work_mode = :work_mode,
        city = :city,
        district = :district
    WHERE id = :id
    """
)


def ensure_work_mode_column(apply: bool) -> bool:
    """给 jobs 表补 work_mode 列。返回是否真的需要 ALTER。"""
    columns = {c["name"] for c in inspect(engine).get_columns("jobs")}
    if WORK_MODE_COLUMN in columns:
        print(f"[schema] jobs.{WORK_MODE_COLUMN} 已存在，跳过")
        return False

    ddl = (
        f"ALTER TABLE jobs ADD COLUMN {WORK_MODE_COLUMN} VARCHAR(10) NULL "
        "COMMENT '工作方式: 现场/混合/远程'"
    )
    if not apply:
        print(f"[schema] 待执行：{ddl}")
        return True

    with engine.begin() as conn:
        conn.execute(text(ddl))
    print(f"[schema] 已执行：{ddl}")
    return True


def plan_row(row, recompute_type: bool = False) -> dict:
    """算出一行迁移后的字段值（不写库）。row 是原生 SQL 的 Row。

    job_type 默认**只做规范名归一，不重算**：
    重算会把「社招」改成「校招」（JD 里出现「毕业生优先」就命中），
    这类漂移与本次「维度拆分」无关，属于另一件事，必须由调用方显式开启。
    work_mode 是全新字段，没有历史包袱，可以直接按原文判定。
    """
    title = row.job_title or ""
    description = row.description or ""
    old_city = row.city or ""

    new_city, new_district = normalize_city(old_city)

    if recompute_type or not (row.job_type or ""):
        raw_type = detect_job_type(
            title, description, row.salary or "", row.experience or ""
        )
    else:
        raw_type = row.job_type

    return {
        "job_type": canonical_job_type(raw_type),
        "work_mode": detect_work_mode(title, description),
        # 归一结果为空（原始城市本身是空串）时保持原样，不制造新的空值
        "city": new_city or old_city,
        "district": new_district or (row.district or ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="存量数据迁移：job_type 收敛 + work_mode 拆分 + 城市归一"
    )
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只预演）")
    parser.add_argument("--batch-size", type=int, default=500, help="每批处理行数")
    parser.add_argument(
        "--recompute-type",
        action="store_true",
        help="按当前规则重判 job_type（默认只归规范名；开启后会有校招/社招漂移）",
    )
    args = parser.parse_args()

    print("=" * 68)
    print("岗位维度迁移（APPLY）" if args.apply else "岗位维度迁移（dry-run）")
    print("=" * 68)

    ensure_work_mode_column(args.apply)

    db = SessionLocal()
    backup_rows = []
    backup_path = None
    if args.apply:
        log_dir = os.path.join(BACKEND, "logs")
        os.makedirs(log_dir, exist_ok=True)
        backup_path = os.path.join(
            log_dir, f"migrate_job_dimensions_{datetime.now():%Y%m%d_%H%M%S}.json"
        )

    changed_type = 0
    changed_mode = 0
    changed_city = 0
    touched = 0
    samples = []

    try:
        total = db.execute(text("SELECT COUNT(*) FROM jobs")).scalar() or 0
        print(f"[scan] 共 {total} 行")

        offset = 0
        while offset < total:
            rows = db.execute(
                SCAN_SQL, {"limit": args.batch_size, "offset": offset}
            ).fetchall()
            if not rows:
                break

            for row in rows:
                target = plan_row(row, recompute_type=args.recompute_type)
                current = {
                    "job_type": row.job_type,
                    "work_mode": None,  # 列刚加时全为 NULL
                    "city": row.city,
                    "district": row.district,
                }
                diffs = {
                    field: (current[field], value)
                    for field, value in target.items()
                    if (current[field] or "") != (value or "")
                }
                if not diffs:
                    continue

                touched += 1
                if "job_type" in diffs:
                    changed_type += 1
                if "work_mode" in diffs:
                    changed_mode += 1
                if "city" in diffs or "district" in diffs:
                    changed_city += 1

                if len(samples) < 8:
                    samples.append((row.id, row.job_title, diffs))

                if args.apply:
                    backup_rows.append({
                        "id": row.id,
                        "job_title": row.job_title,
                        "before": {field: current[field] for field in target},
                    })
                    db.execute(
                        UPDATE_SQL,
                        {
                            "id": row.id,
                            "job_type": target["job_type"],
                            "work_mode": target["work_mode"],
                            "city": target["city"],
                            "district": target["district"],
                        },
                    )

            if args.apply:
                db.commit()
            offset += args.batch_size

        if args.apply and backup_rows:
            with open(backup_path, "w", encoding="utf-8") as f:
                json.dump(backup_rows, f, ensure_ascii=False, indent=2)
            print(f"[backup] 旧值已写入 {backup_path}（{len(backup_rows)} 行）")

        print("-" * 68)
        print(f"待处理行数      : {touched}")
        print(f"  job_type 变更 : {changed_type}")
        print(f"  work_mode 变更: {changed_mode}")
        print(f"  城市/区变更   : {changed_city}")
        print("-" * 68)
        for job_id, title, diffs in samples:
            print(f"  #{job_id} {title}")
            for field, (before, after) in diffs.items():
                print(f"      {field}: {before!r} → {after!r}")

        if not args.apply:
            print("\n这是预演。确认无误后加 --apply 真正写库（记得先备份数据库）。")
        else:
            print("\n迁移完成。若岗位类型/城市参与过向量库文档，建议重建一次向量库：")
            print("    python scripts/rebuild_vector_db.py")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
