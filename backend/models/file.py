# -*- coding: utf-8 -*-
"""
上传文件表
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, BigInteger
from database.session import Base


class UploadedFile(Base):
    """上传的文件/图片"""
    __tablename__ = "uploaded_files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    original_name = Column(String(255), nullable=False, comment="原始文件名")
    stored_name = Column(String(255), nullable=False, comment="存储文件名(UUID)")
    file_path = Column(String(500), nullable=False, comment="相对存储路径")
    file_url = Column(String(500), nullable=False, comment="访问URL")
    mime_type = Column(String(100), nullable=True, comment="MIME类型")
    file_size = Column(BigInteger, default=0, comment="文件大小(字节)")
    file_type = Column(String(20), default="image", comment="image/document/other")
    created_at = Column(DateTime, default=datetime.now)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "original_name": self.original_name,
            "stored_name": self.stored_name,
            "file_url": self.file_url,
            "mime_type": self.mime_type,
            "file_size": self.file_size,
            "file_type": self.file_type,
            "created_at": str(self.created_at) if self.created_at else None,
        }
