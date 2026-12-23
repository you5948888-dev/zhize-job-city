# -*- coding: utf-8 -*-
"""
城市择居决策研究 - 多智能体接口（v2.9：执行与观察解耦）。

  - POST /research              立刻返回 202 + task_id，研究在后台线程跑
  - GET  /research/stream       订阅进度（since 游标可重放，断线重连不丢帧）
  - GET  /research/status       不订阅也能查进度（切页回来自动接上）
  - POST /research/{id}/cancel  节点边界停止

旧实现把执行绑在一次 HTTP 响应上：浏览器刷新 / 关页 / 断网 → Starlette 取消
流式任务 → 图在下个节点边界停住，两三分钟和二十来次搜索额度白费。
现在连接只是「观察窗口」，关掉不影响后台任务；真正跑任务的是
`services/advisor/task_manager.py`。
"""
import json
import math
from typing import Optional

from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from core.deps import get_current_user
from core.exceptions import ExceptionFactory
from core.logger import get_logger
from models.user import User
from services.advisor import task_manager
from services.advisor.config import get_env
from services.advisor.report_store import (
    delete_report,
    get_report,
    list_reports,
    to_markdown,
    update_report,
)

router = APIRouter(prefix="/api/advisor", tags=["城市研究"])
logger = get_logger("api.advisor")


class ResearchRequest(BaseModel):
    question: str = Field(
        ..., min_length=2, max_length=200,
        description="决策问题，如：做后端开发，去杭州还是郑州",
    )


class ReportUpdate(BaseModel):
    """只允许改标题与备注：原始提问和报告正文属于研究记录，改了就失去对比意义。"""
    title: Optional[str] = Field(None, max_length=128, description="报告标题")
    note: Optional[str] = Field(None, max_length=500, description="备注")


class EstimateRequest(BaseModel):
    """测算面板入参：只收用户自己给的三个数，不猜、不补。"""
    rent: float = Field(..., ge=0, description="月租（元）")
    living: float = Field(..., ge=0, description="月日常消费（元，不含房租）")
    target_saving: float = Field(0.0, ge=0, description="每月想存下的钱（元）")
    # 不卡上限：25 薪也在现实里存在，越界由 requirement 归一并发 warning，
    # 而不是让 422 把用户的真实输入挡在门外
    pay_months: int = Field(12, ge=0, description="年发薪月数：12 薪填 12，13 薪填 13")
    city: Optional[str] = Field(None, max_length=32, description="可选：城市（配合 job 才查库对照）")
    job: Optional[str] = Field(None, max_length=32, description="可选：岗位关键词，如 后端开发")

    @field_validator("rent", "living", "target_saving")
    @classmethod
    def _finite(cls, value: float) -> float:
        # JSON 的 1e400 会被解析成 inf 并通过 ge=0；不拦会在金额取整时 OverflowError 变 500
        if not math.isfinite(value):
            raise ValueError("必须是有限数字")
        return value


@router.post("/research", status_code=202)
def research(req: ResearchRequest, user: User = Depends(get_current_user)):
    """发起一次城市择居研究。

    立刻返回 `task_id`，研究在后台线程里跑 —— **不等结果、不占连接**。
    进度改用 `GET /research/stream` 订阅，或在任意页面用 `GET /research/status` 查询。
    """
    try:
        task = task_manager.start(user.id, req.question)
    except task_manager.TaskBusy as exc:
        raise ExceptionFactory.rate_limited(str(exc))
    except task_manager.TooManyTasks as exc:
        raise ExceptionFactory.rate_limited(str(exc))

    return {
        "task_id": task.id,
        "status": task.status,
        "started_at": task.started_at.isoformat(),
        # 订阅入口一并下发：前端不必自己拼 URL 规则
        "stream": f"/api/advisor/research/stream?task_id={task.id}&since=0",
    }


@router.get("/research/stream")
def research_stream(
    task_id: Optional[int] = None,
    since: int = 0,
    user: User = Depends(get_current_user),
):
    """
    订阅研究进度（SSE）。`since` 是事件游标：断线重连从断点续播，不丢帧。

    不传 task_id 时订阅「当前这个用户的任务」——页面切走再回来不需要记 task_id。
    """
    tid = task_id or task_manager.latest_task_id(user.id)
    if not tid:
        raise ExceptionFactory.not_found("研究任务", "当前")

    try:
        stream = task_manager.subscribe(tid, user.id, since=since)
    except task_manager.TaskNotFound:
        raise ExceptionFactory.not_found("研究任务", tid)

    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/research/{task_id}/cancel")
def research_cancel(task_id: int, user: User = Depends(get_current_user)):
    """停止研究：置取消位，当前节点跑完后停下（不硬杀线程）。"""
    try:
        return task_manager.cancel(task_id, user.id)
    except task_manager.TaskNotFound:
        raise ExceptionFactory.not_found("研究任务", task_id)


@router.get("/research/status")
def research_status(user: User = Depends(get_current_user)):
    """
    当前/最近一次任务跑到哪一步。

    研究跑 2~3 分钟，用户切页、刷新都不该让进度消失：
    页面回来先问这个接口，`running=true` 就按 `last_seq` 订阅 `/research/stream` 续播；
    刚跑完的任务在保留期内也能从这里拿到 `report_id` 与终态。
    """
    return task_manager.status(user.id)


