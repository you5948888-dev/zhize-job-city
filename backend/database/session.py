# -*- coding: utf-8 -*-
"""
数据库连接 - SQLAlchemy 2.0
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from core.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    pool_size=10,
    max_overflow=20,
    pool_recycle=3600,
    # echo=True 会把每条 SQL 都打到控制台，日志非常杂乱。
    # 需要调试 SQL 时在 .env 里设 SQL_ECHO=true，或临时改成 echo=True。
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类"""
    pass
