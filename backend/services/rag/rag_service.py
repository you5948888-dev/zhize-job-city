# -*- coding: utf-8 -*-
"""
RAG 向量检索服务（v2 重构版）
参考 QAnything / Vercel AI Chatbot 最佳实践：
  1. 字段加权 embedding：职位名(3) + 技能(2) + 描述(1) + 公司城市(1)
  2. 两阶段检索：召回（稠密向量 / 混合检索）→ rerank 精排 Top-K
  3. 延迟初始化 + 健壮的错误兜底

rerank 走 BGE 服务的 /v1/rerank 端点，**不再加载本地 CrossEncoder**：
`BAAI/bge-reranker-base` 虽然本地有缓存，但加载它要先装
sentence-transformers + torch（约 2GB），比一次 HTTP 调用贵得多。

职责：MySQL 岗位 → ChromaDB 向量同步 + 语义检索
"""
import hashlib
import math
import re
from typing import List, Optional, Tuple, Dict, Any
from pathlib import Path

import httpx

from core.config import settings
from core.logger import get_logger

# 建库时使用的向量维度（bge-m3 = 1024）。换模型必须重建向量库。
EMBEDDING_DIM = 1024

logger = get_logger("rag_service")

# ChromaDB 延迟初始化
_client = None
_collection = None


def embed_texts(texts: List[str]) -> List[List[float]]:
    """
    统一向量化入口：调用内网 BGE 服务（bge-m3，1024 维）。

    为什么不使用 ChromaDB 内置的 embedding_function：
      它依赖 sentence-transformers；该包未安装时会**静默降级**到英文小模型
      all-MiniLM-L6-v2（384 维）。对一个中文岗位库来说，这等于检索基本失效。

    维度必须与建库时一致，换模型必须重建向量库（见 scripts/rebuild_vector_db.py）。
    """
    if not texts:
        return []

    base = (settings.BGE_API_BASE_URL or "").rstrip("/")
    if not base:
        raise RuntimeError("BGE_API_BASE_URL 未配置，无法向量化")

    headers = {"Content-Type": "application/json"}
    if settings.BGE_API_KEY:
        headers["Authorization"] = f"Bearer {settings.BGE_API_KEY}"

    vectors: List[List[float]] = []
    batch = 32
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        resp = httpx.post(
            f"{base}/embeddings",
            json={"model": settings.BGE_MODEL_NAME, "input": chunk},
            headers=headers,
            timeout=60,
        )
        resp.raise_for_status()
        vectors.extend(_parse_embedding_rows(resp.json(), len(chunk)))

    if vectors and len(vectors[0]) != EMBEDDING_DIM:
        logger.warning(
            f"向量维度 {len(vectors[0])} 与预期 {EMBEDDING_DIM} 不一致，"
            f"检索可能失败，请确认 BGE_MODEL_NAME 与建库时一致"
        )
    return vectors


def _get_collection():
    """延迟初始化 ChromaDB（向量统一由内网 BGE 生成）"""
    global _client, _collection
    if _collection is not None:
        return _collection

    try:
        import chromadb
    except ImportError:
        raise RuntimeError("未安装 chromadb: pip install chromadb")

    persist_dir = settings.CHROMA_PERSIST_DIR
    Path(persist_dir).mkdir(parents=True, exist_ok=True)

    _client = chromadb.PersistentClient(path=persist_dir)
    # 不传 embedding_function：向量一律由 embed_texts() 显式计算后写入/查询，
    # 避免 ChromaDB 在依赖缺失时静默换成英文小模型
    _collection = _client.get_or_create_collection(
        name="jobs",
        metadata={"hnsw:space": "cosine"},
    )
    logger.info(f"ChromaDB 已初始化，集合: {_collection.name}, 已有 {_collection.count()} 条")
    return _collection


