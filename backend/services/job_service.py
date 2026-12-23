# -*- coding: utf-8 -*-
"""
岗位数据服务 - 查询、筛选、统计
"""
import json
from datetime import datetime, time, timedelta

from sqlalchemy.orm import Session
from sqlalchemy import case, func, desc, asc, or_

from core.logger import get_logger
from models.job import Job
from schemas.job import (
    JobFilter, JobResponse, JobListResponse,
    SkillStat, CityStat, SalaryStat, PlatformStat,
)
from services.job_family import (
    FAMILIES,
    crawl_family_options,
    crawl_keywords,
    family_name,
    family_of,
    label_family,
    like_safe_aliases,
)
from services.skill_extractor import canonical_skill, split_skills
from services.salary_parser import (
    JOB_TYPES,
    WORK_MODES,
    canonical_job_type,
    is_city_value,
    job_type_aliases,
    normalize_city,
)
# 薪资统计口径的唯一实现（主站与顾问线共用）
from services.salary_stats import DEFAULT_MIN_N, MIN_SALARY, MONTHS_MAX, MONTHS_MIN, aggregate

logger = get_logger("job_service")


def _month_equiv(column):
    """SQL 侧的月等效：月基薪 × coalesce(salary_months, 12) ÷ 12。

    Python 侧的折算在 `salary_stats.aggregate`（拉回内存后算分位）；
    而分组/分桶统计必须在数据库里做，否则要把全表拉回来。
    两处**必须是同一个公式**：少折一次，25.4% 的岗位就按 12 薪参与混算，
    同一页上看板（未折算）和统计页（折算）会给出两个薪资体系。

    越界月数（<12 或 >24）必须与 Python 侧 `months_of` 一样回落到 12：
    库里若混进「60薪」「6薪」这类解析/导入脏值，只做 coalesce 会让 SQL 把
    月薪放大 5 倍或腰斩，而 Python 侧统计页按 12 算 —— 两边再次分叉。
    """
    raw = func.coalesce(Job.salary_months, MONTHS_MIN)
    months = case(
        (raw < MONTHS_MIN, MONTHS_MIN),
        (raw > MONTHS_MAX, MONTHS_MIN),
        else_=raw,
    )
    return column * months / float(MONTHS_MIN)


def _city_clause(value: str):
    """城市筛选条件：归一 + 分隔符前缀兜底，筛选与清理必须同一口径。"""
    city = normalize_city(value)[0] or value.strip()
    return or_(Job.city == city, Job.city.like(f"{city}·%"))


def _title_clause(title: str):
    """岗位名筛选条件：原文 + 同族别名（`like_safe_aliases`，中文与混合词，上限 20）。

    只看原文时，用户选「大模型应用开发」，标题写成「LLM 应用工程师」的岗位搜不出来，
    看起来像"库里没有"，实际是同一岗位换了叫法。

    旧实现只取 `family_aliases()[:3]`（纯中文前 3 个），后果是**族名覆盖不到同族的
    主流写法**：选「后端开发」命不中「Java开发」「Python后端」，选「大模型应用开发」
    命不中「LLM应用工程师」「AIGC应用开发」「Agent开发」—— 而这些恰恰是库里最多的写法。
    现在改成取「LIKE 安全的全部别名」，裸英文（java / go / pm）仍排除在外。
    """
    cond = Job.job_title.like(f"%{title}%")
    family = family_of(title)
    if family:
        for alias in like_safe_aliases(family):
            if alias != title:
                cond = cond | Job.job_title.like(f"%{alias}%")
    return cond

def _count_skills(db: Session, *conditions) -> dict:
    """
    统计技能词频（skills 字段为分号分隔）。
    可传入额外过滤条件，如 _count_skills(db, Job.platform == "BOSS直聘")。

    拆分走 `split_skills`：历史数据里有「、」「,」分隔的行，按分号硬切会把
    「Java、Spring Boot」整串算成一个技能，词频榜上永远排第一。
    """
    query = db.query(Job.skills).filter(Job.skills.isnot(None), Job.skills != "")
    for cond in conditions:
        query = query.filter(cond)
    counter = {}
    for (skills_str,) in query.all():
        for s in split_skills(skills_str):
            counter[s] = counter.get(s, 0) + 1
    return counter


def _top_skills(db: Session, top_n: int, *conditions) -> list:
    """技能词频 Top N，返回 [(skill, count)] 按词频降序"""
    counter = _count_skills(db, *conditions)
    return sorted(counter.items(), key=lambda x: x[1], reverse=True)[:top_n]


# 允许前端指定排序的列白名单（未命中则回落 created_at）
_SORTABLE_COLUMNS = {
    "created_at": Job.created_at,
    "id": Job.id,
    "salary_min": Job.salary_min,
    "salary_max": Job.salary_max,
    "publish_date": Job.publish_date,
}


