# -*- coding: utf-8 -*-
"""
会话相关 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional, List


class ConversationCreate(BaseModel):
    title: str = Field(default="新会话", max_length=200)
    # 不传则由后端填 settings.DEFAULT_MODEL。这里**不能**写死 "mimo-v2.5"：
    # 默认模型是按「凭证是否就绪」动态选的，写死会导致没配 MiMo key 的环境
    # 新建会话默认选中一个用不了的模型
    model_name: Optional[str] = Field(default=None, description="不传则使用服务端默认模型")


class ConversationUpdate(BaseModel):
    title: Optional[str] = None
    model_name: Optional[str] = None


class ConversationResponse(BaseModel):
    id: int
    title: str
    model_name: str
    created_at: str
    updated_at: str


class MessageResponse(BaseModel):
    id: int
    role: str
    content: str
    image_id: Optional[int] = None
    image_url: Optional[str] = None
    model_name: Optional[str] = None
    # 该轮 RAG 引用的岗位列表（历史回放用）
    sources: Optional[list] = None
    created_at: str


class ChatRequest(BaseModel):
    content: str = Field(default="", description="用户消息")
    image_id: Optional[int] = Field(default=None, description="附带图片ID(来自上传接口返回)")
    model_name: Optional[str] = Field(default=None, description="指定模型名(覆盖会话默认)")
    agent_mode: bool = Field(default=False, description="v2.0 Agent 模式：通过 Function Calling 调用查岗位接口")


class RecommendResponse(BaseModel):
    questions: List[str]
