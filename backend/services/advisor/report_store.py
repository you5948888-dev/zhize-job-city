# -*- coding: utf-8 -*-
"""研究报告落库：保存 / 列表 / 详情。

设计原则：**存库失败不能影响用户看到报告**。
一次研究已经花掉 3 分钟和十几次搜索，报告也生成好了，
这时候因为数据库抖动把整个请求判失败，是最不划算的失败方式。
所以 save_report 一律吞异常返回 None，由调用方决定要不要提示。

结构化字段单独存 JSON 而不是从 markdown 里正则抠：
报告正文是给人看的，对比表要能被再次渲染和复算，两者不能混为一谈。

多用户隔离：所有查询都带 user_id 条件，不能靠"前端只展示自己的"来保证。
"""
import json
import threading
from typing import Optional

from sqlalchemy import inspect, text

from core.logger import get_logger
from database.session import SessionLocal, engine
from models.research_report import ResearchReport

logger = get_logger("advisor.report_store")

# 决策摘要（summary）是后加的展示字段，**故意不进 ORM 模型**：
# 老库没迁移时，报告的保存 / 读取完全不受影响；
# 摘要列由 _ensure_summary_column 就地补齐（只加列、不动数据），读写走原生 SQL 并吞异常。
# 缺它只少一张摘要卡，不该让整个报告打不开。
_summary_checked = False
_summary_lock = threading.Lock()


def _ensure_summary_column() -> None:
    global _summary_checked
    if _summary_checked:
        return
    with _summary_lock:
        if _summary_checked:
            return
        try:
            with engine.connect() as conn:
                cols = {c["name"] for c in inspect(conn).get_columns(ResearchReport.__tablename__)}
                if "summary" not in cols:
                    conn.execute(text(
                        f"ALTER TABLE {ResearchReport.__tablename__} ADD COLUMN summary TEXT"
                    ))
                    conn.commit()
            _summary_checked = True
        except Exception as e:  # noqa: BLE001
            # 失败不置位：下次保存/读取仍可重试，否则一次数据库抖动会永久关闭摘要卡
            logger.warning(f"[report] 摘要列补齐失败（仅影响摘要卡展示）: {e}")

# 明细条数上限：这些字段只是展示用，不该让一条记录涨到几 MB
MAX_ITEMS = 40


def _dumps(items, limit: int = MAX_ITEMS) -> str:
    """把 pydantic 模型 / dict 列表序列化成 JSON；单条坏数据跳过而不整体失败。"""
    out = []
    for item in list(items or [])[:limit]:
        try:
            out.append(item.model_dump() if hasattr(item, "model_dump") else item)
        except Exception:  # noqa: BLE001
            continue
    return json.dumps(out, ensure_ascii=False, default=str)


def _loads(raw: Optional[str]):
    try:
        return json.loads(raw) if raw else []
    except Exception:  # noqa: BLE001
        return []