def _family_key(value: str) -> str | None:
    """岗位族入参 → 族 key。

    三种写法都要认：key（`backend`）、展示名（`后端开发`）、以及直接给标题原文
    （`Java开发`）—— 前端下拉给前两种，URL 参数/手输可能是第三种。
    认不出返回 None，调用方按「查不到」处理，而不是悄悄退化成不过滤。
    """
    raw = (value or "").strip()
    if not raw:
        return None
    if raw in FAMILIES:
        return raw
    return label_family(raw) or family_of(raw)


def query_jobs(db: Session, filters: JobFilter) -> JobListResponse:
    """
    岗位筛选查询 - 支持平台、城市、关键词、学历、薪资、技能
    """
    query = db.query(Job)

    # 平台筛选
    if filters.platform:
        query = query.filter(Job.platform == filters.platform)

    # 城市筛选：入库已归一，但存量数据还留着「北京·朝阳区」这种写法，
    # 只做等值匹配会让统计图点过来的「北京」少一截，所以补一个分隔符前缀兜底
    if filters.city:
        query = query.filter(_city_clause(filters.city))

    # 岗位名称筛选（模糊 + 岗位族扩展）：与 keyword 分开，前者只命中岗位名，
    # 后者会把公司名与技能一起带上，混在一个参数里无法精确表达意图。
    # 选「后端开发」时，标题写「Java开发」「服务端开发」的同族岗位也要出现。
    if filters.job_title:
        query = query.filter(_title_clause(filters.job_title))

    # 岗位族筛选：直接命中入库时算好的 `job_family` 列（族规则改过要跑回填脚本）。
    # 认不出的族给一个不可能命中的值，而不是放开条件 —— 「选了族却看到全库」
    # 比「看到空表」更难排查。
    if filters.job_family:
        key = _family_key(filters.job_family) or "__none__"
        query = query.filter(Job.job_family == key)

    # 关键词搜索 (岗位名 / 公司名 / 技能)
    if filters.keyword:
        kw = f"%{filters.keyword}%"
        query = query.filter(
            (Job.job_title.like(kw)) |
            (Job.company.like(kw)) |
            (Job.skills.like(kw))
        )

    # 学历筛选
    if filters.education:
        query = query.filter(Job.education.like(f"%{filters.education}%"))

    # 经验筛选
    if filters.experience:
        query = query.filter(Job.experience == filters.experience)

    # 岗位类型筛选（走规范名：选「外包」时，存量里的「合同工/劳务派遣」也要命中）
    if filters.job_type:
        query = query.filter(Job.job_type.in_(job_type_aliases(filters.job_type)))

    # 工作方式筛选（与类型正交：选「远程」不会把实习岗排除掉）
    if filters.work_mode:
        query = query.filter(Job.work_mode == filters.work_mode)

    # 薪资范围筛选（月薪）
    if filters.salary_min is not None:
        query = query.filter(Job.salary_max >= filters.salary_min)
    if filters.salary_max is not None:
        query = query.filter(Job.salary_min <= filters.salary_max)

    # 技能筛选：先对齐规范名，库里存的是 Kubernetes / Spring Boot 而不是 k8s / springboot
    skill = canonical_skill(filters.skill or "")
    if skill:
        query = query.filter(Job.skills.like(f"%{skill}%"))

    # 总数
    total = query.count()

    # 排序：用白名单映射，不用 getattr 反射，
    # 防止通过 sort_by 枚举到 Job 模型的非公开属性
    sort_col = _SORTABLE_COLUMNS.get(filters.sort_by, Job.created_at)
    order = desc(sort_col) if filters.sort_order == "desc" else asc(sort_col)
    # 必须带唯一键兜底：created_at 在同批采集里大量重复、salary_min 有大量 NULL，
    # 单列排序时 MySQL 不保证稳定序 —— offset 翻页会重复或漏行（用户看到「第 2 页
    # 出现了第 1 页的岗位」）。id 唯一，作为最终 tie-breaker 保证全序。
    query = query.order_by(order, Job.id.desc())

    # 分页
    offset = (filters.page - 1) * filters.page_size
    items = query.offset(offset).limit(filters.page_size).all()

    return JobListResponse(
        total=total,
        page=filters.page,
        page_size=filters.page_size,
        pages=(total + filters.page_size - 1) // filters.page_size,
        items=[JobResponse(**j.to_dict()) for j in items],
    )


def get_job_detail(db: Session, job_id: int) -> dict:
    """获取单个岗位详情"""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        return None
    return job.to_dict()


def _rebuild_bm25_after_delete(db: Session) -> None:
    """
    删除岗位后重建 BM25 稀疏索引。

    为什么必须有：`delete_jobs_from_chroma` 只清向量库，**BM25 是独立的 pickle 文件，
    不会自动感知 MySQL 的删除**。留着旧索引的后果是稀疏召回返回已删除的 job_id ——
    幽灵岗位进入 RRF 融合结果，下游按 id 查 MySQL 查不到，检索质量下降却没有报错。

    批量删除时**只在全部批次结束后调一次**：每批都重建等于把 739 条索引重算 N 遍，
    而中间状态本来就不需要一致。

    失败只告警：删除已经 commit，索引落后可以用 sync_hybrid_index.py 补救。
    """
    from core.config import settings

    if not getattr(settings, "HYBRID_SEARCH_ENABLED", False):
        return
    try:
        from services.rag.sparse_retriever import build_bm25_index_from_db

        docs = build_bm25_index_from_db(db)
        logger.info(f"删除后 BM25 索引重建: {docs} 篇")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            f"删除后 BM25 索引重建失败（稀疏召回可能返回已删岗位）: "
            f"{type(exc).__name__}: {exc}"
        )


