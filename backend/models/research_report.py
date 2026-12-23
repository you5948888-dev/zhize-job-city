# -*- coding: utf-8 -*-
"""
城市择居研究报告模型。

为什么要有它：一次研究要跑 3 分钟、消耗 14~20 次搜索，
而此前报告只写成 `output/*.md` 文件，前端刷新即丢，也没有任何历史可比。
落库之后才有「回看 / 对比上次结论」这两个基本能力。

结构化字段（incomes / costs / jobs）单独存 JSON：
报告正文是给人看的，而对比表需要能被再次计算和渲染，
从 markdown 里正则抠数字迟早出错。
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from database.session import Base


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)

    # 提问与解析结果（city 已归一化，见 services.advisor.data.cities）
    question = Column(String(255), nullable=False)
    job = Column(String(64), default="")
    city_a = Column(String(32), default="")
    city_b = Column(String(32), default="")

    # 用户可改的标题与备注：question 是原始提问，不该被编辑
    title = Column(String(128), default="")
    note = Column(String(500), default="")

    # 报告正文（markdown）
    report = Column(Text)
    report_path = Column(String(255), default="")

    # 结构化快照（JSON 字符串），供前端重建对比表与岗位样本
    incomes = Column(Text)
    costs = Column(Text)
    jobs = Column(Text)
    citations = Column(Text)

    # 本次研究耗时（毫秒）：性能问题（gap-list 功能级 #6）靠它积累真实分布
    duration_ms = Column(Integer, default=0)

    created_at = Column(DateTime, default=datetime.now, index=True)
