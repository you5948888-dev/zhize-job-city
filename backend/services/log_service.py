# -*- coding: utf-8 -*-
"""
日志服务：写入数据库 + 提供查询
"""
import json
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.orm import Session

from core.config import settings
from core.exceptions import ExceptionFactory
from core.logger import get_logger
from core.redact import redact_dict, redact_text
from core.trace import current_trace_id
from models.log import LogEntry

logger = get_logger("log_service")


OP_TYPE_MAP = {
    # 用户管理是管理员操作里风险最高的一类（改权限/重置密码/删号），
    # 单列类型才能在日志页按操作筛出来，而不是混在 login 里
    "auth": {"login", "logout", "register", "user_role", "user_reset_password", "user_delete"},
    "chat": {"chat", "create_conv", "delete_conv", "rag_sync"},
    "jobs": {"job_list", "job_detail", "job_export"},
    "crawl": {"crawl_start", "crawl_cancel", "crawl_status"},
    "upload": {"upload_file", "upload_image"},
    # alert = ERROR 聚合后落库的告警（见 core/alerting.py），归入 system 便于按模块筛
    "system": {"system_other", "alert"},
    # 调试面板查日志本身也是被审计动作（中间件推断为 log_query）
    "log": {"log_query"},
}


def _module_of(op_type: str) -> str:
    for mod, ops in OP_TYPE_MAP.items():
        if op_type in ops:
            return mod
    return "other"


def add_log(
    db: Session,
    operation_type: str,
    *,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    message: Optional[str] = None,
    level: str = "info",
    request_method: Optional[str] = None,
    request_path: Optional[str] = None,
    request_params: Optional[dict] = None,
    status_code: Optional[int] = None,
    duration_ms: int = 0,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    error_detail: Optional[str] = None,
    trace_id: Optional[str] = None,
):
    """
    写一条操作日志到数据库（同时写文件日志）。

    `trace_id` 不传就取当前上下文里的那个 —— 和文件日志、错误响应是同一个值，
    排查时用它一次捞出「响应 + 日志行 + 审计行」。
    """
    module = _module_of(operation_type)
    # 统一落库前脱敏：调用方（路由审计、告警聚合、中间件）各写各的 message 时
    # 很容易漏做 redact，尤其 ERROR 原文来自异常文本。放在 add_log 这个唯一出口最稳。
    safe_message = redact_text(message, max_len=1000) if message is not None else None
    safe_error_detail = redact_text(error_detail or "", max_len=1000)
    params_json = None
    if request_params is not None:
        safe_params = (
            redact_dict(request_params)
            if isinstance(request_params, dict)
            else redact_text(request_params, max_len=1000)
        )
        try:
            params_json = json.dumps(safe_params, ensure_ascii=False)[:1000]
        except Exception:
            params_json = str(safe_params)[:1000]

    entry = LogEntry(
        user_id=user_id,
        username=username,
        operation_type=operation_type,
        module=module,
        level=level,
        message=safe_message,
        request_method=request_method,
        request_path=request_path,
        request_params=params_json,
        status_code=status_code,
        duration_ms=int(duration_ms or 0),
        ip_address=ip_address,
        user_agent=(user_agent or "")[:500],
        error_detail=safe_error_detail,
        trace_id=(trace_id or current_trace_id())[:32],
    )
    # 只在开启时写 DB
    if settings.LOG_DB_ENABLED:
        try:
            db.add(entry)
            db.commit()
        except Exception as e:
            logger.error(f"写日志到DB失败: {e}")
            db.rollback()

    # 同步到文件 logger
    log_fn = {
        "info": logger.info,
        "warn": logger.warning,
        "error": logger.error,
        "debug": logger.debug,
    }.get(level.lower(), logger.info)

    parts = []
    if user_id:
        parts.append(f"user={user_id}")
    if operation_type:
        parts.append(f"op={operation_type}")
    if request_path:
        parts.append(f"{request_method or ''} {request_path}")
    if status_code:
        parts.append(f"status={status_code}")
    if duration_ms:
        parts.append(f"{duration_ms}ms")
    if safe_message:
        parts.append(safe_message)
    log_fn(" | ".join([str(p) for p in parts if p not in (None, "")]))
    return entry


def _parse_log_date(value: str, label: str) -> datetime:
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ExceptionFactory.bad_request(f"{label}日期格式无效，应为 YYYY-MM-DD")


