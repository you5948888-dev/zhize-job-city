# -*- coding: utf-8 -*-
"""
Token 用量记录模型
记录每次 LLM 调用的 token 使用情况，便于成本分析。
参考 Vercel ai-chatbot 的 token usage 追踪设计。
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Text

from database.session import Base


class TokenUsage(Base):
    __tablename__ = "token_usages"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    message_id = Column(Integer, nullable=True)

    # 模型信息
    platform = Column(String(32), default="mimo")
    model_name = Column(String(64))

    # token 用量
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)

    # 估算成本（单位：元，预留扩展）
    estimated_cost = Column(Integer, default=0)

    # 调用耗时（毫秒）
    duration_ms = Column(Integer, default=0)

    # 调用类型：chat / recommendation / rag / other
    call_type = Column(String(32), default="chat")

    # 错误信息（调用失败时记录）
    error = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.now, index=True)
