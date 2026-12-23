# -*- coding: utf-8 -*-
"""
用户认证服务
"""
import secrets
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.user import User
from models.conversation import Conversation, Message
from models.file import UploadedFile
from models.log import LogEntry
from models.resume import Resume
from models.research_report import ResearchReport
from models.research_task import ResearchTask
from models.token_usage import TokenUsage
from schemas.user import RegisterRequest, LoginRequest, TokenResponse
from core.security import hash_password, verify_password, create_token
from core.exceptions import AuthException, BadRequestException, ConflictException, ExceptionFactory
from core.config import settings

from core.logger import get_logger

logger = get_logger("auth_service")


def register(db: Session, req: RegisterRequest) -> TokenResponse:
    """注册"""
    # 检查用户名是否已存在
    existing = db.query(User).filter(User.username == req.username).first()
    if existing:
        raise BadRequestException("用户名已存在")

    # 第一个注册的用户自动成为管理员
    user_count = db.query(User).count()
    role = "admin" if user_count == 0 else "user"

    user = User(
        username=req.username,
        password_hash=hash_password(req.password),
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return TokenResponse(
        token=create_token(user.id),
        user_id=user.id,
        username=user.username,
        role=user.role,
    )


def login(db: Session, req: LoginRequest) -> TokenResponse:
    """登录"""
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise AuthException("用户名或密码错误")

    return TokenResponse(
        token=create_token(user.id),
        user_id=user.id,
        username=user.username,
        role=user.role,
    )


def delete_user(db: Session, target_user_id: int, current_user_id: int) -> dict:
    """
    删除用户（管理员操作）。

    业务规则：
      1. 不能删自己
      2. 不能删最后一个管理员（防止失去管理权限）

    级联策略：
      - conversations + messages（ORM 级联自动删 messages）
      - uploaded_files（删 DB 记录 + 磁盘文件）
      - token_usages（删 DB 记录）
      - crawl_tasks.created_by 改 NULL（任务记录保留，因为是公共资产）

    返回删除统计信息。
    """
    if target_user_id == current_user_id:
        raise BadRequestException("不能删除自己")

    user = db.query(User).filter(User.id == target_user_id).first()
    if not user:
        raise ExceptionFactory.not_found("用户", target_user_id)

    # 检查是否是最后一个管理员
    if user.role == "admin":
        admin_count = db.query(User).filter(User.role == "admin").count()
        if admin_count <= 1:
            raise ConflictException("不能删除最后一个管理员，否则将失去所有管理权限")

    # ---- 1. 删除用户的会话（messages 必须先显式删）----
    # 批量 DELETE 不触发 ORM 的 delete-orphan 级联：不先删消息时，
    # MySQL 外键（messages.conversation_id → conversations.id，NO ACTION）会直接
    # 抛 1451 让整次注销 500；SQLite 未开外键时则留下孤儿消息。
    conv_ids = [
        cid for (cid,) in db.query(Conversation.id).filter(
            Conversation.user_id == target_user_id
        )
    ]
    conv_count = len(conv_ids)
    if conv_ids:
        db.query(Message).filter(Message.conversation_id.in_(conv_ids)).delete(
            synchronize_session=False
        )
        db.query(Conversation).filter(Conversation.id.in_(conv_ids)).delete(
            synchronize_session=False
        )

    # ---- 2. 删除用户上传的文件（DB 记录 + 磁盘文件）----
    uploaded = db.query(UploadedFile).filter(UploadedFile.user_id == target_user_id).all()
    file_count = len(uploaded)
    upload_dir = Path(settings.UPLOAD_DIR) if hasattr(settings, "UPLOAD_DIR") else Path("uploads")
    for f in uploaded:
        # 删磁盘文件：file_path 存的是相对路径（如 images/xxx.png）
        try:
            file_path = upload_dir / (f.file_path or f.stored_name)
            if file_path.exists():
                file_path.unlink()
        except Exception:
            pass  # 磁盘文件删除失败不阻断流程
        db.delete(f)

    # ---- 3. 删除 token 用量记录 ----
    token_count = db.query(TokenUsage).filter(TokenUsage.user_id == target_user_id).delete(
        synchronize_session=False
    )

    # ---- 3.5 删除画像与行为记录 ----
    # 这两张表都有 `user_id` 外键（NO ACTION）。漏掉它们时，只要用户产生过
    # 浏览/收藏行为或保存过偏好，`db.delete(user)` 就会抛 IntegrityError 1451，
    # 表现为「注销按钮点了报 500」——账号删不掉，数据也一直在。
    from models.user_profile import UserBehavior, UserProfile

    behavior_count = (
        db.query(UserBehavior)
        .filter(UserBehavior.user_id == target_user_id)
        .delete(synchronize_session=False)
    )
    db.query(UserProfile).filter(UserProfile.user_id == target_user_id).delete(
        synchronize_session=False
    )

    # ---- 4. 删除简历（原件 + 匹配记录 + 数据行）----
    # 简历里是手机号/邮箱/工作经历，属于最敏感的一类个人数据。
    # 之前只清 UploadedFile，简历原件与结构化 PII 全留在 uploads/resumes/ 和 resumes 表里，
    # 账号删了数据还在 —— 等于「注销」只注销了登录入口。
    from models.resume import Resume, MatchResult

    resumes = db.query(Resume).filter(Resume.user_id == target_user_id).all()
    resume_count = len(resumes)
    for r in resumes:
        try:
            if r.file_path and Path(r.file_path).exists():
                Path(r.file_path).unlink()
        except OSError:
            pass  # 磁盘清理失败不阻断注销，但会留下孤儿文件，由运维脚本定期清理

    resume_ids = [r.id for r in resumes]
    if resume_ids:
        db.query(MatchResult).filter(MatchResult.resume_id.in_(resume_ids)).delete(
            synchronize_session=False
        )
    db.query(Resume).filter(Resume.user_id == target_user_id).delete(
        synchronize_session=False
    )

    # ---- 4.5 删除城市择居研究报告与后台任务 ----
    # 这两张表没有 user_id 外键，漏清不会报错，只会静默残留用户的问题与报告正文
    report_count = (
        db.query(ResearchReport)
        .filter(ResearchReport.user_id == target_user_id)
        .delete(synchronize_session=False)
    )
    research_task_count = (
        db.query(ResearchTask)
        .filter(ResearchTask.user_id == target_user_id)
        .delete(synchronize_session=False)
    )

    # ---- 5. 采集任务 created_by 置 NULL（保留任务记录）----
    from models.job import CrawlTask
    db.query(CrawlTask).filter(CrawlTask.created_by == target_user_id).update(
        {CrawlTask.created_by: None}, synchronize_session=False
    )

    # ---- 5.5 日志：保留审计记录，只解除与用户的关联 ----
    # log_entries.user_id 是外键（RESTRICT），而每个请求都会写一条日志。
    # 不清这一步，**任何有日志的账号都删不掉**（实测 791 个号里 781 个有日志），
    # 表现是「删除按钮点了 500」，账号只能越积越多。
    # 日志是审计资产，不该随账号消失：username 冗余字段仍可追溯是谁。
    db.query(LogEntry).filter(LogEntry.user_id == target_user_id).update(
        {LogEntry.user_id: None}, synchronize_session=False
    )

    # ---- 6. 删除用户记录 ----
    # 先把要回显的字段取出来：commit 后 user 已是 deleted 状态，
    # 再读 user.username 会触发一次 refresh 并抛 ObjectDeletedError
    username = user.username
    db.delete(user)
    db.commit()

    return {
        "user_id": target_user_id,
        "username": username,
        "conversations_deleted": conv_count,
        "files_deleted": file_count,
        "resumes_deleted": resume_count,
        "behaviors_deleted": behavior_count or 0,
        "token_usages_deleted": token_count,
        "research_reports_deleted": report_count or 0,
        "research_tasks_deleted": research_task_count or 0,
    }


# ============================================================ 管理员：用户管理


def _fmt_time(dt) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def list_users(db: Session, *, q: str = "", role: str = "",
               page: int = 1, page_size: int = 20) -> dict:
    """管理员：分页 + 搜索 + 用户维度统计。

    统计一次取回（5 个 group by），不做「每行查一次」——
    用户一多，列表页就会变成几十次往返，翻页肉眼可见地卡。
    """
    query = db.query(User)
    if q and q.strip():
        # 用户名模糊搜索：管理员通常只记得一半
        query = query.filter(User.username.like(f"%{q.strip()}%"))
    if role in ("user", "admin"):
        query = query.filter(User.role == role)

    total = query.count()
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = (
        query.order_by(User.created_at.desc(), User.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    ids = [u.id for u in rows]
    if not ids:
        return {"items": [], "total": total, "page": page, "page_size": page_size}

    conv_counts = dict(
        db.query(Conversation.user_id, func.count(Conversation.id))
        .filter(Conversation.user_id.in_(ids))
        .group_by(Conversation.user_id)
        .all()
    )
    msg_counts = dict(
        db.query(Conversation.user_id, func.count(Message.id))
        .join(Message, Message.conversation_id == Conversation.id)
        .filter(Conversation.user_id.in_(ids))
        .group_by(Conversation.user_id)
        .all()
    )
    resume_counts = dict(
        db.query(Resume.user_id, func.count(Resume.id))
        .filter(Resume.user_id.in_(ids))
        .group_by(Resume.user_id)
        .all()
    )
    file_counts = dict(
        db.query(UploadedFile.user_id, func.count(UploadedFile.id))
        .filter(UploadedFile.user_id.in_(ids))
        .group_by(UploadedFile.user_id)
        .all()
    )
    token_rows = (
        db.query(
            TokenUsage.user_id,
            func.count(TokenUsage.id),
            func.coalesce(func.sum(TokenUsage.total_tokens), 0),
        )
        .filter(TokenUsage.user_id.in_(ids))
        .group_by(TokenUsage.user_id)
        .all()
    )
    tokens = {uid: (calls, int(tokens_ or 0)) for uid, calls, tokens_ in token_rows}
    last_active = dict(
        db.query(LogEntry.user_id, func.max(LogEntry.created_at))
        .filter(LogEntry.user_id.in_(ids))
        .group_by(LogEntry.user_id)
        .all()
    )

    items = []
    for u in rows:
        calls, used = tokens.get(u.id, (0, 0))
        items.append({
            "id": u.id,
            "username": u.username,
            "role": u.role,
            "created_at": _fmt_time(u.created_at),
            "last_active": _fmt_time(last_active.get(u.id)),
            "conversations": conv_counts.get(u.id, 0),
            "messages": msg_counts.get(u.id, 0),
            "resumes": resume_counts.get(u.id, 0),
            "files": file_counts.get(u.id, 0),
            "llm_calls": calls,
            "tokens": used,
        })

    return {"items": items, "total": total, "page": page, "page_size": page_size}


def change_role(db: Session, *, target_user_id: int, current_user_id: int, role: str) -> dict:
    """管理员：修改角色。

    两条硬规则（都是「把自己锁在门外」的典型事故）：
      1. 不能改自己的角色 —— 误降级后连管理页都进不去
      2. 不能把最后一个管理员降级 —— 系统会失去所有管理能力
    """
    if role not in ("user", "admin"):
        raise BadRequestException("角色只能是 user 或 admin")
    if target_user_id == current_user_id:
        raise BadRequestException("不能修改自己的角色，请让其他管理员操作")

    user = db.query(User).filter(User.id == target_user_id).first()
    if not user:
        raise BadRequestException("用户不存在")

    if user.role == "admin" and role != "admin":
        admin_count = db.query(User).filter(User.role == "admin").count()
        if admin_count <= 1:
            raise BadRequestException("这是最后一个管理员，不能降级")

    old_role = user.role
    user.role = role
    db.commit()
    return {"user_id": user.id, "username": user.username,
            "old_role": old_role, "role": role}


def reset_password(db: Session, *, target_user_id: int, password: str | None = None) -> dict:
    """管理员：重置用户密码。

    不传密码则生成一次性临时密码并在响应里回显一次 ——
    管理员没有别的办法看到别人的密码，也不该能「查出」原密码（库里只有哈希）。
    """
    user = db.query(User).filter(User.id == target_user_id).first()
    if not user:
        raise BadRequestException("用户不存在")

    new_password = (password or "").strip() or _random_password()
    if len(new_password) < 6:
        raise BadRequestException("密码至少 6 位")
    if len(new_password) > 100:
        raise BadRequestException("密码不能超过 100 位")

    user.password_hash = hash_password(new_password)
    db.commit()
    return {"user_id": user.id, "username": user.username,
            "password": new_password, "generated": not (password or "").strip()}


def _random_password(length: int = 12) -> str:
    """生成临时密码：去掉 0/O、1/l/I 这类抄错就登不上的字符。"""
    alphabet = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


# ============================================================ 管理员：批量删除

BULK_DELETE_CHUNK = 100
# 一次点掉半个库不是「清理」，是事故：超过这个数必须缩小条件
BULK_DELETE_LIMIT = 2000


def _active_user_ids(db: Session) -> set[int]:
    """有实际使用痕迹的用户（会话/简历/文件/token/行为）。

    日志**不算**痕迹：操作日志是中间件给每个请求都写的，
    把它计入「有数据」，「只删空号」就永远命中 0 人（实测 791 个号里 781 个有日志）。
    """
    from models.user_profile import UserBehavior

    ids: set[int] = set()
    for model in (Conversation, Resume, UploadedFile, TokenUsage, UserBehavior):
        ids.update(uid for (uid,) in db.query(model.user_id).distinct().all() if uid)
    return ids


def _purge_users(db: Session, ids: list[int]) -> int:
    """清理一批用户的关联数据并删除账号本身（调用方负责 commit）。"""
    if not ids:
        return 0

    # 日志保留记录、切断关联（user_id 有外键，不清就删不掉账号）
    db.query(LogEntry).filter(LogEntry.user_id.in_(ids)).update(
        {LogEntry.user_id: None}, synchronize_session=False
    )

    # 会话 + 消息（bulk delete 不走 ORM 级联，必须显式删消息）
    conv_ids = [cid for (cid,) in db.query(Conversation.id).filter(Conversation.user_id.in_(ids))]
    if conv_ids:
        db.query(Message).filter(Message.conversation_id.in_(conv_ids)).delete(
            synchronize_session=False
        )
        db.query(Conversation).filter(Conversation.id.in_(conv_ids)).delete(
            synchronize_session=False
        )

    # 上传文件：先删磁盘再删记录（磁盘失败不阻断，否则整批删不掉）
    upload_dir = Path(settings.UPLOAD_DIR) if hasattr(settings, "UPLOAD_DIR") else Path("uploads")
    for f in db.query(UploadedFile).filter(UploadedFile.user_id.in_(ids)).all():
        try:
            path = upload_dir / (f.file_path or f.stored_name)
            if path.exists():
                path.unlink()
        except OSError:
            # 记录已删、文件还在 = 磁盘残留（含个人简历），必须能在日志里追到
            logger.warning("删除上传文件失败，磁盘可能残留脏文件", exc_info=True)
    db.query(UploadedFile).filter(UploadedFile.user_id.in_(ids)).delete(
        synchronize_session=False
    )

    # 简历 + 匹配记录
    from models.resume import MatchResult

    resumes = db.query(Resume).filter(Resume.user_id.in_(ids)).all()
    for r in resumes:
        try:
            if r.file_path and Path(r.file_path).exists():
                Path(r.file_path).unlink()
        except OSError:
            # 同上：简历含个人信息，删不掉要留痕
            logger.warning("删除简历文件失败，磁盘可能残留脏文件", exc_info=True)
    resume_ids = [r.id for r in resumes]
    if resume_ids:
        db.query(MatchResult).filter(MatchResult.resume_id.in_(resume_ids)).delete(
            synchronize_session=False
        )
    db.query(Resume).filter(Resume.user_id.in_(ids)).delete(synchronize_session=False)

    # 画像 / 行为 / token
    from models.user_profile import UserBehavior, UserProfile

    db.query(UserBehavior).filter(UserBehavior.user_id.in_(ids)).delete(synchronize_session=False)
    db.query(UserProfile).filter(UserProfile.user_id.in_(ids)).delete(synchronize_session=False)
    db.query(TokenUsage).filter(TokenUsage.user_id.in_(ids)).delete(synchronize_session=False)

    # 城市择居研究报告与后台任务（无外键，漏清不会报错，只会静默残留）
    db.query(ResearchReport).filter(ResearchReport.user_id.in_(ids)).delete(
        synchronize_session=False
    )
    db.query(ResearchTask).filter(ResearchTask.user_id.in_(ids)).delete(
        synchronize_session=False
    )

    # 采集任务是公共资产：保留任务，只把创建人置空
    from models.job import CrawlTask

    db.query(CrawlTask).filter(CrawlTask.created_by.in_(ids)).update(
        {CrawlTask.created_by: None}, synchronize_session=False
    )

    return db.query(User).filter(User.id.in_(ids)).delete(synchronize_session=False)


def bulk_delete_users(db: Session, *, current_user_id: int,
                      ids: list[int] | None = None, q: str = "", role: str = "",
                      created_before=None, only_empty: bool = False,
                      dry_run: bool = True) -> dict:
    """批量删除账号（管理员）。

    设计要点：
      1. **先预览再执行**：dry_run 返回会删多少人、其中多少带数据、哪些被保护
      2. **保护不可绕过**：自己与管理员一律跳过，且回报数量而不是报错
         （批量场景里报错会让人反复试，静默保留 + 明示更安全）
      3. **分批提交**：几百个号一个事务会长时间锁 users 表，按 100 一批
      4. **筛选必须显式**：既没给 id 也没给条件时直接拒绝，防「空条件删全库」
    """
    if ids:
        users = db.query(User).filter(User.id.in_(ids)).all()
    else:
        if not (q or role or created_before or only_empty):
            raise BadRequestException("批量删除必须指定账号 id 或至少一个筛选条件")

        query = db.query(User)
        if q and q.strip():
            query = query.filter(User.username.like(f"%{q.strip()}%"))
        if role in ("user", "admin"):
            query = query.filter(User.role == role)
        if created_before:
            query = query.filter(User.created_at < created_before)
        users = query.order_by(User.id.asc()).all()

        if only_empty:
            active = _active_user_ids(db)
            users = [u for u in users if u.id not in active]

    if len(users) > BULK_DELETE_LIMIT:
        raise BadRequestException(
            f"单次最多删除 {BULK_DELETE_LIMIT} 个账号（本次匹配 {len(users)} 个），请缩小条件"
        )

    self_protected = [u.username for u in users if u.id == current_user_id]
    admin_protected = [
        u.username for u in users if u.role == "admin" and u.id != current_user_id
    ]
    candidates = [u for u in users if u.id != current_user_id and u.role != "admin"]

    active = _active_user_ids(db)
    result = {
        "dry_run": bool(dry_run),
        "matched": len(users),
        "deletable": len(candidates),
        "with_data": sum(1 for u in candidates if u.id in active),
        "protected_self": self_protected,
        "protected_admins": admin_protected,
        "samples": [u.username for u in candidates[:10]],
        "deleted": 0,
    }
    if dry_run or not candidates:
        return result

    candidate_ids = [u.id for u in candidates]
    deleted = 0
    for start in range(0, len(candidate_ids), BULK_DELETE_CHUNK):
        chunk = candidate_ids[start:start + BULK_DELETE_CHUNK]
        deleted += _purge_users(db, chunk)
        db.commit()

    result["deleted"] = deleted
    return result
