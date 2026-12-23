# -*- coding: utf-8 -*-
"""技能字段重抽（默认 dry-run，只读）。

## 为什么需要

`jobs.skills` 是**入库时**算一次存下的（爬虫标签 + `extract_skills(title + description)`）。
词表（`services/skill_extractor.SKILL_PATTERNS`）一改，存量行仍停在旧词表上：

- 新补的词（Cursor / Claude / ML / RL / 扩散模型…）只对**之后采集**的岗位生效；
- 入库时「技能标签不足 2 条才补抽 description」的规则，让只有 1 条标签的岗位从未扫过正文。

于是出现「词表改了、统计页没变」——而统计页、筛选下拉、advisor 都只读 `jobs.skills`。

## 用法

    # 预演：看会改多少条、新增哪些技能
    conda run -n jobai python scripts/rebuild_skills.py

    # 只补 skills 为空的行（最保守）
    conda run -n jobai python scripts/rebuild_skills.py --apply --only-empty

    # 写库，并同步检索索引（skills 参与字段加权 embedding 与 BM25 文档文本）
    conda run -n jobai python scripts/rebuild_skills.py --apply --sync

## 判定口径

与入库完全一致：`extract_skills(f"{job_title} {description}")`，再与旧值**并集**
（经 `split_skills` 归一后去重）。**只增不减** —— 爬虫给的平台自有标签不能丢。
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from database.session import SessionLocal, engine
from services.skill_extractor import extract_skills, normalize_skills, split_skills

SCAN_SQL = (
    "SELECT id, platform, job_title, description, skills FROM jobs "
    "WHERE description IS NOT NULL AND description <> '' ORDER BY id"
)
PLATFORM_SQL = (
    "SELECT id, platform, job_title, description, skills FROM jobs "
    "WHERE platform = :platform AND description IS NOT NULL AND description <> '' ORDER BY id"
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="技能字段重抽（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真正写库")
    parser.add_argument("--sync", action="store_true",
                        help="写库后同步检索索引（增量向量 + BM25 重建）")
    parser.add_argument("--only-empty", action="store_true",
                        help="只处理 skills 为空的行（不动已有技能）")
    parser.add_argument("--platform", help="只处理某个平台")
    parser.add_argument("--limit", type=int, default=8, help="示例条数（默认 8）")
    args = parser.parse_args(argv)

    sql = PLATFORM_SQL if args.platform else SCAN_SQL
    params = {"platform": args.platform} if args.platform else {}

    total = 0
    scanned = 0
    changed = 0
    added_counter: Counter[str] = Counter()
    examples: list[tuple] = []
    updates: list[tuple[int, str, str]] = []

    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()

    for row in rows:
        total += 1
        old_raw = (row.skills or "").strip()
        old = split_skills(old_raw)
        if args.only_empty and old:
            continue
        scanned += 1

        text_blob = f"{row.job_title or ''} {row.description or ''}"
        extra = split_skills(extract_skills(text_blob))
        if not extra:
            continue

        merged = list(old)
        for skill in extra:
            if skill not in merged:
                merged.append(skill)

        new_raw = normalize_skills(merged)
        if new_raw == normalize_skills(old_raw):
            continue

        changed += 1
        for skill in merged:
            if skill not in old:
                added_counter[skill] += 1
        if len(examples) < args.limit:
            examples.append((row.id, row.platform, row.job_title, old, merged))
        updates.append((row.id, old_raw, new_raw))

    print(f"[scan] 有描述的岗位 {total} 条（{'仅 ' + args.platform if args.platform else '全表'}），实际检查 {scanned} 条")
    print(f"  将变化          : {changed}")
    if scanned:
        print(f"  变化率          : {changed / scanned * 100:.1f}%")

    if added_counter:
        print("\n[新增技能 Top 20]（旧值里没有、重抽后出现）")
        for skill, cnt in added_counter.most_common(20):
            print(f"  {skill:<14} {cnt:>5}")

    if examples:
        print("\n[示例] 重抽结果")
        for jid, platform, title, old, merged in examples:
            new_only = [s for s in merged if s not in old]
            print(f"  #{jid} {platform} | {str(title)[:26]}")
            print(f"      +{';'.join(new_only) if new_only else '（仅规范格式变化）'}")

    if not updates:
        # 已 apply 过再跑 --apply --sync 时走这里：库里没有待改行，但索引仍可能要同步
        print("\n没有需要写入的行。")
        if not (args.apply and args.sync):
            return 0
    elif not args.apply:
        print(f"\n这是预演：将写入 {len(updates)} 行。确认后加 --apply 真正写库。")
        print("重抽只增不减（保留爬虫标签）；写库后建议加 --sync，否则检索侧仍是旧文本。")
        return 0
    else:
        # 乐观锁：写入前再校验一次旧值，避免覆盖「预演之后被采集任务刚更新」的行
        update_sql = text(
            "UPDATE jobs SET skills = :new WHERE id = :id AND COALESCE(skills, '') = :old"
        )
        written = 0
        with engine.begin() as conn:
            for jid, old_raw, new_raw in updates:
                result = conn.execute(
                    update_sql, {"new": new_raw, "id": jid, "old": old_raw}
                )
                written += result.rowcount or 0

        skipped = len(updates) - written
        print(f"\n重抽完成：写入 {written} 行。")
        if skipped:
            print(f"  跳过 {skipped} 行：预演之后被采集任务改过（乐观锁生效），重跑本脚本即可补上。")

    if not args.sync:
        print("检索索引未同步：skills 参与字段加权 embedding 与 BM25 文档文本，"
              "不同步会「统计变了、检索没变」。补跑：")
        print("  conda run -n jobai python scripts/rebuild_skills.py --apply --sync")
        return 0

    # 同步失败不能判失败：skills 已落库，索引只是「暂时检索不到」
    try:
        from services.rag.rag_service import sync_jobs_to_chroma
        from services.rag.sparse_retriever import build_bm25_index_from_db

        with SessionLocal() as db:
            vec_n = sync_jobs_to_chroma(db, incremental=True)
            bm25_n = build_bm25_index_from_db(db)
        print(f"[sync] 向量库增量写入 {vec_n} 条，BM25 重建 {bm25_n} 篇")
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning(
            "索引同步失败（skills 已落库，手动重跑即可）：%s", exc, exc_info=True
        )
        print(f"[sync] 失败：{exc}（skills 已落库，可稍后手动同步）")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
