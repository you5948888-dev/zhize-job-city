# -*- coding: utf-8 -*-
"""向量库增量同步守卫（第 41 轮，差距 #49）。

取证结论：MySQL 有 739 条岗位，ChromaDB `jobs` 集合只有 636 条，缺的 103 条
**全部是新采集的**。原因不是同步坏了，而是同步从来没人触发 ——
`crawl_service` 入库后不碰向量库，只有管理员手动点 `POST /api/chat/rag/sync`
或跑 `sync_hybrid_index.py` 才会动。

后果是静默的：RAG 只查 ChromaDB、不查 MySQL，所以「新采的岗位问不到」，
而界面上没有任何异常 —— 不报错，只是答案里永远没有那批数据。

本文件钉住三件事：
1. 增量同步只处理「缺失」与「文本变了」的岗位，不改的一律跳过；
2. 老数据没有 `doc_hash` 时会被判为「变了」重算一次（第一次增量≈全量，之后是真增量）；
3. 读不出既有向量时退化为全量，不能因此什么都不做。
"""
import pytest

from models.job import Job
from services.rag import rag_service


class _FakeCollection:
    """内存版 ChromaDB collection，只实现同步路径用到的方法。"""

    def __init__(self, existing=None):
        # id -> doc_hash；None 表示老数据（当初没写过指纹）
        self.store = dict(existing or {})
        self.upserted = []
        self.get_raises = False

    def get(self, include=None):
        if self.get_raises:
            raise RuntimeError("chroma unavailable")
        return {
            "ids": list(self.store.keys()),
            "metadatas": [{"doc_hash": v} for v in self.store.values()],
        }

    def upsert(self, ids, documents, metadatas, embeddings):
        for cid, doc, meta in zip(ids, documents, metadatas):
            assert "doc_hash" in meta, "指纹必须随 metadata 一起写入，否则下次无法判断变化"
            self.store[cid] = meta["doc_hash"]
        self.upserted.extend(ids)


class _FakeQuery:
    def __init__(self, jobs):
        self._jobs = jobs

    def all(self):
        return self._jobs


class _FakeSession:
    def __init__(self, jobs):
        self._jobs = jobs

    def query(self, model):
        return _FakeQuery(self._jobs)


def _job(job_id: int, title: str = "Python后端开发", desc: str = "负责后端接口开发"):
    return Job(
        id=job_id,
        platform="BOSS直聘",
        job_title=title,
        company="某某科技",
        city="北京",
        skills="Python;FastAPI",
        description=desc,
    )


@pytest.fixture
def patched(monkeypatch):
    """替换掉真实 collection 与 embedding 调用，只观察「哪些 id 被写了」。"""
    state = {"collection": _FakeCollection(), "embedded": []}

    def fake_embed(texts):
        state["embedded"].extend(texts)
        return [[0.0] * 4 for _ in texts]

    monkeypatch.setattr(rag_service, "_get_collection", lambda: state["collection"])
    monkeypatch.setattr(rag_service, "embed_texts", fake_embed)
    return state


def test_full_sync_writes_everything(patched):
    """全量模式（管理员重建）不做任何跳过。"""
    jobs = [_job(1), _job(2), _job(3)]
    count = rag_service.sync_jobs_to_chroma(_FakeSession(jobs), incremental=False)

    assert count == 3
    assert sorted(patched["collection"].upserted) == ["1", "2", "3"]


def test_incremental_skips_unchanged(patched):
    """已在库且文本没变的岗位不能重复 embed——这是增量的全部意义。"""
    jobs = [_job(1), _job(2)]
    rag_service.sync_jobs_to_chroma(_FakeSession(jobs), incremental=False)
    patched["collection"].upserted.clear()
    patched["embedded"].clear()

    count = rag_service.sync_jobs_to_chroma(_FakeSession(jobs), incremental=True)

    assert count == 0
    assert patched["collection"].upserted == []
    assert patched["embedded"] == [], "未有变化时不应产生任何 embedding 调用"


def test_incremental_writes_only_missing(patched):
    """只补新增的岗位：这才是「采集后自动同步」的常态。"""
    existing_jobs = [_job(1), _job(2)]
    rag_service.sync_jobs_to_chroma(_FakeSession(existing_jobs), incremental=False)
    patched["collection"].upserted.clear()

    all_jobs = [_job(1), _job(2), _job(3)]
    count = rag_service.sync_jobs_to_chroma(_FakeSession(all_jobs), incremental=True)

    assert count == 1
    assert patched["collection"].upserted == ["3"]


def test_incremental_reembeds_changed_text(patched):
    """岗位描述变了（重新采集覆盖了 JD）必须重算向量，否则检索到的是旧内容。"""
    rag_service.sync_jobs_to_chroma(_FakeSession([_job(1, desc="旧描述")]), incremental=False)
    patched["collection"].upserted.clear()

    count = rag_service.sync_jobs_to_chroma(
        _FakeSession([_job(1, desc="新描述：补上了完整 JD 正文")]), incremental=True
    )

    assert count == 1
    assert patched["collection"].upserted == ["1"]


def test_incremental_reembeds_legacy_rows_without_hash(patched):
    """老数据的 metadata 里没有 doc_hash，必须判为「变了」重算一次。"""
    patched["collection"].store = {"1": None, "2": None}

    count = rag_service.sync_jobs_to_chroma(
        _FakeSession([_job(1), _job(2)]), incremental=True
    )

    assert count == 2
    assert sorted(patched["collection"].upserted) == ["1", "2"]


def test_incremental_falls_back_to_full_when_get_fails(patched):
    """读不出既有向量时退化为全量——比「一条都不写」安全得多。"""
    patched["collection"].get_raises = True

    count = rag_service.sync_jobs_to_chroma(
        _FakeSession([_job(1), _job(2)]), incremental=True
    )

    assert count == 2, "读失败必须退化为全量，否则新数据永远进不去"


def test_empty_db_returns_zero(patched):
    """空库直接返回 0，不触碰 collection。"""
    assert rag_service.sync_jobs_to_chroma(_FakeSession([]), incremental=True) == 0
    assert patched["collection"].upserted == []


# ==================== BM25 重建的并发安全 ====================

def test_bm25_rebuild_swaps_singleton_atomically(monkeypatch):
    """
    重建必须在**新实例**上完成再替换全局单例。

    采集线程会自动重建 BM25，而主线程可能正在检索。若原地改单例，
    `build_index` 内部是多个属性的分步赋值，读线程会看到「词表已换、词频未换」
    的中间状态 —— 检索结果直接错乱，且极难复现。
    """
    from services.rag import sparse_retriever as sr

    old = sr.BM25Retriever()
    monkeypatch.setattr(sr, "_retriever", old)
    monkeypatch.setattr(sr.BM25Retriever, "save_index", lambda self, path=None: None)

    count = sr.build_bm25_index_from_db(_FakeSession([_job(1), _job(2)]))

    assert count == 2
    assert sr._retriever is not old, "必须换新实例，不能原地修改"
    assert sr._retriever.num_docs == 2
    assert old.num_docs == 0, "旧实例不能被改动，它可能正被其他线程读着"


def test_bm25_rebuild_skips_empty_db(monkeypatch):
    """空库不构建、不动单例。"""
    from services.rag import sparse_retriever as sr

    old = sr.BM25Retriever()
    monkeypatch.setattr(sr, "_retriever", old)

    assert sr.build_bm25_index_from_db(_FakeSession([])) == 0
    assert sr._retriever is old
