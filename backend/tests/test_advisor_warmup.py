# -*- coding: utf-8 -*-
"""城市研究图启动预热的守卫（gap-list #6 性能项）。

冷启动时首个研究任务要在 `task_manager._run` 线程里第一次
`from services.advisor.graph.builder import graph`；langchain/langgraph 冷导入
实测 17.05s（热缓存 4.09s），历史真实日志里 2026-11-02 任务 #84 提交到图编译完成
隔了 45 秒、到首个节点事件 50 秒（期间页面零阶段反馈），随后 #85 只隔 1 秒。

这组用例锁住：启动阶段会拉起 daemon 预热线程、预热只导入不抛异常、
预热失败不影响启动（首个任务仍走原懒导入路径兜底）。
"""
import importlib
from pathlib import Path

import main


def test_warmup_imports_builder_module(monkeypatch):
    calls = []

    def fake_import(name, *args, **kwargs):
        calls.append(name)
        return object()

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert main._warm_advisor_graph() is True
    assert calls == ["services.advisor.graph.builder"], "预热应导入研究图模块，而不是别的东西"


def test_warmup_failure_is_swallowed(monkeypatch):
    def boom(name, *args, **kwargs):
        raise RuntimeError("langchain 导入失败")

    monkeypatch.setattr(importlib, "import_module", boom)
    # 预热失败只告警：不能把启动流程带崩
    assert main._warm_advisor_graph() is False


def test_lifespan_starts_daemon_warmup_before_yield():
    src = Path(main.__file__).read_text(encoding="utf-8")
    life = src.split("async def lifespan", 1)[1].split("# 创建应用", 1)[0]
    assert "target=_warm_advisor_graph" in life, "lifespan 未启动研究图预热"
    assert "daemon=True" in life, "预热线程必须是 daemon，不能阻塞进程退出"
    assert life.index("threading.Thread(") < life.index("yield"), (
        "预热必须在 yield 之前启动（而不是停机阶段）"
    )


def test_first_task_still_falls_back_to_lazy_import():
    """预热线程可能失败/尚未跑完：任务线程自己的懒导入兜底必须保留。"""
    tm = Path(main.__file__).parent / "services" / "advisor" / "task_manager.py"
    text = tm.read_text(encoding="utf-8")
    run_body = text.split("def _run(task: Task)", 1)[1][:800]
    assert "from services.advisor.graph.builder import graph" in run_body
