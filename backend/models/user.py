# -*- coding: utf-8 -*-
"""
用户表
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.orm import relationship
from database.session import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(128), nullable=False)
    role = Column(String(20), default="user", comment="角色: user/admin")
    created_at = Column(DateTime, default=datetime.now)
    
    # 关系
    resumes = relationship("Resume", back_populates="user", lazy="dynamic")
    profile = relationship("UserProfile", back_populates="user", uselist=False)
