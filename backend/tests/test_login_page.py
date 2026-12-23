# -*- coding: utf-8 -*-
"""登录页与路由守卫（第 55 轮，gap-list #80/#81）。"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def test_login_errors_include_429_window_and_timeout_texts():
    """A3/F2/G1（gap-list #80）：silent 请求自己补 429 窗宽、超时与网络可行动文案。"""
    src = (FRONTEND / "views" / "Login.vue").read_text(encoding="utf-8")
    fn = src.split("function loginErrorText(error)")[1].split("async function submit()")[0]
    assert "ECONNABORTED" in fn and "请求超时，请稍后重试" in fn
    assert "details.window_seconds" in fn
    assert "error?.response?.status === 429" in fn
    assert "上限 ${details.limit} 次 / ${details.window_seconds} 秒" in fn
    assert "typeof data?.detail === 'string'" in fn

    submit_fn = src.split("async function submit()")[1].split("</script>")[0]
    assert "errorText.value = loginErrorText(e)" in submit_fn
    assert "silent: true" in submit_fn, "登录/注册错误要就地显示，不靠拦截器重复弹窗"
    assert "if (loading.value) return" in submit_fn


def test_route_guard_enforces_require_auth_and_admin():
    """D3/G2（gap-list #81）：受保护路由必须先登录，管理员路由要求 admin 角色。"""
    main_src = (FRONTEND / "main.js").read_text(encoding="utf-8")
    guard = main_src.split("router.beforeEach")[1].split("// 创建应用")[0]
    assert "isLoggedIn" in guard, "requireAuth 元数据此前无人读取，未登录可直接渲染页面"
    assert "to.meta?.requireAuth || to.meta?.requireAdmin" in guard
    assert "!isLoggedIn()" in guard and "next('/login')" in guard
    assert guard.index("!isLoggedIn()") < guard.index("getRole()"), (
        "未登录时要先去登录页，而不是被管理员分支当成普通用户送回 dashboard"
    )
    assert "to.meta?.requireAdmin" in guard and "next('/dashboard')" in guard
    assert "import { getRole, isLoggedIn } from './utils/auth.js'" in main_src

    routes = (FRONTEND / "router" / "index.js").read_text(encoding="utf-8")
    crawl_block = routes.split("path: '/crawl'")[1].split("},", 1)[0]
    assert "requireAuth: true" in crawl_block and "requireAdmin: true" in crawl_block


def test_login_register_password_length_bounded_before_request():
    """C3（gap-list #82）：注册密码超过后端上限 100 位要在入口拒绝并说明上限。"""
    src = (FRONTEND / "views" / "Login.vue").read_text(encoding="utf-8")
    validate_fn = src.split("function validate()")[1].split("function loginErrorText")[0]
    assert "form.password.length < 6" in validate_fn
    assert "form.password.length > 100" in validate_fn
    assert "密码最多 100 位" in validate_fn
    assert validate_fn.index("mode.value === 'register' && form.password.length > 100") < validate_fn.index(
        "return ''"
    )
    submit_fn = src.split("async function submit()")[1].split("</script>")[0]
    assert "errorText.value = validate()" in submit_fn
    assert submit_fn.index("errorText.value = validate()") < submit_fn.index("api.post("), (
        "校验必须在发请求前"
    )
