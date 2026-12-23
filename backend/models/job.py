# -*- coding: utf-8 -*-
"""
岗位表 + 采集任务表 - 核心数据模型
"""
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, Float,
    ForeignKey, Index, Enum as SQLEnum,
)
from sqlalchemy.orm import relationship
from database.session import Base


class CrawlTask(Base):
    """采集任务表"""
    __tablename__ = "crawl_tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    platform = Column(String(20), nullable=False, comment="平台: BOSS直聘/猎聘/牛客/实习僧/智联")
    keywords = Column(Text, nullable=False, comment="关键词列表, JSON数组")
    cities = Column(Text, nullable=False, comment="城市列表, JSON数组")
    target_count = Column(Integer, default=100, comment="目标采集数量")
    status = Column(
        String(20), default="pending",
        comment="状态: pending/running/completed/failed/cancelled"
    )
    collected_count = Column(Integer, default=0, comment="已采集数量")
    error_message = Column(Text, nullable=True, comment="错误信息")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    jobs = relationship("Job", back_populates="crawl_task", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "platform": self.platform,
            "keywords": self.keywords,
            "cities": self.cities,
            "target_count": self.target_count,
            "status": self.status,
            "collected_count": self.collected_count,
            "error_message": self.error_message,
            "started_at": str(self.started_at) if self.started_at else None,
            "finished_at": str(self.finished_at) if self.finished_at else None,
            "created_at": str(self.created_at) if self.created_at else None,
        }


class Job(Base):
    """
    岗位数据表 - 所有平台的岗位统一存储
    """
    __tablename__ = "jobs"
    __table_args__ = (
        Index("idx_platform", "platform"),
        Index("idx_city", "city"),
        Index("idx_salary_range", "salary_min", "salary_max"),
        Index("idx_crawl_task", "crawl_task_id"),
        Index("idx_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # ---- 平台信息 ----
    platform = Column(String(20), nullable=False, comment="来源平台")
    crawl_task_id = Column(Integer, ForeignKey("crawl_tasks.id"), nullable=True, comment="所属采集任务")

    # ---- 岗位基本信息 ----
    job_title = Column(String(200), nullable=False, comment="岗位名称")
    company = Column(String(200), nullable=False, comment="公司名称")
    city = Column(String(50), nullable=False, comment="城市")
    district = Column(String(100), nullable=True, comment="区域/商圈")

    # ---- 薪资 ----
    salary = Column(String(100), nullable=True, comment="原始薪资文本, 如 200-300/天")
    salary_min = Column(Float, nullable=True, comment="薪资下限(统一换算为 元/月)")
    salary_max = Column(Float, nullable=True, comment="薪资上限(统一换算为 元/月)")
    salary_unit = Column(String(20), nullable=True, comment="原始薪资单位: 天/月/年")

    # 年发薪月数（12 = 无年终奖口径，13/14/15 常见，最高见过 24）。
    # 只能从薪资原文提（「30-50K·13薪」），入库后**无法**从 min/max 反推 ——
    # 统计必须用「月基薪 × months ÷ 12」才是月等效，否则 13 薪岗位被系统性低估
    # （实测 303/1192 条原文带 N薪，其中 301 条 ≥13 薪）。
    salary_months = Column(Integer, nullable=True, default=12, comment="年发薪月数，默认 12")

    # ---- 岗位类型 ----
    # 两个正交维度，别合并成一个字段：
    #   job_type  用工身份（实习/校招/社招/兼职/外包）
    #   work_mode 工作方式（现场/混合/远程）
    # 合并会互斥互吞 —— 「远程实习」只能二选一，而真实答案是实习 + 远程
    job_type = Column(String(20), nullable=True, comment="用工身份: 实习/校招/社招/兼职/外包")
    work_mode = Column(String(10), nullable=True, comment="工作方式: 现场/混合/远程")

    # 岗位大类（统计维度，不是展示口径）
    # 为什么落列而不是查询时现算：`family_of()` 是 Python 逻辑（长别名优先 + 括号去噪），
    # SQL 表达不了；而「大类 × 城市」统计必须在 SQL 里 GROUP BY / WHERE，
    # 现算等于每次把全表拉回 Python（当前 1192 行还行，加到十万行就不可用）。
    # 值域见 `services/job_family.py` 的 FAMILIES（backend / llm_app / algorithm ...），
    # 认不出为 NULL（宁缺毋滥，不强行归类）。
    job_family = Column(String(32), nullable=True, index=True, comment="岗位大类 key")

    # ---- 要求 ----
    education = Column(String(50), nullable=True, comment="学历要求")
    experience = Column(String(50), nullable=True, comment="经验要求")
    company_size = Column(String(50), nullable=True, comment="公司规模")

    # ---- 技能与描述 ----
    skills = Column(Text, nullable=True, comment="技能标签, 分号分隔")
    description = Column(Text, nullable=True, comment="岗位描述/福利/链接")

    # ---- 元信息 ----
    job_url = Column(String(500), nullable=True, comment="原始岗位链接")
    publish_date = Column(String(50), nullable=True, comment="发布日期")
    created_at = Column(DateTime, default=datetime.now, comment="入库时间")

    # ---- 关系 ----
    crawl_task = relationship("CrawlTask", back_populates="jobs")

    def to_dict(self):
        return {
            "id": self.id,
            "platform": self.platform,
            "crawl_task_id": self.crawl_task_id,
            "job_title": self.job_title,
            "company": self.company,
            "city": self.city,
            "district": self.district,
            "salary": self.salary,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "salary_unit": self.salary_unit,
            "salary_months": self.salary_months or 12,
            "job_type": self.job_type,
            "work_mode": self.work_mode,
            "job_family": self.job_family,
            "education": self.education,
            "experience": self.experience,
            "company_size": self.company_size,
            "skills": self.skills,
            "description": self.description,
            "job_url": self.job_url,
            "publish_date": self.publish_date,
            "created_at": str(self.created_at) if self.created_at else None,
        }
