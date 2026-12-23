# -*- coding: utf-8 -*-
"""
文件上传服务 - 图片上传与保存
"""
import uuid
import mimetypes
from pathlib import Path
from datetime import datetime
from sqlalchemy.orm import Session
from fastapi import UploadFile

from core.config import settings
from core.exceptions import BadRequestException
from core.logger import get_logger
from models.file import UploadedFile

logger = get_logger("upload_service")


def _ensure_upload_dirs() -> tuple[Path, Path]:
    """确保上传根目录和图片子目录存在，返回 (root, image_dir)"""
    upload_root = Path(settings.UPLOAD_DIR)
    image_dir = upload_root / "images"
    upload_root.mkdir(exist_ok=True, parents=True)
    image_dir.mkdir(exist_ok=True, parents=True)
    return upload_root, image_dir


def _detect_type(ext: str, mime: str) -> str:
    """根据扩展名 + MIME 双重判定文件类型（image / other）。

    扩展名白名单优先：附件后缀不能被客户端伪造的 `image/*` 头改判成图片
    （否则合法 `.pdf` 会被图片白名单拒绝成 400）。仅当后缀不在两套白名单
    中时才由 MIME 兜底，让后续白名单错误提示能区分「图片/文件」。
    """
    ext = (ext or "").lower().lstrip(".")
    if ext in settings.UPLOAD_ALLOWED_IMAGE_EXTS:
        return "image"
    if ext in settings.UPLOAD_ALLOWED_FILE_EXTS:
        return "other"
    if mime and mime.startswith("image/"):
        return "image"
    return "other"


_NAME_MAX = UploadedFile.__table__.c.original_name.type.length or 255
_MIME_MAX = UploadedFile.__table__.c.mime_type.type.length or 100


def _clip_filename(name: str, limit: int = _NAME_MAX) -> str:
    """超长文件名按列宽截断，尽量保留扩展名（截断后扩展名缺失会被看成一团乱码）。"""
    if len(name) <= limit:
        return name
    suffix = Path(name).suffix
    if suffix and len(suffix) < limit:
        return name[: limit - len(suffix)] + suffix
    return name[:limit]


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit]


async def save_uploaded_file(
    db: Session,
    user_id: int,
    file: UploadFile,
    force_type: str | None = None,
) -> UploadedFile:
    """
    保存上传的文件/图片到磁盘，记录到数据库。
    图片限制 10MB；扩展名白名单。
    """
    # 0. 准备路径
    _ensure_upload_dirs()

    # 1. 基本信息
    original_name = file.filename or f"upload_{int(datetime.now().timestamp())}"
    original_name = _clip_filename(original_name)
    ext = Path(original_name).suffix.lstrip(".").lower()
    mime = file.content_type or mimetypes.guess_type(original_name)[0] or ""

    # 2. 类型判定 + 大小限制
    if force_type:
        file_type = force_type
    else:
        file_type = _detect_type(ext, mime)

    # 扩展名白名单（图片与附件各一套）。`/uploads` 是同源静态托管，白名单放开的
    # .html/.svg 会被浏览器当页面执行；无扩展名的文件也无从判断，一律拒。
    allowed_exts = (
        settings.UPLOAD_ALLOWED_IMAGE_EXTS
        if file_type == "image"
        else settings.UPLOAD_ALLOWED_FILE_EXTS
    )
    if ext not in allowed_exts:
        kind = "图片" if file_type == "image" else "文件"
        raise BadRequestException(
            f"不支持的{kind}格式：{ext or '（无扩展名）'}，"
            f"允许: {', '.join(sorted(allowed_exts))}"
        )

    # 3. 读取内容（限制大小）
    chunks: list[bytes] = []
    total = 0
    max_size = (
        settings.UPLOAD_IMAGE_MAX_SIZE
        if file_type == "image"
        else 50 * 1024 * 1024
    )
    while True:
        chunk = await file.read(1024 * 64)
        if not chunk:
            break
        total += len(chunk)
        if total > max_size:
            raise BadRequestException(f"文件大小超过限制：{max_size // 1024 // 1024}MB")
        chunks.append(chunk)
    content = b"".join(chunks)

    # 4. 生成存储文件名
    # 目录结构: backend/uploads/images/<stored_name>  对应  /uploads/images/<stored_name>
    stored_name = f"{uuid.uuid4().hex}{('.' + ext) if ext else ''}"
    sub = "images" if file_type == "image" else "files"
    sub_rel = f"{sub}/{stored_name}"                 # images/xxx.png
    abs_path = Path(settings.UPLOAD_DIR) / sub_rel   # backend/uploads/images/xxx.png
    abs_path.parent.mkdir(parents=True, exist_ok=True)

    # 5. 写磁盘
    with open(abs_path, "wb") as f:
        f.write(content)

    # 6. 组装访问 URL（main.py 把 backend/uploads 挂到 /uploads）
    base = settings.UPLOAD_BASE_URL.rstrip("/") if settings.UPLOAD_BASE_URL else ""
    file_url = f"{base}/uploads/{sub_rel}" if base else f"/uploads/{sub_rel}"

    # 7. 写数据库（file_path 存相对路径，用于后续删除磁盘文件）
    rec = UploadedFile(
        user_id=user_id,
        original_name=original_name,
        stored_name=stored_name,
        file_path=sub_rel,
        file_url=file_url,
        mime_type=_clip(mime, _MIME_MAX),
        file_size=total,
        file_type=file_type,
    )
    db.add(rec)
    try:
        db.commit()
        db.refresh(rec)
    except Exception:
        # 文件已写盘但记录没落库：回滚事务并删掉刚写的文件，避免个人文件无主残留
        try:
            db.rollback()
        except Exception:
            logger.debug("上传记录写入失败后回滚异常", exc_info=True)
        try:
            if abs_path.exists():
                abs_path.unlink()
        except OSError:
            logger.warning("上传记录写入失败且清理磁盘文件失败，磁盘可能残留", exc_info=True)
        raise

    logger.info(f"用户{user_id} 上传文件: {original_name} -> {sub_rel} ({total} bytes)")
    return rec


def get_file(db: Session, file_id: int, user_id: int) -> UploadedFile | None:
    """按 user_id 隔离查询文件记录（用户只能查到自己的文件）"""
    return db.query(UploadedFile).filter(
        UploadedFile.id == file_id,
        UploadedFile.user_id == user_id,
    ).first()
