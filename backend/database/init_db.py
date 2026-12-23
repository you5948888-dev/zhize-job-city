# -*- coding: utf-8 -*-
"""
数据库初始化 - 创建所有表（包含新增的 uploaded_files / log_entries）
用法: python -m database.init_db
"""
from database.session import engine, Base

# 必须导入所有 ORM 模型，否则 Base 不知道有哪些表。
# 这里只 import 一次 models 包：models/__init__.py 是唯一的模型注册表。
# 以前是逐个 from models.xxx import，结果漏了 token_usage / resume / user_profile，
# `init_db` 建出来的库比实际需要的少三张表，直到运行时访问才炸。
import models  # noqa: F401


def init_database():
    """创建所有表（create_all 只补缺失表，不动已有数据）。

    ⚠️ `create_all` **不会给已有表加列**。给 `jobs` 新增字段（如 `work_mode`、
    `job_family`）必须跑对应迁移脚本，否则运行时会 Unknown column：
        python scripts/migrate_job_dimensions.py --apply   # job_type/work_mode
        python scripts/migrate_job_family.py --apply       # job_family
    """
    print("正在创建数据库表...")
    Base.metadata.create_all(bind=engine)
    print("数据库表创建完成！")

    # 显示所有表
    from sqlalchemy import inspect
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    print(f"现有表（共 {len(tables)} 个）：{', '.join(tables)}")


if __name__ == "__main__":
    init_database()
