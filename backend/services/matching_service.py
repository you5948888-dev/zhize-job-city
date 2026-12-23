# -*- coding: utf-8 -*-
"""
智能匹配服务
简历与岗位的多维度匹配算法
"""
import json
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session

from core.config import settings
from core.logger import get_logger
from models.job import Job
from models.resume import Resume, MatchResult
from services.skill_extractor import split_skills

logger = get_logger("matching_service")


# 匹配权重配置
MATCH_WEIGHTS = {
    "skill": 0.35,      # 技能匹配
    "experience": 0.20,  # 经验匹配
    "education": 0.15,   # 学历匹配
    "city": 0.15,        # 城市匹配
    "salary": 0.15,      # 薪资匹配
}


def calculate_skill_score(resume_skills: List[str], job_skills: str) -> Tuple[float, List[str], List[str]]:
    """
    计算技能匹配分数
    
    Args:
        resume_skills: 简历技能列表
        job_skills: 岗位技能字符串
    
    Returns:
        (分数, 匹配的技能, 缺失的技能)
    """
    if not resume_skills or not job_skills:
        return 0.0, [], []
    
    # 标准化技能：岗位技能串统一走 split_skills（库里是分号分隔，手写 replace 只处理了「、」和「，」，
    # 会把「Java;Spring Boot;MySQL」整串当成一个技能，匹配分直接失真）
    resume_skills_lower = [s.strip().lower() for s in resume_skills if s.strip()]
    job_skills_list = [s.lower() for s in split_skills(job_skills)]
    
    if not job_skills_list:
        return 50.0, [], []  # 岗位无技能要求，给中等分
    
    # 计算匹配
    matched = []
    missing = []
    
    for job_skill in job_skills_list:
        found = False
        for resume_skill in resume_skills_lower:
            # 模糊匹配：技能包含关系
            if job_skill in resume_skill or resume_skill in job_skill:
                found = True
                if job_skill not in matched:
                    matched.append(job_skill)
                break
        if not found:
            missing.append(job_skill)
    
    # 计算分数：匹配比例 * 100
    match_ratio = len(matched) / len(job_skills_list) if job_skills_list else 0
    score = match_ratio * 100
    
    return round(score, 1), matched, missing


def calculate_experience_score(resume_years: Optional[float], job_experience: str) -> float:
    """
    计算经验匹配分数
    
    Args:
        resume_years: 简历工作年限
        job_experience: 岗位经验要求字符串
    
    Returns:
        分数 (0-100)
    """
    if resume_years is None:
        return 50.0  # 无信息，给中等分
    
    # 解析岗位经验要求
    import re
    
    # 提取数字
    numbers = re.findall(r'(\d+)', job_experience)
    
    if not numbers:
        # "经验不限"、"应届" 等
        if any(kw in job_experience for kw in ["不限", "应届", "在校"]):
            return 90.0
        return 70.0
    
    min_years = int(numbers[0])
    max_years = int(numbers[1]) if len(numbers) > 1 else min_years + 3
    
    # 计算匹配度
    if min_years <= resume_years <= max_years:
        # 完全匹配
        return 100.0
    elif resume_years < min_years:
        # 经验不足
        gap = min_years - resume_years
        if gap <= 1:
            return 70.0
        elif gap <= 2:
            return 50.0
        else:
            return 30.0
    else:
        # 经验超过
        excess = resume_years - max_years
        if excess <= 2:
            return 80.0
        elif excess <= 5:
            return 60.0
        else:
            return 40.0  # 过度匹配可能不稳定


def calculate_education_score(resume_education: str, job_education: str) -> float:
    """
    计算学历匹配分数
    
    Args:
        resume_education: 简历学历
        job_education: 岗位学历要求
    
    Returns:
        分数 (0-100)
    """
    # 学历等级映射
    education_levels = {
        "博士": 5,
        "硕士": 4,
        "本科": 3,
        "大专": 2,
        "高中": 1,
        "不限": 0,
    }
    
    resume_level = education_levels.get(resume_education, 3)
    job_level = education_levels.get(job_education, 3)
    
    if job_education in ["不限", ""] or job_level == 0:
        return 90.0  # 学历不限
    
    if resume_level >= job_level:
        # 学历达标或超过
        excess = resume_level - job_level
        return min(100.0, 90.0 + excess * 5)
    else:
        # 学历不足
        gap = job_level - resume_level
        return max(30.0, 70.0 - gap * 20)


