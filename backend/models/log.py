# -*- coding: utf-8 -*-
"""
操作日志表
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Index
from database.session import Base


class LogEntry(Base):
    """操作日志"""
    __tablename__ = "log_entries"
    __table_args__ = (
        Index("idx_log_user", "user_id"),
        Index("idx_log_type", "operation_type"),
        Index("idx_log_created", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    username = Column(String(50), nullable=True, comment="冗余用户名方便查询")
    operation_type = Column(String(50), nullable=False, index=True, comment="操作类型: login/logout/chat/create_conv/upload_file/crawl/rag_sync etc.")
    module = Column(String(50), nullable=True, comment="所属模块: auth/chat/jobs/crawl/upload/log")
    level = Column(String(10), default="info", comment="日志级别: info/warn/error")
    message = Column(Text, nullable=True, comment="日志描述")
    request_method = Column(String(10), nullable=True)
    request_path = Column(String(500), nullable=True)
    request_params = Column(Text, nullable=True, comment="请求参数摘要(JSON)")
    status_code = Column(Integer, nullable=True)
    duration_ms = Column(Integer, default=0, comment="耗时毫秒")
    # 与文件日志、错误响应里的 trace_id 同一个值：一个键把「审计行」和「日志行」串起来
    trace_id = Column(String(32), nullable=True, index=True, comment="链路追踪 ID")
    ip_address = Column(String(50), nullable=True)
    user_agent = Column(String(500), nullable=True)
    error_detail = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "username": self.username,
            "operation_type": self.operation_type,
            "module": self.module,
            "level": self.level,
            "message": self.message,
            "request_method": self.request_method,
            "request_path": self.request_path,
            "request_params": self.request_params,
            "status_code": self.status_code,
            "duration_ms": self.duration_ms,
            "trace_id": self.trace_id,
            "ip_address": self.ip_address,
            "user_agent": self.user_agent,
            "error_detail": self.error_detail,
            "created_at": str(self.created_at) if self.created_at else None,
        }
