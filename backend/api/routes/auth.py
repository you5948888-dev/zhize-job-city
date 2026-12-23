# -*- coding: utf-8 -*-
"""
认证接口 - 注册 / 登录
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from core.deps import get_db
from schemas.user import (
    BatchDeleteRequest, LoginRequest, PasswordResetRequest, RegisterRequest,
    RoleUpdate, TokenResponse,
)
from services import auth_service, log_service
from core.deps import get_current_user, get_admin_user
from core.exceptions import BadRequestException
from models.user import User

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.post("/register", response_model=TokenResponse)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    """用户注册"""
    return auth_service.register(db, req)


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    """用户登录"""
    return auth_service.login(db, req)


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    """获取当前用户信息"""
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "created_at": str(user.created_at),
    }


@router.get("/users")
def list_users(
    q: str = Query("", max_length=50, description="用户名模糊搜索"),
    role: str = Query("", description="角色筛选：user / admin"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页条数"),
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """管理员：用户列表（分页 + 搜索 + 用户维度统计）。

    返回 `{items, total, page, page_size}`。统计（会话/简历/文件/token）一次取回，
    列表页不再逐行查库。
    """
    return auth_service.list_users(db, q=q, role=role, page=page, page_size=page_size)


@router.put("/users/{user_id}/role")
def update_role(
    user_id: int,
    req: RoleUpdate,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """管理员：修改用户角色（不能改自己、不能降级最后一个管理员）"""
    result = auth_service.change_role(
        db, target_user_id=user_id, current_user_id=admin.id, role=req.role
    )
    log_service.add_log(
        db,
        operation_type="user_role",
        user_id=admin.id,
        username=admin.username,
        message=f"修改用户 {result['username']}(id={user_id}) 角色："
                f"{result['old_role']} → {result['role']}",
        level="warn",
    )
    return {"message": f"已将 {result['username']} 角色改为 {result['role']}", **result}


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    req: PasswordResetRequest | None = None,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """管理员：重置用户密码。不传密码则生成临时密码，只在响应里回显这一次。"""
    result = auth_service.reset_password(
        db, target_user_id=user_id, password=(req.password if req else None)
    )
    log_service.add_log(
        db,
        operation_type="user_reset_password",
        user_id=admin.id,
        username=admin.username,
        message=f"重置用户 {result['username']}(id={user_id}) 的密码"
                f"{'（系统生成临时密码）' if result['generated'] else ''}",
        level="warn",
    )
    return {
        "message": f"已重置 {result['username']} 的密码",
        "username": result["username"],
        "password": result["password"],
        "generated": result["generated"],
    }


@router.post("/users/batch-delete")
def batch_delete_users(
    req: BatchDeleteRequest,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """管理员：批量删除账号。默认 `dry_run=true` 只预览，执行必须 `confirm="DELETE"`。

    设计取舍：
      - 自己和管理员一律跳过（回报数量，不报错）——批量场景报错会让人反复试
      - 按 100 个一批提交，避免几百行一个事务长时间锁 users 表
      - 日志保留（只把 user_id 置空），删号不该抹掉审计痕迹
    """
    if not req.dry_run and req.confirm != "DELETE":
        raise BadRequestException('执行删除需在 confirm 中提交 "DELETE"')

    created_before = None
    if req.created_before:
        try:
            created_before = datetime.strptime(req.created_before.strip(), "%Y-%m-%d")
        except ValueError:
            raise BadRequestException("created_before 格式应为 YYYY-MM-DD")

    result = auth_service.bulk_delete_users(
        db,
        current_user_id=admin.id,
        ids=req.ids,
        q=req.q,
        role=req.role,
        created_before=created_before,
        only_empty=req.only_empty,
        dry_run=req.dry_run,
    )

    if not req.dry_run and result["deleted"]:
        log_service.add_log(
            db,
            operation_type="user_delete",
            user_id=admin.id,
            username=admin.username,
            message=(
                f"批量删除账号 {result['deleted']} 个（匹配 {result['matched']} 个，"
                f"q={req.q!r} role={req.role!r} only_empty={req.only_empty} "
                f"before={req.created_before or '-'} 显式 id {len(req.ids or [])} 个）；"
                f"保护跳过：自己 {len(result['protected_self'])}、"
                f"管理员 {len(result['protected_admins'])}"
            ),
            level="warn",
        )
    return result


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """
    删除用户（管理员）。
    - 不能删除自己
    - 不能删除最后一个管理员
    - 级联清理：会话/消息/上传文件/Token 用量；采集任务 created_by 置 NULL
    """
    result = auth_service.delete_user(db, target_user_id=user_id, current_user_id=admin.id)

    log_service.add_log(
        db,
        operation_type="user_delete",
        user_id=admin.id,
        username=admin.username,
        message=(
            f"删除用户 {result['username']} (id={user_id})："
            f"会话 {result['conversations_deleted']} 条 / "
            f"文件 {result['files_deleted']} 个 / "
            f"简历 {result['resumes_deleted']} 份 / "
            f"Token 用量 {result['token_usages_deleted']} 条 / "
            f"择居报告 {result['research_reports_deleted']} 份 / "
            f"研究任务 {result['research_tasks_deleted']} 条"
        ),
        level="warn",
    )
    return {
        "message": "用户删除成功",
        **result,
    }
