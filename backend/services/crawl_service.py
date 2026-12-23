# -*- coding: utf-8 -*-
"""
采集服务 - 任务管理 + 平台采集器入口
"""
import json
import threading
from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session

from models.job import Job, CrawlTask
from schemas.job import CrawlTaskCreate
from database.session import SessionLocal
from services.salary_parser import (
    parse_salary,
    detect_job_type,
    detect_work_mode,
    normalize_experience,
    normalize_city,
)
from services.job_family import canonical_title, expand_crawl_keywords, family_of
from services.skill_extractor import extract_skills, normalize_skills, split_skills
from services.field_normalizer import normalize_education
from services.publish_date import extract_publish_date_from_text
from sqlalchemy import and_
from core.config import settings
from core.logger import get_logger

logger = get_logger("crawl_service")

# 全局任务注册表: task_id -> threading.Event (用于取消)
_running_tasks: dict = {}
# 任务参数: task_id -> {"headless": bool} (运行时配置，不入库)
_task_params: dict = {}
_task_lock = threading.Lock()

# 同平台冷却表: platform -> 冷却解除的 monotonic 时间戳
# 只存"被风控判定"的平台；重启进程即清零（与 _running_tasks 同为进程内状态）
_platform_cooldown_until: dict = {}


class CrawlCancelled(Exception):
    """采集被用户取消（重试前或重试等待期间收到取消信号）"""


class CrawlRejected(Exception):
    """任务被闸门拒绝：并发已满，或平台处于风控冷却期。由 API 层转 429。"""

    def __init__(self, reason: str, platform: str = None, retry_after: int = 0):
        super().__init__(reason)
        self.reason = reason
        self.platform = platform
        self.retry_after = retry_after


def _is_risk_error(exc: Exception) -> bool:
    """异常是否命中风控信号（配置关键词，大小写不敏感）。

    只用于编排层判定「这次失败要不要重试 / 要不要给平台打冷却」，
    不改变爬虫内部的熔断逻辑。关键词命中即视为风控，宁可保守。
    """
    text = f"{type(exc).__name__} {exc}".lower()
    return any(kw.lower() in text for kw in settings.CRAWL_RISK_KEYWORDS)


def check_admission(platform: str) -> None:
    """准入检查：并发闸门 + 同平台冷却。不满足抛 CrawlRejected。

    必须在获取 _task_lock 后调用（或由 start_crawl_task 内部调用）。
    这里单独成函数是为了能在 start 之前就拒绝，不必先建任务再标失败。
    """
    # 1) 全局并发闸门
    limit = settings.CRAWL_MAX_CONCURRENT
    if limit > 0 and len(_running_tasks) >= limit:
        raise CrawlRejected(
            reason=(
                f"采集并发已满（{len(_running_tasks)}/{limit}），"
                "请等待当前任务完成后再试"
            ),
            platform=platform,
            retry_after=30,
        )

    # 2) 同平台冷却
    until = _platform_cooldown_until.get(platform, 0.0)
    import time
    now = time.monotonic()
    if until > now:
        raise CrawlRejected(
            reason=(
                f"{platform} 刚触发风控，处于冷却期，"
                f"约 {int(until - now)} 秒后可重试"
            ),
            platform=platform,
            retry_after=max(1, int(until - now)),
        )


def precheck_admission(platform: str) -> None:
    """供 API 在创建任务之前预检，避免"建了任务却被拒、停在 pending"。

    start_crawl_task 内部仍会持锁再查一次（最终防线，防预检与启动之间被并发插入）。
    """
    with _task_lock:
        check_admission(platform)


def mark_platform_cooldown(platform: str, exc: Exception = None) -> int:
    """判定某平台触发风控 -> 打上冷却。返回冷却秒数（0 表示配置关闭）。"""
    seconds = settings.CRAWL_PLATFORM_COOLDOWN
    if seconds <= 0:
        return 0
    import time
    with _task_lock:
        _platform_cooldown_until[platform] = time.monotonic() + seconds
    logger.warning(
        f"[{platform}] 判定触发风控，冷却 {seconds}s"
        + (f"（信号: {type(exc).__name__}: {exc}）" if exc else "")
    )
    return seconds


