# -*- coding: utf-8 -*-
"""图编排 / 计算桥接 / 数值配置解析守卫（第 98 轮整表走查）。

- 某城无岗位时，可支配收入置空但**不能丢已采到的租金/消费**，否则对比表与摘要显示「—」；
- 身份单算 + 库内样本不足时，calculator 与 reporter 对「是否用全量统计」必须同一判据；
- 顾问模块 import 期数值配置遇非法值要告警回落默认，不能把模块 import 直接打挂。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from services.advisor import config, dispatcher
from services.advisor.agents import reporter
from services.advisor.graph import nodes
from services.advisor.graph.bridge import build_run_results
from services.advisor.graph.state import CityCost, JobPosting, Step


def _plan():
    return [
        Step(index=1, title="岗位", step_type="search", target="job"),
        Step(index=2, title="租金", step_type="search", target="rent"),
        Step(index=3, title="消费", step_type="search", target="living"),
        Step(index=4, title="计算", step_type="calc", target="income"),
    ]


def _base_state(identity="社招"):
    return {
        "question": "做后端开发，去杭州还是郑州",
        "identity": identity,
        "job": "后端开发",
        "city_a": "杭州", "city_b": "郑州",
        "jobs": [
            JobPosting(city="杭州", company="A", title="后端开发",
                       salary_min=15000, salary_max=20000, source="jobdb"),
            JobPosting(city="杭州", company="B", title="后端开发",
                       salary_min=13000, salary_max=18000, source="jobdb"),
            JobPosting(city="杭州", company="C", title="后端开发",
                       salary_min=12000, salary_max=16000, source="jobdb"),
        ],
        "costs": [
            CityCost(city="杭州", rent=3500, living=2500,
                     rent_estimated=False, living_estimated=False,
                     rent_samples=3, living_samples=3),
            CityCost(city="郑州", rent=1600, living=1800,
                     rent_estimated=False, living_estimated=False,
                     rent_samples=3, living_samples=3),
        ],
        "incomes": [],
        "plan": _plan(),
        "current_step": 3,
        "salary_stats": {},
    }


def test_missing_job_city_keeps_collected_costs():
    state = _base_state()
    out = nodes.calculator_node(state)
    zz = {i.city: i for i in out["incomes"]}["郑州"]

    assert zz.rent == 1600 and zz.living == 1800, "无岗位城市已采到的成本必须保留"
    assert zz.estimated is True

    merged = {**state, **out}
    run = {r.city: r for r in build_run_results(merged)}["郑州"]
    assert run.rent.value == 1600 and run.living.value == 1800
    assert run.disposable.median is None, "无薪资样本时中位可支配收入应为缺失，不能按 0 计"


def test_report_confidence_matches_calculator_for_identity_thin_stats():
    state = _base_state(identity="校招")
    state["jobs"] = [
        JobPosting(city="杭州", company="A", title="后端开发",
                   salary_min=10000, salary_max=10000, source="jobdb"),
    ]
    state["costs"] = [state["costs"][0]]
    state["salary_stats"] = {
        "杭州": {"city": "杭州", "n": 8,
                "points": [10000.0 + 1000 * i for i in range(8)],
                "mins": [10000.0 + 1000 * i for i in range(8)],
                "maxs": [10000.0 + 1000 * i for i in range(8)],
                "sufficient": False, "total": 8, "sampled": False},
    }

    out = nodes.calculator_node(state)
    merged = {**state, **out}
    hz = {i.city: i for i in out["incomes"]}["杭州"]
    assert hz.sample_n == 8 and hz.salary_estimated is False

    conf = reporter._confidence(merged, "杭州")
    assert conf["salary_stats_used"] is True
    assert conf["salary_n"] == 8, "报告必须与计算器同口径：用库内同身份全量 8 条"
    assert conf["scores"]["salary"] == 0.55, "薄样本（n=8）薪资维度应封顶到 0.55"
    assert "库内 8 条" in conf["note"]

    # 无身份口径时两处仍回落展示样本（不把 insufficient 全量当充分）
    assert reporter.salary_stats_used({**merged, "identity": ""}, state["salary_stats"]["杭州"]) is False


def test_env_numeric_helpers_fall_back_on_bad_values(monkeypatch):
    values = {
        "BAD_INT": "abc",
        "GOOD_INT": "12",
        "BAD_FLOAT": "oops",
        "NAN_FLOAT": "nan",
        "INF_FLOAT": "inf",
        "GOOD_FLOAT": "0.7",
    }
    monkeypatch.setattr(config, "get_env", lambda name, default="": values.get(name, default))

    assert config.env_int("BAD_INT", 2) == 2
    assert config.env_int("GOOD_INT", 2) == 12
    assert config.env_float("BAD_FLOAT", 0.6) == 0.6
    assert config.env_float("NAN_FLOAT", 0.6) == 0.6
    assert config.env_float("INF_FLOAT", 0.6) == 0.6
    assert config.env_float("GOOD_FLOAT", 0.6) == 0.7


def test_graph_edges_import_survives_bad_env():
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, "MAX_RETRY": "abc", "SCORE_THRESHOLD": "nan"}
    code = ("from services.advisor.graph import edges; "
            "print(f'RESULT {edges.MAX_RETRY} {edges.SCORE_THRESHOLD}')")
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=str(backend), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    result = next(line for line in proc.stdout.splitlines() if line.startswith("RESULT "))
    assert result.strip() == "RESULT 2 0.6"


def test_sanitize_plan_keeps_real_done_step():
    """真实 Step 用 target 表示结果写在 state 里，不能误判成假完成重置 pending。"""
    plan = [Step(index=1, title="岗位", step_type="search", target="job", status="done")]
    clean, warnings = dispatcher.sanitize_plan(plan)
    assert clean[0].status == "done"
    assert warnings == []

    # 旧 dict 带 role 仍视为有结果；真正无角色无结果的 done 才重置
    old, old_warns = dispatcher.sanitize_plan([{"status": "done", "role": "jobs", "retry": 0}])
    assert old[0]["status"] == "done" and old_warns == []
    fake, fake_warns = dispatcher.sanitize_plan([{"status": "done", "retry": 0}])
    assert fake[0]["status"] == "pending" and fake_warns


def test_write_report_does_not_overwrite_same_second(tmp_path, monkeypatch):
    """并发任务同城同秒完成时必须各写一个文件，后写不能覆盖先写。"""
    monkeypatch.setattr(nodes.time, "strftime", lambda _fmt: "20261222_120000")

    first = nodes._write_report(tmp_path, "杭州vs郑州", "第一份报告")
    second = nodes._write_report(tmp_path, "杭州vs郑州", "第二份报告")

    assert first != second
    assert first.name == "report_杭州vs郑州_20261222_120000.md"
    assert first.stem[-15:] == "20261222_120000"
    assert second.stem[-15:] == "20261222_120000"
    assert first.read_text(encoding="utf-8") == "第一份报告"
    assert second.read_text(encoding="utf-8") == "第二份报告"
