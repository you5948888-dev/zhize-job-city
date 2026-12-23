# -*- coding: utf-8 -*-
"""
简历相关 Pydantic 模型
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime


class ResumeUpload(BaseModel):
    """简历上传请求"""
    pass  # 文件通过 multipart/form-data 上传


class ResumeResponse(BaseModel):
    """简历响应"""
    id: int
    filename: str
    file_type: str
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    education: Optional[str] = None
    school: Optional[str] = None
    major: Optional[str] = None
    experience_years: Optional[float] = None
    current_company: Optional[str] = None
    current_position: Optional[str] = None
    skills: List[str] = []
    expected_cities: List[str] = []
    expected_salary_min: Optional[float] = None
    expected_salary_max: Optional[float] = None
    expected_job_type: Optional[str] = None
    status: str
    # LLM 不可用时降级为规则解析，前端据此提示「AI 解析不可用，以下为规则提取结果」
    degraded: bool = False
    degraded_reason: Optional[str] = None
    created_at: Optional[str] = None


class MatchResultResponse(BaseModel):
    """匹配结果响应"""
    job_id: int
    job_title: str
    company: str
    city: str
    salary: str
    job_type: Optional[str] = None
    total_score: float
    skill_score: float
    experience_score: float
    education_score: float
    city_score: float
    salary_score: float
    matched_skills: List[str] = []
    missing_skills: List[str] = []
    match_analysis: Optional[str] = None
    optimization_suggestions: List[str] = []


class MatchReport(BaseModel):
    """匹配报告"""
    resume_id: int
    resume_name: Optional[str] = None
    total_matches: int
    matches: List[MatchResultResponse]
    summary: Dict[str, Any]


class ResumeListResponse(BaseModel):
    """简历列表响应"""
    total: int
    resumes: List[ResumeResponse]