def rerank_documents(query: str, documents: List[str]) -> Optional[List[float]]:
    """
    调 BGE 服务的 /rerank 端点精排，返回**与 documents 顺序一致**的分数。

    为什么不用本地 CrossEncoder：
      `sentence-transformers` + torch 约 2GB，而内网 BGE 已部署 bge-m3 并暴露
      /v1/rerank（实测可用），复用现有配置零新增依赖，也没有模型加载延迟。

    失败一律返回 None，由调用方降级到原召回顺序 ——
    精排是效果增强，不能变成问答链路上新增的故障点。
    """
    if not query or not documents:
        return None

    base = (settings.BGE_API_BASE_URL or "").rstrip("/")
    if not base:
        return None

    headers = {"Content-Type": "application/json"}
    if settings.BGE_API_KEY:
        headers["Authorization"] = f"Bearer {settings.BGE_API_KEY}"

    try:
        resp = httpx.post(
            f"{base}/rerank",
            json={
                "model": settings.BGE_MODEL_NAME,
                "query": query,
                "documents": documents,
                "top_n": len(documents),
            },
            headers=headers,
            timeout=20,
        )
        resp.raise_for_status()
        rows = resp.json().get("results") or []
    except Exception as e:  # noqa: BLE001
        logger.warning(f"rerank 调用失败，降级到召回顺序: {e}")
        return None

    if not isinstance(rows, list):
        logger.warning(f"rerank 返回结构异常（{type(rows).__name__}），降级到召回顺序")
        return None

    if len(rows) != len(documents):
        logger.warning(f"rerank 返回 {len(rows)} 条 / 候选 {len(documents)} 条，降级到召回顺序")
        return None

    # 服务端可能乱序返回，按 index 还原成与 documents 对齐的顺序。
    # 每条必须是合法 dict + 唯一合法 index + 有限数字分数；否则半信半疑地
    # 默认 0 分会让排序错位，合计不出结果时应该明确降级。
    scores = [0.0] * len(documents)
    seen: set[int] = set()
    for row in rows:
        if not isinstance(row, dict):
            logger.warning(f"rerank 返回项不是对象（{type(row).__name__}），降级到召回顺序")
            return None
        idx = row.get("index")
        if (
            not isinstance(idx, int)
            or isinstance(idx, bool)
            or not (0 <= idx < len(documents))
            or idx in seen
        ):
            logger.warning(f"rerank 返回非法 index={idx!r}，降级到召回顺序")
            return None
        try:
            score = float(row.get("relevance_score") or 0.0)
        except (TypeError, ValueError):
            logger.warning(f"rerank 返回非法分数 {row.get('relevance_score')!r}，降级到召回顺序")
            return None
        if not math.isfinite(score):
            logger.warning(f"rerank 返回非有限分数 {score!r}，降级到召回顺序")
            return None
        scores[idx] = score
        seen.add(idx)
    if len(seen) != len(documents):
        logger.warning("rerank 返回 index 不完整，降级到召回顺序")
        return None
    return scores


def _apply_rerank(query: str, job_ids: List[int], documents: List[str], top_k: int) -> List[int]:
    """按 rerank 分数重排并截断；任一前置条件不满足都原样返回前 top_k。"""
    if top_k <= 0:
        return []
    if not getattr(settings, "RERANK_ENABLED", False) or len(job_ids) <= top_k:
        return job_ids[:top_k]

    # 文档缺失（向量库没存原文 / 取回数量对不上）时不猜，直接用召回顺序
    if len(documents) != len(job_ids) or not any((d or "").strip() for d in documents):
        return job_ids[:top_k]

    scores = rerank_documents(query, documents)
    if scores is None:
        return job_ids[:top_k]

    ranked = sorted(zip(job_ids, scores), key=lambda pair: pair[1], reverse=True)
    return [job_id for job_id, _ in ranked[:top_k]]


def _documents_of(job_ids: List[int]) -> List[str]:
    """从向量库按 job_id 取回候选原文，供 rerank 使用；取不到返回空列表。"""
    try:
        got = _get_collection().get(ids=[str(i) for i in job_ids])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"rerank 取候选原文失败，降级到召回顺序: {e}")
        return []

    doc_by_id = dict(zip(got.get("ids") or [], got.get("documents") or []))
    return [doc_by_id.get(str(i)) or "" for i in job_ids]



