# -*- coding: utf-8 -*-
"""
岗位接口 - 采集任务管理 + 岗位筛选 + 统计分析
"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_user, get_admin_user
from core.exceptions import NotFoundException, ExceptionFactory, AppException
from models.user import User
from models.job import CrawlTask
from schemas.job import (
    CrawlTaskCreate, CrawlTaskResponse, CrawlLoginRequest,
    JobFilter, JobListResponse, JobResponse, JobBatchDeleteRequest,
    SkillStat, CityStat, SalaryStat, PlatformStat,
    SalaryFamilyOverview,
)
from typing import Any
from services import job_service, crawl_service, export_service
from services import log_service

from core.logger import get_logger

logger = get_logger("jobs")

router = APIRouter(prefix="/api/jobs", tags=["岗位"])


# ==================== 采集任务 ====================

@router.post("/crawl", response_model=CrawlTaskResponse)
def create_and_start_crawl(
    req: CrawlTaskCreate,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """创建并启动采集任务。

    风控闸门：创建前先预检并发/平台冷却，被拒直接 429，不留下 pending 废任务。
    """
    try:
        crawl_service.precheck_admission(req.platform)
    except crawl_service.CrawlRejected as e:
        raise ExceptionFactory.rate_limited(
            message=e.reason,
            details={"platform": e.platform, "retry_after": e.retry_after},
        )
    task = crawl_service.create_crawl_task(db, req, user.id)
    try:
        crawl_service.start_crawl_task(task.id, req.platform)
    except crawl_service.CrawlRejected as e:
        # 预检与启动之间被并发插入时兜底：任务已建，标记为 failed 而非留在 pending
        crawl_service.mark_task_failed(db, task.id, e.reason)
        raise ExceptionFactory.rate_limited(
            message=e.reason,
            details={"platform": e.platform, "retry_after": e.retry_after},
        )
    return CrawlTaskResponse(**task.to_dict())


@router.post("/crawl/login")
def preheat_login(
    req: CrawlLoginRequest,
    user: User = Depends(get_admin_user),
):
    """
    预热登录态：打开浏览器让用户手动登录，保存 cookie。
    只需 platform 字段。

    Windows 兼容：FastAPI 路由在 Starlette 线程池中执行，子线程默认
    SelectorEventLoop 不支持子进程，Playwright 会抛 NotImplementedError。
    这里在调用爬虫前为当前线程绑定 ProactorEventLoop。
    """
    import sys
    import asyncio
    loop = None
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        try:
            current = asyncio.get_event_loop()
        except RuntimeError:
            current = None
        if not isinstance(current, asyncio.ProactorEventLoop):
            loop = asyncio.ProactorEventLoop()
            asyncio.set_event_loop(loop)

    platform = req.platform
    crawler = crawl_service._get_crawler(platform)
    if not crawler:
        raise ExceptionFactory.bad_request("不支持的平台", details={"platform": platform})
    try:
        crawler(login_only=True)
        # ★ 各平台入口 login_only 分支调用基类后统一 return []，无法区分成败；
        # 基类现在在检测不到登录时抛 LoginNotDetectedException，到这里即代表成功。
        return {
            "message": "已检测到登录成功，登录态已保存，现在可以开始采集",
            "platform": platform,
            "login_detected": True,
        }
    except AppException:
        # 业务异常（如 LoginNotDetectedException 400）本身就是可序列化的 AppException，
        # 直接抛出让全局处理器按原状态码返回，保留 message/details 给前端展示。
        raise
    except Exception as e:
        raise ExceptionFactory.from_exception(e)
    finally:
        # 只关闭本次新建的 loop：线程池线程会被复用，长期持有不回收的 loop 会累积泄漏
        if loop is not None:
            try:
                loop.close()
            except Exception:
                logger.debug("preheat_login 处忽略异常", exc_info=True)
            asyncio.set_event_loop(None)


@router.get("/crawl/tasks")
def list_crawl_tasks(
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """采集任务列表。

    列之前先回收僵尸任务：`pending`/`running` 但进程内没有对应线程的行，
    说明跑它的进程已经退出（重启/热重载/崩溃）。不回收的话界面永远显示「采集中」，
    操作按钮永远停在「取消」，点下去也只是把状态改成 cancelled 而已 —— 用户
    完全不知道那次采集其实一条都没跑成。
    """
    crawl_service.recover_stale_tasks(db)
    tasks = db.query(CrawlTask).order_by(CrawlTask.created_at.desc()).limit(50).all()
    return [t.to_dict() for t in tasks]


@router.get("/crawl/tasks/{task_id}")
def get_crawl_task(
    task_id: int,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """获取采集任务详情"""
    task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
    if not task:
        raise NotFoundException("任务不存在")
    result = task.to_dict()
    result["runtime_status"] = crawl_service.get_task_status(task_id)
    return result


@router.post("/crawl/tasks/{task_id}/cancel")
def cancel_crawl_task(
    task_id: int,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """取消采集任务（幂等）。

    判定依据是**数据库状态**，不是「进程内有没有这个任务」：

    - 后台线程随进程退出而消失，重启后 DB 里仍是 `running` 而内存注册表是空的；
    - 旧实现这时只返回「任务未在运行中」并且**不改状态**，前端收到 200 后刷新，
      状态照旧是 running → 按钮照旧是「取消」→ 用户点了等于没点（实测卡了 5 天）。

    现在：先尽力发停止信号（真在跑就提前停），只要 DB 还是 `pending`/`running`
    就落库为 `cancelled`，并把「线程已不在」写进 error_message，避免误以为采到一半。
    """
    task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
    if not task:
        raise NotFoundException("任务不存在")

    was_running = crawl_service.cancel_crawl_task(task_id)

    if task.status not in ("pending", "running"):
        return {
            "message": f"任务已是「{task.status}」，无需取消",
            "was_running": was_running,
            "status": task.status,
        }

    from datetime import datetime
    task.status = "cancelled"
    task.finished_at = datetime.now()
    if not was_running:
        task.error_message = "采集线程已退出（服务重启或异常终止），取消只更新了任务状态"
    db.commit()

    return {
        "message": "已取消" if was_running else "任务线程已不在，已标记为已取消",
        "was_running": was_running,
        "status": "cancelled",
    }


@router.delete("/crawl/tasks/{task_id}")
def delete_crawl_task(
    task_id: int,
    cascade: bool = True,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """
    删除采集任务（管理员）。
    cascade=true: 同时删除该任务采集的所有岗位（默认）
    cascade=false: 仅删任务记录，岗位保留
    """
    # 运行中的任务先发取消信号：后台线程每处理一批都会检查 cancel_event，
    # 提前停下能缩小「线程还在写、任务行已被删」的窗口。
    # 真正的兜底在 crawl_service._save_task_status —— 即使没来得及停，
    # 也不会把 ObjectDeletedError 升级成 PendingRollbackError 污染整个 Session。
    crawl_service.cancel_crawl_task(task_id)

    result = job_service.delete_crawl_task(db, task_id, cascade_jobs=cascade)
    if not result:
        raise ExceptionFactory.not_found("采集任务", task_id)

    log_service.add_log(
        db,
        operation_type="crawl_cancel",
        user_id=user.id,
        username=user.username,
        message=f"删除采集任务 task_id={task_id}（级联岗位 {result['jobs_deleted']} 条）",
        level="warn",
    )
    return {
        "message": "删除成功",
        "task_id": task_id,
        "jobs_deleted": result["jobs_deleted"],
    }


# ==================== 岗位删除 ====================

def _describe_criteria(req: JobBatchDeleteRequest) -> str:
    """把删除条件写成一句人话，进审计日志（事后能回答「当时删了什么」）。"""
    parts = []
    if req.job_ids:
        parts.append(f"勾选 {len(req.job_ids)} 条")
    if req.platform:
        parts.append(f"平台={req.platform}")
    if req.city:
        parts.append(f"城市={req.city}")
    if req.keyword:
        parts.append(f"关键词={req.keyword}")
    if req.created_from and req.created_to:
        parts.append(f"入库 {req.created_from}~{req.created_to}")
    elif req.created_from:
        parts.append(f"入库 ≥{req.created_from}")
    elif req.created_to:
        parts.append(f"入库 ≤{req.created_to}")
    if req.older_than_days:
        parts.append(f"{req.older_than_days} 天前入库")
    return "、".join(parts) or "无条件"


@router.post("/batch/preview")
def preview_jobs_batch_delete(
    req: JobBatchDeleteRequest,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """批量删除预览（管理员）：先看命中多少条，确认后再删。

    岗位有过期时间，用户按日期清理时最怕「点一下删多了」，
    所以删除入口强制先预览，不在前端算条数（前端算的和服务端删的必须同一口径）。
    """
    job_service.validate_delete_criteria(req)
    result = job_service.preview_delete(db, req)
    return {"condition": _describe_criteria(req), **result}


@router.delete("/batch")
def delete_jobs_batch(
    req: JobBatchDeleteRequest,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """批量删除岗位（管理员）：按勾选 ID，或按日期 / 日期范围 / N 天前清理。"""
    job_service.validate_delete_criteria(req)

    result = job_service.delete_jobs_by_criteria(db, req)
    deleted = result["deleted_count"]
    log_service.add_log(
        db,
        operation_type="job_list",
        user_id=user.id,
        username=user.username,
        message=f"批量删除岗位 {deleted} 条（{_describe_criteria(req)}）",
        level="warn",
    )
    return {"message": "批量删除成功", "deleted_count": deleted}


@router.delete("/{job_id}")
def delete_job(
    job_id: int,
    user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """删除单个岗位（管理员）- 联动清理 ChromaDB 向量"""
    success = job_service.delete_job(db, job_id)
    if not success:
        raise ExceptionFactory.not_found("岗位", job_id)

    log_service.add_log(
        db,
        operation_type="job_list",
        user_id=user.id,
        username=user.username,
        message=f"删除岗位 job_id={job_id}",
        level="warn",
    )
    return {"message": "删除成功", "job_id": job_id}


# ==================== 岗位筛选 ====================

@router.post("/search", response_model=JobListResponse)
def search_jobs(filters: JobFilter, db: Session = Depends(get_db)):
    """
    岗位筛选查询 - 支持平台、城市、关键词、学历、薪资、技能
    无需登录即可访问（公开接口）
    """
    return job_service.query_jobs(db, filters)


@router.get("/filter-options")
def get_filter_options(db: Session = Depends(get_db)):
    """
    获取筛选下拉选项 - 前端下拉框数据源
    返回: platforms, cities, educations, skills, job_types, work_modes

    job_types / work_modes 来自 services/salary_parser.py 的 JOB_TYPES / WORK_MODES，
    是唯一真源；前端不要再自己维护一份（历史上三处各写各的，筛出 0 条）。
    """
    return job_service.get_filter_options(db)


@router.get("/{job_id}")
def get_job_detail(job_id: int, db: Session = Depends(get_db)):
    """获取岗位详情"""
    job = job_service.get_job_detail(db, job_id)
    if not job:
        raise NotFoundException("岗位不存在")
    return job


# ==================== 统计分析 ====================

@router.get("/stats/skills", response_model=list[SkillStat])
def get_skill_stats(
    top_n: int = Query(default=20, ge=5, le=50),
    db: Session = Depends(get_db),
):
    """技能词频统计"""
    return job_service.get_skill_stats(db, top_n)


@router.get("/stats/cities", response_model=list[CityStat])
def get_city_stats(
    top_n: int = Query(default=20, ge=5, le=50),
    db: Session = Depends(get_db),
):
    """城市岗位数量统计"""
    return job_service.get_city_stats(db, top_n)


@router.get("/stats/salary", response_model=list[SalaryStat])
def get_salary_stats(
    job_type: str | None = Query(
        default=None,
        description="用工身份：社招/校招/实习/兼职/外包；不传=全量混算",
    ),
    family: str | None = Query(
        default=None,
        description="岗位大类：key（backend）或中文名（后端开发）；不传=全部大类",
    ),
    db: Session = Depends(get_db),
):
    """
    各城市薪资统计（P25/P50/P75 + 样本量）。

    口径统一在 `services/salary_stats`：去重（公司+规范标题+城市）、薪资下限 3000、
    组内取中位。**大类 × 城市交叉后样本会明显变小**，`sufficient=false` 必须标注，
    不能当结论展示。
    """
    return job_service.get_salary_stats(db, job_type=job_type, family=family)


@router.get("/stats/salary/families", response_model=SalaryFamilyOverview)
def get_salary_families(
    job_type: str | None = Query(
        default=None,
        description="用工身份：按该身份统计各族样本数；不传=全量混算",
    ),
    db: Session = Depends(get_db),
):
    """
    薪资统计可筛选的岗位大类清单。

    存在的理由：族表有 30 个，库里有薪资样本的只有二十来个（≥20 条的仅 5 个）。
    直接把 30 个塞进下拉，用户会反复选到空图。这里只列「至少有一个样本」的族，
    并额外返回未归类条数 —— 选具体族时那部分会被排除，必须告知。
    """
    return job_service.get_salary_family_stats(db, job_type=job_type)


@router.get("/stats/platforms", response_model=list[PlatformStat])
def get_platform_stats(db: Session = Depends(get_db)):
    """各平台岗位数量统计"""
    return job_service.get_platform_stats(db)


@router.get("/stats/dashboard")
def get_dashboard_stats(db: Session = Depends(get_db)):
    """仪表盘汇总数据"""
    return job_service.get_dashboard_stats(db)


@router.get("/stats/skill-combinations")
def get_skill_combinations(
    top_n: int = Query(default=15, ge=5, le=30),
    db: Session = Depends(get_db),
):
    """技能组合分析"""
    return job_service.get_skill_combinations(db, top_n)


@router.get("/stats/platform-comparison")
def get_platform_comparison(db: Session = Depends(get_db)):
    """平台对比分析"""
    return job_service.get_platform_comparison(db)


@router.get("/stats/companies")
def get_company_ranking(
    top_n: int = Query(default=20, ge=5, le=50),
    db: Session = Depends(get_db),
):
    """热门公司排名"""
    return job_service.get_company_ranking(db, top_n)


# ==================== 数据导出 ====================

def _export_headers(meta: dict) -> dict:
    """把「实际导出了多少条」放进响应头。

    超过上限时后端只导前 10000 条，而前端原本无条件提示「导出成功」——
    用户会以为拿到了全量。截断与否必须让调用方知道，不能只写日志。
    跨域时前端要读到这些头，需要在 CORSMiddleware 的 expose_headers 里声明。
    """
    return {
        "X-Export-Total": str(meta["total"]),
        "X-Export-Rows": str(meta["exported"]),
        "X-Export-Truncated": "true" if meta["truncated"] else "false",
    }


@router.post("/export/csv")
def export_csv(
    filters: JobFilter,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """导出筛选结果为 CSV（超出上限时截断，见 X-Export-* 响应头）"""
    output, meta = export_service.build_csv(db, filters)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=jobs.csv",
            **_export_headers(meta),
        },
    )


@router.post("/export/excel")
def export_excel(
    filters: JobFilter,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """导出筛选结果为 Excel（超出上限时截断，见 X-Export-* 响应头）"""
    data, meta = export_service.build_excel(db, filters)
    return StreamingResponse(
        iter([data]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename=jobs.xlsx",
            **_export_headers(meta),
        },
    )
