# -*- coding: utf-8 -*-
"""
日志查询接口
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import Optional

from core.deps import get_db, get_admin_user
from core.exceptions import BadRequestException
from models.user import User
from models.log import LogEntry
from services import log_service

router = APIRouter(prefix="/api/logs", tags=["日志查询"])


@router.get("")
def list_logs(
    operation_type: Optional[str] = Query(default=None),
    user_id: Optional[int] = Query(default=None),
    username: Optional[str] = Query(default=None),
    module: Optional[str] = Query(default=None),
    level: Optional[str] = Query(default=None),
    trace_id: Optional[str] = Query(default=None, description="链路 ID（支持前缀匹配）"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """
    查询操作日志（仅管理员）
    支持按 operation_type / user_id / username / module / level / trace_id / 日期范围 过滤 + 分页
    """
    total, items = log_service.query_logs(
        db,
        operation_type=operation_type,
        user_id=user_id,
        username=username,
        module=module,
        level=level,
        trace_id=trace_id,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
    }


@router.get("/alerts/summary")
def alert_summary(
    hours: int = Query(default=24, ge=1, le=24 * 30),
    limit: int = Query(default=20, ge=1, le=100),
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """最近 N 小时的 ERROR 告警概览（仅管理员）。

    ERROR 一直在写文件，但没人会主动去翻 —— 这个接口是「进系统就能看见」的入口，
    告警本身由 `core/alerting.py` 按窗口聚合成 `operation_type='alert'` 的行。
    """
    return log_service.alert_summary(db, hours=hours, limit=limit)


@router.delete("")
def clear_logs(
    days: int = Query(default=30, ge=0, le=3650, description="删除 N 天前的日志，0 表示清空全部"),
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """
    清理旧日志（仅管理员）。
    默认删除 30 天前的日志；days=0 表示清空全部。
    """
    if days == 0:
        # 清空全部
        deleted = db.query(LogEntry).delete(synchronize_session=False)
    else:
        deleted = log_service.delete_logs_before(db, days)
    db.commit()
    log_service.add_log(
        db,
        operation_type="system_other",
        user_id=admin.id,
        username=admin.username,
        message=f"清理日志：删除 {days} 天前日志 {deleted} 条",
        level="warn",
    )
    return {"message": "日志清理成功", "deleted_count": deleted, "days": days}
