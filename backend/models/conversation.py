# -*- coding: utf-8 -*-
"""
会话 + 消息表 - 用于智能问答
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from database.session import Base


class Conversation(Base):
    """问答会话表"""
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), default="新会话")
    # 仅作兜底：正常路径由 api/routes/chat.py 写入 settings.DEFAULT_MODEL
    model_name = Column(String(100), default="mimo-v2.5")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan")


class Message(Base):
    """消息表"""
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False, comment="user/assistant/system")
    content = Column(Text, nullable=False)
    image_id = Column(Integer, ForeignKey("uploaded_files.id"), nullable=True, comment="关联图片ID")
    image_url = Column(String(500), nullable=True, comment="冗余图片URL方便前端展示")
    model_name = Column(String(100), nullable=True, comment="调用的模型名")
    # RAG 参考岗位快照（JSON 字符串）。
    # 只推 SSE 不落库的话，刷新页面/切换会话后"参考岗位"卡片会全部消失，
    # 用户无法回溯这条回答到底基于哪些岗位得出的。
    sources = Column(Text, nullable=True, comment="RAG 引用岗位 JSON")
    created_at = Column(DateTime, default=datetime.now)

    conversation = relationship("Conversation", back_populates="messages")
