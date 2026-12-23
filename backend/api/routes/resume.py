# -*- coding: utf-8 -*-
"""
简历相关 API 路由
"""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from typing import List, Dict
from datetime import datetime

from core.deps import get_db, get_current_user
from core.logger import get_logger
from models.user import User
from models.resume import Resume
from schemas.resume import (
    ResumeResponse, MatchResultResponse, MatchReport, ResumeListResponse
)
from core.config import settings
from services.resume_service import (
    ResumeContentError, save_uploaded_file, parse_resume, read_upload_with_limit
)
from services.matching_service import find_matching_jobs, save_match_results
from services.usage_service import match_history

logger = get_logger("api.resume")

# 前缀必须带 /api：前端 axios 的 baseURL 是 /api，vite 也只代理 /api 与 /health。
# 原前缀 "/resume" 会让前端请求（/api + /resume/...）与后端实际路径对不上，简历功能整体 404。
router = APIRouter(prefix="/api/resume", tags=["简历"])


@router.post("/upload", response_model=ResumeResponse)
async def upload_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    上传并解析简历
    
    支持格式：PDF、Word (docx/doc)、TXT
    最大大小：10MB
    """
    # 边读边校验大小，防止超大文件一次性读入内存
    try:
        content = await read_upload_with_limit(file, settings.RESUME_MAX_FILE_SIZE)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    try:
        # 保存文件（同步磁盘 IO，丢进线程池，避免阻塞事件循环）
        file_path, file_type = await run_in_threadpool(
            save_uploaded_file, content, file.filename, current_user.id
        )
        
        # 创建简历记录
        resume = Resume(
            user_id=current_user.id,
            filename=file.filename or "resume",
            file_path=file_path,
            file_type=file_type,
            file_size=len(content),
            status="parsing",
        )
        db.add(resume)
        db.commit()
        db.refresh(resume)
        
        # 解析简历（PDF/Word 解析 + LLM 调用是秒级同步阻塞，
        # 必须丢进线程池，否则整个服务的请求都会排队等这一个任务）
        try:
            parse_result = await run_in_threadpool(parse_resume, file_path, file_type)
            
            # 更新简历信息
            resume.raw_text = parse_result.get("raw_text")
            resume.parsed_data = parse_result.get("parsed_data")
            resume.name = parse_result.get("name")
            resume.phone = parse_result.get("phone")
            resume.email = parse_result.get("email")
            resume.education = parse_result.get("education")
            resume.school = parse_result.get("school")
            resume.major = parse_result.get("major")
            resume.experience_years = parse_result.get("experience_years")
            resume.current_company = parse_result.get("current_company")
            resume.current_position = parse_result.get("current_position")
            resume.skills = parse_result.get("skills", [])
            resume.expected_cities = parse_result.get("expected_cities", [])
            resume.expected_salary_min = parse_result.get("expected_salary_min")
            resume.expected_salary_max = parse_result.get("expected_salary_max")
            resume.expected_job_type = parse_result.get("expected_job_type")
            # status 必须取解析结果里的值：`parse_resume` 会区分 `parsed` 与
            # `parsed_degraded`（模型不可用时降级为规则提取）。写死成 "parsed" 的话，
            # 「AI 解析」和「正则猜出来的」在库里长得一模一样，历史列表再也分不出来，
            # 用户只能看到上传那一刻的一次性 toast。
            resume.status = parse_result.get("status") or "parsed"
            
            db.commit()
            db.refresh(resume)
            
            logger.info(f"简历解析成功: {resume.id} - {resume.name}")
            
        except ResumeContentError as e:
            resume.status = "failed"
            resume.parse_error = str(e)
            db.commit()
            logger.warning(f"简历内容无法解析: {e}")
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            resume.status = "failed"
            resume.parse_error = str(e)
            db.commit()
            logger.error(f"简历解析失败: {e}", exc_info=True)
            # 不把内部异常细节回传给客户端，避免泄露路径 / 密钥等内部信息
            raise HTTPException(status_code=500, detail="简历解析失败，请稍后重试")
        
        return ResumeResponse(
            id=resume.id,
            filename=resume.filename,
            file_type=resume.file_type,
            name=resume.name,
            phone=resume.phone,
            email=resume.email,
            education=resume.education,
            school=resume.school,
            major=resume.major,
            experience_years=resume.experience_years,
            current_company=resume.current_company,
            current_position=resume.current_position,
            skills=resume.skills or [],
            expected_cities=resume.expected_cities or [],
            expected_salary_min=resume.expected_salary_min,
            expected_salary_max=resume.expected_salary_max,
            expected_job_type=resume.expected_job_type,
            status=resume.status,
            degraded=bool(parse_result.get("degraded")),
            degraded_reason=parse_result.get("degraded_reason"),
            created_at=str(resume.created_at) if resume.created_at else None,
        )
        
    except HTTPException:
        # 内层已构造好状态码与用户可读文案（400 内容/格式问题、500 解析失败），
        # 不能被外层 except Exception 再吞掉改写成「简历上传失败」
        raise
    except ValueError as e:
        # ValueError 是主动校验失败（格式不支持 / 内容为空），文案本身可以给用户看
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"简历上传失败: {e}", exc_info=True)
        # 与上面的解析失败分支保持一致：内部异常可能带绝对路径、SQL 片段、
        # 模型配置，只进日志不回传。要排查就查这条日志的 traceback
        raise HTTPException(status_code=500, detail="简历上传失败，请稍后重试")


@router.get("/list", response_model=ResumeListResponse)
def list_resumes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取用户的所有简历"""
    resumes = db.query(Resume).filter(
        Resume.user_id == current_user.id
    ).order_by(Resume.created_at.desc()).all()
    
    resume_list = [
        ResumeResponse(
            id=r.id,
            filename=r.filename,
            file_type=r.file_type,
            name=r.name,
            phone=r.phone,
            email=r.email,
            education=r.education,
            school=r.school,
            major=r.major,
            experience_years=r.experience_years,
            current_company=r.current_company,
            current_position=r.current_position,
            skills=r.skills or [],
            expected_cities=r.expected_cities or [],
            expected_salary_min=r.expected_salary_min,
            expected_salary_max=r.expected_salary_max,
            expected_job_type=r.expected_job_type,
            status=r.status,
            created_at=str(r.created_at) if r.created_at else None,
        )
        for r in resumes
    ]
    
    return ResumeListResponse(total=len(resume_list), resumes=resume_list)


