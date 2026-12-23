# -*- coding: utf-8 -*-
"""pytest 公共配置：把 backend 加入 sys.path，使测试能按 services/core 的方式导入。"""
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _iter_app_chain(node):
    """沿 ASGI 中间件的 `.app` 链逐层下钻（Starlette 的包装是嵌套的）。"""
    seen = set()
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        yield node
        node = getattr(node, "app", None)


@pytest.fixture(autouse=True)
def reset_rate_limit_windows():
    """每个用例前后清空限流窗口。

    限流器挂在 `main.app` 的中间件链上，是**跨测试共享的单例**；而 `TestClient`
    的客户端 IP 恒为 `testclient`，于是一个文件里十几个用例打同一路径，就会把后面
    的用例挤成 429 —— 表现为「单独跑绿、全量跑红」，且报错信息（429）与被测逻辑
    毫无关系，极易被误判成业务回归。

    这里只清计数、**不改上限**，限流规则本身仍由 `test_smoke.py` 直接对
    `SlidingWindowLimiter` 类做断言来保证。
    """
    try:
        import main
        from api.middleware.rate_limit import RateLimitMiddleware
    except Exception:                                    # noqa: BLE001
        yield
        return

    def _clear() -> None:
        if getattr(main.app, "middleware_stack", None) is None:
            # Starlette 懒构建：首次请求才会建栈。这里提前建，否则拿不到 limiter 实例
            main.app.middleware_stack = main.app.build_middleware_stack()
        for mw in _iter_app_chain(main.app.middleware_stack):
            if isinstance(mw, RateLimitMiddleware):
                for limiter in mw._limiters.values():
                    with limiter._lock:
                        limiter._hits.clear()

    _clear()
    yield
    _clear()
