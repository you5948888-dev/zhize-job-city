# -*- coding: utf-8 -*-
"""
混合检索模块（Hybrid Retrieval）
结合稠密向量检索和稀疏检索（BM25）的优势，提升检索精度。

混合检索原理：
  - 稠密向量检索：擅长语义相似性（如"机器学习"≈"深度学习"）
  - 稀疏检索（BM25）：擅长精确匹配（如"Python"、"TensorFlow"）
  - 混合融合：综合两者结果，取长补短

融合算法：
  1. RRF (Reciprocal Rank Fusion)：基于排名的融合，无需归一化
  2. 加权求和：需要将分数归一化到同一尺度
  3. 级联检索：先用稀疏召回，再用稠密精排

本实现使用 RRF 算法，因其简单高效且无需分数归一化。
"""
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass

from core.config import settings
from core.logger import get_logger

logger = get_logger("rag.hybrid_retriever")


@dataclass
class RetrievalResult:
    """检索结果"""
    doc_id: str
    dense_score: float = 0.0
    sparse_score: float = 0.0
    hybrid_score: float = 0.0
    dense_rank: int = 0
    sparse_rank: int = 0


def reciprocal_rank_fusion(
    dense_results: List[Tuple[str, float]],
    sparse_results: List[Tuple[str, float]],
    k: int = 60,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
) -> List[Tuple[str, float]]:
    """
    RRF (Reciprocal Rank Fusion) 融合算法
    
    RRF 公式：score(d) = Σ 1 / (k + rank_i(d))
    
    优点：
      - 不需要分数归一化
      - 对异常值鲁棒
      - 简单高效
    
    Args:
        dense_results: 稠密检索结果 [(doc_id, score), ...]
        sparse_results: 稀疏检索结果 [(doc_id, score), ...]
        k: RRF 参数，控制排名靠后的文档权重衰减速度（通常 60）
        dense_weight: 稠密检索权重
        sparse_weight: 稀疏检索权重
    
    Returns:
        [(doc_id, rrf_score), ...] 按 RRF 分数降序排列
    """
    # 构建排名映射
    dense_ranks = {doc_id: rank + 1 for rank, (doc_id, _) in enumerate(dense_results)}
    sparse_ranks = {doc_id: rank + 1 for rank, (doc_id, _) in enumerate(sparse_results)}
    
    # 收集所有文档
    all_doc_ids = set(dense_ranks.keys()) | set(sparse_ranks.keys())
    
    # 计算 RRF 分数
    rrf_scores = []
    for doc_id in all_doc_ids:
        score = 0.0
        
        # 稠密检索贡献
        if doc_id in dense_ranks:
            score += dense_weight * (1.0 / (k + dense_ranks[doc_id]))
        
        # 稀疏检索贡献
        if doc_id in sparse_ranks:
            score += sparse_weight * (1.0 / (k + sparse_ranks[doc_id]))
        
        rrf_scores.append((doc_id, score))
    
    # 按分数降序排序
    rrf_scores.sort(key=lambda x: x[1], reverse=True)
    
    return rrf_scores


def weighted_score_fusion(
    dense_results: List[Tuple[str, float]],
    sparse_results: List[Tuple[str, float]],
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
    normalize: bool = True,
) -> List[Tuple[str, float]]:
    """
    加权分数融合算法
    
    需要将两种检索的分数归一化到 [0, 1] 区间
    
    Args:
        dense_results: 稠密检索结果 [(doc_id, score), ...]
        sparse_results: 稀疏检索结果 [(doc_id, score), ...]
        dense_weight: 稠密检索权重
        sparse_weight: 稀疏检索权重
        normalize: 是否归一化分数
    
    Returns:
        [(doc_id, weighted_score), ...]
    """
    # 归一化函数
    def normalize_scores(results: List[Tuple[str, float]]) -> Dict[str, float]:
        if not results:
            return {}
        
        scores = [s for _, s in results]
        min_score = min(scores)
        max_score = max(scores)
        score_range = max_score - min_score if max_score != min_score else 1.0
        
        return {
            doc_id: (score - min_score) / score_range
            for doc_id, score in results
        }
    
    if normalize:
        dense_scores = normalize_scores(dense_results)
        sparse_scores = normalize_scores(sparse_results)
    else:
        dense_scores = {doc_id: score for doc_id, score in dense_results}
        sparse_scores = {doc_id: score for doc_id, score in sparse_results}
    
    # 收集所有文档
    all_doc_ids = set(dense_scores.keys()) | set(sparse_scores.keys())
    
    # 计算加权分数
    weighted_scores = []
    for doc_id in all_doc_ids:
        d_score = dense_scores.get(doc_id, 0.0)
        s_score = sparse_scores.get(doc_id, 0.0)
        combined = dense_weight * d_score + sparse_weight * s_score
        weighted_scores.append((doc_id, combined))
    
    # 按分数降序排序
    weighted_scores.sort(key=lambda x: x[1], reverse=True)
    
    return weighted_scores


