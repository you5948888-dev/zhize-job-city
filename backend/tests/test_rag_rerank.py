# -*- coding: utf-8 -*-
"""RAG 精排（rerank）的守卫测试。

背景：rerank 曾长期是**死代码** —— `HYBRID_SEARCH_ENABLED=True` 时混合检索成功就
直接 return，后面的精排永远走不到，而 docstring 一直写着「两阶段检索」。
现在改走 BGE 服务的 /v1/rerank 端点，并接在两条召回路径之后。

这组用例锁三件事：开关有效、失败降级、分数与候选对齐。
"""
from pathlib import Path

import pytest

from core.config import settings
from services.rag import rag_service
from services.rag import sparse_retriever


@pytest.fixture
def rerank_on(monkeypatch):
    monkeypatch.setattr(settings, "RERANK_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "BGE_API_BASE_URL", "http://bge.test/v1", raising=False)


def test_apply_rerank_disabled_keeps_recall_order(monkeypatch):
    monkeypatch.setattr(settings, "RERANK_ENABLED", False, raising=False)
    assert rag_service._apply_rerank("q", [1, 2, 3], ["a", "b", "c"], 2) == [1, 2]


def test_sparse_retriever_does_not_claim_third_party_bm25():
    """
    BM25 由本模块自实现，不该声称依赖第三方库。

    守卫的是「文档说有、代码其实没有」这类账目缺陷：模块头曾写「依赖 rank_bm25」，
    而全文没有对应 import —— 别人照着装一个用不上的包，还会误以为索引逻辑来自外部库。
    """
    src = Path(sparse_retriever.__file__).read_text(encoding="utf-8")

    assert "import rank_bm25" not in src
    assert "from rank_bm25" not in src
    assert "pip install rank_bm25" not in src
    # 自实现的证据：类与核心公式都在本文件里
    assert "class BM25Retriever" in src
    assert "_compute_idf" in src


def test_apply_rerank_skips_when_no_room_to_reorder(rerank_on, monkeypatch):
    """候选数不超过 top_k 时没有重排余量，不该白花一次远程调用。"""
    called = []
    monkeypatch.setattr(rag_service, "rerank_documents", lambda q, d: called.append(1) or [0.1, 0.9])

    assert rag_service._apply_rerank("q", [1, 2], ["a", "b"], 2) == [1, 2]
    assert called == []


def test_apply_rerank_reorders_by_score(rerank_on, monkeypatch):
    monkeypatch.setattr(rag_service, "rerank_documents", lambda q, d: [0.2, 0.9, 0.5])

    assert rag_service._apply_rerank("q", [1, 2, 3], ["a", "b", "c"], 2) == [2, 3]


def test_apply_rerank_falls_back_on_document_mismatch(rerank_on, monkeypatch):
    """文档条数与候选对不上时不能猜，直接用召回顺序。"""
    monkeypatch.setattr(rag_service, "rerank_documents", lambda q, d: [0.9])

    assert rag_service._apply_rerank("q", [1, 2, 3], ["a", "b"], 2) == [1, 2]


def test_apply_rerank_falls_back_when_all_documents_blank(rerank_on, monkeypatch):
    monkeypatch.setattr(rag_service, "rerank_documents", lambda q, d: [0.9, 0.1, 0.5])

    assert rag_service._apply_rerank("q", [1, 2, 3], ["", "  ", ""], 2) == [1, 2]


def test_rerank_documents_returns_none_without_base_url(monkeypatch):
    monkeypatch.setattr(settings, "BGE_API_BASE_URL", "", raising=False)
    assert rag_service.rerank_documents("q", ["a"]) is None


def test_rerank_documents_returns_none_on_http_failure(rerank_on, monkeypatch):
    """精排是效果增强，调用失败必须降级而不是把问答链路打断。"""
    def boom(*args, **kwargs):
        raise RuntimeError("service down")

    monkeypatch.setattr(rag_service.httpx, "post", boom)

    assert rag_service.rerank_documents("q", ["a", "b"]) is None


def test_rerank_documents_returns_none_on_count_mismatch(rerank_on, monkeypatch):
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"index": 0, "relevance_score": 0.9}]}

    monkeypatch.setattr(rag_service.httpx, "post", lambda *a, **k: Resp())

    assert rag_service.rerank_documents("q", ["a", "b"]) is None


def test_rerank_documents_restores_server_order(rerank_on, monkeypatch):
    """服务端可能乱序返回，分数必须按 index 还原到候选顺序，否则排错人。"""
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [
                {"index": 1, "relevance_score": 0.1},
                {"index": 0, "relevance_score": 0.9},
            ]}

    monkeypatch.setattr(rag_service.httpx, "post", lambda *a, **k: Resp())

    assert rag_service.rerank_documents("q", ["a", "b"]) == [0.9, 0.1]


def test_health_does_not_load_model():
    """guard：健康检查不能触发模型加载，否则一次探活能把服务卡几十秒。"""
    import inspect

    src = inspect.getsource(rag_service.get_chroma_stats)
    assert "_load_reranker" not in src
    assert "RERANK_ENABLED" in src