def search_relevant_jobs_dense(query: str, top_k: int = 20) -> List[Tuple[int, float]]:
    """
    纯稠密向量检索（供混合检索模块调用）
    
    Args:
        query: 查询文本
        top_k: 返回数量
    
    Returns:
        [(job_id, distance_score), ...] 按距离升序排列（距离越小越相似）
    """
    if top_k <= 0:
        return []
    collection = _get_collection()
    if collection.count() == 0:
        return []
    
    # 向量检索（显式算 query 向量，不使用 ChromaDB 内置 embedding_function）
    query_vec = embed_texts([query])
    if not query_vec:
        return []
    results = collection.query(
        query_embeddings=query_vec,
        n_results=min(top_k, collection.count()),
    )
    
    ids = results.get("ids", [[]])[0]
    distances = results.get("distances", [[]])[0]
    
    if not ids:
        return []
    
    # 返回 (job_id, distance) 列表
    job_results = []
    for id_str, distance in zip(ids, distances):
        try:
            job_id = int(id_str)
            job_results.append((job_id, distance))
        except (ValueError, TypeError):
            continue
    
    return job_results


def build_weighted_document(job) -> str:
    """
    字段加权拼接 embedding 文档：
      - 职位名（权重 3，重复 3 次）
      - 技能（权重 2，重复 2 次）
      - 岗位描述（权重 1）
      - 公司 + 城市（权重 1）
    让核心语义在向量空间中更突出。
    """
    title = (job.job_title or "").strip()
    skills = (job.skills or "").strip()
    desc = (job.description or "").strip()
    company = (job.company or "").strip()
    city = (job.city or "").strip()

    parts = []
    # 职位名重复 3 次（核心语义）
    if title:
        parts.extend([title, title, title])
    # 技能重复 2 次
    if skills:
        parts.extend([skills, skills])
    # 描述 1 次
    if desc:
        parts.append(desc[:500])  # 截断避免过长
    # 公司 + 城市 1 次
    extra = " ".join([x for x in [company, city] if x])
    if extra:
        parts.append(extra)
    return " ".join(parts)


def _doc_fingerprint(doc_text: str) -> str:
    """文档文本指纹：判断「这条岗位的向量要不要重算」。"""
    return hashlib.md5(doc_text.encode("utf-8")).hexdigest()


def sync_jobs_to_chroma(db_session, incremental: bool = False) -> int:
    """
    将 MySQL 中的岗位数据同步到 ChromaDB。
    使用字段加权 embedding 文档，返回写入条数。

    `incremental=True` 时只处理「向量库里没有」或「文档文本变了」的岗位：
    采集完成后自动同步走增量——739 条全量 embed 要几十秒且绝大多数没变；
    管理员手动重建仍走全量（`incremental=False`），保证口径可以硬重来。

    为什么要做增量：RAG 只查 ChromaDB、不查 MySQL，不同步就是「采了但检索不到」，
    而且完全静默。实测 739 条岗位只有 636 条在向量库里，差的 103 条正是新采的。
    """
    from models.job import Job

    collection = _get_collection()

    jobs = db_session.query(Job).all()
    if not jobs:
        print("MySQL 中无岗位数据，跳过同步")
        return 0

    # 增量模式先读出已有指纹：老数据没有 doc_hash，会被判为「变了」而重算一次，
    # 之后每次就是真增量了
    existing_fp: Dict[str, Optional[str]] = {}
    if incremental:
        try:
            got = collection.get(include=["metadatas"])
            for cid, meta in zip(got.get("ids") or [], got.get("metadatas") or []):
                existing_fp[str(cid)] = (meta or {}).get("doc_hash")
        except Exception as exc:  # noqa: BLE001
            # 读不出来就退化成全量，比「什么都不做」安全
            logger.warning(f"读取现有向量指纹失败，退化为全量同步: {exc}")
            existing_fp = {}

    batch_size = 100
    synced = 0
    skipped = 0

    for i in range(0, len(jobs), batch_size):
        batch = jobs[i:i + batch_size]

        ids = []
        documents = []
        metadatas = []

        for job in batch:
            doc_text = build_weighted_document(job)
            if not doc_text:
                continue

            fingerprint = _doc_fingerprint(doc_text)
            if incremental and existing_fp.get(str(job.id)) == fingerprint:
                skipped += 1
                continue

            ids.append(str(job.id))
            documents.append(doc_text)
            metadatas.append({
                "platform": job.platform or "",
                "city": job.city or "",
                "job_type": job.job_type or "",
                "salary_min": job.salary_min or 0,
                "salary_max": job.salary_max or 0,
                # 指纹入库组：下次增量靠它判断「要不要重算」
                "doc_hash": fingerprint,
            })

        if ids:
            # 向量显式计算后写入，保证与查询侧模型、维度完全一致
            collection.upsert(
                ids=ids,
                documents=documents,
                metadatas=metadatas,
                embeddings=embed_texts(documents),
            )
            synced += len(ids)

    if incremental:
        print(f"ChromaDB 增量同步完成: 写入 {synced} 条，跳过未变化 {skipped} 条")
    else:
        print(f"ChromaDB 同步完成: {synced} 条")
    return synced


