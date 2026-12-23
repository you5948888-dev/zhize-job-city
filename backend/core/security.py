# -*- coding: utf-8 -*-
"""
JWT 令牌 + 密码加密
"""
import jwt
from datetime import datetime, timedelta, timezone
from passlib.context import CryptContext

from core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """bcrypt 加密密码（截断到72字节）"""
    return pwd_context.hash(password[:72])


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """验证密码"""
    return pwd_context.verify(plain_password[:72], hashed_password)


def create_token(user_id: int) -> str:
    """生成 JWT token"""
    payload = {
        "sub": str(user_id),
        # utcnow() 已废弃（返回 naive datetime，未来版本会移除），
        # 改用带时区的 now(timezone.utc)，语义更明确
        "exp": datetime.now(timezone.utc) + timedelta(days=settings.JWT_EXPIRE_DAYS),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> int:
    """解析 JWT token，返回 user_id"""
    payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    return int(payload["sub"])
