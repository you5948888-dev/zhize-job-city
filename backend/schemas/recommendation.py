# -*- coding: utf-8 -*-
"""
推荐相关 Pydantic 模型
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal


class RecommendationResponse(BaseModel):
    """推荐岗位响应"""
    job_id: int
    job_title: str
    company: str
    city: str
    salary: str
    job_type: Optional[str] = None
    skills: Optional[str] = None
    recommendation_score: float
    recommendation_reason: Optional[str] = None


class SimilarJobResponse(BaseModel):
    """相似岗位响应"""
    job_id: int
    job_title: str
    company: str
    city: str
    salary: str
    job_type: Optional[str] = None
    similarity_reason: Optional[str] = None


class UserProfileResponse(BaseModel):
    """用户画像响应"""
    user_id: int
    preferred_cities: List[str] = []
    preferred_skills: List[str] = []
    preferred_job_types: List[str] = []
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    total_views: int = 0
    total_applies: int = 0
    total_collections: int = 0
    enable_recommendation: bool = True
    recommendation_frequency: str = "daily"


class UserProfileUpdate(BaseModel):
    """用户画像更新请求"""
    preferred_cities: Optional[List[str]] = None
    preferred_skills: Optional[List[str]] = None
    preferred_job_types: Optional[List[str]] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    enable_recommendation: Optional[bool] = None
    recommendation_frequency: Optional[Literal["daily", "weekly", "manual"]] = None


class BehaviorRecord(BaseModel):
    """行为记录请求"""
    job_id: Optional[int] = None
    behavior_type: Literal["view", "apply", "collect", "search"] = Field(..., description="行为类型: view/apply/collect/search")
    search_keyword: Optional[str] = None
    duration: Optional[int] = None


class PreferenceAnalysis(BaseModel):
    """偏好分析响应"""
    preferred_cities: List[str] = []
    preferred_skills: List[str] = []
    preferred_job_types: List[str] = []
    confidence: str = "low"


class DailyRecommendationResponse(BaseModel):
    """每日推荐响应"""
    user_id: int
    date: str
    # 开关关闭时 recommendations 为空；前端据 enabled 区分「已关闭」与「暂无推荐」
    enabled: bool = True
    recommendations: List[RecommendationResponse]
    total: int


class CollectionItem(BaseModel):
    """收藏岗位条目"""
    job_id: int
    job_title: str
    company: str
    city: str
    salary: str
    job_type: Optional[str] = None
    skills: Optional[str] = None
    platform: Optional[str] = None
    job_url: Optional[str] = None
    collected_at: Optional[str] = None


class CollectionListResponse(BaseModel):
    """收藏列表响应"""
    items: List[CollectionItem] = []
    total: int = 0
