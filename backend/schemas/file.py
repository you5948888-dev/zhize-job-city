# -*- coding: utf-8 -*-
"""
文件上传相关 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional


class FileUploadResponse(BaseModel):
    id: int
    original_name: str
    file_url: str
    file_size: int
    file_type: str
    mime_type: Optional[str] = None
    created_at: str


class ModelInfo(BaseModel):
    name: str
    label: str
    description: str
    supports_vision: bool = False
    type: str = "standard"  # standard / pro / vision


class ModelListResponse(BaseModel):
    models: list
