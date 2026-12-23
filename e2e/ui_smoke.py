# -*- coding: utf-8 -*-
"""
前端 UI 冒烟：启动前后端 → Playwright 打开关键页面 → 截图 + 断言关键元素。

用途：给「按需引入 / 拆包 / 样式改动」这类会影响渲染的变更提供客观回归手段，
不再靠"看起来没坏"。截图落在 e2e/screenshots/，可人工比对或作为基线。

运行（必须用装了 playwright 的 conda 环境 jobai）：
    conda activate jobai
    python e2e\\ui_smoke.py
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = r"e:\job-analysis-system"
# 用「跑本脚本的解释器」起后端：仓库根的 .venv 已在 v2.7.0 清理，
# 写死路径会让脚本直接 FileNotFoundError。请先 `conda activate jobai` 再运行本脚本。
BACKEND_PY = sys.executable
BACKEND_DIR = os.path.join(ROOT, "backend")
FRONTEND_DIR = os.path.join(ROOT, "frontend")
SHOT_DIR = os.path.join(ROOT, "e2e", "screenshots")

API = "http://127.0.0.1:8000"
# 前端 dev 端口见 frontend/vite.config.js：5173 让给本机另一个前端项目
WEB = "http://127.0.0.1:5180"


def wait_port(port, timeout=90):
    """IPv4 / IPv6 都探一遍：Windows 上 localhost 常优先解析到 ::1"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for host in ("127.0.0.1", "::1"):
            try:
                with socket.create_connection((host, port), timeout=1):
                    return True
            except OSError:
                pass
        time.sleep(0.5)
    return False


def post_json(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def main():
    os.makedirs(SHOT_DIR, exist_ok=True)
    api_proc = web_proc = None
    failures = []

    try:
        print("[1/4] 启动后端 ...")
        api_proc = subprocess.Popen(
            [BACKEND_PY, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=BACKEND_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not wait_port(8000, timeout=60):
            raise RuntimeError("后端 60s 内未就绪（检查 MySQL 与 .env）")
        print("      后端 OK")

        print("[2/4] 启动前端 dev server ...")
        web_proc = subprocess.Popen(
            "npm run dev", cwd=FRONTEND_DIR, shell=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not wait_port(5180, timeout=120):
            raise RuntimeError("前端 120s 内未就绪")
        print("      前端 OK")

        print("[3/4] 注册临时用户 ...")
        username = "smoke_" + uuid.uuid4().hex[:8]
        token = post_json(f"{API}/api/auth/register",
                          {"username": username, "password": "Test123456"})["token"]
        print(f"      user={username}")

        print("[4/4] Playwright 走查页面 ...")
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # 未登录态：登录页应正常渲染
            anon = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
            anon.goto(f"{WEB}/login", wait_until="networkidle")
            anon.screenshot(path=os.path.join(SHOT_DIR, "login.png"))
            if anon.query_selector("input") is None:
                failures.append("login: 没有渲染出任何输入框")

            # 已登录态：注入 token 后逐页走查
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            ctx.add_init_script(
                "localStorage.setItem('token', %r); localStorage.setItem('role', 'user');" % token
            )
            page = ctx.new_page()

            # 捕获未处理的 JS 异常：像「取 response.data 得到 undefined 后访问 .summary」
            # 这类问题，页面看起来还在，只有控制台报错，纯靠元素断言发现不了
            js_errors = []
            page.on("pageerror", lambda exc: js_errors.append(str(exc).strip()[:200]))

            checks = [
                ("jobs", "/jobs", ".el-table, .el-empty"),
                ("dashboard", "/dashboard", ".el-card"),
                ("chat", "/chat", ".messages, .welcome"),
                ("statistics", "/statistics", "canvas, .el-card"),
                ("resume", "/resume", ".el-upload, .el-card"),
                ("recommendation", "/recommendation", ".el-card"),
                ("city-research", "/city-research", ".el-card"),
            ]
            for name, path, selector in checks:
                js_errors.clear()
                page.goto(f"{WEB}{path}", wait_until="networkidle")
                page.wait_for_timeout(1800)
                page.screenshot(path=os.path.join(SHOT_DIR, f"{name}.png"))
                ok = page.query_selector(selector) is not None
                status = "OK" if ok else "MISSING"
                if js_errors:
                    status += f" JS_ERROR({js_errors[0][:80]})"
                    failures.append(f"{name}: JS 运行时错误 -> {js_errors[0]}")
                print(f"      {name:14s} {selector:20s} {status}")
                if not ok:
                    failures.append(f"{name}: 未找到 {selector}")

            # 交互级走查：静态截图看不出「点了没反应」，按钮和抽屉必须真点一次。
            # 这一段是 Element Plus 按需引入（gap-list #17）真正的前置条件
            print("      交互走查: 城市择居 → 历史报告抽屉")
            js_errors.clear()
            page.goto(f"{WEB}/city-research", wait_until="networkidle")
            page.wait_for_timeout(1200)
            history_btn = page.query_selector('.el-button:has-text("历史报告")')
            if history_btn is None:
                failures.append("city-research: 找不到「历史报告」按钮")
            else:
                history_btn.click()
                page.wait_for_timeout(1500)
                drawer = page.query_selector(".el-drawer")
                if drawer is None:
                    failures.append("city-research: 点击后历史报告抽屉未打开")
                page.screenshot(path=os.path.join(SHOT_DIR, "city-research-history.png"))
                if js_errors:
                    failures.append(f"city-research 交互: JS 运行时错误 -> {js_errors[0]}")

            browser.close()

    finally:
        for proc, label in ((web_proc, "前端"), (api_proc, "后端")):
            if proc:
                subprocess.run(
                    f"taskkill /F /T /PID {proc.pid}", shell=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                print(f"      已停止{label}")

    print("\nRESULT:", "PASS" if not failures else f"FAIL -> {failures}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