def delete_job(db: Session, job_id: int) -> bool:
    """
    删除单个岗位 - 同时联动清理 ChromaDB 向量。
    返回是否删除成功。
    """
    from services.rag.rag_service import delete_job_from_chroma

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        return False

    # 批量/单条删除都要先清引用行：match_results/user_behaviors 的外键是 NO ACTION
    purge_job_references(db, [job.id])
    db.delete(job)
    db.commit()

    # 联动清理 ChromaDB（失败可忽略，下次 sync 会修正）
    delete_job_from_chroma(job_id)
    _rebuild_bm25_after_delete(db)
    return True


def delete_jobs_batch(db: Session, job_ids: list[int]) -> int:
    """
    批量删除岗位 - 同时联动清理 ChromaDB 向量。
    返回实际删除数量。
    """
    from services.rag.rag_service import delete_jobs_from_chroma

    if not job_ids:
        return 0

    jobs = db.query(Job).filter(Job.id.in_(job_ids)).all()
    if not jobs:
        return 0

    deleted_ids = [j.id for j in jobs]
    purge_job_references(db, deleted_ids)
    for j in jobs:
        db.delete(j)
    db.commit()

    # 联动清理 ChromaDB
    delete_jobs_from_chroma(deleted_ids)
    _rebuild_bm25_after_delete(db)
    return len(deleted_ids)


def validate_delete_criteria(criteria) -> None:
    """校验批量删除条件。三条铁律，任一条不满足直接 400。

    1. 至少给一个条件 —— 否则等于「删全表」，前端少传参数就能触发；
    2. 日期范围不能倒置 —— 倒置会查不到行，用户以为删了实际没事；
    3. `older_than_days` 与日期范围不能混用 —— 两种口径叠加时谁都算不清删了哪批。
    """
    from core.exceptions import BadRequestException

    if not criteria.has_condition():
        raise BadRequestException("请至少指定一个删除条件（勾选岗位、日期、日期范围或平台/城市）")
    if criteria.created_from and criteria.created_to and criteria.created_from > criteria.created_to:
        raise BadRequestException("开始日期不能晚于结束日期")
    if criteria.older_than_days and (criteria.created_from or criteria.created_to):
        raise BadRequestException("「N 天前」与日期范围不能同时使用，请二选一")


def build_delete_query(db: Session, criteria):
    """把删除条件翻译成 Query（预览与执行共用，避免两套口径）。"""
    query = db.query(Job)
    if criteria.job_ids:
        return query.filter(Job.id.in_(criteria.job_ids))
    if criteria.platform:
        query = query.filter(Job.platform == criteria.platform)
    if criteria.city:
        query = query.filter(_city_clause(criteria.city))
    if criteria.keyword:
        kw = f"%{criteria.keyword}%"
        query = query.filter(
            (Job.job_title.like(kw)) | (Job.company.like(kw)) | (Job.skills.like(kw))
        )
    if criteria.created_from:
        query = query.filter(Job.created_at >= datetime.combine(criteria.created_from, time.min))
    if criteria.created_to:
        # 含当天：用户选「到今天」时，今天的岗位不应该留到明天再删
        query = query.filter(Job.created_at <= datetime.combine(criteria.created_to, time.max))
    if criteria.older_than_days:
        query = query.filter(
            Job.created_at < datetime.now() - timedelta(days=criteria.older_than_days)
        )
    return query


def publish_date_coverage(db: Session) -> dict:
    """
    发布日期覆盖率：有多少岗位真的能按发布日判断过期。

    第 38 轮取证：636 行里只有 28 行（4.4%）有 `publish_date`。这个数字必须让
    用户在「按日期清理」之前看到 —— 否则他会以为按发布日清理掉的是「过期岗位」，
    实际是按入库时间清理，只是自己不知道。
    """
    from services.publish_date import parse_publish_date

    total = db.query(func.count(Job.id)).scalar() or 0
    raws = [
        row[0]
        for row in db.query(Job.publish_date)
        .filter(Job.publish_date.isnot(None), Job.publish_date != "")
        .all()
    ]
    parsed = sum(1 for raw in raws if parse_publish_date(raw))

    return {
        "total": total,
        "with_publish_date": len(raws),
        "parsable": parsed,
        # 保留一位小数：4.4% 和 5% 对「能不能按发布日清理」是两个结论
        "coverage_percent": round(parsed * 100 / total, 1) if total else 0.0,
        "basis": "created_at",
        "note": (
            "当前清理按「入库时间」判断过期：可解析发布日期的岗位仅占 "
            f"{round(parsed * 100 / total, 1) if total else 0.0}%。"
            "发布日缺失时以入库时间为准，不会把「不知道发布日」当成「很早就发布」"
        ),
    }


