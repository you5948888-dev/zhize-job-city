# -*- coding: utf-8 -*-
"""用量与匹配历史的只读查询（差距 #11）。

背景：`token_usages` 只在 `chat.py` 落库、`match_results` 只在匹配时 `db.add`，
两张表**只写不读**——能力建好了却没有入口，等于没建。本模块补读侧。

两个刻意的取舍：

1. **不返回金额**。`TokenUsage.estimated_cost` 字段存在但从未赋值（永远 0）。
   要出成本就得配一张「元/百万 token」单价表，而单价随厂商随版本变，
   硬编码单价就是假精度 —— 与项目「不折算五险一金」同一条口径：
   宁可只给 token 数，也不给一个看起来精确的错数。
2. **token 数是估算值**。`chat.py` 按「中文约 1.5 字符/token」估算，不是厂商
   计费口径。响应里必须带 `token_note`，否则前端会把它当账单展示。
"""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.job import Job
from models.resume import MatchResult, Resume
from models.token_usage import TokenUsage

# 前端/报告里随数据一起展示的口径声明
TOKEN_NOTE = "token 数按字符数估算（中文约 1.5 字符/token），非厂商计费口径；未计费用"


def usage_summary(db: Session, user_id: Optional[int] = None, days: int = 30) -> dict:
    """
    Token 用量汇总：总量 + 按模型 + 按天 + 按调用类型。

    `user_id=None` 表示全站（仅管理员入口会这么传）；普通用户入口强制带自己的 id。
    """
    since = datetime.now() - timedelta(days=days)
    base_filters = [TokenUsage.created_at >= since]
    if user_id is not None:
        base_filters.append(TokenUsage.user_id == user_id)

    total_row = (
        db.query(
            func.count(TokenUsage.id),
            func.coalesce(func.sum(TokenUsage.prompt_tokens), 0),
            func.coalesce(func.sum(TokenUsage.completion_tokens), 0),
            func.coalesce(func.sum(TokenUsage.total_tokens), 0),
            func.coalesce(func.avg(TokenUsage.duration_ms), 0),
        )
        .filter(*base_filters)
        .one()
    )

    by_model = [
        {
            "model": model or "unknown",
            "requests": int(requests or 0),
            "total_tokens": int(tokens or 0),
            "avg_duration_ms": int(avg_dur or 0),
        }
        for model, requests, tokens, avg_dur in (
            db.query(
                TokenUsage.model_name,
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.total_tokens), 0),
                func.coalesce(func.avg(TokenUsage.duration_ms), 0),
            )
            .filter(*base_filters)
            .group_by(TokenUsage.model_name)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
            .all()
        )
    ]

    # 按天：MySQL 与 SQLite 都支持 DATE()，不用前端再折算时区
    by_day = [
        {
            "date": str(day),
            "requests": int(requests or 0),
            "total_tokens": int(tokens or 0),
        }
        for day, requests, tokens in (
            db.query(
                func.date(TokenUsage.created_at),
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.total_tokens), 0),
            )
            .filter(*base_filters)
            .group_by(func.date(TokenUsage.created_at))
            .order_by(func.date(TokenUsage.created_at))
            .all()
        )
    ]

    by_call_type = [
        {
            "call_type": call_type or "unknown",
            "requests": int(requests or 0),
            "total_tokens": int(tokens or 0),
        }
        for call_type, requests, tokens in (
            db.query(
                TokenUsage.call_type,
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.total_tokens), 0),
            )
            .filter(*base_filters)
            .group_by(TokenUsage.call_type)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
            .all()
        )
    ]

    return {
        "days": days,
        "since": since.strftime("%Y-%m-%d %H:%M:%S"),
        "scope": "all" if user_id is None else "self",
        "total": {
            "requests": int(total_row[0] or 0),
            "prompt_tokens": int(total_row[1] or 0),
            "completion_tokens": int(total_row[2] or 0),
            "total_tokens": int(total_row[3] or 0),
            "avg_duration_ms": int(total_row[4] or 0),
        },
        "by_model": by_model,
        "by_day": by_day,
        "by_call_type": by_call_type,
        "token_note": TOKEN_NOTE,
    }


def match_history(db: Session, user_id: int, limit: int = 20) -> list:
    """
    最近的匹配记录（按「简历 × 岗位」去重，只留最新一次）。

    为什么要去重：`save_match_results` 历史上是无条件插入，同一份简历重新匹配
    会再写一批行。若直接按 id 倒序取 20 条，可能 20 条全是同一份简历同一批岗位，
    「历史」变成「最近一次」的重复。这里先按 (resume_id, job_id) 取最新，
    再按时间排序截断。
    """
    rows = (
        db.query(
            MatchResult.id,
            MatchResult.resume_id,
            MatchResult.job_id,
            MatchResult.total_score,
            MatchResult.created_at,
            Resume.filename,
            Job.job_title,
            Job.company,
            Job.city,
        )
        .outerjoin(Resume, Resume.id == MatchResult.resume_id)
        .outerjoin(Job, Job.id == MatchResult.job_id)
        .filter(MatchResult.user_id == user_id)
        .order_by(MatchResult.created_at.desc(), MatchResult.id.desc())
        .all()
    )

    seen = set()
    history = []
    for row in rows:
        key = (row.resume_id, row.job_id)
        if key in seen:
            continue
        seen.add(key)
        history.append({
            "id": row.id,
            "resume_id": row.resume_id,
            "resume_name": row.filename,
            "job_id": row.job_id,
            # 岗位可能已被批量删除：宁可显示 None，也不要显示空白行
            "job_title": row.job_title,
            "company": row.company,
            "city": row.city,
            "total_score": row.total_score,
            "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else None,
        })
        if len(history) >= limit:
            break

    return history