def hybrid_search(
    query: str,
    top_k: int = 10,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
    fusion_method: str = "rrf",
    rrf_k: int = 60,
    recall_k: int = 20,
) -> List[RetrievalResult]:
    """
    混合检索
    
    Args:
        query: 查询文本
        top_k: 最终返回数量
        dense_weight: 稠密检索权重
        sparse_weight: 稀疏检索权重
        fusion_method: 融合方法 ("rrf" 或 "weighted")
        rrf_k: RRF 参数 k
        recall_k: 每种检索的召回数量
    
    Returns:
        [RetrievalResult, ...] 混合检索结果
    """
    if top_k <= 0:
        return []

    from services.rag.rag_service import search_relevant_jobs_dense
    from services.rag.sparse_retriever import search_bm25
    
    # 稠密向量检索
    dense_results_raw = search_relevant_jobs_dense(query, top_k=recall_k)
    dense_results = [(str(doc_id), score) for doc_id, score in dense_results_raw]
    
    # 稀疏检索
    sparse_results = search_bm25(query, top_k=recall_k)
    
    logger.info(f"混合检索 - 稠密召回: {len(dense_results)}, 稀疏召回: {len(sparse_results)}")
    
    # 融合
    if fusion_method == "rrf":
        fused_results = reciprocal_rank_fusion(
            dense_results, sparse_results,
            k=rrf_k,
            dense_weight=dense_weight,
            sparse_weight=sparse_weight,
        )
    else:
        fused_results = weighted_score_fusion(
            dense_results, sparse_results,
            dense_weight=dense_weight,
            sparse_weight=sparse_weight,
        )
    
    # 构建排名映射
    dense_ranks = {doc_id: rank + 1 for rank, (doc_id, _) in enumerate(dense_results)}
    sparse_ranks = {doc_id: rank + 1 for rank, (doc_id, _) in enumerate(sparse_results)}
    dense_score_map = {doc_id: score for doc_id, score in dense_results}
    sparse_score_map = {doc_id: score for doc_id, score in sparse_results}
    
    # 构建结果
    results = []
    for doc_id, hybrid_score in fused_results[:top_k]:
        result = RetrievalResult(
            doc_id=doc_id,
            dense_score=dense_score_map.get(doc_id, 0.0),
            sparse_score=sparse_score_map.get(doc_id, 0.0),
            hybrid_score=hybrid_score,
            dense_rank=dense_ranks.get(doc_id, 0),
            sparse_rank=sparse_ranks.get(doc_id, 0),
        )
        results.append(result)
    
    return results


def hybrid_search_simple(
    query: str,
    top_k: int = 10,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
) -> List[int]:
    """
    简化的混合检索接口，返回 job_id 列表
    
    Args:
        query: 查询文本
        top_k: 返回数量
        dense_weight: 稠密检索权重
        sparse_weight: 稀疏检索权重
    
    Returns:
        [job_id, ...] 按相关性排序的岗位 ID 列表
    """
    results = hybrid_search(
        query=query,
        top_k=top_k,
        dense_weight=dense_weight,
        sparse_weight=sparse_weight,
    )
    return [int(r.doc_id) for r in results]


# ===== 配置管理 =====

class HybridSearchConfig:
    """混合检索配置"""
    
    # 是否启用混合检索
    enabled: bool = getattr(settings, 'HYBRID_SEARCH_ENABLED', True)
    
    # 融合方法: "rrf" 或 "weighted"
    fusion_method: str = getattr(settings, 'HYBRID_FUSION_METHOD', 'rrf')
    
    # 稠密检索权重
    dense_weight: float = getattr(settings, 'HYBRID_DENSE_WEIGHT', 0.6)
    
    # 稀疏检索权重
    sparse_weight: float = getattr(settings, 'HYBRID_SPARSE_WEIGHT', 0.4)
    
    # RRF 参数 k
    rrf_k: int = getattr(settings, 'HYBRID_RRF_K', 60)
    
    # 召回数量
    recall_k: int = getattr(settings, 'HYBRID_RECALL_K', 20)


hybrid_config = HybridSearchConfig()


__all__ = [
    "RetrievalResult",
    "reciprocal_rank_fusion",
    "weighted_score_fusion",
    "hybrid_search",
    "hybrid_search_simple",
    "HybridSearchConfig",
    "hybrid_config",
]
