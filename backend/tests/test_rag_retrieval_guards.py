# -*- coding: utf-8 -*-
"""RAG 检索基础设施守卫（第 83 轮，gap-list #160/#161/#162）。

- #160 BM25 索引非原子保存：直接 open(path,"wb") 先截断旧文件，写入中途失败
  会让已有索引变成半截 pickle，稀疏召回静默变 0 条；
- #161 `top_k` 负数在切片 `[:top_k]` 变成「除最后 N 条全返回」：BM25 / 混合检索 /
  `_apply_rerank` 全部漏掉下界；
- #162 精排返回畸形 `results`（非 dict 项 / 非法 index / 非数字分数）在请求 try 之外
  抛 AttributeError/ValueError，把本应降级的精排变成问答链路故障点。
"""
import pytest

from core.config import settings
from services.rag import hybrid_retriever, rag_service, sparse_retriever


def test_bm25_save_is_atomic_and_keeps_existing_index(tmp_path, monkeypatch):
    r = sparse_retriever.BM25Retriever()
    r.build_index([
        ("1", "python backend engineer"),
        ("2", "java frontend engineer"),
        ("3", "python data engineer"),
    ])
    path = tmp_path / "bm25_index.pkl"
    r.save_index(path)
    original = path.read_bytes()

    def boom(obj, f, *args, **kwargs):
        f.write(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(sparse_retriever.pickle, "dump", boom)
    with pytest.raises(OSError):
        r.save_index(path)
    monkeypatch.undo()

    # 旧索引必须原样可读，且临时文件清理干净
    assert path.read_bytes() == original
    assert [p for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []
    fresh = sparse_retriever.BM25Retriever()
    assert fresh.load_index(path) is True
    assert fresh.search("python", top_k=5)


def test_non_positive_top_k_returns_empty_everywhere(monkeypatch):
    r = sparse_retriever.BM25Retriever()
    r.build_index([
        ("1", "python backend engineer"),
        ("2", "java frontend engineer"),
        ("3", "python data engineer"),
        ("4", "go backend engineer"),
    ])
    assert r.search("python", top_k=-1) == []
    assert r.search("python", top_k=0) == []
    assert rag_service.search_relevant_jobs_dense("q", top_k=0) == []

    monkeypatch.setattr(
        rag_service,
        "search_relevant_jobs_dense",
        lambda q, top_k=20: [(1, 0.1), (2, 0.2), (3, 0.3)],
    )
    monkeypatch.setattr(
        sparse_retriever,
        "search_bm25",
        lambda q, top_k=20: [("2", 1.0), ("3", 0.9)],
    )
    assert hybrid_retriever.hybrid_search("q", top_k=-1) == []
    assert hybrid_retriever.hybrid_search_simple("q", top_k=0) == []

    monkeypatch.setattr(settings, "RERANK_ENABLED", False, raising=False)
    assert rag_service._apply_rerank("q", [1, 2, 3], ["a", "b", "c"], -1) == []
    assert rag_service._apply_rerank("q", [1, 2, 3], ["a", "b", "c"], 0) == []
    assert rag_service.search_relevant_jobs("q", top_k=-1) == []


def test_rerank_malformed_rows_degrades_to_none(monkeypatch):
    class _Resp:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    monkeypatch.setattr(settings, "BGE_API_BASE_URL", "http://bge.test/v1", raising=False)

    bad_payloads = [
        {"results": [{"index": 0, "relevance_score": 0.9}, "bad"]},
        {"results": {"0": {"index": 0, "relevance_score": 0.9}}},
        {"results": [
            {"index": 0, "relevance_score": 0.9},
            {"index": 0, "relevance_score": 0.1},
        ]},
        {"results": [
            {"index": 0, "relevance_score": "abc"},
            {"index": 1, "relevance_score": 0.1},
        ]},
        {"results": [
            {"index": 0, "relevance_score": float("nan")},
            {"index": 1, "relevance_score": 0.1},
        ]},
        {"results": [
            {"index": 0, "relevance_score": 0.9},
            {"index": 5, "relevance_score": 0.1},
        ]},
    ]
    for payload in bad_payloads:
        monkeypatch.setattr(
            rag_service.httpx, "post", lambda *a, _p=payload, **k: _Resp(_p)
        )
        assert rag_service.rerank_documents("q", ["a", "b"]) is None, payload
