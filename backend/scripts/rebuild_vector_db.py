# -*- coding: utf-8 -*-
"""
重建向量库。

背景：旧集合是 ChromaDB 在 sentence-transformers 缺失时降级用英文小模型
all-MiniLM-L6-v2 建的（384 维），对中文岗位库检索几乎无效。
本脚本删除旧集合并用内网 BGE（bge-m3，1024 维中文模型）重新向量化。

用法（必须用项目 venv）：
    python scripts/rebuild_vector_db.py
"""
import os
import shutil
import sys
from datetime import datetime

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

import chromadb  # noqa: E402

from core.config import settings  # noqa: E402


def main() -> int:
    persist = settings.CHROMA_PERSIST_DIR

    # 1) 备份（重建失败可回滚）
    if os.path.isdir(persist):
        backup = f"{persist}.bak-{datetime.now():%Y%m%d_%H%M%S}"
        shutil.copytree(persist, backup)
        print(f"[1/4] 已备份旧库 -> {backup}")

    # 2) 删除旧集合
    client = chromadb.PersistentClient(path=persist)
    try:
        old = client.get_collection("jobs")
        print(f"[2/4] 旧集合 {old.count()} 条，准备删除")
        client.delete_collection("jobs")
        print("      已删除")
    except Exception as exc:  # noqa: BLE001
        print(f"[2/4] 旧集合不存在或删除失败（可忽略）: {exc}")

    # 3) 重建
    from database.session import SessionLocal
    from services.rag.rag_service import sync_jobs_to_chroma

    print(f"[3/4] 用 {settings.BGE_MODEL_NAME} 重新向量化 ...")
    db = SessionLocal()
    try:
        synced = sync_jobs_to_chroma(db)
    finally:
        db.close()

    # 4) 校验维度
    col = client.get_collection("jobs")
    got = col.get(limit=1, include=["embeddings"])
    embs = got.get("embeddings")
    # 注意不能写 `if embs:` —— numpy 数组的真值判断会抛 ValueError
    dim = len(embs[0]) if embs is not None and len(embs) else 0
    print(f"[4/4] 完成：{synced} 条，向量维度 {dim}")
    if dim != 1024:
        print("      ⚠️ 维度不是 1024，请检查 BGE_MODEL_NAME 是否指向 bge-m3")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
