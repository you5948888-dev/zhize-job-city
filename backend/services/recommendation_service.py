# -*- coding: utf-8 -*-
"""
个性化推荐服务
基于用户行为和偏好生成岗位推荐
"""
import json
import random
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, or_
from sqlalchemy.exc import IntegrityError

from core.config import settings
from core.logger import get_logger
from models.job import Job
from models.user_profile import UserProfile, UserBehavior
from services.job_service import _month_equiv
from services.salary_parser import job_type_aliases
from services.skill_extractor import split_skills

logger = get_logger("recommendation_service")


def get_or_create_profile(db: Session, user_id: int) -> UserProfile:
    """获取或创建用户画像

    首次访问时前端会并发拉「画像」和「偏好」，两个请求都走到这里，
    先查后插会撞上 user_profiles.user_id 的唯一索引。
    撞了就回滚再读一次 —— 结果是一样的，没必要把 500 抛给用户。
    """
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()

    if not profile:
        profile = UserProfile(user_id=user_id)
        db.add(profile)
        try:
            db.commit()
            db.refresh(profile)
            logger.info(f"创建用户画像: user_id={user_id}")
        except IntegrityError:
            db.rollback()
            profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()

    return profile


def record_behavior(db: Session, user_id: int, job_id: Optional[int] = None, 
                   behavior_type: str = "view", search_keyword: Optional[str] = None,
                   duration: Optional[int] = None):
    """
    记录用户行为
    
    Args:
        db: 数据库会话
        user_id: 用户ID
        job_id: 岗位ID
        behavior_type: 行为类型 (view/apply/collect/search)
        search_keyword: 搜索关键词
        duration: 浏览时长(秒)
    """
    # 记录行为
    behavior = UserBehavior(
        user_id=user_id,
        job_id=job_id,
        behavior_type=behavior_type,
        search_keyword=search_keyword,
        duration=duration,
    )
    db.add(behavior)
    
    # 更新画像统计
    profile = get_or_create_profile(db, user_id)
    
    # 注意：JSON 列必须「赋新 list」。直接 append 到 `profile.xxx_jobs`
    # 再赋回同一个对象，SQLAlchemy 判定「没变化」不写库，表现为只记下第一条。
    if behavior_type == "view":
        profile.total_views += 1
        viewed = list(profile.viewed_jobs or [])
        if job_id and job_id not in viewed:
            viewed.append(job_id)
        # 只保留最近 500 条
        profile.viewed_jobs = viewed[-500:]
    
    elif behavior_type == "apply":
        profile.total_applies += 1
        applied = list(profile.applied_jobs or [])
        if job_id and job_id not in applied:
            applied.append(job_id)
        profile.applied_jobs = applied[-200:]
    
    elif behavior_type == "collect":
        collected = list(profile.collected_jobs or [])
        if job_id and job_id not in collected:
            collected.append(job_id)
        profile.collected_jobs = collected[-200:]
        # 口径统一为「已收藏岗位数」：以前每次点收藏都 +1，重复收藏会让
        # 「收藏岗位」比实际列表大，且没有任何路径能把它降回来
        profile.total_collections = len(profile.collected_jobs)
    
    elif behavior_type == "search" and search_keyword:
        keywords = list(profile.search_keywords or [])
        keywords.append(search_keyword)
        # 只保留最近 100 个搜索词
        profile.search_keywords = keywords[-100:]
    
    db.commit()


def analyze_user_preferences(db: Session, user_id: int) -> Dict[str, Any]:
    """
    分析用户偏好
    
    基于用户行为数据推断偏好
    """
    profile = get_or_create_profile(db, user_id)
    
    # 获取用户浏览/收藏的岗位
    viewed_job_ids = (profile.viewed_jobs or [])[-50:]  # 最近 50 条
    collected_job_ids = profile.collected_jobs or []
    
    all_job_ids = list(set(viewed_job_ids + collected_job_ids))
    
    if not all_job_ids:
        return {
            "preferred_cities": profile.preferred_cities or [],
            "preferred_skills": profile.preferred_skills or [],
            "preferred_job_types": profile.preferred_job_types or [],
            "confidence": "low",
        }
    
    # 查询这些岗位的特征
    jobs = db.query(Job).filter(Job.id.in_(all_job_ids)).all()
    
    # 统计城市偏好
    city_counts = {}
    for job in jobs:
        city = job.city or "未知"
        city_counts[city] = city_counts.get(city, 0) + 1
    preferred_cities = sorted(city_counts.keys(), key=lambda x: city_counts[x], reverse=True)[:5]
    
    # 统计技能偏好
    skill_counts = {}
    for job in jobs:
        # 统一拆分：库里是分号分隔，手写 replace("、", ",") 拆不出「;」，整串会被当成一个技能
        for skill in split_skills(job.skills):
            skill_counts[skill] = skill_counts.get(skill, 0) + 1
    preferred_skills = sorted(skill_counts.keys(), key=lambda x: skill_counts[x], reverse=True)[:10]
    
    # 统计岗位类型偏好
    type_counts = {}
    for job in jobs:
        job_type = job.job_type or "社招"
        type_counts[job_type] = type_counts.get(job_type, 0) + 1
    preferred_types = sorted(type_counts.keys(), key=lambda x: type_counts[x], reverse=True)[:3]
    
    # 更新画像
    if preferred_cities and not profile.preferred_cities:
        profile.preferred_cities = preferred_cities
    if preferred_skills and not profile.preferred_skills:
        profile.preferred_skills = preferred_skills
    if preferred_types and not profile.preferred_job_types:
        profile.preferred_job_types = preferred_types
    
    db.commit()
    
    return {
        "preferred_cities": preferred_cities,
        "preferred_skills": preferred_skills,
        "preferred_job_types": preferred_types,
        "city_stats": city_counts,
        "skill_stats": skill_counts,
        "type_stats": type_counts,
        "confidence": "high" if len(all_job_ids) >= 20 else "medium",
    }


