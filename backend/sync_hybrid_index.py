#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
混合检索索引同步脚本
构建 BM25 稀疏索引，与 ChromaDB 稠密向量配合使用
"""
import sys
import os

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# get_db 是 FastAPI 依赖（在 core.deps 里），脚本直接建 session 即可
from database.session import SessionLocal
from services.rag.rag_service import sync_jobs_to_chroma
from services.rag.sparse_retriever import build_bm25_index_from_db


def main():
    """同步索引"""
    print("=" * 60)
    print("混合检索索引同步")
    print("=" * 60)

    db = SessionLocal()
    try:
        _run(db)
    finally:
        db.close()


def _run(db):

    # 1. 同步 ChromaDB 稠密向量
    print("\n📊 步骤 1: 同步 ChromaDB 稠密向量...")
    dense_count = sync_jobs_to_chroma(db)
    print(f"   ✅ 稠密向量同步完成: {dense_count} 条")
    
    # 2. 构建 BM25 稀疏索引
    print("\n📊 步骤 2: 构建 BM25 稀疏索引...")
    sparse_count = build_bm25_index_from_db(db)
    print(f"   ✅ 稀疏索引构建完成: {sparse_count} 条")
    
    # 3. 验证
    print("\n📊 步骤 3: 验证索引...")
    
    from services.rag.rag_service import get_chroma_stats
    stats = get_chroma_stats()
    print(f"   ChromaDB 状态: {stats['status']}")
    print(f"   稠密向量数量: {stats['count']}")
    
    from services.rag.sparse_retriever import get_bm25_retriever
    bm25 = get_bm25_retriever()
    print(f"   BM25 索引数量: {bm25.num_docs}")
    
    print("\n" + "=" * 60)
    print("✅ 索引同步完成!")
    print("=" * 60)
    
    # 4. 测试检索
    print("\n🧪 测试混合检索...")
    test_query = "Python 开发工程师"
    
    from services.rag.hybrid_retriever import hybrid_search
    
    results = hybrid_search(
        query=test_query,
        top_k=5,
        dense_weight=0.6,
        sparse_weight=0.4,
    )
    
    print(f"\n   查询: '{test_query}'")
    print(f"   返回 {len(results)} 条结果:")
    
    for i, r in enumerate(results[:3], 1):
        print(f"   [{i}] Job ID: {r.doc_id}")
        print(f"       稠密排名: {r.dense_rank}, 稀疏排名: {r.sparse_rank}")
        print(f"       混合分数: {r.hybrid_score:.4f}")
    
    print("\n✅ 测试完成!")


if __name__ == "__main__":
    main()