def _fmt_time(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def save_report(user_id: int, state: dict, duration_ms: int = 0) -> Optional[int]:
    """保存一次成功的研究，返回报告 id；失败返回 None（不影响本次响应）。"""
    report = (state.get("final_report") or "").strip()
    if not report:
        # 没生成正文就不记，否则列表里会堆满点开是空的记录
        return None

    try:
        with SessionLocal() as db:
            row = ResearchReport(
                user_id=int(user_id),
                question=(state.get("question") or "")[:255],
                title=(state.get("question") or "")[:30],
                job=(state.get("job") or "")[:64],
                city_a=(state.get("city_a") or "")[:32],
                city_b=(state.get("city_b") or "")[:32],
                report=report,
                report_path=(state.get("report_path") or "")[:255],
                incomes=_dumps(state.get("incomes")),
                costs=_dumps(state.get("costs")),
                jobs=_dumps(state.get("jobs")),
                citations=_dumps(state.get("citations")),
                duration_ms=int(duration_ms or 0),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            report_id = row.id
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[report] 落库失败（不影响本次报告返回）: {e}")
        return None

    summary = state.get("report_summary") or {}
    if summary:
        try:
            _ensure_summary_column()
            with engine.begin() as conn:
                conn.execute(
                    text(f"UPDATE {ResearchReport.__tablename__} SET summary = :s WHERE id = :id"),
                    {"s": json.dumps(summary, ensure_ascii=False, default=str), "id": report_id},
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[report] 摘要保存失败（不影响报告与历史记录）: {e}")

    logger.info(f"[report] 研究结果已落库 id={report_id} user={user_id}")
    return report_id


def list_reports(user_id: int, page: int = 1, page_size: int = 10) -> dict:
    """历史报告列表：只返回元信息，正文按需在详情接口取。"""
    page = max(1, int(page or 1))
    page_size = min(50, max(1, int(page_size or 10)))

    with SessionLocal() as db:
        query = db.query(ResearchReport).filter(ResearchReport.user_id == user_id)
        total = query.count()
        rows = (
            query.order_by(ResearchReport.created_at.desc(), ResearchReport.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        items = [
            {
                "id": r.id,
                "title": r.title or r.question,
                "question": r.question,
                "note": r.note or "",
                "job": r.job,
                "city_a": r.city_a,
                "city_b": r.city_b,
                "created_at": _fmt_time(r.created_at),
                "duration_ms": r.duration_ms or 0,
            }
            for r in rows
        ]

    return {"total": total, "page": page, "page_size": page_size, "items": items}


def get_report(user_id: int, report_id: int) -> Optional[dict]:
    """报告详情。别人的报告一律当作不存在，不返回 403（不泄露 id 是否存在）。"""
    with SessionLocal() as db:
        row = (
            db.query(ResearchReport)
            .filter(ResearchReport.id == report_id, ResearchReport.user_id == user_id)
            .first()
        )
        if row is None:
            return None

        detail = {
            "id": row.id,
            "title": row.title or row.question,
            "question": row.question,
            "note": row.note or "",
            "job": row.job,
            "city_a": row.city_a,
            "city_b": row.city_b,
            "report": row.report or "",
            "report_path": row.report_path or "",
            "incomes": _loads(row.incomes),
            "costs": _loads(row.costs),
            "jobs": _loads(row.jobs),
            "citations": _loads(row.citations),
            "duration_ms": row.duration_ms or 0,
            "created_at": _fmt_time(row.created_at),
        }

    # 摘要单独取：老报告没有这份数据时返回 None，前端降级为纯正文展示
    try:
        _ensure_summary_column()
        with engine.connect() as conn:
            raw = conn.execute(
                text(f"SELECT summary FROM {ResearchReport.__tablename__} WHERE id = :id"),
                {"id": report_id},
            ).scalar()
        detail["summary"] = json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        detail["summary"] = None
    return detail


def update_report(user_id: int, report_id: int, title: Optional[str] = None,
                  note: Optional[str] = None) -> Optional[dict]:
    """
    改名 / 改备注（CRUD 里的 U）。

    只允许改这两个字段：question 是原始提问、report 是生成结果，
    让用户改它们等于篡改研究记录，对比历史时就没意义了。
    返回更新后的元信息；不存在或不属于该用户时返回 None。
    """
    with SessionLocal() as db:
        row = (
            db.query(ResearchReport)
            .filter(ResearchReport.id == report_id, ResearchReport.user_id == user_id)
            .first()
        )
        if row is None:
            return None

        if title is not None:
            row.title = (title or "").strip()[:128]
        if note is not None:
            row.note = (note or "").strip()[:500]

        db.commit()
        return {"id": row.id, "title": row.title or row.question, "note": row.note or ""}


def delete_report(user_id: int, report_id: int) -> bool:
    """删除报告。别人的 id 与不存在的 id 一样返回 False，不做区分。"""
    with SessionLocal() as db:
        row = (
            db.query(ResearchReport)
            .filter(ResearchReport.id == report_id, ResearchReport.user_id == user_id)
            .first()
        )
        if row is None:
            return False
        db.delete(row)
        db.commit()
    logger.info(f"[report] 已删除 id={report_id} user={user_id}")
    return True


def to_markdown(detail: dict) -> str:
    """
    把报告详情渲染成可导出的 Markdown。

    为什么单独渲染而不是直接存原文：
      落库时只存了正文，对比表和引用是结构化字段。
      导出件要能独立看懂，所以这里把两者拼成一份完整文档。
    """
    lines = [
        f"# {detail.get('title') or detail.get('question') or '择居研究报告'}",
        "",
        f"- 岗位：{detail.get('job') or '—'}",
        f"- 城市：{detail.get('city_a') or '—'} vs {detail.get('city_b') or '—'}",
        f"- 生成时间：{detail.get('created_at') or '—'}",
        f"- 研究耗时：{round((detail.get('duration_ms') or 0) / 1000)} 秒",
    ]
    if detail.get("note"):
        lines.append(f"- 备注：{detail['note']}")
    if detail.get("question"):
        lines += ["", f"> 原始提问：{detail['question']}"]

    lines += ["", "---", "", detail.get("report") or "（无报告正文）"]

    incomes = detail.get("incomes") or []
    if incomes:
        costs = {c.get("city"): c for c in (detail.get("costs") or [])}
        lines += [
            "", "## 可支配收入对比", "",
            "| 城市 | 月薪下限 | 月薪上限 | 月租金 | 月消费 | 保守可支配 | 乐观可支配 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for i in incomes:
            c = costs.get(i.get("city"), {})
            lines.append(
                f"| {i.get('city')} | {i.get('salary_min')} | {i.get('salary_max')} | "
                f"{c.get('rent', i.get('rent', 0))} | {c.get('living', i.get('living', 0))} | "
                f"{i.get('conservative')} | {i.get('optimistic')} |"
            )

    citations = detail.get("citations") or []
    if citations:
        lines += ["", "## 关键引用", ""]
        for idx, c in enumerate(citations, 1):
            label = c.get("title") or c.get("url") or ""
            lines.append(f"{idx}. [{label}]({c.get('url') or ''})")

    lines += ["", "---", "",
              "> 由智择 ZhiZe 城市择居研究生成。标记为「估值」的字段为网络检索未覆盖时的城市先验值。"]
    return "\n".join(lines)