def search_relevant_jobs(query: str, top_k: int = 10) -> List[int]:
    """
    语义检索（支持混合检索）
    
    检索策略：
      1. 如果启用混合检索：稠密向量 + BM25 稀疏 → RRF 融合
      2. 如果未启用：纯稠密向量召回
      3. 两条路径最终都过一遍 rerank 精排（`RERANK_ENABLED` 控制，失败自动降级）

    融合与精排解决的是两件不同的事：
      RRF 决定「两路召回怎么合并成一份候选」，
      rerank 决定「合并后的候选里谁该排前面」。

    返回最相关的 job_id 列表。
    """
    from core.config import settings

    if top_k <= 0:
        return []

    # 混合检索模式
    if getattr(settings, 'HYBRID_SEARCH_ENABLED', False):
        try:
            from services.rag.hybrid_retriever import hybrid_search_simple

            # 多取一倍候选给精排留重排余量：只拿 top_k 去 rerank，
            # 排在后面的好结果永远上不来，等于只是重新排列前十名
            candidate_k = max(top_k, min(top_k * 2, 20))
            job_ids = hybrid_search_simple(
                query=query,
                top_k=candidate_k,
                dense_weight=getattr(settings, 'HYBRID_DENSE_WEIGHT', 0.6),
                sparse_weight=getattr(settings, 'HYBRID_SPARSE_WEIGHT', 0.4),
            )
            
            if job_ids:
                logger.info(f"混合检索返回 {len(job_ids)} 条候选，精排取前 {top_k} 条")
                ordered = []
                for raw in job_ids:
                    try:
                        ordered.append(int(raw))
                    except (ValueError, TypeError):
                        continue
                return _apply_rerank(query, ordered, _documents_of(ordered), top_k)
            else:
                logger.warning("混合检索无结果，降级到稠密检索")
        except Exception as e:
            logger.warning(f"混合检索失败，降级到稠密检索: {e}")
    
    # 传统两阶段检索（稠密向量 + rerank）
    collection = _get_collection()
    if collection.count() == 0:
        return []

    # 第一阶段：向量召回（扩大召回数量）
    recall_k = min(top_k * 2, 20, collection.count())
    query_vec = embed_texts([query])
    if not query_vec:
        return []
    results = collection.query(
        query_embeddings=query_vec,
        n_results=recall_k,
    )

    ids = results.get("ids", [[]])[0]
    documents = results.get("documents", [[]])[0]
    distances = results.get("distances", [[]])[0]

    if not ids:
        return []

    # 第二阶段：rerank 精排（HTTP 调 BGE，失败自动降级到召回顺序）
    candidate_ids = []
    for id_str in ids:
        try:
            candidate_ids.append(int(id_str))
        except (ValueError, TypeError):
            continue
    return _apply_rerank(query, candidate_ids, list(documents), top_k)