def calculate_city_score(expected_cities: List[str], job_city: str) -> float:
    """
    计算城市匹配分数
    
    Args:
        expected_cities: 期望城市列表
        job_city: 岗位城市
    
    Returns:
        分数 (0-100)
    """
    if not expected_cities or not job_city:
        return 70.0  # 无明确要求
    
    job_city = job_city.strip()
    
    for city in expected_cities:
        if city.strip() in job_city or job_city in city.strip():
            return 100.0
    
    return 30.0  # 城市不匹配


def calculate_salary_score(expected_min: Optional[float], expected_max: Optional[float], 
                          job_salary_min: Optional[float], job_salary_max: Optional[float]) -> float:
    """
    计算薪资匹配分数
    
    Args:
        expected_min/max: 期望薪资范围
        job_salary_min/max: 岗位薪资范围
    
    Returns:
        分数 (0-100)
    """
    if not job_salary_min or not job_salary_max:
        return 70.0  # 薪资面议
    
    if not expected_min or not expected_max:
        return 70.0  # 无期望薪资
    
    # 计算重叠比例
    overlap_min = max(expected_min, job_salary_min)
    overlap_max = min(expected_max, job_salary_max)
    
    if overlap_min <= overlap_max:
        # 有重叠
        overlap_range = overlap_max - overlap_min
        expected_range = expected_max - expected_min
        job_range = job_salary_max - job_salary_min
        
        if expected_range > 0 and job_range > 0:
            overlap_ratio = overlap_range / min(expected_range, job_range)
            return round(70 + overlap_ratio * 30, 1)
        return 85.0
    else:
        # 无重叠
        gap = overlap_min - overlap_max
        if gap < 2000:
            return 60.0
        elif gap < 5000:
            return 40.0
        else:
            return 20.0


def match_resume_to_job(resume: Resume, job: Job) -> Dict[str, Any]:
    """
    简历与单个岗位的匹配
    
    Args:
        resume: 简历对象
        job: 岗位对象
    
    Returns:
        匹配结果字典
    """
    # 计算各维度分数
    skill_score, matched_skills, missing_skills = calculate_skill_score(
        resume.skills or [], job.skills or ""
    )
    
    experience_score = calculate_experience_score(
        resume.experience_years, job.experience or ""
    )
    
    education_score = calculate_education_score(
        resume.education or "", job.education or ""
    )
    
    city_score = calculate_city_score(
        resume.expected_cities or [], job.city or ""
    )
    
    salary_score = calculate_salary_score(
        resume.expected_salary_min, resume.expected_salary_max,
        job.salary_min, job.salary_max
    )
    
    # 计算加权总分
    total_score = (
        skill_score * MATCH_WEIGHTS["skill"] +
        experience_score * MATCH_WEIGHTS["experience"] +
        education_score * MATCH_WEIGHTS["education"] +
        city_score * MATCH_WEIGHTS["city"] +
        salary_score * MATCH_WEIGHTS["salary"]
    )
    
    # 生成匹配分析
    analysis_parts = []
    if skill_score >= 80:
        analysis_parts.append("技能匹配度高")
    elif skill_score >= 50:
        analysis_parts.append("技能部分匹配")
    else:
        analysis_parts.append("技能匹配度较低")
    
    if experience_score >= 80:
        analysis_parts.append("经验符合要求")
    elif experience_score >= 50:
        analysis_parts.append("经验基本符合")
    else:
        analysis_parts.append("经验差距较大")
    
    # 生成优化建议
    suggestions = []
    if missing_skills:
        suggestions.append(f"建议补充技能：{', '.join(missing_skills[:3])}")
    if experience_score < 60:
        suggestions.append("建议在简历中突出相关项目经验")
    if education_score < 60:
        suggestions.append("建议考虑提升学历或突出专业技能")
    
    return {
        "total_score": round(total_score, 1),
        "skill_score": skill_score,
        "experience_score": experience_score,
        "education_score": education_score,
        "city_score": city_score,
        "salary_score": salary_score,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "match_analysis": "，".join(analysis_parts),
        "optimization_suggestions": suggestions,
    }


