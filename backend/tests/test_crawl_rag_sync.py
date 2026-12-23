# -*- coding: utf-8 -*-
"""采集后自动同步检索索引的接线守卫（第 42 轮，差距 #50）。

`sync_jobs_to_chroma` 和 `build_bm25_index_from_db` 各自有测试，但**接线**没有：
开关关掉还同步吗？任务取消了还同步吗？同步炸了会不会把采集判成失败？
这几个分支决定「采了但检索不到」会不会复发，比函数内部逻辑更值得钉。

另一个容易漏的点：BM25 只在混合检索开启时才重建。它和向量库是两套独立索引，
只补一个等于半残 —— 但也不该在混合检索关闭时白跑一次全量重建。
"""
import pytest

from services import crawl_service
from services.rag import rag_service as rag_mod
from services.rag import sparse_retriever as sr_mod


@pytest.fixture
def calls(monkeypatch):
    """记录两个同步函数被调用的顺序与参数，并默认让它们成功。"""
    recorded = []

    def fake_dense(db, incremental=False):
        recorded.append(("dense", incremental))
        return 3

    def fake_bm25(db):
        recorded.append(("bm25", None))
        return 3

    monkeypatch.setattr(rag_mod, "sync_jobs_to_chroma", fake_dense)
    monkeypatch.setattr(sr_mod, "build_bm25_index_from_db", fake_bm25)
    return recorded


@pytest.fixture
def enabled(monkeypatch):
    """默认开启自动同步 + 混合检索。"""
    monkeypatch.setattr(crawl_service.settings, "RAG_AUTO_SYNC_AFTER_CRAWL", True, raising=False)
    monkeypatch.setattr(crawl_service.settings, "HYBRID_SEARCH_ENABLED", True, raising=False)


def test_skips_when_switch_off(calls, monkeypatch):
    """开关关闭时一步都不做——这是运维能彻底关掉自动 embed 的唯一手段。"""
    monkeypatch.setattr(crawl_service.settings, "RAG_AUTO_SYNC_AFTER_CRAWL", False, raising=False)
    monkeypatch.setattr(crawl_service.settings, "HYBRID_SEARCH_ENABLED", True, raising=False)

    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)

    assert calls == []


def test_skips_when_cancelled(calls, enabled):
    """被用户取消的任务不同步：半截数据进索引没有意义，还白烧 embedding。"""
    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=True)

    assert calls == []


def test_syncs_dense_and_bm25_when_enabled(calls, enabled):
    """正常路径：先补向量（增量），再重建 BM25。"""
    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)

    assert calls == [("dense", True), ("bm25", None)]
    assert calls[0][1] is True, "向量必须走增量，否则每次采集都全量重算 700+ 条"


def test_skips_bm25_when_hybrid_disabled(calls, monkeypatch):
    """混合检索关闭时不重建 BM25：稀疏索引根本不会被用到。"""
    monkeypatch.setattr(crawl_service.settings, "RAG_AUTO_SYNC_AFTER_CRAWL", True, raising=False)
    monkeypatch.setattr(crawl_service.settings, "HYBRID_SEARCH_ENABLED", False, raising=False)

    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)

    assert calls == [("dense", True)]


def test_dense_failure_does_not_raise_nor_block_bm25(calls, enabled, monkeypatch):
    """
    向量库炸了不能把任务判成失败，也不能顺手跳过 BM25。

    两套索引互相独立：向量服务挂了，BM25 可能还是好的，稠密路废掉时
    稀疏路是唯一能用的召回通道。
    """

    def boom(db, incremental=False):
        raise RuntimeError("bge down")

    monkeypatch.setattr(rag_mod, "sync_jobs_to_chroma", boom)

    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)  # 不能抛

    assert calls == [("bm25", None)], "向量失败后 BM25 仍应尝试重建"


def test_bm25_failure_does_not_raise(calls, enabled, monkeypatch):
    """BM25 重建失败同样只告警，且不应影响已经完成的向量同步。"""

    def boom(db):
        raise RuntimeError("pickle 坏了")

    monkeypatch.setattr(sr_mod, "build_bm25_index_from_db", boom)

    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)  # 不能抛

    assert calls == [("dense", True)]


def test_both_fail_does_not_raise(calls, enabled, monkeypatch):
    """两个都失败也必须静默返回——采集结果已经落库了。"""
    monkeypatch.setattr(
        rag_mod, "sync_jobs_to_chroma",
        lambda db, incremental=False: (_ for _ in ()).throw(RuntimeError("down")),
    )
    monkeypatch.setattr(
        sr_mod, "build_bm25_index_from_db",
        lambda db: (_ for _ in ()).throw(RuntimeError("down")),
    )

    crawl_service._sync_rag_index_after_crawl(None, 1, cancelled=False)  # 不能抛
