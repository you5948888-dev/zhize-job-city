# -*- coding: utf-8 -*-
"""A 级验收项的自动化证据（AC-04 / AC-07 / AC-08a / AC-11 / AC-12 / AC-13）。

为什么单独一个文件：`out/selfcheck.md` 里这 6 条长期是 NOT RUN，原因写的是
「需接入 N5 / N8 / N7」，而它们都是 A 级（制度要求 100%）。一份指着空白的
证据链是没法交付的。

这里的用例同时被两个地方消费：
1. `python -m pytest tests/test_ac_evidence.py` —— 回归；
2. `scripts/selfcheck.py` 通过 `--junit-xml` 直接读每个用例的结论 —— **断言只有
   一份真源**，自检脚本不再自己复写一遍规则（复写两份必然漂移，AC-30 就是为此存在）。

每条用例的 docstring 都写了「这条断言为什么等价于验收项」，因为等价关系本身
也是需要被审的东西。
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from services.advisor import delivery
from services.advisor.agents import reporter
from services.advisor.budget import Budget
from services.advisor.contract import MAX_NODES, MAX_RETRY, MIN_CITATIONS, WALL_CLOCK_S
from services.advisor.graph import nodes
from services.advisor.graph.bridge import build_report, build_run_results, markdown_to_sections
from services.advisor.graph.builder import graph
from services.advisor.graph.state import CityCost, JobPosting

OUTPUT_DIR = Path(nodes.__file__).parent.parent / "output"


@pytest.fixture(autouse=True)
def clean_report_files():
    """reporter_node 会往 output/ 写带时间戳的 md，测试后不能留垃圾。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    before = set(OUTPUT_DIR.glob("report_*.md"))
    yield
    for path in set(OUTPUT_DIR.glob("report_*.md")) - before:
        path.unlink(missing_ok=True)


def _state(question: str = "做后端开发，去杭州还是郑州") -> dict:
    """与 `api/routes/advisor.py::_new_state` 对齐的完整初始态。

    老测试的 `_state()` 只有业务字段，`budget` / `started_monotonic` 都没给，
    于是节点不计数、`duration_ms` 恒为 0 —— AC-08a 因此长期无法断言。
    """
    return {
        "question": question,
        "intent": "", "chat_reply": "", "job": "", "city_a": "", "city_b": "",
        "plan": [], "current_step": -1,
        "jobs": [], "costs": [], "incomes": [],
        "citations": [], "final_report": "", "report_path": "", "logs": [],
        "report_summary": {}, "duration_ms": 0, "self_score": 0.0, "gate_result": [],
        "started_monotonic": time.monotonic(),
        "budget": Budget(), "budget_exhausted": "",
        "decision_type": "", "decision_note": "", "comparability": {},
    }


def _jobs_with_l3_citations(job, city_a, city_b, identity=None):
    """4 条岗位 + 4 条 L3 引用（G2 要求有效引用 ≥ MIN_CITATIONS）。

    `identity` 是用工身份口径参数（`nodes.researcher_node` 会透传），桩不需要它，
    但签名必须收得下 —— 否则节点调用直接 TypeError。
    """
    jobs = [
        JobPosting(city=city_a, company="A", title=job, salary_min=15000, salary_max=20000,
                   url="https://www.zhipin.com/a1", source="web"),
        JobPosting(city=city_a, company="B", title=job, salary_min=13000, salary_max=18000,
                   url="https://www.zhipin.com/a2", source="web"),
        JobPosting(city=city_b, company="C", title=job, salary_min=9000, salary_max=12000,
                   url="https://www.zhipin.com/b1", source="web"),
        JobPosting(city=city_b, company="D", title=job, salary_min=8000, salary_max=11000,
                   url="https://www.zhipin.com/b2", source="web"),
    ]
    cites = [
        {"title": f"岗位{i}", "url": f"https://www.zhipin.com/job/{i}",
         "verify_level": 3, "link_ok": True}
        for i in range(MIN_CITATIONS)
    ]
    return jobs, cites, {}


def _fake_cost(field, city_a, city_b, costs):
    if field == "rent":
        return ([CityCost(city=city_a, rent=3500, rent_estimated=False, rent_samples=3),
                 CityCost(city=city_b, rent=1600, rent_estimated=False, rent_samples=3)], [])
    return ([CityCost(city=city_a, living=2500, living_estimated=False, living_samples=3),
             CityCost(city=city_b, living=1800, living_estimated=False, living_samples=3)], [])


def _empty_jobs(job, city_a, city_b, identity=None):
    return [], [], {}


