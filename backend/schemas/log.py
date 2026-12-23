# -*- coding: utf-8 -*-
"""
日志相关 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class LogQueryRequest(BaseModel):
    operation_type: Optional[str] = None
    user_id: Optional[int] = None
    username: Optional[str] = None
    module: Optional[str] = None
    level: Optional[str] = None
    start_date: Optional[str] = None  # YYYY-MM-DD
    end_date: Optional[str] = None    # YYYY-MM-DD
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class LogEntryResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    username: Optional[str] = None
    operation_type: str
    module: Optional[str] = None
    level: str
    message: Optional[str] = None
    request_method: Optional[str] = None
    request_path: Optional[str] = None
    status_code: Optional[int] = None
    duration_ms: int = 0
    ip_address: Optional[str] = None
    created_at: str


class LogListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[dict]
