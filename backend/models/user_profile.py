# -*- coding: utf-8 -*-
"""
用户画像模型 - 用于个性化推荐
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Float, JSON, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from database.session import Base


class UserProfile(Base):
    """用户画像表"""
    __tablename__ = "user_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False, comment="关联用户")
    
    # 偏好设置
    preferred_cities = Column(JSON, nullable=True, comment="偏好城市列表")
    preferred_skills = Column(JSON, nullable=True, comment="偏好技能列表")
    preferred_job_types = Column(JSON, nullable=True, comment="偏好岗位类型")
    preferred_companies = Column(JSON, nullable=True, comment="偏好公司类型(大厂/创业/外企)")
    
    # 期望范围
    salary_min = Column(Float, nullable=True, comment="期望薪资下限")
    salary_max = Column(Float, nullable=True, comment="期望薪资上限")
    
    # 行为统计
    viewed_jobs = Column(JSON, nullable=True, comment="浏览过的岗位ID列表")
    applied_jobs = Column(JSON, nullable=True, comment="投递过的岗位ID列表")
    collected_jobs = Column(JSON, nullable=True, comment="收藏的岗位ID列表")
    search_keywords = Column(JSON, nullable=True, comment="搜索过的关键词")
    
    # 推荐控制
    enable_recommendation = Column(Boolean, default=True, comment="是否启用推荐")
    recommendation_frequency = Column(String(20), default="daily", comment="推荐频率: daily/weekly/manual")
    
    # 统计数据
    total_views = Column(Integer, default=0, comment="总浏览次数")
    total_applies = Column(Integer, default=0, comment="总投递次数")
    total_collections = Column(Integer, default=0, comment="总收藏次数")
    
    # 时间
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    # 关系
    user = relationship("User", back_populates="profile")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "preferred_cities": self.preferred_cities or [],
            "preferred_skills": self.preferred_skills or [],
            "preferred_job_types": self.preferred_job_types or [],
            "preferred_companies": self.preferred_companies or [],
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "viewed_jobs": self.viewed_jobs or [],
            "applied_jobs": self.applied_jobs or [],
            "collected_jobs": self.collected_jobs or [],
            "search_keywords": self.search_keywords or [],
            "enable_recommendation": self.enable_recommendation,
            "recommendation_frequency": self.recommendation_frequency,
            "total_views": self.total_views,
            "total_applies": self.total_applies,
            "total_collections": self.total_collections,
            "created_at": str(self.created_at) if self.created_at else None,
            "updated_at": str(self.updated_at) if self.updated_at else None,
        }


class UserBehavior(Base):
    """用户行为记录表"""
    __tablename__ = "user_behaviors"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, comment="关联用户")
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=True, comment="关联岗位")
    
    # 行为类型
    behavior_type = Column(String(20), nullable=False, comment="行为类型: view/apply/collect/search")
    
    # 行为详情
    search_keyword = Column(String(200), nullable=True, comment="搜索关键词(仅search类型)")
    duration = Column(Integer, nullable=True, comment="浏览时长(秒)")
    
    # 时间
    created_at = Column(DateTime, default=datetime.now)
    
    # 关系
    user = relationship("User")
    job = relationship("Job")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "job_id": self.job_id,
            "behavior_type": self.behavior_type,
            "search_keyword": self.search_keyword,
            "duration": self.duration,
            "created_at": str(self.created_at) if self.created_at else None,
        }
