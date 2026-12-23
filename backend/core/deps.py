# -*- coding: utf-8 -*-
"""
FastAPI 公共依赖注入
"""
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from core.security import decode_token
from core.exceptions import AuthException, PermissionException
from database.session import SessionLocal


def get_db():
    """注入数据库会话"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    authorization: str = Header(None),
    db: Session = Depends(get_db),
):
    """JWT 认证，返回 User 对象"""
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthException("缺少认证令牌")

    token = authorization.split(" ", 1)[1]
    try:
        user_id = decode_token(token)
    except Exception:
        raise AuthException("令牌无效或已过期")

    from models.user import User
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise AuthException("用户不存在")

    return user


def get_admin_user(
    user = Depends(get_current_user),
):
    """要求管理员权限"""
    if user.role != "admin":
        raise PermissionException("需要管理员权限")
    return user