def _parse_embedding_rows(body: Any, expected: int) -> List[List[float]]:
    """
    校验 Embedding 响应并还原成与输入一一对应的向量列表。

    为什么必须校验：调用方按 `ids`/`documents` 与返回向量的位置一一对应写入 Chroma
    （`sync_jobs_to_chroma`）或按第一条查询（`search_relevant_jobs`）。服务端少返回、
    多返回、缺 `embedding` 或 index 重复时，静默接受会造成文档与向量错位、
    检索命中错误岗位，甚至让 Chroma 在写入中途报错而前面批次已落库。
    这类结构异常应立即失败，不能带着半份数据继续走。
    """
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("Embedding 服务返回结构异常：缺少 data 列表")

    if len(rows) != expected:
        raise RuntimeError(
            f"Embedding 服务返回 {len(rows)} 条向量，与请求 {expected} 条不一致"
        )

    indexed: List[Tuple[int, Any]] = []
    for pos, item in enumerate(rows):
        if not isinstance(item, dict):
            raise RuntimeError(f"Embedding 服务返回第 {pos} 项不是对象")
        idx = item.get("index", pos)
        if isinstance(idx, bool) or not isinstance(idx, int):
            raise RuntimeError(f"Embedding 服务返回非法 index={idx!r}")
        if not (0 <= idx < expected):
            raise RuntimeError(f"Embedding 服务返回越界 index={idx}")
        indexed.append((idx, item))

    if len({idx for idx, _ in indexed}) != len(indexed):
        raise RuntimeError("Embedding 服务返回重复 index")

    # 服务端可能乱序返回，按 index 排序保证与输入一一对应；缺 index 时按原顺序
    indexed.sort(key=lambda pair: pair[0])

    vectors: List[List[float]] = []
    for pos, (_, item) in enumerate(indexed):
        emb = item.get("embedding")
        if not isinstance(emb, list) or not emb:
            raise RuntimeError(f"Embedding 服务返回第 {pos} 项缺少有效 embedding")
        if any(
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            for v in emb
        ):
            raise RuntimeError(f"Embedding 服务返回第 {pos} 项向量含非法数值")
        vectors.append([float(v) for v in emb])
    return vectors


def get_chroma_stats() -> dict:
    """获取 ChromaDB 统计信息。

    reranker_enabled 只看配置，**不再触发模型加载**：
    以前的实现会在健康检查里 import sentence-transformers 并加载 600MB 模型，
    一次探活把服务卡住几十秒（依赖没装时则是每次抛一次异常）。

    错误响应只给通用文案：该接口普通登录用户即可访问，原始异常会带出持久化目录
    等本机路径，只写服务端日志。
    """
    try:
        collection = _get_collection()
        return {
            "status": "ok",
            "collection": collection.name,
            "count": collection.count(),
            "reranker_enabled": bool(getattr(settings, "RERANK_ENABLED", False)),
        }
    except Exception as e:
        logger.warning(f"获取 ChromaDB 状态失败: {e}", exc_info=True)
        return {
            "status": "error",
            "message": "向量库状态获取失败，请查看服务端日志",
            "count": 0,
            "reranker_enabled": False,
        }


def delete_job_from_chroma(job_id: int) -> bool:
    """
    从 ChromaDB 删除单个岗位的向量。
    用于岗位删除时联动清理向量库，保持 MySQL 与 ChromaDB 一致。
    """
    try:
        collection = _get_collection()
        collection.delete(ids=[str(job_id)])
        return True
    except Exception as e:
        logger.warning(f"从 ChromaDB 删除 job_id={job_id} 失败（可忽略，下次同步会修正）: {e}")
        return False


def delete_jobs_from_chroma(job_ids: List[int]) -> int:
    """
    批量从 ChromaDB 删除岗位向量。
    返回成功删除的数量。
    """
    if not job_ids:
        return 0
    try:
        collection = _get_collection()
        ids = [str(jid) for jid in job_ids]
        collection.delete(ids=ids)
        return len(ids)
    except Exception as e:
        logger.warning(f"批量从 ChromaDB 删除 {len(job_ids)} 条失败（可忽略，下次同步会修正）: {e}")
        return 0


