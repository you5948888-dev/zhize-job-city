# -*- coding: utf-8 -*-
"""
向量库 (ChromaDB) + 岗位表 (MySQL jobs) 清理脚本

用途：
  - 清除 1.0 旧版本分得不太清的数据（实习/校招/社招分类错误、平台缺失等）
  - 重置向量库重新同步
  - 按平台/类型选择性清理

五种模式：
  1. 仅清空向量库（保留 MySQL 岗位数据，之后重新同步）
  2. 按平台清理（指定平台从 MySQL + 向量库同时删除）
  3. 按岗位类型清理（如删除所有误标为社招的实习岗位）
  4. 全部清空（MySQL jobs 表 + 向量库，慎用）
  5. 重算 job_type（用增强版 detect_job_type 修正 MySQL 旧分类 + 清向量库重同步）

用法（在 backend/ 目录下）:
  python clean_vector_db.py                    # 交互式菜单
  python clean_vector_db.py --mode 1           # 直接指定模式 1=清空向量库
  python clean_vector_db.py --mode 2 --platform 智联
  python clean_vector_db.py --mode 3 --job-type 实习
  python clean_vector_db.py --mode 4 --yes     # 全清，跳过确认
  python clean_vector_db.py --mode 5           # 重算 job_type + 清向量库

注意：
  - 模式 2/3/4 会删除 MySQL 数据，不可恢复，务必先备份
  - 模式 1/5 只清向量库，重新同步即可恢复，最安全
  - 模式 5 专治 1.0 旧数据分类错误（job_type 字段），修复后重新同步向量库
"""
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def get_db_session():
    """获取 DB session"""
    from database.session import SessionLocal
    return SessionLocal()


def get_chroma_collection():
    """获取 ChromaDB collection"""
    from services.rag.rag_service import _get_collection
    return _get_collection()


def show_stats(db):
    """显示当前数据统计"""
    from models.job import Job
    from sqlalchemy import func

    total = db.query(func.count(Job.id)).scalar()
    by_platform = db.query(Job.platform, func.count(Job.id)).group_by(Job.platform).all()
    by_type = db.query(Job.job_type, func.count(Job.id)).group_by(Job.job_type).all()

    print("\n" + "=" * 50)
    print("MySQL jobs 表统计")
    print("=" * 50)
    print(f"总数: {total}")
    print("\n按平台:")
    for p, c in by_platform:
        print(f"  {p or '(空)':<12} {c}")
    print("\n按岗位类型:")
    for t, c in by_type:
        print(f"  {t or '(空)':<12} {c}")

    try:
        collection = get_chroma_collection()
        print(f"\nChromaDB 向量库: {collection.count()} 条")
    except Exception as e:
        print(f"\nChromaDB 状态获取失败: {e}")
    print("=" * 50)


def mode1_clear_chroma_only():
    """模式 1：仅清空向量库"""
    print("\n[模式 1] 清空向量库（保留 MySQL 数据）")
    collection = get_chroma_collection()
    before = collection.count()
    if before == 0:
        print("  向量库已是空的，无需清理")
        return

    print(f"  当前向量数: {before}")
    # ChromaDB 清空方式：删除集合内所有 id
    # 用 get() 取所有 id 再 delete
    all_data = collection.get()
    ids = all_data.get("ids", [])
    if ids:
        collection.delete(ids=ids)
    after = collection.count()
    print(f"  清理后向量数: {after}")
    print(f"  ✅ 已删除 {before - after} 条向量")
    print("  >>> 后续在 Debug 页面点'同步数据到向量库'即可重建 <<<")


def mode2_clear_by_platform(db, platform: str):
    """模式 2：按平台清理（MySQL + ChromaDB）"""
    from models.job import Job
    from services.rag.rag_service import delete_jobs_from_chroma

    print(f"\n[模式 2] 清理平台: {platform}")
    jobs = db.query(Job).filter(Job.platform == platform).all()
    if not jobs:
        print(f"  没有平台为 '{platform}' 的岗位")
        return

    job_ids = [j.id for j in jobs]
    print(f"  将删除 {len(job_ids)} 条岗位（MySQL + 向量库）")

    # 先删向量库
    deleted_vectors = delete_jobs_from_chroma(job_ids)
    print(f"  向量库删除: {deleted_vectors} 条")

    # 再删 MySQL
    for j in jobs:
        db.delete(j)
    db.commit()
    print(f"  ✅ MySQL 已删除 {len(job_ids)} 条")


