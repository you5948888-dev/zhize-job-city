# -*- coding: utf-8 -*-
"""
岗位 + 采集任务相关 Schema
"""
from datetime import date
from pydantic import BaseModel, Field
from typing import Optional, List


# ---- 采集任务 ----

class CrawlTaskCreate(BaseModel):
    """创建采集任务"""
    platform: str = Field(..., description="平台: BOSS直聘/猎聘/牛客/实习僧/智联/前程无忧")
    keywords: List[str] = Field(
        default=["大模型应用开发", "AI应用开发", "Agent开发", "LLM应用开发"],
        description="搜索关键词列表"
    )
    cities: List[str] = Field(
        default=["北京", "上海", "杭州", "深圳"],
        description="目标城市列表"
    )
    target_count: int = Field(default=100, ge=1, le=1000, description="目标采集数量")
    headless: bool = Field(default=False, description="无头模式（不弹浏览器窗口）")


class CrawlLoginRequest(BaseModel):
    """预热登录请求（只需 platform）"""
    platform: str = Field(..., description="平台: BOSS直聘/猎聘/牛客/实习僧/智联/前程无忧")


class CrawlTaskResponse(BaseModel):
    """采集任务详情"""
    id: int
    platform: str
    keywords: str
    cities: str
    target_count: int
    status: str
    collected_count: int
    error_message: Optional[str]
    started_at: Optional[str]
    finished_at: Optional[str]
    created_at: Optional[str]


# ---- 岗位筛选 ----

class JobFilter(BaseModel):
    """岗位筛选条件"""
    platform: Optional[str] = Field(None, description="平台筛选")
    city: Optional[str] = Field(None, description="城市筛选")
    job_title: Optional[str] = Field(None, description="岗位名称筛选（模糊匹配）")
    job_family: Optional[str] = Field(
        None,
        description="岗位族筛选：族 key（backend）或展示名（后端开发）",
    )
    keyword: Optional[str] = Field(None, description="关键词搜索(岗位名/公司/技能)")
    education: Optional[str] = Field(None, description="学历要求")
    experience: Optional[str] = Field(None, description="经验要求: 在校/应届/1年以下/1-3年/3-5年/5-10年/10年以上")
    job_type: Optional[str] = Field(None, description="用工身份: 实习/校招/社招/兼职/外包")
    work_mode: Optional[str] = Field(None, description="工作方式: 现场/混合/远程")
    salary_min: Optional[float] = Field(None, description="最低月薪(元/月)")
    salary_max: Optional[float] = Field(None, description="最高月薪(元/月)")
    skill: Optional[str] = Field(None, description="技能筛选")
    # 上界是防深分页的兜底：offset 分页在 page=1000000 时会让 MySQL 扫千万行再丢弃，
    # 一条请求就能把连接池占满。1000 页 × 100 条 = 10 万行，够用且不至于失控
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=100)
    sort_by: str = Field(default="created_at", description="排序字段")
    sort_order: str = Field(default="desc", description="排序方向: asc/desc")


class JobBatchDeleteRequest(BaseModel):
    """批量删除岗位的条件（管理员）。

    岗位有时效性：过期 JD 会让「岗位数」「薪资样本量」「技能词频」一起虚高，
    所以除了按勾选 ID，也要能按入库日期、日期范围、N 天前批量清理。

    安全：`has_condition()` 为 False 时上层必须拒绝（400）——前端少传一个参数
    就变成「清空全表」，这是最贵的一类事故。
    """
    job_ids: List[int] = Field(default_factory=list, description="按勾选的岗位 ID 删除（优先于其他条件）")
    platform: Optional[str] = Field(None, description="限定平台")
    city: Optional[str] = Field(None, description="限定城市")
    keyword: Optional[str] = Field(None, description="限定关键词（岗位名/公司/技能模糊匹配）")
    created_from: Optional[date] = Field(None, description="入库日期起（含当天 00:00）")
    created_to: Optional[date] = Field(None, description="入库日期止（含当天 23:59:59）")
    older_than_days: Optional[int] = Field(
        None, ge=1, le=3650, description="删除 N 天前入库的岗位（时效性清理）"
    )

    def has_condition(self) -> bool:
        return bool(
            self.job_ids or self.platform or self.city or self.keyword
            or self.created_from or self.created_to or self.older_than_days
        )


class JobResponse(BaseModel):
    """岗位数据"""
    id: int
    platform: str
    job_title: str
    company: str
    city: str
    district: Optional[str]
    salary: Optional[str]
    salary_min: Optional[float]
    salary_max: Optional[float]
    salary_unit: Optional[str]
    # 年发薪月数：13/14/15 薪不进 API，前端就只能展示月基薪，
    # 用户会拿它跟统计页的月等效中位数对比，差一截还以为算错了
    salary_months: Optional[int] = None
    job_type: Optional[str]
    work_mode: Optional[str] = None
    job_family: Optional[str] = None
    education: Optional[str]
    experience: Optional[str]
    company_size: Optional[str]
    skills: Optional[str]
    description: Optional[str]
    job_url: Optional[str]
    publish_date: Optional[str]
    created_at: Optional[str]


class JobListResponse(BaseModel):
    """岗位列表（分页）"""
    total: int
    page: int
    page_size: int
    pages: int
    items: List[JobResponse]


# ---- 统计 ----

class SkillStat(BaseModel):
    skill: str
    count: int


class CityStat(BaseModel):
    city: str
    count: int


class SalaryStat(BaseModel):
    city: str
    # 上下限各自求均值：用来画「平均月薪下限/上限」两条线。
    # **与分位不同源**，不要和 median/p50 并列读成「均值 vs 中位数」的差别。
    avg_min: float
    avg_max: float
    # 去重后（公司 + 规范标题 + 城市）的样本条数，不是原始行数
    count: int
    # 中位数反映「典型岗位给多少」，均值会被少数高薪岗拉偏。
    # 招聘平台的标准展示是「中位数 + 样本量」，只给均值等于给一个不存在的岗位。
    median: Optional[float] = None
    # ---- 以下为口径统一（services/salary_stats）后新增 ----
    p25: Optional[float] = None
    p75: Optional[float] = None
    # 月中点均值：与 median 同一个池子，可以和分位并列解读
    mean_mid: Optional[float] = None
    # count 是否达到「样本充分」门槛（20 条）。false 时前端必须标注，不能给结论式展示
    sufficient: bool = True
    # 该城市做过「月等效折算」的原始行数（去重前）：13/14/15 薪按 ×N/12 计入。
    # 不披露的话，读者拿岗位表里的月基薪去对中位数，永远差 8%~25%，会以为算错了
    months_adjusted: int = 0


class SalaryFamilyStat(BaseModel):
    """薪资统计里可筛选的岗位大类。

    `count` 是**原始行数**（不是去重后的组数），只用于「这个族有没有样本、
    够不够撑一张图」的判断，不能和 `SalaryStat.count` 并排展示 ——
    后者是去重后条数，两者相差 10~30%。
    """
    key: str
    name: str
    count: int


class SalaryFamilyOverview(BaseModel):
    families: list[SalaryFamilyStat]
    # 未归类（job_family 为 NULL）但有有效薪资的岗位数：选具体族时它们会被排除，
    # 前端据此提示「已排除 N 条未归类岗位」，避免把「不知道是什么」当成不存在
    unclassified: int
    total: int


class PlatformStat(BaseModel):
    platform: str
    count: int


