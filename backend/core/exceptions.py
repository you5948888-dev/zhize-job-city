# -*- coding: utf-8 -*-
"""
自定义异常体系 - 统一错误处理（v2）

设计要点：
  1. AppException 基类：业务错误码 (error_code) + HTTP status + 可观测字段 (trace_id/details)
  2. 按业务场景细分的异常类（认证/权限/参数/资源/采集/模型/数据库/向量库/文件/限流/超时/网络）
  3. ExceptionFactory 异常工厂：集中创建异常，避免散落各处直接构造
  4. from_exception 适配器：把第三方异常（httpx/playwright/sqlalchemy 等）转为业务异常

向后兼容：保留原有 `code`/`status_code`/`message` 三字段语义不变。
"""

import time
import uuid
from typing import Optional, Any, Dict


class AppException(Exception):
    """
    业务异常基类

    Attributes:
        message: 用户可读的错误信息
        code: 业务错误码（兼容旧版，等价于 status_code）
        status_code: HTTP 状态码
        error_code: 细粒度业务错误码（如 AUTH_001 / CRAWL_003 / MODEL_002）
        details: 附加上下文（dict，非敏感调试信息）
        trace_id: 链路追踪 ID（自动生成，便于日志关联）
        timestamp: 异常发生时间戳
    """

    # 默认 HTTP 状态码
    default_status_code: int = 500
    # 默认业务错误码前缀（子类覆盖）
    error_code_prefix: str = "APP"

    def __init__(
        self,
        message: str = "服务器错误",
        code: int = None,
        status_code: int = None,
        error_code: str = None,
        details: Optional[Dict[str, Any]] = None,
        trace_id: str = None,
    ):
        self.message = message
        # 兼容旧版：code 字段优先取传入值，否则用 status_code
        self.status_code = status_code or code or self.default_status_code
        self.code = self.status_code
        self.error_code = error_code or f"{self.error_code_prefix}_000"
        self.details = details or {}
        self.trace_id = trace_id or uuid.uuid4().hex[:12]
        self.timestamp = int(time.time())
        super().__init__(message)

    def to_dict(self) -> dict:
        """转换为 API 响应字典"""
        return {
            "code": self.code,
            "error_code": self.error_code,
            "message": self.message,
            "trace_id": self.trace_id,
            "timestamp": self.timestamp,
            "details": self.details if self.details else None,
        }

    def __str__(self):
        return f"[{self.error_code}] {self.message} (trace={self.trace_id})"


# ===== 认证 / 权限 =====