def _estimated_cost(field, city_a, city_b, costs):
    """成本全部来自城市等级先验（= 无任何可用来源），必须标 estimated。"""
    if field == "rent":
        return ([CityCost(city=city_a, rent=3200, rent_estimated=True, rent_samples=0),
                 CityCost(city=city_b, rent=1800, rent_estimated=True, rent_samples=0)], [])
    return ([CityCost(city=city_a, living=2600, living_estimated=True, living_samples=0),
             CityCost(city=city_b, living=2000, living_estimated=True, living_samples=0)], [])


def _patch_research(monkeypatch, *, job_fn=None, cost_fn=None, score=1.0):
    """替换「谁采集、给几分、报告写什么」，只留图本身在跑（不联网、不调模型）。"""
    monkeypatch.setattr(nodes, "route", lambda q: {
        "intent": "research", "job": "后端开发",
        "city_a": "杭州", "city_b": "郑州", "chat_reply": "",
    })
    monkeypatch.setattr(nodes, "collect_jobs", job_fn or _jobs_with_l3_citations)
    monkeypatch.setattr(nodes, "collect_cost", cost_fn or _fake_cost)
    monkeypatch.setattr(nodes, "score_step", lambda *a, **k: score)

    # 真实 render_report 会把第 4/7 段交给 LLM；预置 `_llm_sections` 后它只做渲染，
    # 于是报告、Gate、表格全部走真实代码，唯独不花模型调用。
    real_render = reporter.render_report

    def render_without_llm(state):
        return real_render({**state, "_llm_sections": {
            "highlights": "- 固定要点：杭州中位可支配更高",
            "analysis": "### 分析\n固定文本，供确定性比对。",
        }})

    monkeypatch.setattr(nodes, "render_report", render_without_llm)


# ---------------------------------------------------------------- AC-04

def test_ac04_calculated_numbers_trace_to_l3_sources(monkeypatch):
    """AC-04：进入计算的每个非估值数字 verify_level ≥ L3。

    等价关系说明：`calculator_node` 只读 `JobPosting.salary_*` / `CityCost.rent|living`，
    样本上没有 level 字段，所以「逐数字断言 level」在当前契约下不可直接表达。
    真实成立的两条机制是：① L3 以下的引用会被 G2 拦下，不得计入有效来源；
    ② 无来源的维度必须走估值标记（AC-07 覆盖）。
    因此这里断言：真实样本（real_n > 0）存在时，G2 必须通过且有效引用全部 ≥ L3；
    把同一批引用降为 L1 后，G2 必须失败。
    """
    _patch_research(monkeypatch)
    final = graph.invoke(_state(), config={"recursion_limit": 50})

    runs = build_run_results(final, conf_rows=reporter.confidence_payload(final))
    real_dims = [(r.city, r.salary.real_n) for r in runs if r.salary.real_n > 0]
    assert real_dims, "假数据应产生真实薪资样本，否则这条断言没有意义"

    sections = markdown_to_sections(final["final_report"])
    good = build_report(final, sections, final["citations"])
    gate = delivery.g2_citations(good)
    assert gate.passed, f"有真实样本却拿不到合格引用：{gate.issues}"

    # 反例：低级别引用必须被拦（否则「≥ L3」只是句口号）
    downgraded = [{**c, "verify_level": 1} for c in final["citations"]]
    bad_gate = delivery.g2_citations(build_report(final, sections, downgraded))
    assert not bad_gate.passed, "L1 引用通过了 G2，说明级别校验形同虚设"
    assert any("未达 L3" in issue for issue in bad_gate.issues), bad_gate.issues


# ---------------------------------------------------------------- AC-07

def test_ac07_no_source_still_reports_with_estimate_marks(monkeypatch):
    """AC-07：断网 / 无 key 时仍产出报告，且估值 100% 带标记。

    「断网」用「采集一条都拿不到 + 成本全部走先验」来模拟（生产里这两件事对
    下游是同一个形状：没有来源）。断言报告非空、8 段齐全、G3 通过、文本含「估值」。
    """
    _patch_research(monkeypatch, job_fn=_empty_jobs, cost_fn=_estimated_cost)
    final = graph.invoke(_state(), config={"recursion_limit": 100})

    report = final["final_report"]
    assert report, "无来源时也必须出报告，不能空着返回"
    assert len(markdown_to_sections(report)) == 8, "报告必须仍是 8 段结构"

    runs = build_run_results(final, conf_rows=reporter.confidence_payload(final))
    gates = {g["id"]: g for g in final["gate_result"]}
    assert "G3" in gates, "Gate 结论必须随状态返回，否则无法自证"
    assert gates["G3"]["passed"], f"估值未标注：{gates['G3']['issues']}"
    assert "估值" in report, "估值维度存在时报告正文必须出现「估值」字样"
    assert all(r.salary.real_n == 0 for r in runs), "无来源时薪资不得出现真实样本"