# 注意：静态路径必须注册在 `/{resume_id}` 之前。
# FastAPI 按注册顺序匹配，`/match-history` 若排在 `/{resume_id}` 后面，
# 会被当成 resume_id="match-history" 解析 int 失败，直接返回 422 参数校验失败。
@router.get("/match-history")
def get_match_history(
    limit: int = Query(20, ge=1, le=100, description="返回条数"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    最近匹配记录（按「简历 × 岗位」去重，只留最新一次）。

    `match_results` 以前只写不读，用户重新匹配后旧结果既看不到也删不掉；
    配合 `save_match_results` 改成因 (简历, 岗位) 覆盖，这里读到的就是
    「每个岗位最近一次被打多少分」，而不是同一批结果的重复堆叠。
    """
    return {"items": match_history(db, current_user.id, limit=limit)}


@router.get("/{resume_id}", response_model=ResumeResponse)
def get_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单个简历详情"""
    resume = db.query(Resume).filter(
        Resume.id == resume_id,
        Resume.user_id == current_user.id,
    ).first()
    
    if not resume:
        raise HTTPException(status_code=404, detail="简历不存在")
    
    return ResumeResponse(
        id=resume.id,
        filename=resume.filename,
        file_type=resume.file_type,
        name=resume.name,
        phone=resume.phone,
        email=resume.email,
        education=resume.education,
        school=resume.school,
        major=resume.major,
        experience_years=resume.experience_years,
        current_company=resume.current_company,
        current_position=resume.current_position,
        skills=resume.skills or [],
        expected_cities=resume.expected_cities or [],
        expected_salary_min=resume.expected_salary_min,
        expected_salary_max=resume.expected_salary_max,
        expected_job_type=resume.expected_job_type,
        status=resume.status,
        created_at=str(resume.created_at) if resume.created_at else None,
    )


@router.post("/{resume_id}/match", response_model=MatchReport)
def match_resume_to_jobs(
    resume_id: int,
    top_k: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    简历匹配岗位
    
    返回最匹配的岗位列表和匹配分析
    """
    resume = db.query(Resume).filter(
        Resume.id == resume_id,
        Resume.user_id == current_user.id,
    ).first()
    
    if not resume:
        raise HTTPException(status_code=404, detail="简历不存在")
    
    # `parsed_degraded` 也是「解析完成」（模型不可用时用规则提取），必须放行：
    # 只认 "parsed" 会让降级简历的「开始匹配」直接 400，而页面上明明显示了字段。
    if resume.status not in ("parsed", "parsed_degraded"):
        raise HTTPException(status_code=400, detail="简历尚未解析完成")
    
    # 查找匹配岗位
    match_results = find_matching_jobs(db, resume, top_k=top_k)
    
    # 保存匹配结果
    save_match_results(db, current_user.id, resume.id, match_results)
    
    # 构建响应
    matches = [
        MatchResultResponse(
            job_id=r["job_id"],
            job_title=r["job_title"],
            company=r["company"],
            city=r["city"],
            salary=r["salary"],
            job_type=r.get("job_type"),
            total_score=r["total_score"],
            skill_score=r["skill_score"],
            experience_score=r["experience_score"],
            education_score=r["education_score"],
            city_score=r["city_score"],
            salary_score=r["salary_score"],
            matched_skills=r["matched_skills"],
            missing_skills=r["missing_skills"],
            match_analysis=r["match_analysis"],
            optimization_suggestions=r["optimization_suggestions"],
        )
        for r in match_results
    ]
    
    # 生成摘要
    avg_score = sum(r["total_score"] for r in match_results) / len(match_results) if match_results else 0
    top_match = match_results[0] if match_results else None
    
    summary = {
        "average_score": round(avg_score, 1),
        "top_match": {
            "job_title": top_match["job_title"],
            "company": top_match["company"],
            "score": top_match["total_score"],
        } if top_match else None,
        "common_missing_skills": _get_common_missing_skills(match_results),
        "recommendations": _generate_match_recommendations(match_results, resume),
    }
    
    return MatchReport(
        resume_id=resume.id,
        resume_name=resume.name,
        total_matches=len(matches),
        matches=matches,
        summary=summary,
    )


def _get_common_missing_skills(match_results: List[Dict]) -> List[str]:
    """获取共同缺失的技能"""
    skill_counts = {}
    for r in match_results:
        for skill in r.get("missing_skills", []):
            skill_counts[skill] = skill_counts.get(skill, 0) + 1
    
    # 返回出现次数最多的技能
    sorted_skills = sorted(skill_counts.items(), key=lambda x: x[1], reverse=True)
    return [skill for skill, _ in sorted_skills[:5]]


def _generate_match_recommendations(match_results: List[Dict], resume: Resume) -> List[str]:
    """生成匹配建议"""
    recommendations = []
    
    if not match_results:
        return ["暂无匹配岗位，建议扩大搜索范围"]
    
    avg_score = sum(r["total_score"] for r in match_results) / len(match_results)
    
    if avg_score < 50:
        recommendations.append("整体匹配分较低，建议补充相关技能或调整求职方向")
    
    # 分析技能匹配
    all_missing = []
    for r in match_results:
        all_missing.extend(r.get("missing_skills", []))
    
    if all_missing:
        from collections import Counter
        common_missing = Counter(all_missing).most_common(3)
        skills_str = "、".join([s for s, _ in common_missing])
        recommendations.append(f"建议优先学习：{skills_str}")
    
    return recommendations


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除简历"""
    resume = db.query(Resume).filter(
        Resume.id == resume_id,
        Resume.user_id == current_user.id,
    ).first()
    
    if not resume:
        raise HTTPException(status_code=404, detail="简历不存在")
    
    # 1. 先删匹配结果：match_results.resume_id 是外键，留着的孤儿行仍能
    #    反查到这份简历的分析文本（含技能/薪资期望），等于「删了但没删干净」
    from models.resume import MatchResult

    match_count = (
        db.query(MatchResult)
        .filter(MatchResult.resume_id == resume.id)
        .delete(synchronize_session=False)
    )

    # 2. 删磁盘文件。文件可能已被人工清理，删失败不该让整个请求 500
    import os
    try:
        if resume.file_path and os.path.exists(resume.file_path):
            os.remove(resume.file_path)
    except OSError as e:
        logger.warning(f"简历文件删除失败（继续删库）: {resume.file_path} | {e}")

    # 3. 删数据库记录
    db.delete(resume)
    db.commit()
    
    return {"message": "简历已删除", "id": resume_id, "matches_deleted": match_count}