def preview_delete(db: Session, criteria, sample_size: int = 5) -> dict:
    """预览：命中多少条 + 前几条样例（不含 IDs 全量，避免大响应）。"""
    query = build_delete_query(db, criteria)
    count = query.count()
    samples = [
        {
            "id": j.id,
            "job_title": j.job_title,
            "company": j.company,
            "city": j.city,
            "platform": j.platform,
            "publish_date": j.publish_date or None,
            "created_at": str(j.created_at) if j.created_at else None,
        }
        for j in query.order_by(Job.created_at.desc()).limit(sample_size).all()
    ]
    # 删除是不可逆操作：连「按什么时间口径删」也一起下发
    return {"count": count, "samples": samples, "date_basis": publish_date_coverage(db)}


def purge_job_references(db: Session, job_ids: list) -> dict:
    """
    删除岗位前，先清掉所有引用这些岗位的行。

    为什么必须显式做：`match_results.job_id` 与 `user_behaviors.job_id` 的外键
    都是 **NO ACTION**（MySQL 实际行为等于 RESTRICT，见第 39 轮
    `information_schema.REFERENTIAL_CONSTRAINTS` 取证）。只要有一个用户匹配过
    或被推荐的岗位产生过浏览/收藏行为，直接 `DELETE FROM jobs` 就会抛
    `IntegrityError 1451`，整批清理中断——管理员看到的是 500。

    这里不依赖 `ON DELETE CASCADE`：已有表的约束改不了（`create_all` 不会改表），
    而且级联删除是「看不见的删除」，显式清理能把删了多少条记录下来。
    """
    from models.resume import MatchResult
    from models.user_profile import UserBehavior

    if not job_ids:
        return {"match_results": 0, "user_behaviors": 0}

    matches = (
        db.query(MatchResult)
        .filter(MatchResult.job_id.in_(job_ids))
        .delete(synchronize_session=False)
    )
    behaviors = (
        db.query(UserBehavior)
        .filter(UserBehavior.job_id.in_(job_ids))
        .delete(synchronize_session=False)
    )
    return {"match_results": matches or 0, "user_behaviors": behaviors or 0}


def delete_jobs_by_criteria(db: Session, criteria, chunk_size: int = 500) -> dict:
    """按条件删除岗位，分批 commit 并同步清理 ChromaDB 向量。

    分批是为了不让一次 DELETE 锁表太久——清理三万条旧数据时，单事务会拖住整个库。
    向量清理放在每批之后：MySQL 已删、向量没删时，RAG 会召回不存在的岗位。
    每批还先清 `match_results` / `user_behaviors` 的引用行，否则外键会挡住 DELETE。
    """
    from services.rag.rag_service import delete_jobs_from_chroma

    ids = [row[0] for row in build_delete_query(db, criteria).with_entities(Job.id).all()]
    if not ids:
        return {"deleted_count": 0, "match_results_deleted": 0, "user_behaviors_deleted": 0}

    deleted = 0
    matches_deleted = 0
    behaviors_deleted = 0
    for start in range(0, len(ids), chunk_size):
        chunk = ids[start:start + chunk_size]
        purged = purge_job_references(db, chunk)
        matches_deleted += purged["match_results"]
        behaviors_deleted += purged["user_behaviors"]
        db.query(Job).filter(Job.id.in_(chunk)).delete(synchronize_session=False)
        db.commit()
        delete_jobs_from_chroma(chunk)
        deleted += len(chunk)

    # 索引重建放在全部批次之后：每批都重建等于把整份索引重算 N 遍，
    # 而中间态本来就不需要一致
    _rebuild_bm25_after_delete(db)
    return {
        "deleted_count": deleted,
        "match_results_deleted": matches_deleted,
        "user_behaviors_deleted": behaviors_deleted,
    }


def delete_crawl_task(db: Session, task_id: int, cascade_jobs: bool = True) -> dict:
    """
    删除采集任务。

    cascade_jobs=True: 同时删除该任务采集的所有岗位（默认）
    cascade_jobs=False: 仅删任务记录，岗位保留（crawl_task_id 会被置 NULL）
    """
    from services.rag.rag_service import delete_jobs_from_chroma
    from models.job import CrawlTask

    task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
    if not task:
        return None

    jobs_count = 0
    purged = {"match_results": 0, "user_behaviors": 0}
    if cascade_jobs:
        # 级联删除任务下的所有岗位
        jobs = db.query(Job).filter(Job.crawl_task_id == task_id).all()
        job_ids = [j.id for j in jobs]
        # 同 delete_jobs_by_criteria：外键是 NO ACTION，先清引用行再删，
        # 否则任务下只要有一个岗位被匹配过，整个任务删除就失败
        purged = purge_job_references(db, job_ids)
        for j in jobs:
            db.delete(j)
        jobs_count = len(job_ids)

    # 删除任务记录
    db.delete(task)
    db.commit()

    # 联动清理 ChromaDB
    if cascade_jobs and jobs_count > 0:
        delete_jobs_from_chroma(job_ids)
        _rebuild_bm25_after_delete(db)

    return {
        "task_id": task_id,
        "jobs_deleted": jobs_count,
        "match_results_deleted": purged["match_results"],
        "user_behaviors_deleted": purged["user_behaviors"],
    }