def get_content_based_recommendations(db: Session, user_id: int, top_k: int = 10) -> List[Dict]:
    """
    基于内容的推荐
    
    根据用户偏好推荐相似岗位
    """
    if top_k <= 0:
        return []
    profile = get_or_create_profile(db, user_id)
    # 显式设置的偏好优先：行为推断只填补「用户没设置」的维度，不能在明确指定城市/类型/
    # 技能后被浏览记录盖掉（否则画像卡片写北京，偏好分析与每日推荐却按杭州）。
    explicit = {
        "preferred_cities": list(profile.preferred_cities or []),
        "preferred_skills": list(profile.preferred_skills or []),
        "preferred_job_types": list(profile.preferred_job_types or []),
    }
    preferences = analyze_user_preferences(db, user_id)
    effective = {
        key: explicit[key] or preferences.get(key, [])
        for key in explicit
    }

    # 构建查询
    query = db.query(Job)
    
    # 排除已投递的岗位
    applied_jobs = profile.applied_jobs or []
    if applied_jobs:
        query = query.filter(~Job.id.in_(applied_jobs))
    
    # 基于偏好筛选
    preferred_cities = effective.get("preferred_cities", [])
    preferred_skills = effective.get("preferred_skills", [])
    # 画像里可能存着旧取值（「全职」等）：不归一会永远匹配不到任何岗位
    preferred_types = []
    for raw_type in effective.get("preferred_job_types", []):
        for alias in job_type_aliases(raw_type):
            if alias not in preferred_types:
                preferred_types.append(alias)

    # 如果有城市偏好，优先推荐
    if preferred_cities:
        city_filters = [Job.city.like(f"%{city}%") for city in preferred_cities[:3]]
        query = query.filter(or_(*city_filters))
    
    # 如果有类型偏好
    if preferred_types:
        query = query.filter(Job.job_type.in_(preferred_types))

    # 期望薪资（差距 #58）：按「月等效」区间重叠过滤。
    # 与统计/看板共用 job_service._month_equiv（月基薪 × 年发薪月数 ÷ 12），
    # 否则 13 薪 19K 会被当作 19K 错杀/误留。0 或 None 表示不限；
    # 薪资未知（面议）无法判断是否匹配，保留而不臆断排除。
    expected_min = profile.salary_min
    expected_max = profile.salary_max
    if expected_min is not None and expected_min > 0:
        job_high = _month_equiv(func.coalesce(Job.salary_max, Job.salary_min))
        query = query.filter(or_(job_high >= expected_min, job_high.is_(None)))
    if expected_max is not None and expected_max > 0:
        job_low = _month_equiv(func.coalesce(Job.salary_min, Job.salary_max))
        query = query.filter(or_(job_low <= expected_max, job_low.is_(None)))
    
    # 获取结果
    jobs = query.order_by(desc(Job.created_at)).limit(top_k * 3).all()
    
    # 计算推荐分数
    recommendations = []
    for job in jobs:
        score = 50.0  # 基础分
        
        # 技能匹配加分：按拆分后的技能整词比较，不能把技能拼成一串做子串匹配
        # （否则偏好 Go 会命中只有 Django 的岗位，且与推荐理由口径不一致）
        matched_skills = _matched_skills(job, preferred_skills)
        if matched_skills:
            score += 5 * len(matched_skills)
        
        # 城市匹配加分
        if job.city and preferred_cities:
            for city in preferred_cities:
                if city in job.city:
                    score += 10
                    break
        
        # 类型匹配加分
        if job.job_type and preferred_types:
            if job.job_type in preferred_types:
                score += 10
        
        # 最近发布加分
        if job.created_at:
            days_old = (datetime.now() - job.created_at).days
            if days_old <= 7:
                score += 15
            elif days_old <= 30:
                score += 10
        
        recommendations.append({
            "job_id": job.id,
            "job_title": job.job_title,
            "company": job.company,
            "city": job.city,
            "salary": job.salary or "面议",
            "job_type": job.job_type,
            "skills": job.skills,
            "recommendation_score": round(score, 1),
            "recommendation_reason": _generate_recommendation_reason(job, effective),
        })
    
    # 按分数排序
    recommendations.sort(key=lambda x: x["recommendation_score"], reverse=True)
    
    return recommendations[:top_k]


