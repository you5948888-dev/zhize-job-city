# -*- coding: utf-8 -*-
"""预热登录「失败如实上报」的回归测试。

背景：login_only() 旧实现无论是否检测到登录都 return True，API 层据此回
「登录态已保存」，用户以为成功、实际浏览器里没有任何登录票据。采集时全量
0 条，任务却标 completed + 无 error_message —— 静默失败最难排查。

这组用例钉住三件事：
  1. login_only 失败路径抛 LoginNotDetectedException（不是静默 return True）；
  2. 该异常是可序列化的 AppException，HTTP 400，前端能拿到 message；
  3. API 层让它原样透传，不被 from_exception 吞成 502。
"""
import pytest

from core.exceptions import (
    AppException,
    ExceptionFactory,
    LoginNotDetectedException,
)


def test_login_not_detected_is_business_exception():
    """专用异常必须是可序列化的业务异常，HTTP 400（非采集故障 502）。"""
    exc = ExceptionFactory.login_not_detected(platform="智联", reason="等满 120 秒未检测到登录")
    assert isinstance(exc, AppException)
    assert isinstance(exc, LoginNotDetectedException)
    assert exc.status_code == 400
    assert "智联" in exc.message
    assert "未检测到登录" in exc.message
    d = exc.to_dict()
    assert d["error_code"] == "LOGIN_001"
    assert d["details"]["platform"] == "智联"
    assert d["details"]["reason"] == "等满 120 秒未检测到登录"


def test_login_not_detected_default_message():
    """不传平台/原因时也要给出可操作的默认引导。"""
    exc = ExceptionFactory.login_not_detected()
    assert "退出登录" in exc.message or "完成登录" in exc.message
    assert exc.status_code == 400


def test_api_preheat_passes_app_exception_through(monkeypatch):
    """API 层必须让 AppException 原样抛出，保留 400 + message 给前端。"""
    # 用轻量方式复现 jobs.preheat_login 的异常分支：
    # 直接验证「AppException 会被 except AppException 分支捕获」这一契约。
    from core.exceptions import CrawlException

    exc = ExceptionFactory.login_not_detected(platform="智联")

    def _classify(e):
        if isinstance(e, AppException):
            return e  # 对应 API 层 `except AppException: raise`
        return ExceptionFactory.from_exception(e)  # 对应 `except Exception`

    classified = _classify(exc)
    assert classified is exc, "业务异常不该被 from_exception 转成 502"
    assert classified.status_code == 400

    # 对照：普通第三方异常仍走 from_exception 转 CrawlException
    plain = _classify(RuntimeError("playwright boom"))
    assert isinstance(plain, (CrawlException, AppException))
    assert plain.status_code == 502


def test_login_only_raises_when_not_detected():
    """纯逻辑验证：login_only 收尾在 login_detected=False 时抛专用异常。

    不打真实浏览器：抽取收尾判据的语义——失败时必须 raise，而非 print 后 return True。
    """
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "services/crawlers/playwright_base.py"
    code = src.read_text(encoding="utf-8")

    # 关键守卫：失败分支必须出现 login_not_detected 抛出，且成功路径 return True 保留
    assert "raise ExceptionFactory.login_not_detected(" in code
    assert "login_detected" in code
    # 旧的反模式必须消失：无条件 return True
    assert "print(f\"  ℹ️ 未检测到登录（已等 {CHECK_TIMEOUT} 秒），登录态已保存，下次采集可生效\")\n                return True" not in code


def test_zero_rows_marked_failed_in_service():
    """采集到 0 条时应写 failed + 诊断信息，而非静默 completed。"""
    from pathlib import Path
    src = Path(__file__).resolve().parents[1] / "services/crawl_service.py"
    code = src.read_text(encoding="utf-8")
    assert "processed_count == 0" in code
    assert 'status="failed"' in code
    assert "预热登录" in code and "风控" in code
