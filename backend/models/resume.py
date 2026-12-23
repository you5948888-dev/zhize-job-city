# -*- coding: utf-8 -*-
"""
简历数据模型
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Float, JSON, ForeignKey
from sqlalchemy.orm import relationship
from database.session import Base


class Resume(Base):
    """简历表"""
    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, comment="关联用户")
    
    # 文件信息
    filename = Column(String(255), nullable=False, comment="原始文件名")
    file_path = Column(String(500), nullable=False, comment="存储路径")
    file_type = Column(String(20), nullable=False, comment="文件类型: pdf/docx/txt")
    file_size = Column(Integer, nullable=True, comment="文件大小(字节)")
    
    # 解析结果
    raw_text = Column(Text, nullable=True, comment="提取的原始文本")
    parsed_data = Column(JSON, nullable=True, comment="AI 解析结果(JSON)")
    
    # 结构化信息
    name = Column(String(100), nullable=True, comment="姓名")
    phone = Column(String(20), nullable=True, comment="电话")
    email = Column(String(100), nullable=True, comment="邮箱")
    education = Column(String(50), nullable=True, comment="最高学历")
    school = Column(String(100), nullable=True, comment="毕业院校")
    major = Column(String(100), nullable=True, comment="专业")
    experience_years = Column(Float, nullable=True, comment="工作年限")
    current_company = Column(String(200), nullable=True, comment="当前/最近公司")
    current_position = Column(String(200), nullable=True, comment="当前/最近职位")
    
    # 技能和期望
    skills = Column(JSON, nullable=True, comment="技能列表")
    expected_cities = Column(JSON, nullable=True, comment="期望城市")
    expected_salary_min = Column(Float, nullable=True, comment="期望薪资下限")
    expected_salary_max = Column(Float, nullable=True, comment="期望薪资上限")
    expected_job_type = Column(String(20), nullable=True, comment="期望岗位类型")
    
    # 状态
    status = Column(String(20), default="parsed", comment="状态: parsing/parsed/failed")
    parse_error = Column(Text, nullable=True, comment="解析错误信息")
    
    # 时间
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    # 关系
    user = relationship("User", back_populates="resumes")
    match_results = relationship("MatchResult", back_populates="resume", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "filename": self.filename,
            "file_type": self.file_type,
            "name": self.name,
            "education": self.education,
            "school": self.school,
            "major": self.major,
            "experience_years": self.experience_years,
            "current_company": self.current_company,
            "current_position": self.current_position,
            "skills": self.skills or [],
            "expected_cities": self.expected_cities or [],
            "expected_salary_min": self.expected_salary_min,
            "expected_salary_max": self.expected_salary_max,
            "expected_job_type": self.expected_job_type,
            "status": self.status,
            "created_at": str(self.created_at) if self.created_at else None,
        }


class MatchResult(Base):
    """匹配结果表"""
    __tablename__ = "match_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False, comment="关联简历")
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False, comment="关联岗位")
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, comment="关联用户")
    
    # 匹配分数
    total_score = Column(Float, nullable=False, comment="总匹配分(0-100)")
    skill_score = Column(Float, nullable=True, comment="技能匹配分")
    experience_score = Column(Float, nullable=True, comment="经验匹配分")
    education_score = Column(Float, nullable=True, comment="学历匹配分")
    city_score = Column(Float, nullable=True, comment="城市匹配分")
    salary_score = Column(Float, nullable=True, comment="薪资匹配分")
    
    # 匹配详情
    matched_skills = Column(JSON, nullable=True, comment="匹配的技能")
    missing_skills = Column(JSON, nullable=True, comment="缺失的技能")
    match_analysis = Column(Text, nullable=True, comment="匹配分析文本")
    optimization_suggestions = Column(JSON, nullable=True, comment="优化建议")
    
    # 时间
    created_at = Column(DateTime, default=datetime.now)
    
    # 关系
    resume = relationship("Resume", back_populates="match_results")
    job = relationship("Job")
    user = relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "resume_id": self.resume_id,
            "job_id": self.job_id,
            "total_score": self.total_score,
            "skill_score": self.skill_score,
            "experience_score": self.experience_score,
            "education_score": self.education_score,
            "city_score": self.city_score,
            "salary_score": self.salary_score,
            "matched_skills": self.matched_skills or [],
            "missing_skills": self.missing_skills or [],
            "match_analysis": self.match_analysis,
            "optimization_suggestions": self.optimization_suggestions or [],
            "created_at": str(self.created_at) if self.created_at else None,
        }