def call_crawler_with_retry(
    crawler,
    crawler_kwargs: dict,
    cancel_event: threading.Event,
    max_retries: int = 2,
    backoff: float = 5.0,
):
    """
    调用采集器，失败时按递增退避重试。

    约定：
      - max_retries 是「总尝试次数」，1 表示不重试
      - 重试等待使用 cancel_event.wait()，等待期间收到取消信号立即中止
      - 全部尝试失败后抛出最后一次异常，由调用方标记任务失败
      - 取消时抛 CrawlCancelled，调用方应标记为 cancelled 而非 failed
      - 命中风控关键词的异常**不重试**：被风控时重试只会加速封禁，
        直接抛出交给上层标记平台冷却（见 _run_crawl_task）

    之所以抽成独立纯函数：重试策略不该和 Playwright、DB、线程绑在一起，
    否则只能靠真实跑一遍爬虫来验证，成本高且不可复现。
    """
    total = max(1, int(max_retries))
    last_exc = None

    for attempt in range(1, total + 1):
        if cancel_event.is_set():
            raise CrawlCancelled("取消采集：重试前检查到取消信号")
        try:
            return crawler(**crawler_kwargs)
        except Exception as exc:
            last_exc = exc
            # ★ 风控信号：不重试，立刻抛出（上层会给该平台打冷却）
            if _is_risk_error(exc):
                logger.warning(
                    f"采集命中风控信号，放弃重试: {type(exc).__name__}: {exc}"
                )
                raise
            if attempt >= total:
                logger.error(
                    f"采集第 {attempt}/{total} 次尝试失败，放弃重试: "
                    f"{type(exc).__name__}: {exc}"
                )
                raise
            wait_seconds = backoff * attempt
            logger.warning(
                f"采集第 {attempt}/{total} 次尝试失败"
                f"（{type(exc).__name__}: {exc}），{wait_seconds:.0f}s 后重试"
            )
            if cancel_event.wait(wait_seconds):
                raise CrawlCancelled("取消采集：重试等待期间收到取消信号") from exc

    raise last_exc  # 循环正常结束时不可达，保留以消除静态检查告警


def _sanitize_row(row: dict) -> dict:
    """入库前字段统一兜底（所有平台通用）

    处理场景：
    - 字体反爬失败：字段为空字符串（爬虫层 _sanitize_field 已清空私有区字符）
    - 选择器未匹配：字段为 None 或空字符串
    - 网站本身未提供：字段为 None 或空字符串

    兜底规则：
    - company  : 空 → "未知公司"
    - city     : 空 → "全国"
    - salary   : 空 → "面议"
    - education: 空 → "不限"（经 normalize_education 标准化）
    - experience: 空 → "不限"（经 normalize_experience 标准化）
    - company_size: 空 → "未知"
    - skills/description/job_url/publish_date: 空 → ""（保持空字符串，不影响展示）
    - job_title: 空 → 跳过该条（返回 None，由调用方过滤）
    """
    if not row:
        return None

    # 岗位名为空 → 整条数据无意义，丢弃
    job_title = (row.get("job_title") or "").strip()
    if not job_title:
        return None
    row["job_title"] = job_title

    # 公司名兜底
    company = (row.get("company") or "").strip()
    row["company"] = company or "未知公司"

    # 城市兜底
    city = (row.get("city") or "").strip()
    row["city"] = city or "全国"

    # 薪资兜底
    salary = (row.get("salary") or "").strip()
    row["salary"] = salary or "面议"

    # 学历兜底（调用 normalize_education 统一标准化）
    row["education"] = normalize_education(row.get("education") or "")

    # 经验兜底（normalize_experience 内部已处理空值 → "不限"）
    row["experience"] = normalize_experience(row.get("experience") or "")

    # 公司规模兜底
    company_size = (row.get("company_size") or "").strip()
    row["company_size"] = company_size or "未知"

    # 技能兜底 + 对齐：各平台给的标签分隔符不统一（拉勾/应届生是「、」），
    # 不在这里归一，下游按 split(";") 解析就会把「Java、Spring Boot」当成一个技能
    row["skills"] = normalize_skills(row.get("skills"))

    # 发布日期兜底（差距 #47）：实习僧等平台的详情页正文头部带
    # 「岗位名 2023-11-15 19:10:04 刷新」，但爬虫没有映射到 publish_date。
    # 只在原字段为空时从正文提取明确日期，不覆盖爬虫给的正式字段。
    publish_date = (row.get("publish_date") or "").strip()
    if not publish_date:
        publish_date = extract_publish_date_from_text(row.get("description") or "") or ""
    row["publish_date"] = publish_date

    return row


