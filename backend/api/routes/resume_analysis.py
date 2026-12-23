# -*- coding: utf-8 -*-
"""
简历分析与优化API接口
"""
from fastapi import APIRouter, HTTPException, UploadFile, File, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from typing import Optional, List

from core.config import settings
from core.deps import get_current_user
from models.user import User
from services.resume_analyzer_service import resume_analyzer_service
from services.resume_service import (
    ALLOWED_EXTENSIONS,
    extract_text_from_bytes,
    get_file_ext,
    read_upload_with_limit,
)

router = APIRouter(prefix="/api/resume-analysis", tags=["简历分析优化"])


class ResumeAnalysisRequest(BaseModel):
    """简历分析请求"""
    resume_content: str


class ResumeOptimizeRequest(BaseModel):
    """简历优化请求"""
    resume_content: str
    job_description: str


class ResumeAnalysisResponse(BaseModel):
    """简历分析响应"""
    success: bool
    data: Optional[dict] = None
    error: Optional[str] = None


@router.post("/analyze", response_model=ResumeAnalysisResponse)
async def analyze_resume(
    request: ResumeAnalysisRequest,
    current_user: User = Depends(get_current_user),
):
    """
    分析简历内容
    
    - **resume_content**: 简历文本内容
    """
    if not request.resume_content.strip():
        raise HTTPException(status_code=400, detail="简历内容不能为空")
    
    result = await resume_analyzer_service.analyze_resume(request.resume_content)
    return result


@router.post("/optimize", response_model=ResumeAnalysisResponse)
async def optimize_resume_for_job(
    request: ResumeOptimizeRequest,
    current_user: User = Depends(get_current_user),
):
    """
    基于岗位JD优化简历
    
    - **resume_content**: 简历文本内容
    - **job_description**: 岗位描述(JD)
    """
    if not request.resume_content.strip():
        raise HTTPException(status_code=400, detail="简历内容不能为空")
    
    if not request.job_description.strip():
        raise HTTPException(status_code=400, detail="岗位描述不能为空")
    
    result = await resume_analyzer_service.optimize_resume_for_job(
        request.resume_content, 
        request.job_description
    )
    return result


@router.post("/upload-and-analyze", response_model=ResumeAnalysisResponse)
async def upload_and_analyze_resume(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    """
    上传简历文件并分析（不落盘）

    支持格式：txt, pdf, docx, doc；大小上限见 RESUME_MAX_FILE_SIZE
    """
    file_ext = get_file_ext(file.filename)
    if file_ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式，支持: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    # 边读边校验大小，避免超大文件一次性进入内存
    try:
        content = await read_upload_with_limit(file, settings.RESUME_MAX_FILE_SIZE)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # PDF / Word 走真正的解析器（此前是按 utf-8 强行解码，得到的是乱码）；
    # 解析是同步 CPU/IO 阻塞操作，丢进线程池，否则大文件会卡住整个事件循环
    try:
        text_content = await run_in_threadpool(extract_text_from_bytes, content, file_ext)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not text_content.strip():
        raise HTTPException(status_code=400, detail="未能从文件中提取到文本内容，若为扫描件请改用文本粘贴方式分析")

    result = await resume_analyzer_service.analyze_resume(text_content)
    return result