def find_matching_jobs(db: Session, resume: Resume, top_k: int = 10) -> List[Dict[str, Any]]:
    """
    为简历找到最匹配的岗位
    
    Args:
        db: 数据库会话
        resume: 简历对象
        top_k: 返回数量
    
    Returns:
        匹配结果列表
    """
    from services.rag.rag_service import search_relevant_jobs
    
    if top_k <= 0:
        return []

    # 构建查询文本
    query_parts = []
    if resume.current_position:
        query_parts.append(resume.current_position)
    if resume.skills:
        query_parts.extend(resume.skills[:5])
    if resume.expected_cities:
        query_parts.extend(resume.expected_cities[:2])
    
    query_text = " ".join(query_parts) if query_parts else "软件开发"
    
    # 使用 RAG 检索相关岗位；向量库不可用/异常时降级为最新岗位，
    # 不能把整次匹配请求变成 500（下方本就保留了无检索结果时的降级查询）
    job_ids = []
    try:
        job_ids = search_relevant_jobs(query_text, top_k=top_k * 2) or []
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            f"匹配检索失败，降级为最新岗位: resume_id={getattr(resume, 'id', None)} err={exc}"
        )

    jobs = []
    if job_ids:
        rows = db.query(Job).filter(Job.id.in_(job_ids)).all()
        by_id = {job.id: job for job in rows}
        # 按 RAG 返回顺序取库内仍存在的岗位：IN 查询不保序，
        # 同分时稳定排序会按主键而非相似度排列
        jobs = [by_id[jid] for jid in job_ids if jid in by_id]
    if not jobs:
        jobs = db.query(Job).order_by(Job.created_at.desc()).limit(top_k * 2).all()
    
    # 计算匹配分数
    match_results = []
    for job in jobs:
        match_result = match_resume_to_job(resume, job)
        match_result["job_id"] = job.id
        match_result["job_title"] = job.job_title
        match_result["company"] = job.company
        match_result["city"] = job.city
        match_result["salary"] = job.salary or "面议"
        match_result["job_type"] = job.job_type
        match_results.append(match_result)
    
    # 按总分排序
    match_results.sort(key=lambda x: x["total_score"], reverse=True)
    
    return match_results[:top_k]


def save_match_results(db: Session, user_id: int, resume_id: int, match_results: List[Dict]) -> List[MatchResult]:
    """
    保存匹配结果：同一 (简历, 岗位) 只保留最新一条。

    原来是无条件 `db.add` —— 同一份简历点三次「重新匹配」，库里就是三倍行数，
    而匹配历史又按 created_at 倒序读，重复项会把真正的历史挤掉（差距 #11）。

    这里按 (resume_id, job_id) 覆盖：分数变了就更新，没变也不新增，
    `created_at` 刷新为最近一次匹配时间。不同岗位的记录仍然各自保留，
    所以「历史」语义没变，只是同一对不再无限膨胀。
    """
    if not match_results:
        return []

    job_ids = [r["job_id"] for r in match_results]
    existing = {
        m.job_id: m
        for m in db.query(MatchResult).filter(
            MatchResult.resume_id == resume_id,
            MatchResult.job_id.in_(job_ids),
        )
    }

    saved_results = []
    for result in match_results:
        match = existing.get(result["job_id"])
        if match is None:
            match = MatchResult(
                resume_id=resume_id,
                job_id=result["job_id"],
                user_id=user_id,
            )
            db.add(match)

        match.user_id = user_id
        match.total_score = result["total_score"]
        match.skill_score = result.get("skill_score")
        match.experience_score = result.get("experience_score")
        match.education_score = result.get("education_score")
        match.city_score = result.get("city_score")
        match.salary_score = result.get("salary_score")
        match.matched_skills = result.get("matched_skills")
        match.missing_skills = result.get("missing_skills")
        match.match_analysis = result.get("match_analysis")
        match.optimization_suggestions = result.get("optimization_suggestions")
        match.created_at = datetime.now()

        saved_results.append(match)

    db.commit()
    return saved_results


__all__ = [
    "calculate_skill_score",
    "calculate_experience_score",
    "calculate_education_score",
    "calculate_city_score",
    "calculate_salary_score",
    "match_resume_to_job",
    "find_matching_jobs",
    "save_match_results",
    "MATCH_WEIGHTS",
]