def mode3_clear_by_job_type(db, job_type: str):
    """模式 3：按岗位类型清理（MySQL + ChromaDB）"""
    from models.job import Job
    from services.rag.rag_service import delete_jobs_from_chroma

    print(f"\n[模式 3] 清理岗位类型: {job_type}")
    jobs = db.query(Job).filter(Job.job_type == job_type).all()
    if not jobs:
        print(f"  没有类型为 '{job_type}' 的岗位")
        return

    job_ids = [j.id for j in jobs]
    print(f"  将删除 {len(job_ids)} 条岗位（MySQL + 向量库）")

    deleted_vectors = delete_jobs_from_chroma(job_ids)
    print(f"  向量库删除: {deleted_vectors} 条")

    for j in jobs:
        db.delete(j)
    db.commit()
    print(f"  ✅ MySQL 已删除 {len(job_ids)} 条")


def mode4_clear_all(db):
    """模式 4：全部清空（MySQL jobs 表 + 向量库）"""
    from models.job import Job
    from sqlalchemy import func

    print("\n[模式 4] 全部清空（MySQL jobs 表 + 向量库）")
    total = db.query(func.count(Job.id)).scalar()
    print(f"  将删除 MySQL {total} 条岗位 + 全部向量")

    # 清向量库
    try:
        collection = get_chroma_collection()
        all_data = collection.get()
        ids = all_data.get("ids", [])
        if ids:
            collection.delete(ids=ids)
        print(f"  向量库已清空 (原 {len(ids)} 条)")
    except Exception as e:
        print(f"  向量库清理失败: {e}")

    # 清 MySQL
    db.query(Job).delete()
    db.commit()
    print(f"  ✅ MySQL jobs 表已清空")


def mode5_recompute_job_type(db):
    """
    模式 5：重算 job_type + 清向量库

    专治 1.0 旧数据分类错误：
      - 用增强版 detect_job_type() 重新判断每条岗位的 job_type
      - 更新 MySQL 的 job_type 字段
      - 清空向量库（让后续同步用新的 job_type 重建 embedding）
    """
    from models.job import Job
    from services.salary_parser import detect_job_type
    from sqlalchemy import func

    print("\n[模式 5] 重算 job_type + 清向量库")
    total = db.query(func.count(Job.id)).scalar()
    if total == 0:
        print("  MySQL 无岗位数据，无需重算")
        return

    print(f"  将对 {total} 条岗位用增强版 detect_job_type 重新分类")

    # 统计修改前分布
    before = dict(db.query(Job.job_type, func.count(Job.id)).group_by(Job.job_type).all())

    changed = 0
    type_changes = {}  # {(old, new): count}
    batch_size = 500
    offset = 0

    while True:
        jobs = db.query(Job).offset(offset).limit(batch_size).all()
        if not jobs:
            break
        for job in jobs:
            old_type = job.job_type or ""
            new_type = detect_job_type(
                title=job.job_title or "",
                description=job.description or "",
                salary_text=job.salary or "",
                experience=job.experience or "",
            )
            if old_type != new_type:
                job.job_type = new_type
                changed += 1
                key = (old_type or "(空)", new_type)
                type_changes[key] = type_changes.get(key, 0) + 1
        db.commit()
        offset += batch_size
        if offset % 2000 == 0:
            print(f"  已处理 {min(offset, total)}/{total}")

    # 统计修改后分布
    after = dict(db.query(Job.job_type, func.count(Job.id)).group_by(Job.job_type).all())

    print(f"\n  ✅ MySQL job_type 重算完成")
    print(f"  共修改: {changed} 条 ({changed*100//total}%)")
    print(f"\n  分类变化 Top:")
    for (old, new), cnt in sorted(type_changes.items(), key=lambda x: -x[1])[:10]:
        print(f"    {old:<6} -> {new:<6} : {cnt} 条")

    print(f"\n  修改前分布: {before}")
    print(f"  修改后分布: {after}")

    # 清向量库
    print(f"\n  正在清空向量库（用新 job_type 重建 embedding）...")
    try:
        collection = get_chroma_collection()
        all_data = collection.get()
        ids = all_data.get("ids", [])
        if ids:
            collection.delete(ids=ids)
        print(f"  ✅ 向量库已清空 (原 {len(ids)} 条)")
        print("  >>> 后续在 Debug 页面点'同步数据到向量库'即可重建 <<<")
    except Exception as e:
        print(f"  ⚠️ 向量库清理失败: {e}")
        print("  >>> 可单独跑 --mode 1 清空向量库 <<<")