def _family_title_groups(title_rows: list, max_groups: int = 40, max_titles: int = 30) -> list[dict]:
    """
    岗位下拉的「按族分组」视图（**分组，不是合并**）。

    差距 #43 的原诉求是「一个岗位族只出现一次」。第 35 轮取证后改成
    「同族归到同一个选项组」，原因是合并会破坏筛选正确性：

      - 族名「后端开发」要覆盖 `Java开发` / `Go开发`，只能靠 LIKE 英文别名；
      - 但 `LIKE '%go%'` 会命中 django、google、mongo 这类标题；
      - 不过滤英文别名，真正的 Java / Go 岗位又漏掉。

    也就是说合并后的筛选结果「要么漏、要么脏」，比下拉多几行更糟。
    所以只做组织方式改进：同族归组（选中值仍是原写法），筛选语义零变化。

    返回 `[{label: 族名, key: 族 key, crawl_keywords: [采集搜索词],
    count: 组内岗位数, titles: [{value, count}]}]`，
    认不出族的标题自成一组（label 用原文，key 为空，crawl_keywords 只有它自己）。

    `crawl_keywords` 是「选了这个族，采集时实际会搜哪几个词」的**预览**：
    采集侧按族展开 3 个写法，界面必须把它显示出来，不能偷偷多发请求。
    """
    groups: dict[str, dict] = {}
    for title, count in title_rows:
        key = family_of(title)
        label = family_name(key) if key else title
        group = groups.setdefault(
            label,
            {"label": label, "key": key or "", "count": 0, "titles": [],
             "crawl_keywords": list(crawl_keywords(key)) if key else [title]},
        )
        group["count"] += count
        group["titles"].append({"value": title, "count": count})

    ordered = sorted(groups.values(), key=lambda g: g["count"], reverse=True)[:max_groups]
    for group in ordered:
        group["titles"].sort(key=lambda t: t["count"], reverse=True)
        group["titles"] = group["titles"][:max_titles]
    return ordered


def get_filter_options(db: Session) -> dict:
    """
    获取筛选下拉选项 - 前端下拉框 / 采集表单的数据源

    返回的每一项都来自库里真实存在的数据（除 experiences / job_types 是固定枚举）。
    附带 `*_counts`：下拉框里直接显示「BOSS直聘 · 128」，用户不用猜哪个选项有数据。

    job_titles 是 v3.0 新增：前端的「岗位」筛选与采集关键词候选都基于它，
    此前采集页的关键词/城市是写死在 JS 里的，与库内数据完全脱节。
    """
    # 平台列表（按岗位数降序，最常用的平台排在最前）
    platform_rows = (
        db.query(Job.platform, func.count(Job.id))
        .filter(Job.platform.isnot(None), Job.platform != "")
        .group_by(Job.platform)
        .order_by(func.count(Job.id).desc())
        .all()
    )
    platforms = [p for p, _ in platform_rows]
    platform_counts = {p: n for p, n in platform_rows}

    # 城市列表（按岗位数降序，归一后合并计数）
    # 库里可能有「北京」和「北京·朝阳区」两种写法，直接 group_by 下拉会出现两行、
    # 两份数字；「全国/不限/远程」这类没有单一城市归属的值也不进下拉 ——
    # 选了只会得到一堆不可比的结果。数据本身保留，只是不做城市维度统计。
    raw_city_rows = (
        db.query(Job.city, func.count(Job.id))
        .filter(Job.city.isnot(None), Job.city != "")
        .group_by(Job.city)
        .all()
    )
    city_counter = {}
    for raw_city, count in raw_city_rows:
        city = normalize_city(raw_city)[0]
        if not is_city_value(city):
            continue
        city_counter[city] = city_counter.get(city, 0) + count
    cities = sorted(city_counter, key=lambda c: city_counter[c], reverse=True)
    city_counts = {c: city_counter[c] for c in cities}

    # 岗位名称计数：这里取全量（不 limit），一次查询同时服务两个视图——
    # ① job_titles 原写法 top 60（采集关键词候选，需要精确写法）
    # ② job_family_titles 族聚合 top 60（岗位筛选下拉，同族只出现一次）
    # 先 limit 再聚合会漏掉长尾写法，导致族的 count 偏小、排序错位。
    title_rows = (
        db.query(Job.job_title, func.count(Job.id))
        .filter(Job.job_title.isnot(None), Job.job_title != "")
        .group_by(Job.job_title)
        .order_by(func.count(Job.id).desc())
        .all()
    )
    job_titles = [t for t, _ in title_rows[:60]]
    job_family_groups = _family_title_groups(title_rows)

    # 采集页的族候选：族表**全集**（含库里 0 条的族），与筛选下拉故意不同源。
    # 筛选下拉只能用「库内有的族」（选 0 条的族会筛出空列表，像 bug）；
    # 采集要的是反过来 —— 库里没有的族才更需要采，不给候选就只能手输关键词，
    # 而手输的词不会展开（展开只认恰为族名的词），一个新族会永远采不进来。
    # 条数按**标题现算**（与上面 `job_family_groups` 同一口径），不查 job_family 列：
    # 列是入库时算好存的，历史行/导入行可能还是 NULL，按列统计会少算，
    # 于是采集页把「已经采过 100 条的族」显示成 0 条
    family_counts: dict[str, int] = {}
    for title, cnt in title_rows:
        key = family_of(title)
        if key:
            family_counts[key] = family_counts.get(key, 0) + int(cnt or 0)
    crawl_family_groups = sorted(
        ({**opt, "count": family_counts.get(opt["key"], 0)} for opt in crawl_family_options()),
        # 有数据的族排前面（stable sort：0 条的保持族表顺序），
        # 界面上「已经采过的族」和「还没采的族」一眼能分开
        key=lambda g: -g["count"],
    )

    # 学历列表
    educations = [
        r[0] for r in db.query(Job.education)
        .filter(Job.education.isnot(None), Job.education != "")
        .distinct().all()
    ]

    # 技能 Top 30
    top_skills = _top_skills(db, 30)

    # 经验分类（与 normalize_experience 的落库取值一致；漏掉「在校」会让实习岗无法按经验筛）
    experiences = ["在校", "应届", "1年以下", "1-3年", "3-5年", "5-10年", "10年以上"]

    # 岗位类型 / 工作方式：**唯一真源**在 services/salary_parser.py。
    # 这里曾经写死 ["实习","校招","社招"]，而 Dashboard 饼图画的是库里的全部取值，
    # 于是图上能看到「外包/兼职/远程」、下拉里没有 —— 用户点了筛出 0 条。
    job_types = list(JOB_TYPES)
    work_modes = list(WORK_MODES)

    # 公司规模
    company_sizes = [
        r[0] for r in db.query(Job.company_size)
        .filter(Job.company_size.isnot(None), Job.company_size != "")
        .distinct().all()
    ]

    return {
        "platforms": platforms,
        "platform_counts": platform_counts,
        "cities": cities,
        "city_counts": city_counts,
        "job_titles": job_titles,
        "job_family_groups": job_family_groups,
        "crawl_family_groups": crawl_family_groups,
        "educations": educations,
        "experiences": experiences,
        "job_types": job_types,
        "work_modes": work_modes,
        "company_sizes": company_sizes,
        "skills": [s[0] for s in top_skills],
    }


