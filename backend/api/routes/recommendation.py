# -*- coding: utf-8 -*-
"""
推荐相关 API 路由
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List
from datetime import datetime

from core.deps import get_db, get_current_user
from core.logger import get_logger
from models.user import User
from schemas.recommendation import (
    RecommendationResponse, SimilarJobResponse, UserProfileResponse,
    UserProfileUpdate, BehaviorRecord, PreferenceAnalysis,
    DailyRecommendationResponse, CollectionItem, CollectionListResponse
)
from services.recommendation_service import (
    get_or_create_profile, record_behavior, analyze_user_preferences,
    get_content_based_recommendations, get_similar_job_recommendations,
    get_daily_recommendations, get_collected_jobs, remove_collected_job
)

logger = get_logger("api.recommendation")

# 前缀必须带 /api：前端 axios 的 baseURL 是 /api，vite 也只代理 /api 与 /health。
# 原前缀 "/recommendation" 会让前端请求（/api + /recommendation/...）与后端实际路径对不上，推荐功能整体 404。
router = APIRouter(prefix="/api/recommendation", tags=["推荐"])


@router.get("/daily", response_model=DailyRecommendationResponse)
def get_daily_recommendation(
    top_k: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    获取每日推荐
    
    基于用户画像和行为生成个性化推荐
    """
    profile = get_or_create_profile(db, current_user.id)
    recommendations = get_daily_recommendations(db, current_user.id, top_k=top_k)
    
    today = datetime.now().strftime("%Y-%m-%d")
    
    return DailyRecommendationResponse(
        user_id=current_user.id,
        date=today,
        enabled=profile.enable_recommendation is not False,
        recommendations=[
            RecommendationResponse(
                job_id=r["job_id"],
                job_title=r["job_title"],
                company=r["company"],
                city=r["city"],
                salary=r["salary"],
                job_type=r.get("job_type"),
                skills=r.get("skills"),
                recommendation_score=r["recommendation_score"],
                recommendation_reason=r.get("recommendation_reason"),
            )
            for r in recommendations
        ],
        total=len(recommendations),
    )