class AuthException(AppException):
    """认证失败 401"""
    default_status_code = 401
    error_code_prefix = "AUTH"

    def __init__(self, message: str = "认证失败，请重新登录", error_code: str = "AUTH_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class PermissionException(AppException):
    """权限不足 403"""
    default_status_code = 403
    error_code_prefix = "PERM"

    def __init__(self, message: str = "权限不足", error_code: str = "PERM_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


# ===== 参数 / 资源 =====

class BadRequestException(AppException):
    """请求参数错误 400"""
    default_status_code = 400
    error_code_prefix = "PARAM"

    def __init__(self, message: str = "请求参数错误", error_code: str = "PARAM_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class NotFoundException(AppException):
    """资源不存在 404"""
    default_status_code = 404
    error_code_prefix = "NOT_FOUND"

    def __init__(self, message: str = "资源不存在", error_code: str = "NOT_FOUND_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class ConflictException(AppException):
    """资源冲突 409（如用户名已存在、重复创建）"""
    default_status_code = 409
    error_code_prefix = "CONFLICT"

    def __init__(self, message: str = "资源已存在", error_code: str = "CONFLICT_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


# ===== 业务场景 =====

class CrawlException(AppException):
    """采集异常 502"""
    default_status_code = 502
    error_code_prefix = "CRAWL"

    def __init__(self, message: str = "采集失败", error_code: str = "CRAWL_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class LoginNotDetectedException(AppException):
    """预热登录未检测到成功标识 400。

    与 CrawlException(502) 区分开：这是「用户没完成登录」的可预期结果，
    不是采集故障。前端据此给出明确引导，而不是笼统的「采集失败」。
    """
    default_status_code = 400
    error_code_prefix = "LOGIN"

    def __init__(self, message: str = "未检测到登录成功，登录态未保存", error_code: str = "LOGIN_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class ModelCallException(AppException):
    """AI 模型调用异常 502"""
    default_status_code = 502
    error_code_prefix = "MODEL"

    def __init__(self, message: str = "AI 模型调用失败", error_code: str = "MODEL_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class DatabaseException(AppException):
    """数据库异常 500"""
    default_status_code = 500
    error_code_prefix = "DB"

    def __init__(self, message: str = "数据库操作失败", error_code: str = "DB_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class VectorDBException(AppException):
    """向量库（ChromaDB）异常 500"""
    default_status_code = 500
    error_code_prefix = "VECTOR"

    def __init__(self, message: str = "向量库操作失败", error_code: str = "VECTOR_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class FileException(AppException):
    """文件操作异常 400/500"""
    default_status_code = 400
    error_code_prefix = "FILE"

    def __init__(self, message: str = "文件操作失败", error_code: str = "FILE_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class RateLimitException(AppException):
    """限流/请求过于频繁 429"""
    default_status_code = 429
    error_code_prefix = "RATE_LIMIT"

    def __init__(self, message: str = "请求过于频繁，请稍后再试", error_code: str = "RATE_LIMIT_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class TimeoutException(AppException):
    """操作超时 504"""
    default_status_code = 504
    error_code_prefix = "TIMEOUT"

    def __init__(self, message: str = "操作超时", error_code: str = "TIMEOUT_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class NetworkException(AppException):
    """网络异常 502"""
    default_status_code = 502
    error_code_prefix = "NETWORK"

    def __init__(self, message: str = "网络连接失败", error_code: str = "NETWORK_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


class ConfigException(AppException):
    """
    服务配置缺失/漂移 503

    典型场景：一个 LLM 凭证都没配。此前抛的是裸 `ValueError`，
    它不属于 AppException，会一路冒到全局处理器被包成 500「服务器内部错误」——
    用户看到的是「系统炸了」，实际只需要去 .env 补一行 key。
    """
    default_status_code = 503
    error_code_prefix = "CONFIG"

    def __init__(self, message: str = "服务配置缺失", error_code: str = "CONFIG_001", **kwargs):
        super().__init__(message=message, error_code=error_code, **kwargs)


# ===== 异常工厂 =====

class ExceptionFactory:
    """
    异常工厂：集中创建业务异常，提供语义化的静态方法。

    用法：
        raise ExceptionFactory.not_found("会话", conv_id=123)
        raise ExceptionFactory.model_call_failed("LLM 调用超时", retry=True)
        raise ExceptionFactory.from_exception(original_exc, "采集 BOSS 失败")
    """

    # ===== 认证 / 权限 =====

    @staticmethod
    def unauthorized(message: str = "认证失败，请重新登录", **kwargs) -> AuthException:
        return AuthException(message=message, error_code="AUTH_001", **kwargs)

    @staticmethod
    def token_invalid(message: str = "令牌无效或已过期", **kwargs) -> AuthException:
        return AuthException(message=message, error_code="AUTH_002", **kwargs)

    @staticmethod
    def token_missing(message: str = "缺少认证令牌", **kwargs) -> AuthException:
        return AuthException(message=message, error_code="AUTH_003", **kwargs)

    @staticmethod
    def forbidden(message: str = "权限不足", **kwargs) -> PermissionException:
        return PermissionException(message=message, error_code="PERM_001", **kwargs)

    @staticmethod
    def admin_required(message: str = "需要管理员权限", **kwargs) -> PermissionException:
        return PermissionException(message=message, error_code="PERM_002", **kwargs)

    # ===== 参数 / 资源 =====

    @staticmethod
    def bad_request(message: str = "请求参数错误", **kwargs) -> BadRequestException:
        return BadRequestException(message=message, error_code="PARAM_001", **kwargs)

    @staticmethod
    def validation_error(message: str = "参数校验失败", details: dict = None, **kwargs) -> BadRequestException:
        return BadRequestException(
            message=message, error_code="PARAM_002", details=details, **kwargs
        )

    @staticmethod
    def not_found(resource: str = "资源", resource_id: Any = None, **kwargs) -> NotFoundException:
        msg = f"{resource}不存在" if resource_id is None else f"{resource}不存在: {resource_id}"
        return NotFoundException(message=msg, error_code="NOT_FOUND_001", **kwargs)

    @staticmethod
    def conflict(message: str = "资源已存在", **kwargs) -> ConflictException:
        return ConflictException(message=message, error_code="CONFLICT_001", **kwargs)

    @staticmethod
    def login_not_detected(platform: str = None, reason: str = None, **kwargs) -> LoginNotDetectedException:
        """预热登录未成功：如实返回失败并给出可操作提示。"""
        detail = reason or "请在弹出的浏览器中完成登录，页面出现「退出登录 / 我的简历」后再关闭"
        message = f"{platform} 预热登录未成功：{detail}" if platform else f"预热登录未成功：{detail}"
        return LoginNotDetectedException(
            message=message,
            details={"platform": platform, "reason": reason},
            **kwargs,
        )

    @staticmethod
    def duplicate(resource: str = "资源", value: Any = None, **kwargs) -> ConflictException:
        msg = f"{resource}已存在" if value is None else f"{resource}已存在: {value}"
        return ConflictException(message=msg, error_code="CONFLICT_002", **kwargs)

    # ===== 业务场景 =====

    @staticmethod
    def crawl_failed(message: str = "采集失败", platform: str = None, **kwargs) -> CrawlException:
        details = kwargs.pop("details", {})
        if platform:
            details["platform"] = platform
        return CrawlException(message=message, error_code="CRAWL_001", details=details, **kwargs)

    @staticmethod
    def crawl_timeout(platform: str = None, **kwargs) -> CrawlException:
        msg = "采集超时" if not platform else f"{platform} 采集超时"
        return CrawlException(message=msg, error_code="CRAWL_002", details={"platform": platform}, **kwargs)

    @staticmethod
    def crawl_blocked(platform: str = None, **kwargs) -> CrawlException:
        """被反爬拦截"""
        msg = "被反爬拦截，请稍后重试" if not platform else f"{platform} 触发反爬，请稍后重试"
        return CrawlException(
            message=msg, error_code="CRAWL_003",
            details={"platform": platform}, **kwargs
        )

    @staticmethod
    def model_call_failed(message: str = "AI 模型调用失败", model: str = None, **kwargs) -> ModelCallException:
        details = kwargs.pop("details", {})
        if model:
            details["model"] = model
        return ModelCallException(message=message, error_code="MODEL_001", details=details, **kwargs)

    @staticmethod
    def model_timeout(model: str = None, **kwargs) -> ModelCallException:
        msg = "AI 模型调用超时" if not model else f"{model} 调用超时"
        return ModelCallException(message=msg, error_code="MODEL_002", details={"model": model}, **kwargs)

    @staticmethod
    def model_unavailable(model: str = None, **kwargs) -> ModelCallException:
        """无法连接 LLM 服务"""
        msg = "无法连接 AI 服务，请检查 API 配置"
        if model:
            msg = f"无法连接 {model} 服务，请检查 API 配置"
        return ModelCallException(message=msg, error_code="MODEL_003", details={"model": model}, **kwargs)

    @staticmethod
    def model_rate_limited(model: str = None, **kwargs) -> ModelCallException:
        """LLM 服务限流"""
        msg = "AI 服务限流，请稍后重试"
        return ModelCallException(
            message=msg, error_code="MODEL_004", details={"model": model}, **kwargs
        )

    @staticmethod
    def db_error(message: str = "数据库操作失败", **kwargs) -> DatabaseException:
        return DatabaseException(message=message, error_code="DB_001", **kwargs)

    @staticmethod
    def db_connection_error(**kwargs) -> DatabaseException:
        return DatabaseException(message="数据库连接失败", error_code="DB_002", **kwargs)

    @staticmethod
    def vector_db_error(message: str = "向量库操作失败", **kwargs) -> VectorDBException:
        return VectorDBException(message=message, error_code="VECTOR_001", **kwargs)

    @staticmethod
    def file_too_large(max_size: int, actual_size: int = None, **kwargs) -> FileException:
        mb = max_size // 1024 // 1024
        details = {"max_size": max_size, "max_mb": mb}
        if actual_size is not None:
            details["actual_size"] = actual_size
        return FileException(
            message=f"文件大小超过限制：{mb}MB",
            error_code="FILE_002", details=details, **kwargs
        )

    @staticmethod
    def file_type_not_allowed(allowed: set, actual: str = None, **kwargs) -> FileException:
        details = {"allowed": list(allowed), "actual": actual}
        return FileException(
            message=f"不支持的文件类型，仅支持: {', '.join(allowed)}",
            error_code="FILE_003", details=details, **kwargs
        )

    @staticmethod
    def rate_limited(message: str = "请求过于频繁，请稍后再试", **kwargs) -> RateLimitException:
        return RateLimitException(message=message, error_code="RATE_LIMIT_001", **kwargs)

    @staticmethod
    def timeout(message: str = "操作超时", **kwargs) -> TimeoutException:
        return TimeoutException(message=message, error_code="TIMEOUT_001", **kwargs)

    @staticmethod
    def network_error(message: str = "网络连接失败", **kwargs) -> NetworkException:
        return NetworkException(message=message, error_code="NETWORK_001", **kwargs)

    @staticmethod
    def config_missing(message: str = "服务配置缺失", **kwargs) -> ConfigException:
        return ConfigException(message=message, error_code="CONFIG_001", **kwargs)

    # ===== 第三方异常适配器 =====

    @staticmethod
    def from_exception(
        exc: Exception,
        message: str = None,
        default_exc_cls: type = None,
    ) -> AppException:
        """
        把第三方异常（httpx/playwright/sqlalchemy 等）转换为业务异常。

        Args:
            exc: 原始异常
            message: 自定义消息，None 则用原始异常的 str
            default_exc_cls: 无法识别时的默认异常类，默认 CrawlException

        Returns:
            AppException 子类实例
        """
        msg = message or str(exc) or exc.__class__.__name__
        default_exc_cls = default_exc_cls or CrawlException
        details = {"original_type": exc.__class__.__name__, "original_msg": str(exc)}

        # httpx
        if exc.__class__.__module__ == "httpx":
            import httpx
            if isinstance(exc, httpx.TimeoutException):
                return TimeoutException(message=msg, error_code="TIMEOUT_002", details=details)
            if isinstance(exc, httpx.ConnectError):
                return NetworkException(message=msg, error_code="NETWORK_002", details=details)
            if isinstance(exc, httpx.HTTPStatusError):
                return NetworkException(message=msg, error_code="NETWORK_003", details=details)

        # playwright
        if "playwright" in exc.__class__.__module__.lower():
            if "timeout" in exc.__class__.__name__.lower():
                return TimeoutException(message=msg, error_code="TIMEOUT_003", details=details)
            return CrawlException(message=msg, error_code="CRAWL_004", details=details)

        # sqlalchemy
        if "sqlalchemy" in exc.__class__.__module__.lower():
            return DatabaseException(message=msg, error_code="DB_003", details=details)

        # chromadb
        if "chromadb" in exc.__class__.__module__.lower():
            return VectorDBException(message=msg, error_code="VECTOR_002", details=details)

        # 已经是 AppException 的直接返回
        if isinstance(exc, AppException):
            return exc

        # 兜底
        return default_exc_cls(message=msg, error_code=f"{default_exc_cls.error_code_prefix}_999", details=details)