def get_skill_stats(db: Session, top_n: int = 20) -> list:
    """技能词频统计"""
    return [SkillStat(skill=s, count=c) for s, c in _top_skills(db, top_n)]


def get_city_stats(db: Session, top_n: int = 20) -> list:
    """
    城市岗位数量统计（归一后合并计数）。

    ★ limit 必须放在归并之后：SQL 层先 limit 20 再合并，
    「北京」和「北京·朝阳区」会各占一个名额，合并完只剩十几条，
    图上柱子数直接对不上。
    """
    raw_rows = (
        db.query(Job.city, func.count(Job.id))
        .group_by(Job.city)
        .all()
    )
    counter = {}
    for raw_city, count in raw_rows:
        city = normalize_city(raw_city)[0]
        if not is_city_value(city):
            continue
        counter[city] = counter.get(city, 0) + count

    ranked = sorted(counter.items(), key=lambda x: x[1], reverse=True)[:top_n]
    return [CityStat(city=c, count=n) for c, n in ranked]


def get_salary_stats(db: Session, min_samples: int = 3,
                     job_type: str | None = None, family: str | None = None) -> list:
    """
    各城市薪资统计：分位 + 样本量（归一后合并）。

    **口径全部委托 `services.salary_stats.aggregate`**：去重（公司 + 规范标题 + 城市）、
    薪资下限 3000、按年发薪月数折算月等效、组内取中位、P25/P50/P75。历史实现是本文件里独立算一遍
    （不过滤类型、不去重、无下限、只有均值+中位数），结果与顾问线同一批库相差 25%
    —— 上海 20000 vs 25000 就是这么来的。两套数字并存比数字本身不准更糟。

    为什么必须有分位而不只是均值：均值会被少数高薪岗拉偏（实测兼职 2 条薪资、
    月中点 47500，`sum/n` 直接被单点拉爆）。招聘平台的标准展示是「分位 + 样本量」。

    `job_type` 传 None 表示全量五值混算（主站默认口径：回答「这个城市全市场给多少」）；
    传「社招」「校招」则只看该身份。

    `family` 是岗位大类：可传 key（`backend`）也可传中文名（`后端开发`），
    内部统一转 key 后按 `jobs.job_family` 过滤。**大类 × 城市交叉后样本会明显变小**
    （实测除「大模型应用」外多数格子 3~20 条），所以 `count` / `sufficient` 必须一起展示。

    为什么保留 min_samples 门槛：3 条样本算出来的中位数没有统计意义，
    但不能悄悄丢掉这些城市 —— 与 `sufficient`（是否够 20 条）是两个问题。
    """
    query = (
        db.query(
            Job.city, Job.company, Job.job_title,
            Job.salary_min, Job.salary_max, Job.platform, Job.job_type,
            # 年发薪月数必须一起取：月等效在 aggregate 里一次算完，
            # 少取这一列，13/14/15 薪的岗位就按 12 薪参与混算（低估 8%~25%）
            Job.salary_months,
        )
        .filter(
            Job.salary_min.isnot(None),
            Job.salary_max.isnot(None),
            # 脏值下限：库里混有「算法设计-数控系统 1500-2500」这类非目标岗位
            Job.salary_min >= MIN_SALARY,
        )
    )
    if job_type:
        query = query.filter(Job.job_type.in_(job_type_aliases(job_type)))
    if family:
        # 中文名与 key 都收：前端下拉给的是中文名，接口文档给的是 key，
        # 让调用方不用记两套。识别不出就按原样匹配（查不到即空，不静默变成全量）
        query = query.filter(Job.job_family == (family_of(family) or family))

    by_city: dict[str, list[dict]] = {}
    for (raw_city, company, title, salary_min, salary_max, platform, jtype,
         salary_months) in query.all():
        city = normalize_city(raw_city)[0]
        if not is_city_value(city):
            continue
        by_city.setdefault(city, []).append({
            "city": city,
            "company": company,
            "title": title,
            "salary_min": salary_min,
            "salary_max": salary_max,
            "salary_months": salary_months,
            "platform": platform,
            "job_type": jtype,
        })

    stats = []
    for city, items in by_city.items():
        agg = aggregate(items, city=city, min_samples=DEFAULT_MIN_N)
        if agg["n"] < min_samples:
            continue
        stats.append(
            SalaryStat(
                city=city,
                avg_min=agg["avg_min"] or 0,
                avg_max=agg["avg_max"] or 0,
                count=agg["n"],
                median=agg["p50"],
                p25=agg["p25"],
                p75=agg["p75"],
                mean_mid=agg["mean_mid"],
                sufficient=agg["sufficient"],
                months_adjusted=agg["months_adjusted"],
            )
        )
    stats.sort(key=lambda s: s.median or 0, reverse=True)
    return stats