@router.get("/similar/{job_id}", response_model=List[SimilarJobResponse])
def get_similar_jobs(
    job_id: int,
    top_k: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    获取相似岗位推荐
    
    基于当前岗位推荐相似岗位
    """
    similar_jobs = get_similar_job_recommendations(db, job_id, top_k=top_k)
    
    return [
        SimilarJobResponse(
            job_id=r["job_id"],
            job_title=r["job_title"],
            company=r["company"],
            city=r["city"],
            salary=r["salary"],
            job_type=r.get("job_type"),
            similarity_reason=r.get("similarity_reason"),
        )
        for r in similar_jobs
    ]


@router.get("/profile", response_model=UserProfileResponse)
def get_user_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取用户画像"""
    profile = get_or_create_profile(db, current_user.id)
    
    return UserProfileResponse(
        user_id=profile.user_id,
        preferred_cities=profile.preferred_cities or [],
        preferred_skills=profile.preferred_skills or [],
        preferred_job_types=profile.preferred_job_types or [],
        salary_min=profile.salary_min,
        salary_max=profile.salary_max,
        total_views=profile.total_views,
        total_applies=profile.total_applies,
        total_collections=profile.total_collections,
        enable_recommendation=profile.enable_recommendation,
        recommendation_frequency=profile.recommendation_frequency,
    )


@router.put("/profile", response_model=UserProfileResponse)
def update_user_profile(
    profile_update: UserProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新用户画像"""
    profile = get_or_create_profile(db, current_user.id)

    # 期望薪资校验（差距 #57）：以前下限 30K、上限 20K 也能保存，画像里就留下
    # 一段不存在的区间；partial update 也要把未传的另一端合并进来再判。
    new_min = profile_update.salary_min if profile_update.salary_min is not None else profile.salary_min
    new_max = profile_update.salary_max if profile_update.salary_max is not None else profile.salary_max
    if (new_min is not None and new_min < 0) or (new_max is not None and new_max < 0):
        raise HTTPException(status_code=400, detail="期望薪资不能为负数")
    if new_min is not None and new_max is not None and new_min > new_max:
        raise HTTPException(status_code=400, detail="期望薪资下限不能高于上限")

    if profile_update.preferred_cities is not None:
        profile.preferred_cities = profile_update.preferred_cities
    if profile_update.preferred_skills is not None:
        profile.preferred_skills = profile_update.preferred_skills
    if profile_update.preferred_job_types is not None:
        profile.preferred_job_types = profile_update.preferred_job_types
    if profile_update.salary_min is not None:
        profile.salary_min = profile_update.salary_min
    if profile_update.salary_max is not None:
        profile.salary_max = profile_update.salary_max
    if profile_update.enable_recommendation is not None:
        profile.enable_recommendation = profile_update.enable_recommendation
    if profile_update.recommendation_frequency is not None:
        profile.recommendation_frequency = profile_update.recommendation_frequency
    
    db.commit()
    db.refresh(profile)
    
    logger.info(f"用户画像已更新: user_id={current_user.id}")
    
    return UserProfileResponse(
        user_id=profile.user_id,
        preferred_cities=profile.preferred_cities or [],
        preferred_skills=profile.preferred_skills or [],
        preferred_job_types=profile.preferred_job_types or [],
        salary_min=profile.salary_min,
        salary_max=profile.salary_max,
        total_views=profile.total_views,
        total_applies=profile.total_applies,
        total_collections=profile.total_collections,
        enable_recommendation=profile.enable_recommendation,
        recommendation_frequency=profile.recommendation_frequency,
    )


@router.post("/behavior")
def record_user_behavior(
    behavior: BehaviorRecord,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    记录用户行为
    
    用于更新用户画像和推荐优化
    """
    record_behavior(
        db=db,
        user_id=current_user.id,
        job_id=behavior.job_id,
        behavior_type=behavior.behavior_type,
        search_keyword=behavior.search_keyword,
        duration=behavior.duration,
    )
    
    return {"message": "行为已记录", "behavior_type": behavior.behavior_type}


@router.get("/collections", response_model=CollectionListResponse)
def list_collections(
    limit: int = Query(100, ge=1, le=200, description="返回条数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    我的收藏岗位列表（最近收藏在前）。

    收藏只写进 `user_profiles.collected_jobs`，以前没有任何读侧接口，
    用户点完「收藏」就再也看不到那条岗位了。
    """
    items = get_collected_jobs(db, current_user.id, limit=limit)

    return CollectionListResponse(
        items=[CollectionItem(**item) for item in items],
        total=len(items),
    )


@router.delete("/collections/{job_id}")
def remove_collection(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """取消收藏"""
    if not remove_collected_job(db, current_user.id, job_id):
        raise HTTPException(status_code=404, detail="该岗位不在收藏中")

    logger.info(f"取消收藏: user_id={current_user.id} job_id={job_id}")
    return {"message": "已取消收藏", "job_id": job_id}


@router.get("/preferences", response_model=PreferenceAnalysis)
def analyze_preferences(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """分析用户偏好"""
    preferences = analyze_user_preferences(db, current_user.id)
    
    return PreferenceAnalysis(
        preferred_cities=preferences.get("preferred_cities", []),
        preferred_skills=preferences.get("preferred_skills", []),
        preferred_job_types=preferences.get("preferred_job_types", []),
        confidence=preferences.get("confidence", "low"),
    )


@router.get("/stats")
def get_recommendation_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取推荐统计"""
    profile = get_or_create_profile(db, current_user.id)
    
    return {
        "user_id": current_user.id,
        "total_views": profile.total_views,
        "total_applies": profile.total_applies,
        "total_collections": profile.total_collections,
        "preferred_cities_count": len(profile.preferred_cities or []),
        "preferred_skills_count": len(profile.preferred_skills or []),
        "recommendation_enabled": profile.enable_recommendation,
    }