def _find_existing_job(db: Session, job: Job):
    """同平台 + 同公司下按「规范标题」查重。

    标题只差「（急招）」「工程师」后缀时，原实现（`job_title` 精确相等）会重复入库：
    同一个岗位在库里出现两三次，统计词频与推荐列表都会被放大。
    精确命中优先（走索引），未命中再按规范标题在同公司候选里比对（一般几十条）。
    """
    base = db.query(Job).filter(
        and_(Job.platform == job.platform, Job.company == job.company)
    )
    exact = base.filter(Job.job_title == job.job_title).first()
    if exact:
        return exact
    canon = canonical_title(job.job_title)
    if not canon:
        return None
    for cand in base.limit(200).all():
        if canonical_title(cand.job_title) == canon:
            return cand
    return None


def create_crawl_task(db: Session, req: CrawlTaskCreate, user_id: Optional[int] = None) -> CrawlTask:
    """创建采集任务（不立即执行）。

    **关键词按岗位族展开**：用户选族名「大模型应用」，实际要搜「大模型应用 / 大模型开发 /
    大模型工程师」，否则标题写成「LLM应用工程师」「AIGC应用开发」的岗位永远采不到。
    只有恰为族名的词才展开（输具体写法按原样搜），所以前端能精确预览、成本可见。
    展开后落库 —— 任务列表显示的就是真正会跑的那几个词，不做隐藏动作。
    """
    raw_keywords = list(req.keywords or [])
    keywords = expand_crawl_keywords(raw_keywords)
    if keywords != raw_keywords:
        logger.info(f"关键词按岗位族展开: {raw_keywords} → {keywords}（请求数≈×{len(keywords)}）")

    task = CrawlTask(
        platform=req.platform,
        keywords=json.dumps(keywords, ensure_ascii=False),
        cities=json.dumps(req.cities, ensure_ascii=False),
        target_count=req.target_count,
        status="pending",
        created_by=user_id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    # 保存运行时参数（不入库）
    with _task_lock:
        _task_params[task.id] = {"headless": getattr(req, "headless", False)}
    return task


def start_crawl_task(task_id: int, platform: str = None):
    """
    在后台线程中启动采集任务。
    非阻塞，立即返回。

    风控闸门：并发超限 / 平台冷却中 -> 抛 CrawlRejected（API 层转 429），
    任务根本不启动。platform 由调用方传入；缺省时从 DB 读。
    """
    with _task_lock:
        if task_id in _running_tasks:
            return False  # 已在运行

        if platform is None:
            db = SessionLocal()
            try:
                row = db.query(CrawlTask.platform).filter(CrawlTask.id == task_id).first()
                platform = row[0] if row else None
            finally:
                db.close()

        # 并发闸门 + 同平台冷却（持锁检查，避免 check 与注册之间被其他任务插入）
        check_admission(platform)

        cancel_event = threading.Event()
        _running_tasks[task_id] = cancel_event

    thread = threading.Thread(
        target=_run_crawl_task,
        args=(task_id, cancel_event),
        daemon=True,
    )
    thread.start()
    return True


def mark_task_failed(db, task_id: int, reason: str) -> bool:
    """任务已创建但被闸门拒绝时，标记为 failed 并写明原因（不留 pending 废任务）。"""
    return _save_task_status(
        db, task_id,
        status="failed",
        error_message=f"被风控闸门拒绝: {reason}",
        finished_at=datetime.now(),
    )


def cancel_crawl_task(task_id: int) -> bool:
    """给正在运行的采集任务发停止信号。返回「进程内确实有这个任务」。

    注意返回值**只代表信号发出与否**，不代表任务状态已经改好：
    线程随进程退出而消失，重启后 DB 里仍是 running 而 `_running_tasks` 是空的，
    这时调用方仍然必须把状态落库为 cancelled（幂等），否则界面永远卡在「取消」。
    """
    with _task_lock:
        event = _running_tasks.get(task_id)
        if event:
            event.set()
            return True
    return False


def recover_stale_tasks(db: Session) -> int:
    """把「DB 说在跑、进程里没有」的任务标记为中断，返回修正条数。

    为什么必然会有这种行：采集跑在**后台线程**里，线程随进程退出而消失，
    但数据库状态不会跟着变。服务重启、热重载、进程崩溃之后，
    任务就永远停在 `pending`/`running`：

    - 列表里一直显示「采集中」，操作按钮一直是「取消」；
    - 点取消以前只发信号、不改状态（进程内没有这个任务 → 返回 False → 什么都不做），
      前端收到 200 还以为成功了，刷新后照旧是 running；
    - 实测 task #75 就这样卡了 5 天，采集 0 条、`finished_at` 为空。

    幂等：只处理 `pending`/`running`，不碰已终结状态；进程内真在跑的任务跳过。
    """
    alive = set(_running_tasks.keys())
    rows = (
        db.query(CrawlTask)
        .filter(CrawlTask.status.in_(("pending", "running")))
        .all()
    )
    fixed_ids: list[int] = []
    for task in rows:
        if task.id in alive:
            continue
        task.status = "failed"
        task.error_message = "采集进程已退出（服务重启或异常终止），任务被标记为中断"
        task.finished_at = datetime.now()
        fixed_ids.append(task.id)
    if fixed_ids:
        db.commit()
        logger.warning(
            f"回收 {len(fixed_ids)} 个僵尸采集任务"
            f"（DB 为 pending/running，进程内已无对应线程）：{fixed_ids}"
        )
    return len(fixed_ids)


def get_task_status(task_id: int) -> str:
    """获取任务运行状态"""
    with _task_lock:
        if task_id in _running_tasks:
            return "running"
    return "idle"


def _save_task_status(db, task_id: int, **fields) -> bool:
    """
    安全地更新采集任务状态（任务行可能已被管理员删除）。

    为什么需要这层包装：`DELETE /api/jobs/crawl/tasks/{id}` 会把任务行直接删掉，
    而后台线程仍持有旧的 ORM 实例。直接 `task.status = ...` + `commit()` 会抛
    ObjectDeletedError；随后 except 分支再 commit 一次就升级成 PendingRollbackError，
    把整个 Session 弄脏（实测 17:50:37 就是这么炸的，日志见 logs/app.log）。

    每次都重新 query 而不是复用实例：行被删时 query 返回 None，能安静退出。
    """
    try:
        task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
        if task is None:
            logger.info(f"任务{task_id} 已被删除，跳过状态更新（{fields.get('status', '')}）")
            return False
        for key, value in fields.items():
            setattr(task, key, value)
        db.commit()
        return True
    except Exception as e:  # noqa: BLE001
        # 包含 ObjectDeletedError / PendingRollbackError：任务没了，没什么可挽救的，
        # 但必须 rollback，否则这条连接后续任何 SQL 都会失败
        logger.info(f"任务{task_id} 状态更新跳过（{type(e).__name__}）: {e}")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            logger.debug("_save_task_status 处忽略异常", exc_info=True)
        return False


def _run_crawl_task(task_id: int, cancel_event: threading.Event):
    """
    后台执行采集任务 - 在独立线程中运行

    Windows 兼容：子线程默认使用 SelectorEventLoop，不支持子进程创建，
    Playwright sync_playwright() 启动浏览器时会抛 NotImplementedError。
    这里为当前线程显式创建并绑定 ProactorEventLoop 作为双保险
    （main.py 已全局设置策略，此处防止外部代码 reset 策略）。
    """
    # 线程级 trace：contextvar 不跨线程，不显式设置的话，这条采集链路的日志全是 "-"，
    # 出事时无法和「发起采集的那次请求」对上。线程随任务结束而销毁，不需要复位。
    from core.trace import set_trace_id

    set_trace_id(f"crawl{task_id}")

    import sys
    import asyncio
    loop = None
    if sys.platform == "win32":
        # 确保策略正确（防止被其他库重置）
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        # 为当前线程显式创建 ProactorEventLoop 并绑定
        # sync_playwright() 内部会调用 asyncio.get_event_loop() 获取当前线程的 loop
        loop = asyncio.ProactorEventLoop()
        asyncio.set_event_loop(loop)

    db = SessionLocal()
    try:
        task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
        if not task:
            return

        # 更新状态为运行中（走安全包装：排队期间任务可能已被删）
        if not _save_task_status(db, task_id, status="running", started_at=datetime.now()):
            return
        logger.info(f"任务{task_id} 开始运行: 平台={task.platform}")

        keywords = json.loads(task.keywords)
        cities = json.loads(task.cities)

        # 根据平台选择采集器
        crawler = _get_crawler(task.platform)
        if not crawler:
            _save_task_status(
                db, task_id,
                status="failed",
                error_message=f"不支持的平台: {task.platform}",
                finished_at=datetime.now(),
            )
            return

        # 执行采集
        with _task_lock:
            params = _task_params.get(task_id, {})
        headless = params.get("headless", False)  # 默认非 headless，用户需看到浏览器登录页
        logger.info(
            f"[任务{task_id}] 开始执行采集, 平台: {task.platform}, headless={headless}, "
            f"关键词: {keywords}, 城市: {cities}"
        )
        try:
            rows = call_crawler_with_retry(
                crawler,
                {
                    "keywords": keywords,
                    "cities": cities,
                    "target_count": task.target_count,
                    "cancel_event": cancel_event,
                    "task_id": task_id,
                    "headless": headless,
                },
                cancel_event,
                max_retries=settings.CRAWL_MAX_RETRIES,
                backoff=settings.CRAWL_RETRY_BACKOFF,
            )

            # 保存到数据库
            saved_count = 0
            skipped_count = 0
            processed_count = 0
            for row in rows:
                processed_count += 1
                # ★ 入库前字段统一兜底（空值降级 / 私有区字符清理 / 学历标准化）
                row = _sanitize_row(row)
                if row is None:
                    skipped_count += 1
                    continue

                # 技能补充提取：为空或少于 2 个时，从职位名+描述再提取
                # 拆分统一走 split_skills：按 ";" 硬切会把旧数据里的「Java、Spring Boot」当成一个词
                skills = row.get("skills", "")
                if len(split_skills(skills)) < 2:
                    extra = extract_skills(
                        f"{row.get('job_title', '')} {row.get('description', '')}"
                    )
                    if extra:
                        merged = split_skills(skills)
                        merged += [s for s in split_skills(extra) if s not in merged]
                        row["skills"] = normalize_skills(merged)

                # 薪资解析（统一为月基薪 + 年发薪月数）
                salary_min, salary_max, salary_unit, salary_months = parse_salary(
                    row.get("salary", "")
                )

                # 岗位类型检测（综合 title/description/薪资单位/经验）
                job_type = detect_job_type(
                    row.get("job_title", ""),
                    row.get("description", ""),
                    row.get("salary", ""),
                    row.get("experience", ""),
                )

                # 工作方式（与用工身份正交：远程实习 = 实习 + 远程）
                work_mode = detect_work_mode(
                    row.get("job_title", ""),
                    row.get("description", ""),
                )

                # 城市归一化（写入时归一，避免「北京」与「北京市·朝阳区」并存）
                city, district = normalize_city(row.get("city", ""))
                if not district:
                    district = row.get("district")

                job = Job(
                    platform=row.get("platform", task.platform),
                    crawl_task_id=task_id,
                    job_title=row.get("job_title", ""),
                    company=row.get("company", ""),
                    city=city or row.get("city", ""),
                    district=district or row.get("district"),
                    salary=row.get("salary"),
                    salary_min=salary_min,
                    salary_max=salary_max,
                    salary_unit=salary_unit,
                    # 13/14/15 薪：不落库就永远算不出月等效（见 models/job.py）
                    salary_months=salary_months,
                    job_type=job_type,
                    work_mode=work_mode,
                    # 岗位大类在入库时算一次（统计维度要在 SQL 里分组，见 models/job.py）
                    job_family=family_of(row.get("job_title")),
                    education=row.get("education"),
                    experience=row.get("experience"),
                    company_size=row.get("company_size"),
                    skills=row.get("skills"),
                    description=row.get("description"),
                    job_url=row.get("job_url"),
                    publish_date=row.get("publish_date"),
                )
                # Upsert: 先按规范标题查（「Java开发」与「Java开发工程师」是同一条）
                existing = _find_existing_job(db, job)

                if existing:
                    # 更新已有记录
                    for field in [
                        'city', 'district', 'salary', 'salary_min', 'salary_max',
                        'salary_unit', 'salary_months', 'job_type', 'work_mode', 'job_family',
                        'education', 'experience',
                        'company_size', 'skills', 'description', 'job_url', 'publish_date',
                    ]:
                        val = getattr(job, field, None)
                        if val is not None:
                            setattr(existing, field, val)
                else:
                    db.add(job)
                    saved_count += 1

                # 每处理 100 条提交一次。
                # 注意：必须用「处理数」而不是「新增数」计数——
                # 全量 upsert 时新增数为 0，"0 % 100 == 0" 恒成立，会退化成每行一次事务。
                if processed_count % 100 == 0:
                    db.commit()

            db.commit()

            # 检查是否被取消
            cancelled = cancel_event.is_set()
            # ★ 0 条不能静默标 completed：此前登录态缺失/被风控导致全量 0 条时，
            # 任务显示「已完成、0 条、无错误」，用户完全看不出哪里出了问题。
            # 标 failed + 写诊断提示，让前端一眼可见（不改变已入库数据）。
            # 用 processed_count（爬虫返回的岗位数）而非 saved_count（新增数）：
            # 重复采集时全量 upsert，saved_count 可能是 0 但 processed_count > 0，不能误判为失败。
            if not cancelled and processed_count == 0:
                _save_task_status(
                    db, task_id,
                    status="failed",
                    error_message=(
                        "采集到 0 条岗位。常见原因：①预热登录未成功、登录态缺失；"
                        "②触发平台风控（安全验证/访问频繁）；③关键词或城市无匹配岗位。"
                        "建议先重新预热登录（需看到「检测到登录成功」提示），再重试采集。"
                    ),
                    collected_count=0,
                    finished_at=datetime.now(),
                )
            else:
                _save_task_status(
                    db, task_id,
                    status="cancelled" if cancelled else "completed",
                    error_message="用户取消" if cancelled else None,
                    collected_count=saved_count,
                    finished_at=datetime.now(),
                )

            # ★ 字段容错统计日志
            if skipped_count > 0:
                logger.info(
                    f"任务{task_id} 字段容错: 入库 {saved_count} 条, 丢弃 {skipped_count} 条（岗位名为空或解密失败）"
                )

            # ★ 采集后自动同步检索索引（细节见 _sync_rag_index_after_crawl）
            _sync_rag_index_after_crawl(db, task_id, cancelled)

        except CrawlCancelled as e:
            # 取消不是失败：任务状态应为 cancelled，不应污染失败统计
            logger.info(f"任务{task_id} 采集已取消: {e}")
            _save_task_status(
                db, task_id,
                status="cancelled",
                error_message="用户取消",
                finished_at=datetime.now(),
            )

        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            # 同时记录异常类型和消息，避免 NotImplementedError 等无消息异常导致 error_message 为空
            error_msg = f"{type(e).__name__}: {str(e)}" if str(e) else type(e).__name__
            # 取消期间爬虫抛的异常不是故障：用户点了取消，页面关掉被判成 failed
            # 会在失败统计里凭空多一条，也和按钮状态（已取消）对不上
            cancelled = cancel_event.is_set()
            logger.error(f"任务{task_id} 采集异常{'(取消中)' if cancelled else ''}: {error_msg}\n{error_detail}")

            # ★ 风控判定：命中关键词 -> 给该平台打冷却，后续同平台任务短期被拒
            # 必须放在"取消"判断之后：用户主动取消导致的页面断开不应误封平台
            if not cancelled and _is_risk_error(e):
                mark_platform_cooldown(task.platform, e)

            _save_task_status(
                db, task_id,
                status="cancelled" if cancelled else "failed",
                error_message="用户取消" if cancelled else error_msg[:500],
                finished_at=datetime.now(),
            )

    except Exception as e:
        # 记录完整堆栈，否则任务失败原因只能靠猜
        logger.error(f"任务{task_id} 执行异常（未捕获）: {type(e).__name__}: {e}", exc_info=True)
    finally:
        with _task_lock:
            _running_tasks.pop(task_id, None)
            _task_params.pop(task_id, None)
        db.close()
        # 释放本线程创建的事件循环，避免每个采集任务泄漏一个 ProactorEventLoop
        if loop is not None:
            try:
                loop.close()
            except Exception:
                logger.debug("_run_crawl_task 处忽略异常", exc_info=True)
            asyncio.set_event_loop(None)


def _sync_rag_index_after_crawl(db, task_id: int, cancelled: bool) -> None:
    """
    采集入库后同步检索索引：向量库增量 + BM25 全量重建。

    为什么必须有这一步：RAG **只查 ChromaDB、不查 MySQL**。不同步就是
    「采了但检索不到」，而且完全静默 —— 实测 739 条岗位只有 636 条在向量库、
    BM25 索引更只有 167 条，界面上没有任何异常。

    两处失败都只 `warning`，**不抛出**：采集结果已经落库，不该因为检索侧不可用
    就把任务判成失败。可降级的依赖不能升级成硬依赖。

    独立成函数而不是内联，是为了能单独测「开关关闭 / 已取消 / 失败降级」这几个分支
    —— 内联在 `run_crawl_task` 里既不好测，也容易在后续改动中被误删。
    """
    if not settings.RAG_AUTO_SYNC_AFTER_CRAWL or cancelled:
        return

    # 1) 稠密向量：增量（缺失或文本变化的才重算）
    try:
        from services.rag.rag_service import sync_jobs_to_chroma

        synced = sync_jobs_to_chroma(db, incremental=True)
        logger.info(f"任务{task_id} 向量库增量同步: 写入 {synced} 条")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            f"任务{task_id} 向量库同步失败（不影响已入库数据）: "
            f"{type(exc).__name__}: {exc}"
        )

    # 2) BM25 稀疏索引：全量重建
    # 不做增量的原因：纯本地计算、无网络调用，739 条是秒级；
    # 而增量维护倒排表容易和 pickle 里的 doc_ids 错位，不值得。
    if getattr(settings, "HYBRID_SEARCH_ENABLED", False):
        try:
            from services.rag.sparse_retriever import build_bm25_index_from_db

            docs = build_bm25_index_from_db(db)
            logger.info(f"任务{task_id} BM25 索引重建: {docs} 篇")
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                f"任务{task_id} BM25 索引重建失败（稀疏召回会退化为旧索引）: "
                f"{type(exc).__name__}: {exc}"
            )


def _get_crawler(platform: str):
    """
    根据平台名称返回对应的采集函数。
    平台名必须和 CrawlManager.vue 选项 + schemas/job.py 描述保持一致。
    新增平台需在此映射，否则会被拒绝为「不支持的平台」。
    
    支持的平台（v2.1）：
      - BOSS直聘
      - 猎聘
      - 牛客
      - 实习僧
      - 智联
      - 前程无忧
    """
    from services.crawlers.boss_crawler import crawl_boss
    from services.crawlers.nowcoder_crawler import crawl_nowcoder
    from services.crawlers.shixiseng_crawler import crawl_shixiseng
    from services.crawlers.zhilian_crawler import crawl_zhilian
    from services.crawlers.liepin_crawler import crawl_liepin
    from services.crawlers.qiancheng_crawler import crawl_51job
    
    crawler_map = {
        "BOSS直聘": crawl_boss,
        "猎聘": crawl_liepin,
        "牛客": crawl_nowcoder,
        "实习僧": crawl_shixiseng,
        "智联": crawl_zhilian,
        "前程无忧": crawl_51job,
    }
    
    return crawler_map.get(platform)