def get_salary_family_stats(db: Session, job_type: str | None = None) -> dict:
    """可筛选的岗位大类清单（带各族薪资样本行数）。

    **不能复用 `_family_title_groups` 的 count**：那是全量标题计数，包含面议、
    实习、无薪资的岗位；拿它做下拉会出现「选了某个族却是一张空图」。
    这里用与 `get_salary_stats` 完全相同的薪资口径（薪资非空 + 下限 3000 + 用工身份），
    保证「下拉里出现了，就至少有一个样本」。

    返回的 `count` 是原始行数：族内去重要在 Python 侧做（`canonical_title`），
    SQL 表达不了，所以不等于统计图的 n。前端只用它判断有无样本，不展示数字。
    """
    query = (
        db.query(Job.job_family, func.count(Job.id))
        .filter(
            Job.salary_min.isnot(None),
            Job.salary_max.isnot(None),
            Job.salary_min >= MIN_SALARY,
        )
    )
    if job_type:
        query = query.filter(Job.job_type.in_(job_type_aliases(job_type)))
    rows = query.group_by(Job.job_family).order_by(func.count(Job.id).desc()).all()

    families = []
    unclassified = 0
    total = 0
    for key, count in rows:
        n = int(count or 0)
        total += n
        if not key:
            unclassified = n
            continue
        families.append({"key": key, "name": family_name(key) or key, "count": n})

    return {"families": families, "unclassified": unclassified, "total": total}


def get_platform_stats(db: Session) -> list:
    """各平台岗位数量统计"""
    results = (
        db.query(Job.platform, func.count(Job.id))
        .group_by(Job.platform)
        .order_by(func.count(Job.id).desc())
        .all()
    )
    return [PlatformStat(platform=p, count=n) for p, n in results]