def _matched_skills(job: Job, preferred_skills: List[str]) -> List[str]:
    """岗位技能与偏好技能的交集：拆分后整词匹配、不区分大小写，保留偏好里的写法"""
    if not job.skills or not preferred_skills:
        return []
    job_skills = {skill.strip().lower() for skill in split_skills(job.skills) if skill.strip()}
    if not job_skills:
        return []
    matched = []
    seen = set()
    for skill in preferred_skills:
        key = (skill or "").strip().lower()
        if key and key in job_skills and key not in seen:
            seen.add(key)
            matched.append(skill)
    return matched


def _generate_recommendation_reason(job: Job, preferences: Dict) -> str:
    """生成推荐理由"""
    reasons = []
    
    preferred_skills = preferences.get("preferred_skills", [])
    matched = _matched_skills(job, preferred_skills)
    if matched:
        reasons.append(f"技能匹配：{', '.join(matched[:3])}")
    
    preferred_cities = preferences.get("preferred_cities", [])
    if job.city and preferred_cities:
        for city in preferred_cities:
            if city in job.city:
                reasons.append(f"城市偏好：{city}")
                break
    
    if job.created_at:
        days_old = (datetime.now() - job.created_at).days
        if days_old <= 3:
            reasons.append("最新发布")
    
    return "；".join(reasons) if reasons else "综合推荐"


def get_similar_job_recommendations(db: Session, job_id: int, top_k: int = 5) -> List[Dict]:
    """
    相似岗位推荐
    
    基于当前岗位推荐相似岗位
    """
    from services.rag.rag_service import search_relevant_jobs
    
    # 获取当前岗位
    current_job = db.query(Job).filter(Job.id == job_id).first()
    if not current_job or top_k <= 0:
        return []
    
    # 构建查询文本
    query_parts = [current_job.job_title or ""]
    if current_job.skills:
        # 库里 skills 是分号分隔的，早先按逗号切会整串当成一个词喂给检索
        query_parts.extend(split_skills(current_job.skills)[:3])
    if current_job.city:
        query_parts.append(current_job.city)
    
    query_text = " ".join(query_parts)
    
    # 使用 RAG 检索相似岗位；检索不可用（向量库/依赖异常）时降级到同城/同公司，
    # 不能把整页推荐变成 500（下方原本就有降级路径，只是异常没走到它）
    similar_ids: List[int] = []
    try:
        similar_ids = search_relevant_jobs(query_text, top_k=top_k + 5) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"相似岗位检索失败，降级为同城/同公司: job_id={job_id} err={exc}")
    
    # 排除当前岗位
    similar_ids = [jid for jid in similar_ids if jid != job_id]
    
    # 按 RAG 返回的顺序取库内仍存在的岗位：`IN (...)` 不保序，
    # 直接查会按主键返回，相似度第 1 的岗位排到最后；失效 id 也不能占名额
    selected: List[Job] = []
    if similar_ids:
        rows = db.query(Job).filter(Job.id.in_(similar_ids)).all()
        by_id = {job.id: job for job in rows}
        for jid in similar_ids:
            job = by_id.get(jid)
            if job is not None:
                selected.append(job)
            if len(selected) >= top_k:
                break
    
    # 检索结果不足 top_k（无向量库、失效 id 等）：按同城/同公司补齐
    if len(selected) < top_k:
        conditions = []
        if current_job.city:
            conditions.append(Job.city == current_job.city)
        if current_job.company:
            conditions.append(Job.company == current_job.company)
        if conditions:
            exclude_ids = {current_job.id} | {job.id for job in selected}
            fallback_jobs = (
                db.query(Job)
                .filter(~Job.id.in_(exclude_ids), or_(*conditions))
                .limit(top_k - len(selected))
                .all()
            )
            selected.extend(fallback_jobs)
    
    return [
        {
            "job_id": job.id,
            "job_title": job.job_title,
            "company": job.company,
            "city": job.city,
            "salary": job.salary or "面议",
            "job_type": job.job_type,
            "similarity_reason": _get_similarity_reason(current_job, job),
        }
        for job in selected
    ]


