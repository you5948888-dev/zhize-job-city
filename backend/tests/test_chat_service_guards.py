# -*- coding: utf-8 -*-
"""聊天服务主链路守卫（第 85 轮）。

覆盖三类静默/高影响缺口：
  1. RAG 检索异常（BGE/Chroma 不可用）不能让整条对话 500，
     应降级为无 RAG 上下文继续回答；
  2. 推荐问题读取历史按 created_at 排序，同一秒的 user/assistant 会乱序，
     导致追问基于「助手回答在前、用户问题在后」的错乱上下文生成；
  3. 请求指定未开通（available=False）的模型时不能采用，应回落到会话模型/默认。
"""
import inspect
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401  建表时保证外键引用的表齐全
from core.config import settings
from database.session import Base
from models.conversation import Conversation, Message
from models.user import User
from services import chat_service


# ==================== 1. RAG 检索失败降级 ====================

class _EmptyDB:
    """没有历史消息、可回滚的会话替身。"""

    def __init__(self):
        self.rollbacks = 0

    def rollback(self):
        self.rollbacks += 1

    def query(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def all(self):
        return []


def test_build_rag_context_degrades_when_search_fails(monkeypatch):
    """检索层抛异常时必须返回空上下文并记录告警，不能冒泡把对话打成 500。"""
    warnings = []

    def boom(*args, **kwargs):
        raise RuntimeError("BGE down")

    monkeypatch.setattr(chat_service, "search_relevant_jobs", boom)
    monkeypatch.setattr(
        chat_service.logger, "warning",
        lambda *args, **kwargs: warnings.append(args[0]),
    )
    db = _EmptyDB()

    context, jobs = chat_service.build_rag_context(db, "北京有哪些AI岗位")

    assert context == "" and jobs == []
    assert db.rollbacks == 1, "检索异常后的 Session 需要回滚复位"
    assert any("降级" in str(w) for w in warnings)


def test_build_messages_falls_back_to_no_rag_prompt(monkeypatch):
    """检索失败时 build_messages 仍要产出可发送的消息，并使用无 RAG 系统提示。"""
    def boom(*args, **kwargs):
        raise RuntimeError("chroma down")

    monkeypatch.setattr(chat_service, "search_relevant_jobs", boom)

    messages, _model, has_image, jobs = chat_service.build_messages(
        _EmptyDB(), 1, "北京有哪些AI岗位"
    )

    assert has_image is False
    assert jobs == []
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == settings.get_prompt("no_rag")
    assert messages[-1] == {"role": "user", "content": "北京有哪些AI岗位"}


# ==================== 2. 推荐问题历史顺序 ====================

def test_recommendations_history_keeps_same_second_order(monkeypatch):
    """同一秒写入的 user / assistant 必须保持先问后答顺序，不能被排反。"""
    chat_service.clear_recommendation_cache()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(User(id=1, username="u", password_hash="x", role="user"))
    db.add(Conversation(id=1, user_id=1, title="t"))
    db.commit()
    ts = datetime(2026, 12, 21, 10, 0, 0)
    db.add(Message(conversation_id=1, role="user", content="USER-Q", created_at=ts))
    db.add(Message(conversation_id=1, role="assistant", content="ASSISTANT-A", created_at=ts))
    db.commit()

    captured = {}

    def fake_llm(messages, model_name=None):
        captured["messages"] = messages
        return "问题一\n问题二\n问题三"

    monkeypatch.setattr(chat_service, "call_llm", fake_llm)
    try:
        questions = chat_service.get_recommendations(db, 1)
    finally:
        chat_service.clear_recommendation_cache()

    assert questions == ["问题一", "问题二", "问题三"]
    prompt = captured["messages"][1]["content"]
    assert prompt.index("USER-Q") < prompt.index("ASSISTANT-A"), (
        f"历史顺序错乱（助手排到了用户前面）: {prompt!r}"
    )


def test_recommendations_query_orders_by_id_not_created_at():
    """守卫：历史排序必须沿用按 id 的稳定口径，不能退回 created_at。"""
    src = inspect.getsource(chat_service.get_recommendations)

    assert "order_by(Message.id.desc())" in src
    assert "Message.created_at.desc()" not in src


# ==================== 3. 未开通模型不能由请求强行指定 ====================

def test_unavailable_requested_model_falls_back(monkeypatch):
    monkeypatch.setattr(settings, "AVAILABLE_MODELS", [
        {"name": "ok-a", "platform": "mimo", "available": True},
        {"name": "off-b", "platform": "mimo", "available": False},
    ])
    monkeypatch.setattr(settings, "DEFAULT_MODEL", "ok-a")

    conv_ok = Conversation(id=1, user_id=1, model_name="ok-a")
    assert chat_service.pick_effective_model(conv_ok, "off-b", None) == "ok-a"

    conv_off = Conversation(id=1, user_id=1, model_name="off-b")
    assert chat_service.pick_effective_model(conv_off, "off-b", None) == "ok-a"


def test_available_requested_model_is_respected(monkeypatch):
    """正常可用模型的指定行为不能被削弱：请求模型优先于会话模型。"""
    monkeypatch.setattr(settings, "AVAILABLE_MODELS", [
        {"name": "ok-a", "platform": "mimo", "available": True},
        {"name": "ok-b", "platform": "mimo", "available": True},
    ])
    monkeypatch.setattr(settings, "DEFAULT_MODEL", "ok-a")
    conv = Conversation(id=1, user_id=1, model_name="ok-a")

    assert chat_service.pick_effective_model(conv, "ok-b", None) == "ok-b"