def interactive_menu(db):
    """交互式菜单"""
    show_stats(db)
    print("\n请选择清理模式:")
    print("  1. 仅清空向量库（保留 MySQL，最安全）")
    print("  2. 按平台清理（删除指定平台的所有岗位 + 向量）")
    print("  3. 按岗位类型清理（如删除误标的实习/校招/社招）")
    print("  4. 全部清空（MySQL + 向量库，慎用）")
    print("  5. 重算 job_type + 清向量库（修复 1.0 旧分类错误，推荐）")
    print("  0. 退出")

    choice = input("\n>>> 输入数字: ").strip()
    if choice == "0":
        return False
    elif choice == "1":
        confirm = input("确认清空向量库？(y/N): ").strip().lower()
        if confirm == "y":
            mode1_clear_chroma_only()
        else:
            print("已取消")
    elif choice == "2":
        platform = input("输入要清理的平台名（如 前程无忧/智联）: ").strip()
        if platform:
            confirm = input(f"确认删除平台 '{platform}' 的所有岗位？(y/N): ").strip().lower()
            if confirm == "y":
                mode2_clear_by_platform(db, platform)
            else:
                print("已取消")
        else:
            print("平台名不能为空")
    elif choice == "3":
        job_type = input("输入要清理的岗位类型（实习/校招/社招）: ").strip()
        if job_type:
            confirm = input(f"确认删除类型 '{job_type}' 的所有岗位？(y/N): ").strip().lower()
            if confirm == "y":
                mode3_clear_by_job_type(db, job_type)
            else:
                print("已取消")
        else:
            print("类型不能为空")
    elif choice == "4":
        confirm = input("⚠️  确认清空全部岗位数据？此操作不可恢复！(输入 DELETE 确认): ").strip()
        if confirm == "DELETE":
            mode4_clear_all(db)
        else:
            print("已取消")
    elif choice == "5":
        confirm = input("确认重算所有岗位的 job_type 并清空向量库？(y/N): ").strip().lower()
        if confirm == "y":
            mode5_recompute_job_type(db)
        else:
            print("已取消")
    else:
        print("无效输入")
    return True


def main():
    parser = argparse.ArgumentParser(description="向量库 + 岗位清理")
    parser.add_argument("--mode", type=int, choices=[0, 1, 2, 3, 4, 5],
                        help="1=清空向量库 2=按平台 3=按类型 4=全清 5=重算job_type 0=交互菜单")
    parser.add_argument("--platform", type=str, help="模式 2 指定平台名")
    parser.add_argument("--job-type", type=str, help="模式 3 指定岗位类型")
    parser.add_argument("--yes", action="store_true", help="跳过确认（危险）")
    args = parser.parse_args()

    db = get_db_session()
    try:
        if args.mode is None or args.mode == 0:
            # 交互菜单
            while True:
                if not interactive_menu(db):
                    break
                cont = input("\n继续操作？(y/N): ").strip().lower()
                if cont != "y":
                    break
        elif args.mode == 1:
            if args.yes or input("确认清空向量库？(y/N): ").strip().lower() == "y":
                mode1_clear_chroma_only()
        elif args.mode == 2:
            if not args.platform:
                print("模式 2 需要 --platform 参数")
                return
            if args.yes or input(f"确认删除平台 '{args.platform}'？(y/N): ").strip().lower() == "y":
                mode2_clear_by_platform(db, args.platform)
        elif args.mode == 3:
            if not args.job_type:
                print("模式 3 需要 --job-type 参数")
                return
            if args.yes or input(f"确认删除类型 '{args.job_type}'？(y/N): ").strip().lower() == "y":
                mode3_clear_by_job_type(db, args.job_type)
        elif args.mode == 4:
            if args.yes or input("确认全清？(y/N): ").strip().lower() == "y":
                mode4_clear_all(db)
        elif args.mode == 5:
            if args.yes or input("确认重算 job_type + 清向量库？(y/N): ").strip().lower() == "y":
                mode5_recompute_job_type(db)

        # 最终统计
        show_stats(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
