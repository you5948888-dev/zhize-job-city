# -*- coding: utf-8 -*-
"""RAG 向量化与状态接口的守卫测试。

覆盖两类会静默出错的点：
  1. `rag_service.embed_texts` 对 Embedding 服务响应的可靠性：
     少返回/多返回、缺 embedding、重复或越界 index 时，调用方按位置把
     id / 文档 / 向量一一对应写入 Chroma —— 静默接受会让文档与向量错位，
     或让 Chroma 在写入中途报错而前面的批次已落库。
  2. `get_chroma_stats` 的异常响应只给通用文案：
     `/api/chat/rag/stats` 普通登录用户即可访问，原始异常会带出持久化目录等本机路径。
"""
import pytest

from services.rag import rag_service


class _Resp:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


def _patch_embed(monkeypatch, responder):
    monkeypatch.setattr(rag_service.settings, "BGE_API_BASE_URL", "http://bge.test/v1")
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        return _Resp(responder(json))

    monkeypatch.setattr(rag_service.httpx, "post", fake_post)
    return calls


def _row(index, value=0.1, dim=2):
    return {"index": index, "embedding": [value] * dim}


def test_embed_texts_restores_order_by_index(monkeypatch):
    """服务端乱序返回时必须按 index 还原，向量位置对应输入顺序。"""
    _patch_embed(monkeypatch, lambda req: {
        "data": [_row(1, 0.2), _row(0, 0.1)],
    })

    assert rag_service.embed_texts(["a", "b"]) == [[0.1, 0.1], [0.2, 0.2]]


def test_embed_texts_accepts_rows_without_index_in_input_order(monkeypatch):
    """服务端不返回 index 时保持原始顺序，不能误判成重复 index。"""
    _patch_embed(monkeypatch, lambda req: {
        "data": [{"embedding": [0.1]}, {"embedding": [0.2]}],
    })

    assert rag_service.embed_texts(["a", "b"]) == [[0.1], [0.2]]


def test_embed_texts_empty_input_skips_http(monkeypatch):
    calls = _patch_embed(monkeypatch, lambda req: {"data": []})

    assert rag_service.embed_texts([]) == []
    assert calls == []


@pytest.mark.parametrize("rows", [
    [_row(0)],                    # 2 条输入只回 1 条（少返回）
    [_row(0), _row(1), _row(2)],  # 多返回
])
def test_embed_texts_rejects_count_mismatch(monkeypatch, rows):
    """返回条数与输入不一致必须立即失败，不能只返回半份向量继续写入。"""
    _patch_embed(monkeypatch, lambda req: {"data": rows})

    with pytest.raises(RuntimeError, match="不一致"):
        rag_service.embed_texts(["a", "b"])


@pytest.mark.parametrize("body", [
    {"error": "upstream"},                       # 缺 data
    {"data": "oops"},                            # data 非列表
    {"data": [{"index": 0}]},                    # 缺 embedding
    {"data": [{"index": 0, "embedding": []}]},   # embedding 为空
    {"data": [{"index": 0, "embedding": [float("nan")]}]},
    {"data": [{"index": 0, "embedding": [True]}]},
    {"data": [{"index": 0, "embedding": ["x"]}]},
    {"data": ["bad"]},                           # 项非对象
    {"data": [{"index": True, "embedding": [0.1]}]},
], ids=[
    "missing-data", "data-not-list", "missing-embedding", "empty-embedding",
    "nan-value", "bool-value", "string-value", "item-not-dict", "bool-index",
])
def test_embed_texts_rejects_malformed_rows(monkeypatch, body):
    """畸形响应必须抛可读异常，而不是 AttributeError/KeyError 或把脏值当向量。"""
    _patch_embed(monkeypatch, lambda req: body)

    with pytest.raises(RuntimeError, match="Embedding 服务返回"):
        rag_service.embed_texts(["a"])


@pytest.mark.parametrize("rows", [
    [_row(0, 0.1), _row(0, 0.2)],   # index 重复
    [_row(0, 0.1), _row(2, 0.2)],   # index 越界
], ids=["duplicate-index", "out-of-range-index"])
def test_embed_texts_rejects_bad_indices(monkeypatch, rows):
    _patch_embed(monkeypatch, lambda req: {"data": rows})

    with pytest.raises(RuntimeError, match="index"):
        rag_service.embed_texts(["a", "b"])


def test_chroma_stats_error_message_does_not_leak_exception_detail(monkeypatch):
    """状态接口失败时只能返回通用文案，路径等异常原文只进服务端日志。"""
    secret_path = r"E:\secret\chroma_data\jobs"
    warnings = []

    def boom():
        raise RuntimeError(f"open {secret_path} failed: permission denied")

    monkeypatch.setattr(rag_service, "_get_collection", boom)
    monkeypatch.setattr(
        rag_service.logger, "warning",
        lambda *args, **kwargs: warnings.append(args[0]),
    )

    stats = rag_service.get_chroma_stats()

    assert stats["status"] == "error"
    assert stats["count"] == 0
    assert stats["reranker_enabled"] is False
    assert "secret" not in stats["message"]
    assert "failed" not in stats["message"]
    assert stats["message"], "失败时仍需给前端可展示的通用提示"
    assert any("secret" in str(msg) for msg in warnings), "原始异常必须留在服务端日志"