@router.get("/health")
def advisor_health(user: User = Depends(get_current_user)):
    """研究模块自检：数据源可用性 + 搜索引擎配置。"""
    from services.advisor.tools import jobdb

    return {
        "jobdb_available": jobdb.available(),
        # 各城市在可用口径（社招/校招 + 薪资达标 + 有链接）内的岗位数。
        # 前端据此能看出哪些城市会退化成「全靠搜索」——那是采集覆盖缺口，不是代码问题
        "jobdb_coverage": jobdb.coverage(),
        # 多源时显示完整列表（前端沿用同一字段，不需要改）
        "search_api": get_env("SEARCH_APIS") or get_env("SEARCH_API", "duckduckgo"),
        "recursion_limit": int(get_env("RECURSION_LIMIT", "50")),
    }


def _market_reference(city: str, job: str, required: float) -> dict:
    """把反解出的税前要求放进本地库的真实薪资分布里对照。

    没有这一步，「需要 12k」只是个算术结果：用户真正想知道的是
    「这个数在当地这个岗位上够不够得着」。所以这里只读库、不做估值，
    库内样本不足时明确说「没有对照」，而不是拿 2 条样本冒充分布。
    """
    from services.advisor.calc import salary_stat
    from services.advisor.tools import jobdb

    base = {"available": False, "city": city, "job": job}
    try:
        stats = jobdb.stats_jobs(job, city)
    except Exception as exc:  # noqa: BLE001  对照是增强项，不能让它拖垮反解
        logger.warning(f"[estimate] 本地库对照失败（忽略对照）: {exc}")
        return {**base, "note": "本地岗位库暂时不可用，本次不给市场对照"}

    points = list(stats.get("points") or [])
    if not points:
        return {**base, "note": "本地岗位库没有该城市该岗位的可用样本"}

    stat = salary_stat(points)
    p50 = stat.p50
    gap = round(required - p50, 2) if p50 else None
    return {
        "available": True,
        "city": city,
        "job": job,
        "n": int(stats.get("n") or len(points)),
        "total": int(stats.get("total") or 0),
        "sampled": bool(stats.get("sampled")),
        "sufficient": bool(stats.get("sufficient")),
        "p25": _num_or_none(stat.p25),
        "p50": _num_or_none(p50),
        "p75": _num_or_none(stat.p75),
        # 差额为正 = 该城的真实中位薪资拿不到你要求的生活水平
        "gap": gap,
        "gap_ratio": round(gap / p50, 3) if (gap is not None and p50) else None,
        "note": stat.note,
        "platforms": stats.get("platforms") or {},
    }


def _num_or_none(value):
    if value is None:
        return None
    v = round(float(value), 2)
    return int(v) if v == int(v) else v


@router.post("/estimate")
def estimate(req: EstimateRequest, user: User = Depends(get_current_user)):
    """反解接口：给定房租 + 消费 + 储蓄目标 → 需要多少税前月薪。

    纯计算，不调 LLM、不花搜索额度；带 city + job 时才多一次本地库只读查询。
    口径见 `services/advisor/requirement.py`（与可支配收入同为税前）。
    """
    from services.advisor.requirement import required_gross

    result = required_gross(
        rent=req.rent,
        living=req.living,
        target_saving=req.target_saving,
        pay_months=req.pay_months,
    )
    if req.city and req.job:
        result["market"] = _market_reference(req.city, req.job, result["required_monthly_gross"])
    return result


@router.get("/reports")
def list_research_reports(
    page: int = 1,
    page_size: int = 10,
    user: User = Depends(get_current_user),
):
    """历史研究列表（只含元信息，正文走详情接口）。"""
    return list_reports(user.id, page=page, page_size=page_size)


@router.get("/reports/{report_id}")
def get_research_report(report_id: int, user: User = Depends(get_current_user)):
    """单份研究详情。别人的报告一律按「不存在」处理。"""
    data = get_report(user.id, report_id)
    if data is None:
        raise ExceptionFactory.not_found("研究报告", report_id)
    return data


@router.patch("/reports/{report_id}")
def update_research_report(
    report_id: int,
    req: ReportUpdate,
    user: User = Depends(get_current_user),
):
    """改名 / 改备注。原始提问与报告正文不允许改 —— 那是研究记录。"""
    data = update_report(user.id, report_id, title=req.title, note=req.note)
    if data is None:
        raise ExceptionFactory.not_found("研究报告", report_id)
    return data


@router.delete("/reports/{report_id}")
def delete_research_report(report_id: int, user: User = Depends(get_current_user)):
    """删除报告。别人的 id 与不存在的 id 一样返回 404。"""
    if not delete_report(user.id, report_id):
        raise ExceptionFactory.not_found("研究报告", report_id)
    return {"ok": True, "id": report_id}


@router.get("/reports/{report_id}/export")
def export_research_report(
    report_id: int,
    format: str = "md",
    user: User = Depends(get_current_user),
):
    """
    导出报告为文件（md 便于阅读与贴进文档，json 便于二次处理）。

    文件名用 RFC 5987 的 filename*：中文名直接写进 Content-Disposition
    在部分浏览器会乱码甚至丢后缀，所以同时给一个 ASCII 兜底名。
    """
    detail = get_report(user.id, report_id)
    if detail is None:
        raise ExceptionFactory.not_found("研究报告", report_id)

    if (format or "").lower() == "json":
        body = json.dumps(detail, ensure_ascii=False, indent=2)
        ext, media = "json", "application/json"
    else:
        body = to_markdown(detail)
        ext, media = "md", "text/markdown; charset=utf-8"

    cn_name = f"择居报告_{detail.get('city_a') or ''}vs{detail.get('city_b') or ''}_{report_id}.{ext}"
    disposition = (
        f"attachment; filename=report_{report_id}.{ext}; "
        f"filename*=UTF-8''{quote(cn_name)}"
    )
    return Response(content=body, media_type=media, headers={"Content-Disposition": disposition})