def _get_similarity_reason(current: Job, similar: Job) -> str:
    """获取相似理由"""
    reasons = []
    
    if current.company == similar.company:
        reasons.append("同公司")
    
    if current.city == similar.city:
        reasons.append("同城")
    
    if current.job_type == similar.job_type:
        reasons.append("同类型")
    
    return "、".join(reasons) if reasons else "相似岗位"


def get_daily_recommendations(db: Session, user_id: int, top_k: int = 10) -> List[Dict]:
    """
    获取每日推荐
    
    综合多种推荐策略
    """
    # 「启用推荐」关闭后不再生成推荐（差距 #58）：只存开关不生效等于页面上
    # 一个骗人的开关。返回空列表，由路由把 enabled=False 下发给前端说明原因。
    profile = get_or_create_profile(db, user_id)
    if profile.enable_recommendation is False:
        return []

    # 获取内容推荐
    content_recs = get_content_based_recommendations(db, user_id, top_k=top_k)
    
    # 去重
    seen_ids = set()
    unique_recs = []
    for rec in content_recs:
        if rec["job_id"] not in seen_ids:
            seen_ids.add(rec["job_id"])
            unique_recs.append(rec)
    
    return unique_recs[:top_k]


def get_collected_jobs(db: Session, user_id: int, limit: int = 100) -> List[Dict]:
    """
    我的收藏列表

    `collected_jobs` 是追加写入的 JSON 数组，倒序才是「最近收藏在前」。
    收藏的岗位后来被删除时，id 会以幽灵形式留在数组里（删岗位不会反查画像），
    这里顺手清掉 —— 否则「收藏 N 个」与列表条数永远对不上，而且没有别的地方能清。
    """
    profile = get_or_create_profile(db, user_id)
    collected = list(profile.collected_jobs or [])
    if not collected:
        return []

    # 上限 200 条，一次查全：既要判断哪些 id 已失效，也要按 limit 截断展示
    jobs = db.query(Job).filter(Job.id.in_(collected)).all()
    by_id = {job.id: job for job in jobs}

    kept = [job_id for job_id in collected if job_id in by_id]
    lost = len(collected) - len(kept)
    # 顺带把统计拉回真实值：历史数据里 total_collections 是「收藏点击次数」，
    # 与列表长度无关，重复点几次就永远对不上
    if lost or (profile.total_collections or 0) != len(kept):
        profile.collected_jobs = kept
        profile.total_collections = len(kept)
        db.commit()
        if lost:
            logger.info(f"清理失效收藏: user_id={user_id} count={lost}")

    ordered_ids = [job_id for job_id in reversed(collected) if job_id in by_id][:limit]
    if not ordered_ids:
        return []

    # 收藏时间取该岗位最近一次 collect 行为的时间
    collected_at = dict(
        db.query(UserBehavior.job_id, func.max(UserBehavior.created_at))
        .filter(
            UserBehavior.user_id == user_id,
            UserBehavior.behavior_type == "collect",
            UserBehavior.job_id.in_(ordered_ids),
        )
        .group_by(UserBehavior.job_id)
        .all()
    )

    items: List[Dict] = []
    for job_id in ordered_ids:
        job = by_id[job_id]
        ts = collected_at.get(job_id)
        items.append({
            "job_id": job.id,
            "job_title": job.job_title,
            "company": job.company,
            "city": job.city,
            "salary": job.salary or "面议",
            "job_type": job.job_type,
            "skills": job.skills,
            "platform": job.platform,
            "job_url": job.job_url,
            "collected_at": ts.strftime("%Y-%m-%d %H:%M") if ts else None,
        })

    return items


def remove_collected_job(db: Session, user_id: int, job_id: int) -> bool:
    """取消收藏；该岗位不在收藏里时返回 False（由路由转 404）"""
    profile = get_or_create_profile(db, user_id)
    collected = list(profile.collected_jobs or [])
    if job_id not in collected:
        return False

    profile.collected_jobs = [jid for jid in collected if jid != job_id]
    # 口径是「已收藏岗位数」，直接跟随列表长度，避免历史虚高时减不下来
    profile.total_collections = len(profile.collected_jobs)
    db.commit()
    return True


__all__ = [
    "get_or_create_profile",
    "record_behavior",
    "analyze_user_preferences",
    "get_content_based_recommendations",
    "get_similar_job_recommendations",
    "get_daily_recommendations",
    "get_collected_jobs",
    "remove_collected_job",
]
