# -*- coding: utf-8 -*-
"""
文件/图片上传接口
"""
from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_user
from models.user import User
from schemas.file import FileUploadResponse
from services import upload_service

router = APIRouter(prefix="/api/upload", tags=["文件上传"])


@router.post("/image")
async def upload_image(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    上传图片（jpg / jpeg / png / gif / webp，最大 10MB）
    返回 { id, file_url, ... }
    """
    rec = await upload_service.save_uploaded_file(db, user.id, file, force_type="image")
    return {
        "id": rec.id,
        "original_name": rec.original_name,
        "file_url": rec.file_url,
        "file_size": rec.file_size,
        "file_type": rec.file_type,
        "mime_type": rec.mime_type,
        "created_at": str(rec.created_at),
    }


@router.post("/file")
async def upload_file(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    上传普通文件（最大 50MB）
    """
    rec = await upload_service.save_uploaded_file(db, user.id, file)
    return {
        "id": rec.id,
        "original_name": rec.original_name,
        "file_url": rec.file_url,
        "file_size": rec.file_size,
        "file_type": rec.file_type,
        "mime_type": rec.mime_type,
        "created_at": str(rec.created_at),
    }