# ---------------------------------------------------------------- AC-08a

def test_ac08a_budget_counters_within_limits(monkeypatch):
    """AC-08a：重做 ≤2 / 节点 ≤50 / 墙钟 ≤240s。

    关键是计数器**真的在计**（nodes > 0、duration_ms > 0），否则三条断言全是恒真。
    """
    _patch_research(monkeypatch)
    final = graph.invoke(_state(), config={"recursion_limit": 50})

    budget = final.get("budget")
    assert budget is not None, "状态里必须带回 Budget，否则节点数不可审计"
    assert budget.nodes > 0, "节点计数器没接上（恒为 0 时上限检查毫无意义）"
    assert budget.nodes <= MAX_NODES, f"节点数 {budget.nodes} 超上限 {MAX_NODES}"

    retries = [step.retry for step in final["plan"]]
    assert max(retries) <= MAX_RETRY, f"重做次数 {retries} 超上限 {MAX_RETRY}"

    duration_ms = final.get("duration_ms") or 0
    assert duration_ms > 0, "墙钟计时没接上（duration_ms 恒为 0）"
    assert duration_ms <= WALL_CLOCK_S * 1000, f"墙钟 {duration_ms}ms 超上限 {WALL_CLOCK_S}s"


# ---------------------------------------------------------------- AC-11

def test_ac11_two_runs_agree_on_deterministic_parts(monkeypatch):
    """AC-11：同输入两次运行的「确定性部分」一致。

    剔除的三类：第 1 段生成时间、执行记录（耗时/日志顺序）、LLM 叙述段。
    比对：计划（含重做）、收入数值、Gate 结论、第 3/5/6 段表格文本。
    """
    _patch_research(monkeypatch)

    def run_once() -> dict:
        final = graph.invoke(_state(), config={"recursion_limit": 50})
        sections = markdown_to_sections(final["final_report"])
        return {
            "plan": [(s.index, s.status, s.retry, s.score) for s in final["plan"]],
            "incomes": sorted(
                (i.city, i.salary_min, i.p50, i.conservative, i.median, i.optimistic)
                for i in final["incomes"]
            ),
            "gates": sorted((g["id"], g["passed"], tuple(g["issues"]))
                            for g in final["gate_result"]),
            "sections": [sections[1], sections[2], sections[4], sections[5]],
        }

    first, second = run_once(), run_once()
    for key in ("plan", "incomes", "gates", "sections"):
        assert first[key] == second[key], (
            f"「{key}」两次运行不一致 —— 确定性部分出现了隐藏的不确定源"
        )


# ---------------------------------------------------------------- AC-12