def query_logs(
    db: Session,
    *,
    operation_type: Optional[str] = None,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    module: Optional[str] = None,
    level: Optional[str] = None,
    trace_id: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[int, list[dict]]:
    """
    分页查询操作日志。
    支持按操作类型/用户/模块/级别/trace_id/日期范围筛选，返回 (total, items)。

    `trace_id` 是首选检索键：用户报一个 id，就能把这次请求的审计行全部捞出来；
    没有它时只能按「时间点 ± 几分钟」猜。
    """
    q = db.query(LogEntry)
    if trace_id:
        # 支持前缀匹配：用户可能只截到了 id 的前几位
        q = q.filter(LogEntry.trace_id.like(f"{trace_id.strip()}%"))
    if operation_type:
        q = q.filter(LogEntry.operation_type == operation_type)
    if user_id:
        q = q.filter(LogEntry.user_id == user_id)
    if username:
        q = q.filter(LogEntry.username.like(f"%{username}%"))
    if module:
        q = q.filter(LogEntry.module == module)
    if level:
        q = q.filter(LogEntry.level == level)
    start_dt = _parse_log_date(start_date, "开始") if start_date else None
    end_dt = _parse_log_date(end_date, "结束") if end_date else None
    if start_dt and end_dt and end_dt < start_dt:
        raise ExceptionFactory.bad_request("结束日期不能早于开始日期")
    if start_dt:
        q = q.filter(LogEntry.created_at >= start_dt)
    if end_dt:
        # 取到当天最后一微秒，否则 23:59:59.xxx 的日志会被漏掉
        end_dt = end_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        q = q.filter(LogEntry.created_at <= end_dt)

    total = q.count()
    items = (
        q.order_by(LogEntry.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return total, [it.to_dict() for it in items]


def delete_logs_before(db: Session, days: int) -> int:
    """
    删除 N 天前的日志（按 created_at 比较）。
    返回删除的条数。
    """
    if days < 0:
        return 0
    cutoff = datetime.now() - timedelta(days=days)
    deleted = db.query(LogEntry).filter(LogEntry.created_at < cutoff).delete(
        synchronize_session=False
    )
    db.commit()
    return deleted


def delete_logs_by_retention(
    db: Session,
    request_days: Optional[int] = None,
    other_days: Optional[int] = None,
) -> dict:
    """按类型分别清理：请求流水留得短，审计类留得久。

    为什么不能一刀切：`request` 一周就几十万行、价值只有排障那几天；
    而 `user_role` / `user_delete` 这类审计行必须留过年限（等保 6 个月）。
    用同一个天数要么库爆，要么合规缺口。
    """
    request_days = settings.LOG_RETENTION_REQUEST_DAYS if request_days is None else request_days
    other_days = settings.LOG_RETENTION_OTHER_DAYS if other_days is None else other_days

    now = datetime.now()
    stats = {}
    if request_days >= 0:
        stats["request"] = (
            db.query(LogEntry)
            .filter(
                LogEntry.operation_type == "request",
                LogEntry.created_at < now - timedelta(days=request_days),
            )
            .delete(synchronize_session=False)
        )
    if other_days >= 0:
        # operation_type 非空，所以 != 能覆盖全部全审计类
        stats["other"] = (
            db.query(LogEntry)
            .filter(
                LogEntry.operation_type != "request",
                LogEntry.created_at < now - timedelta(days=other_days),
            )
            .delete(synchronize_session=False)
        )
    db.commit()
    return stats


def alert_summary(db: Session, hours: int = 24, limit: int = 20) -> dict:
    """最近 N 小时的告警概览：总数 + 最近几条。

    给「没人主动看日志」这个问题一个可见入口：管理员进系统就能看到「近 24h 有 N 条告警」，
    点进去按 `operation_type=alert` 筛选即可。
    """
    hours = max(int(hours or 24), 1)
    since = datetime.now() - timedelta(hours=hours)
    q = (
        db.query(LogEntry)
        .filter(LogEntry.operation_type == "alert", LogEntry.created_at >= since)
    )
    total = q.count()
    recent = q.order_by(LogEntry.created_at.desc()).limit(max(int(limit), 1)).all()
    return {
        "hours": hours,
        "count": total,
        "items": [it.to_dict() for it in recent],
    }
