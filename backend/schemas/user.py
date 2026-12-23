# -*- coding: utf-8 -*-
"""
用户相关 Schema
"""
from pydantic import BaseModel, Field, field_validator
from typing import Optional


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=100, description="密码")

    @field_validator("username", mode="before")
    @classmethod
    def _strip_username(cls, value):
        """用户名前后空白先去掉：前端登录会 trim，后端允许空白会让账号在界面登不进。

        空白串（如 `"  "`）在 trim 后长度不足 2，由字段约束拒绝为 422，
        不会在库里留下看不见的用户名。
        """
        return value.strip() if isinstance(value, str) else value


class LoginRequest(BaseModel):
    username: str
    password: str

    @field_validator("username", mode="before")
    @classmethod
    def _strip_username(cls, value):
        """与注册/前端保持一致：登录前去掉用户名前后空白。"""
        return value.strip() if isinstance(value, str) else value


class TokenResponse(BaseModel):
    token: str
    user_id: int
    username: str
    role: str = "user"


class UserResponse(BaseModel):
    id: int
    username: str
    created_at: str


class RoleUpdate(BaseModel):
    """改角色走 body：query 参数会被浏览器历史/代理日志原样记下来，改动管理权限的操作不该这么裸奔。"""
    role: str = Field(..., pattern="^(user|admin)$", description="角色：user / admin")


class PasswordResetRequest(BaseModel):
    # 不填则服务端生成一次性临时密码，并在响应里回显一次
    password: Optional[str] = Field(None, max_length=100, description="新密码（留空自动生成）")


class BatchDeleteRequest(BaseModel):
    """批量删除账号。默认 dry_run：先看影响面，再执行。"""
    ids: Optional[list[int]] = Field(None, description="显式指定的用户 id；给了就不看筛选条件")
    q: str = Field("", max_length=50, description="用户名模糊匹配")
    role: str = Field("", description="角色筛选：user / admin")
    created_before: Optional[str] = Field(None, description="注册时间早于该日期（YYYY-MM-DD）")
    only_empty: bool = Field(False, description="只删没有任何使用痕迹的账号（日志不算痕迹）")
    dry_run: bool = Field(True, description="true 只预览不删除")
    confirm: str = Field("", description="执行删除时必须提交 DELETE")