_INTERNAL_PATTERNS = [
    (r"Traceback \(most recent call last\)", "堆栈"),
    (r'File\s+"[^"]+\.py"', "源码路径"),
    (r"\b(?:SELECT|INSERT|UPDATE|DELETE)\b\s+", "SQL 语句"),
    (r"mysql|sqlalchemy|pymysql", "数据库驱动"),
    (r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?\b", "内网地址"),
    (r"(?i)\b(secret_key|password|api_key|token)\b\s*[:=]", "凭证"),
]


def _assert_clean(body: str, where: str) -> None:
    for pattern, label in _INTERNAL_PATTERNS:
        assert not re.search(pattern, body), f"{where} 响应体泄漏了{label}：{body[:200]}"


@pytest.fixture()
def client():
    import main

    from fastapi.testclient import TestClient

    return TestClient(main.app)


@pytest.fixture()
def auth_headers(client):
    uname = f"acev{int(time.time() * 1000) % 10_000_000}"
    r = client.post("/api/auth/register", json={"username": uname, "password": "test123456"})
    if r.status_code != 200:
        pytest.skip(f"注册失败（无可用数据库？）：{r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('token')}"}, r.json().get("user_id")


def test_ac12_error_responses_do_not_leak_internals(monkeypatch, client, auth_headers):
    """AC-12：异常响应不含堆栈 / SQL / 内网地址。

    三类最容易漏的响应：研究流程内部异常（SSE error 事件）、未鉴权 401、限流 429。
    """
    from services.advisor import task_manager

    class _BoomGraph:
        def stream(self, *args, **kwargs):
            raise RuntimeError("boom-secret-marker")
            yield  # pragma: no cover

    import services.advisor.graph.builder as builder

    monkeypatch.setattr(builder, "graph", _BoomGraph(), raising=False)

    headers, uid = auth_headers
    task_manager.reset()

    # v2.9：研究改为「开任务 + 订阅」，所以错误通过订阅流下发，HTTP 仍是 200
    started = client.post("/api/advisor/research",
                          json={"question": "做后端开发，去杭州还是郑州"},
                          headers=headers)
    assert started.status_code == 202, started.text
    tid = started.json()["task_id"]

    with client.stream("GET", f"/api/advisor/research/stream?task_id={tid}",
                       headers=headers) as resp:
        body = "".join(resp.iter_text())
        assert resp.status_code == 200, "SSE 约定：错误通过事件下发，HTTP 仍 200"
    _assert_clean(body, "SSE 错误事件")
    assert "boom-secret-marker" not in body, "内部异常文本被透传给前端"

    # 401 用 /api/auth/me 验：与报告接口走同一个异常 handler，但**不占**
    # /api/advisor/reports 的限流额度 —— 该额度是 main.app 上的单例，被
    # report_store 的十几个用例共享，多占一次就会把别人挤成 429。
    unauth = client.get("/api/auth/me")
    assert unauth.status_code == 401
    _assert_clean(unauth.text, "401")

    # 429：预置一个「正在跑」的任务
    task_manager.reset()
    blocked = task_manager.Task(id=-1, user_id=uid, question="占位")
    with task_manager._lock:
        task_manager._tasks[-1] = blocked
        task_manager._user_running[uid] = -1
    limited = client.post("/api/advisor/research",
                          json={"question": "做后端开发，去杭州还是郑州"},
                          headers=headers)
    task_manager.reset()
    assert limited.status_code == 429
    _assert_clean(limited.text, "429")


# ---------------------------------------------------------------- AC-13

def test_ac13_concurrent_429_and_four_release_paths(monkeypatch, client, auth_headers):
    """AC-13：并发 429 + 四条退出路径都要释放占用。

    四条路径（见 `api/routes/advisor.py` 的 finally 注释）：
    正常完成 / 闲聊分流 / 无任何输出 / 异常（含客户端断开，走 GeneratorExit）。
    任何一条不释放，用户就被永久锁在「已有任务进行中」。
    """
    from services.advisor import task_manager

    headers, uid = auth_headers
    task_manager.reset()

    # ① 并发：已在跑时再发必须 429（占用由 task_manager 维护）
    with task_manager._lock:
        blocked = task_manager.Task(id=-1, user_id=uid, question="占位")
        task_manager._tasks[-1] = blocked
        task_manager._user_running[uid] = -1
    limited = client.post("/api/advisor/research",
                          json={"question": "做后端开发，去杭州还是郑州"},
                          headers=headers)
    task_manager.reset()
    assert limited.status_code == 429, f"并发未拦截，实际 {limited.status_code}"

    def _drain(payload_question="做后端开发，去杭州还是郑州") -> None:
        started = client.post("/api/advisor/research",
                              json={"question": payload_question}, headers=headers)
        assert started.status_code == 202, started.text
        tid = started.json()["task_id"]
        with client.stream("GET", f"/api/advisor/research/stream?task_id={tid}",
                           headers=headers) as resp:
            for _ in resp.iter_lines():
                pass
        # 流在 done/error/cancelled 之后才关闭，此时任务必须已经收尾
        assert not task_manager.status(uid).get("running"), "退出后占用未释放"
        task_manager.reset()

    # ② 闲聊分流
    class _ChatGraph:
        def stream(self, *args, **kwargs):
            yield {"intent": "chat", "chat_reply": "这是闲聊"}

    # ③ 无任何输出
    class _EmptyGraph:
        def stream(self, *args, **kwargs):
            return iter(())

    # ④ 正常完成
    class _DoneGraph:
        def stream(self, *args, **kwargs):
            yield {"intent": "research", "current_step": 3, "plan": [],
                   "final_report": "报告正文", "report_summary": {}, "citations": []}

    # ⑤ 异常
    class _BoomGraph:
        def stream(self, *args, **kwargs):
            raise RuntimeError("boom")
            yield  # pragma: no cover

    import services.advisor.graph.builder as builder
    import services.advisor.report_store as report_store

    for name, fake in (("闲聊分流", _ChatGraph()), ("无输出", _EmptyGraph()),
                       ("正常完成", _DoneGraph()), ("异常", _BoomGraph())):
        monkeypatch.setattr(builder, "graph", fake, raising=False)
        if name == "正常完成":
            # 落库是增强项，单测不该写真实报告表
            monkeypatch.setattr(report_store, "save_report", lambda *a, **k: 1, raising=False)
        _drain("你好" if name == "闲聊分流" else "做后端开发，去杭州还是郑州")