def get_dashboard_stats(db: Session) -> dict:
    """仪表盘汇总数据"""
    total = db.query(Job).count()

    # 岗位类型分布：读取时也要过 canonical_job_type。
    # 存量数据里还有「全职/合同工/劳务派遣/远程」，不归一会让饼图同时出现
    # 「外包」和「合同工」两个语义相同的扇区（判定层已经合并，读侧必须跟上）。
    raw_type_rows = (
        db.query(Job.job_type, func.count(Job.id))
        .filter(Job.job_type.isnot(None))
        .group_by(Job.job_type)
        .all()
    )
    type_counter = {}
    for raw_type, count in raw_type_rows:
        job_type = canonical_job_type(raw_type)
        if not job_type:
            continue
        type_counter[job_type] = type_counter.get(job_type, 0) + count
    # 固定按 JOB_TYPES 顺序输出，颜色在饼图上才稳定（不然每次刷新扇区颜色乱跳）
    type_stats = [(t, type_counter[t]) for t in JOB_TYPES if type_counter.get(t)]

    # 工作方式分布（与类型正交，远程不再是 job_type 的一个扇区）
    work_mode_rows = (
        db.query(Job.work_mode, func.count(Job.id))
        .filter(Job.work_mode.isnot(None))
        .group_by(Job.work_mode)
        .all()
    )
    work_mode_stats = {m: n for m, n in work_mode_rows}

    # 今日新增
    from datetime import datetime, timedelta
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = db.query(Job).filter(Job.created_at >= today).count()

    # 平台数量
    platform_count = db.query(Job.platform).distinct().count()

    # 薪资区间分布：一条 CASE WHEN 分组，不再逐桶 COUNT。
    # 原来 6 个区间 = 6 次全表 COUNT，首页每刷新一次就是 6 次往返。
    salary_ranges = [
        ("0-5K", 0, 5000),
        ("5K-10K", 5000, 10000),
        ("10K-15K", 10000, 15000),
        ("15K-25K", 15000, 25000),
        ("25K-40K", 25000, 40000),
        ("40K+", 40000, 999999),
    ]
    # 分档用**月等效**而不是月基薪：15-20K·15薪 的年包等价于 18.75-25K·12薪，
    # 按月基薪分桶会把它放在「15K-25K」，实际落在「15K-25K」上沿 —— 逐条算下来
    # 25% 的岗位会整体左移一档，看板读出来的「主流薪资带」比真实水平低
    month_equiv = _month_equiv(Job.salary_min)
    # 区间连续，「小于上界依次命中」与原来的 [low, high) 等价；最后一段走 else_
    bucket = case(
        *[(month_equiv < high, label) for label, _, high in salary_ranges[:-1]],
        else_=salary_ranges[-1][0],
    )
    bucket_rows = (
        db.query(bucket.label("bucket"), func.count(Job.id))
        .filter(Job.salary_min.isnot(None))
        .group_by(bucket)
        .all()
    )
    bucket_counts = {label: n for label, n in bucket_rows}
    salary_dist = [
        {"range": label, "count": bucket_counts.get(label, 0)}
        for label, _, _ in salary_ranges
    ]

    return {
        "total": total,
        "today_count": today_count,
        "platform_count": platform_count,
        "type_stats": {t: n for t, n in type_stats},
        "work_mode_stats": work_mode_stats,
        "salary_distribution": salary_dist,
    }


def get_skill_combinations(db: Session, top_n: int = 15) -> list:
    """技能组合分析：哪些技能经常一起出现"""
    all_skills = db.query(Job.skills).filter(Job.skills.isnot(None), Job.skills != "").all()

    # 统计技能对共现次数
    pair_counter = {}
    for (skills_str,) in all_skills:
        skills = split_skills(skills_str)
        # 只取前 5 个技能避免组合爆炸
        skills = skills[:5]
        for i in range(len(skills)):
            for j in range(i + 1, len(skills)):
                pair = tuple(sorted([skills[i], skills[j]]))
                pair_counter[pair] = pair_counter.get(pair, 0) + 1

    # 排序取 Top N
    result = sorted(pair_counter.items(), key=lambda x: x[1], reverse=True)[:top_n]
    return [{"skill_pair": f"{p[0]} + {p[1]}", "count": c} for p, c in result]


def get_platform_comparison(db: Session) -> list:
    """平台对比分析：各平台的岗位数、平均薪资、热门技能"""
    platforms = [r[0] for r in db.query(Job.platform).distinct().all()]
    result = []

    for platform in platforms:
        # 岗位数
        count = db.query(Job).filter(Job.platform == platform).count()

        # 平均薪资：同样按**月等效**平均。用月基薪平均会让「13 薪更多」的平台
        # 看起来给得更少（13 薪的 20K 年包 = 12 薪的 21.7K），正好把结论读反。
        # 下限与完整性与统计页同口径（>= MIN_SALARY 且上下限齐全）：
        # 否则 1500-2500 的脏岗会把均价拉低，缺 salary_max 的行只进下限不进上限，
        # 出现 avg_min > avg_max 的倒挂区间。
        avg_result = db.query(
            func.avg(_month_equiv(Job.salary_min)),
            func.avg(_month_equiv(Job.salary_max)),
        ).filter(
            Job.platform == platform,
            Job.salary_min.isnot(None),
            Job.salary_max.isnot(None),
            Job.salary_min >= MIN_SALARY,
        ).first()
        avg_min = round(avg_result[0], 0) if avg_result[0] else 0
        avg_max = round(avg_result[1], 0) if avg_result[1] else 0

        # 热门技能 Top 5
        top_skills = _top_skills(db, 5, Job.platform == platform)

        result.append({
            "platform": platform,
            "count": count,
            "avg_salary_min": avg_min,
            "avg_salary_max": avg_max,
            "top_skills": [s[0] for s in top_skills],
        })

    return result


def get_company_ranking(db: Session, top_n: int = 20) -> list:
    """热门公司排名"""
    results = (
        db.query(Job.company, func.count(Job.id))
        .filter(Job.company.isnot(None), Job.company != "")
        .group_by(Job.company)
        .order_by(func.count(Job.id).desc())
        .limit(top_n)
        .all()
    )
    return [{"company": c, "count": n} for c, n in results]
