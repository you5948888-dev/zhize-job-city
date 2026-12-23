# -*- coding: utf-8 -*-
"""LangGraph 编排的守卫测试（mock 搜索层与 LLM，不联网）。

第 11 轮就欠着这条：advisor 此前只有纯函数测试（合并器、城市先验），
4 步编排、重做与降级逻辑全靠人工跑一次真实研究来验证 ——
而真跑一次要 3 分钟 + 十几次付费搜索，不可能进回归。

这里把「谁采集、给几分、报告写什么」全部替换成假函数，
只验证图本身：分流、调度、重做上限、缺失数据兜底。
"""
from pathlib import Path

import pytest

from services.advisor.agents import reporter
from services.advisor.contract import (
    GRADE_MEDIUM,
    GRADE_STRONG,
    SALARY_MID_N,
    SALARY_REAL_POOL_MIN,
    SALARY_THIN_N,
)
from services.advisor.graph import nodes
from services.advisor.graph.builder import graph
from services.advisor.graph.state import (
    CityCost,
    IncomeResult,
    JobPosting,
    Step,
)

OUTPUT_DIR = Path(nodes.__file__).parent.parent / "output"


@pytest.fixture(autouse=True)
def clean_report_files():
    """
    reporter_node 会往 output/ 写带时间戳的 md，测试后不能留垃圾。

    只删「本次测试新增」的文件：output/ 里可能有真实研究跑出来的报告，
    按 report_*.md 一把全删会误伤生产数据。
    """
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    before = set(OUTPUT_DIR.glob("report_*.md"))

    yield

    for path in set(OUTPUT_DIR.glob("report_*.md")) - before:
        path.unlink(missing_ok=True)


def _state(question="做后端开发，去杭州还是郑州", identity="") -> dict:
    # identity 默认空串：老用例验证的是「router 没定身份」的旧口径，
    # 空身份时 calculator 仍走「样本不足就混算」的兜底，与改造前一致
    return {
        "question": question,
        "identity": identity,
        "intent": "", "chat_reply": "", "job": "", "city_a": "", "city_b": "",
        "plan": [], "current_step": -1,
        "jobs": [], "costs": [], "incomes": [],
        "citations": [], "final_report": "", "report_path": "", "logs": [],
    }


def _fake_jobs(job, city_a, city_b, identity=None):
    """返回 (postings, citations, salary_stats)。

    `identity` 由 `nodes.researcher_node` 透传（社招/校招/实习），桩不关心值，
    但签名必须收下 —— 节点是按位置传的。

    `salary_stats` 给空：这些用例验证的是「没有全量统计时的兜底口径」，
    全量统计的分支由 `test_calculator_uses_full_stats` 单独覆盖。
    """
    return (
        [
            JobPosting(city=city_a, company="A", title=job, salary_min=15000, salary_max=20000),
            JobPosting(city=city_a, company="B", title=job, salary_min=13000, salary_max=18000),
            JobPosting(city=city_b, company="C", title=job, salary_min=9000, salary_max=12000),
            JobPosting(city=city_b, company="D", title=job, salary_min=8000, salary_max=11000),
        ],
        [{"title": f"{city_a} 岗位", "url": "https://example.com/a"}],
        {},
    )


def _fake_cost(field, city_a, city_b, costs):
    if field == "rent":
        return (
            [
                CityCost(city=city_a, rent=3500, rent_estimated=False),
                CityCost(city=city_b, rent=1600, rent_estimated=False),
            ],
            [],
        )
    return (
        [
            CityCost(city=city_a, living=2500, living_estimated=False),
            CityCost(city=city_b, living=1800, living_estimated=False),
        ],
        [],
    )


def _patch_research(monkeypatch, *, job_fn=None, cost_fn=None, score=1.0, report="报告正文"):
    monkeypatch.setattr(nodes, "route", lambda q: {
        "intent": "research", "job": "后端开发",
        "city_a": "杭州", "city_b": "郑州", "chat_reply": "",
    })
    monkeypatch.setattr(nodes, "collect_jobs", job_fn or _fake_jobs)
    monkeypatch.setattr(nodes, "collect_cost", cost_fn or _fake_cost)
    monkeypatch.setattr(nodes, "score_step", lambda *a, **k: score)
    monkeypatch.setattr(nodes, "render_report", lambda state: report)


def test_chat_intent_skips_research(monkeypatch):
    """闲聊分流：不生成计划、不采集、不出报告。"""
    monkeypatch.setattr(nodes, "route", lambda q: {
        "intent": "chat", "chat_reply": "你好", "job": "", "city_a": "", "city_b": "",
    })
    monkeypatch.setattr(nodes, "collect_jobs", lambda *a: pytest.fail("闲聊不该采集岗位"))

    final = graph.invoke(_state("你好"), config={"recursion_limit": 50})

    assert final.get("intent") == "chat"
    assert final.get("plan") == []
    assert not final.get("final_report")


def test_full_pipeline_produces_income_and_report(monkeypatch):
    """4 步走完：plan 全部 done，两城各出一条可支配收入，报告落盘。"""
    _patch_research(monkeypatch)

    final = graph.invoke(_state(), config={"recursion_limit": 50})

    assert len(final["plan"]) == 4
    assert all(s.status == "done" for s in final["plan"])
    assert [s.retry for s in final["plan"]] == [0, 0, 0, 0], "满分不该触发重做"

    incomes = {i.city: i for i in final["incomes"]}
    assert set(incomes) == {"杭州", "郑州"}
    # N8 口径：分位取「每条岗位月等效中点」的分布（P52），不是上下限各自中位
    assert incomes["杭州"].salary_min == 14000          # 下限中位仍留痕，供复算
    assert incomes["杭州"].p50 == 16500                 # 中点集合的 P50
    assert incomes["杭州"].conservative == 16500 - 3500 - 2500
    assert incomes["杭州"].median == 16500 - 3500 - 2500
    assert incomes["郑州"].conservative == 10000 - 1600 - 1800

    assert final["final_report"] == "报告正文"
    path = Path(final["report_path"])
    assert path.exists()
    # 文件名必须带时间戳：早期固定 report_{a}vs{b}.md，同一城市对的第二次研究会
    # 直接把上一次的报告覆盖掉，磁盘上永远只剩最新一份
    assert path.stem.startswith("report_杭州vs郑州_")
    stamp = path.stem[-15:]
    assert stamp[:8].isdigit() and stamp[8] == "_" and stamp[9:].isdigit(), \
        f"时间戳格式应为 YYYYmmdd_HHMMSS，实际 {stamp}"
    # 每个节点都要留耗时：整轮 189 秒的优化只能建立在「哪步慢」有数据之上
    assert any(line.startswith("[耗时] research[job]") for line in final["logs"])


def test_report_filename_sanitizes_path_chars():
    """
    文件名清洗：Cities 来自 review 的手输，Windows 禁止 \\ / : * ? " < > |。
    不清洗会写到子目录、或直接抛 OSError。
    """
    safe = nodes._safe_name('a/b:c*?d')
    for bad in '\\/:*?"<>|':
        assert bad not in safe, f"{bad} 未被替换"
    assert safe  # 不能变成空串

    # 正常中文城市名不受影响
    assert nodes._safe_name("杭州vs郑州") == "杭州vs郑州"


def test_low_score_retries_within_limit_then_continues(monkeypatch):
    """
    低分重做：必须真的重跑，但重做到上限后要认命继续 ——
    否则 pick 会一直选中同一一步，图要么死循环要么撞递归上限。
    """
    _patch_research(monkeypatch, score=0.1)

    calls = {"job": 0}
    real_fake_jobs = _fake_jobs

    def counting_jobs(job, city_a, city_b, identity=None):
        calls["job"] += 1
        return real_fake_jobs(job, city_a, city_b, identity)

    monkeypatch.setattr(nodes, "collect_jobs", counting_jobs)

    final = graph.invoke(_state(), config={"recursion_limit": 100})

    # 首轮 + 重做 MAX_RETRY 次
    assert calls["job"] == nodes.MAX_RETRY + 1
    assert all(s.status == "done" for s in final["plan"])
    assert final["final_report"] == "报告正文"


def test_calculator_flags_city_without_jobs(monkeypatch):
    """某城一条岗位都没有时，收入置 0 并标记估值，而不是编一个数字。"""
    def empty_jobs(job, city_a, city_b, identity=None):
        return [], [], {}

    _patch_research(monkeypatch, job_fn=empty_jobs)

    final = graph.invoke(_state(), config={"recursion_limit": 100})

    incomes = {i.city: i for i in final["incomes"]}
    assert incomes["杭州"].conservative == 0
    assert incomes["杭州"].estimated is True


def test_calculator_prefers_full_stats(monkeypatch):
    """库内该族样本够时，分位来自**全量统计**，展示样本的条数不再决定结论。

    实测代价：只抽 12 条时同一问题连跑三次，P50 在 20000 / 21250 / 25750 之间跳，
    而可支配收入直接拿这个 P50 做减法 —— 报告等于每次都换个答案。
    """
    city_a, city_b = "杭州", "郑州"
    full = [10000.0 + 500 * i for i in range(40)]        # 10000 ~ 29500，中位 19750

    def jobs_with_stats(job, ca, cb, identity=None):
        return (
            [JobPosting(city=ca, company="A", title=job, salary_min=10000, salary_max=10000)],
            [{"title": "x", "url": "https://example.com/x"}],
            {ca: {"city": ca, "n": 40, "points": full, "mins": full, "maxs": full,
                  "sufficient": True, "total": 40, "sampled": False}},
        )

    _patch_research(monkeypatch, job_fn=jobs_with_stats)
    final = graph.invoke(_state(), config={"recursion_limit": 100})

    hz = {i.city: i for i in final["incomes"]}["杭州"]
    assert hz.sample_n == 40, "分位样本数应来自全量统计"
    assert hz.p50 == 19800, "分位必须按全量 40 条算，而不是那条 10000 的展示样本"


def test_calculator_falls_back_when_stats_insufficient(monkeypatch):
    """库内该族不足 20 条时不采用全量口径 —— 8 条不是「全量」，只是更小的样本。"""
    city_a = "杭州"
    full = [10000.0 + 1000 * i for i in range(8)]

    def jobs_with_thin_stats(job, ca, cb, identity=None):
        return (
            [JobPosting(city=ca, company="A", title=job, salary_min=10000, salary_max=10000)],
            [],
            {ca: {"city": ca, "n": 8, "points": full, "mins": full, "maxs": full,
                  "sufficient": False, "total": 8, "sampled": False}},
        )

    _patch_research(monkeypatch, job_fn=jobs_with_thin_stats)
    final = graph.invoke(_state(), config={"recursion_limit": 100})

    hz = {i.city: i for i in final["incomes"]}["杭州"]
    assert hz.sample_n == 1, "样本不足时应退回「库内 + 网络抽取」的混合口径"
    assert hz.p50 == 10000


def test_calculator_folds_pay_months_in_fallback(monkeypatch):
    """回退口径同样要折月等效：13 薪的 20000 与 12 薪的 21667 是同一份年包。

    不折的后果不是「差一点」：同一次研究里，全量统计（已在 aggregate 折算）
    与回退混合口径会给出两个中位数，而报告第 2 段写着「发薪月数已折算为月等效」。
    库内实测 25.4% 的岗位带 N薪，回退口径恰恰出现在样本最少、最容易被单条数值
    带偏的时候，口径分裂的破坏力最大。
    """
    city_a = "杭州"

    def jobs_with_months(job, ca, cb, identity=None):
        return (
            [
                JobPosting(city=ca, company="A", title=job, salary_min=20000,
                           salary_max=20000, pay_months=12),
                JobPosting(city=ca, company="B", title=job, salary_min=20000,
                           salary_max=20000, pay_months=15),
            ],
            [],
            {},                         # 没有全量统计 → 走回退口径
        )

    _patch_research(monkeypatch, job_fn=jobs_with_months)
    final = graph.invoke(_state(), config={"recursion_limit": 100})

    hz = {i.city: i for i in final["incomes"]}["杭州"]
    assert hz.sample_n == 2
    # 20000 与 20000×15/12=25000 的中点分别是 20000 / 25000，两点中位数 = 22500
    assert hz.p50 == 22500, "15 薪必须折成 25000 月等效，否则 P50 停在 20000"
    assert hz.salary_min == 22500 and hz.salary_max == 22500


def test_identity_keeps_thin_stats_instead_of_mixing(monkeypatch):
    """身份已定时，库内样本不足也不退回混合口径 —— 搜索结果不区分身份。

    郑州校招实测只有 11 条。混入不区分身份的搜索样本，等于给「校招结论」
    塞了社招岗位：数字看起来更稳，口径已经崩了。宁可 n=11 + ⚠️ 标注。
    """
    city_a = "杭州"
    thin = [10000.0 + 1000 * i for i in range(8)]

    def jobs_with_thin_stats(job, ca, cb, identity=None):
        return (
            [JobPosting(city=ca, company="A", title=job, salary_min=10000, salary_max=10000)],
            [],
            {ca: {"city": ca, "n": 8, "points": thin, "mins": thin, "maxs": thin,
                  "sufficient": False, "total": 8, "sampled": False}},
        )

    _patch_research(monkeypatch, job_fn=jobs_with_thin_stats)
    final = graph.invoke(_state(identity="校招"), config={"recursion_limit": 100})

    hz = {i.city: i for i in final["incomes"]}["杭州"]
    assert hz.sample_n == 8, "身份已定时必须用库内同身份全量，而不是混入搜索样本"
    assert hz.p50 == 13500, "分位应来自那 8 条库内样本"


def test_costs_from_two_steps_are_merged_not_overwritten(monkeypatch):
    """
    成本两步（租金 / 消费）各写一半字段。

    这是真实跑研究才会暴露的坑：若按整体覆盖，第二步会把第一步采到的租金清零，
    可支配收入凭空多出一笔租金。
    """
    _patch_research(monkeypatch)

    final = graph.invoke(_state(), config={"recursion_limit": 50})

    costs = {c.city: c for c in final["costs"]}
    assert costs["杭州"].rent == 3500
    assert costs["杭州"].living == 2500
    assert costs["郑州"].rent == 1600
    assert costs["郑州"].living == 1800


# ============ 报告可信度评分（口径自洽性守卫） ============

def _real_jobs(n, estimated=False):
    return [
        JobPosting(city="杭州", salary_min=10000, salary_max=15000,
                   is_estimated=estimated, source="estimate" if estimated else "jobdb")
        for _ in range(n)
    ]


def _cost(rent_est=False, living_est=False, rent_n=2, living_n=2):
    return CityCost(city="杭州", rent=3000, living=2000,
                    rent_estimated=rent_est, living_estimated=living_est,
                    rent_samples=rent_n, living_samples=living_n)


def test_confidence_threshold_matches_calculator():
    """
    计算层与报告层必须用同一个**起步线** `SALARY_REAL_POOL_MIN`。

    曾各自硬编码：calculator 用 2、报告用 3 —— 2 条真实样本的数据，
    一边说「不算估值」，一边说「样本不足」，同一事实两种结论。

    这里用 `SALARY_THIN_N`（10）条：既越过起步线（不判估值），
    又刚好脱离「薄样本」封顶（0.75 ≥ 0.6），两条断言都能同时成立。
    """
    state = {
        "jobs": _real_jobs(SALARY_THIN_N), "costs": [_cost()],
        "city_a": "杭州", "city_b": "杭州",
        "plan": [Step(index=i, title="x", step_type="calc", target="income") for i in range(4)],
        "current_step": 3, "incomes": [],
    }
    income = nodes.calculator_node(state)["incomes"][0]
    conf = reporter._confidence(state, "杭州")

    assert income.salary_estimated is False                        # 计算层：达到阈值即真实口径
    assert conf["scores"]["salary"] >= GRADE_MEDIUM                # 报告层：同样不判弱


def test_confidence_capped_by_weakest_dimension():
    """租金孤证时，即使薪资维度满分，加权总分过线也不允许判「强」。

    样本给到 `SALARY_MID_N`（30）条，让薪资维度真的能到 1.00 ——
    否则测的就变成「薄样本封顶」而不是「短板封顶」，两者会互相掩盖。
    """
    conf = reporter._confidence(
        {"jobs": _real_jobs(SALARY_MID_N), "costs": [_cost(rent_n=1)]}, "杭州")

    assert conf["scores"]["salary"] == 1.0
    assert conf["total"] >= GRADE_STRONG            # 0.95，按总分算是「强」
    assert conf["level"] == "中"                    # 但租金只有孤证，封顶到「中」
    assert conf["weakest"]["label"] == "月租金"


def test_confidence_levels_for_degraded_data():
    """全估值 → 弱（有样本，不是无数据）；完全无样本 → 无数据。"""
    all_est = reporter._confidence(
        {"jobs": _real_jobs(3, estimated=True), "costs": [_cost(True, True, 0, 0)]}, "杭州")
    empty = reporter._confidence({"jobs": [], "costs": []}, "杭州")

    assert all_est["level"] == "弱"
    assert empty["level"] == "无数据"


def test_snapshot_confidence_matches_report_text():
    """
    守卫「同一定义两处实现」：SSE/status 下发的可信度必须与报告正文同源。

    背景：前端曾自算一套「N 源交叉 / 单一来源」标签 —— 只看成本、不看薪资，
    也没有短板封顶，于是报告写「可信度：中」，表格却显示「2 源交叉」。
    现在 payload 由 confidence_payload 生成，正文由 _fmt_confidence 生成，
    两者必须落在同一个等级上；且前端要用的总分/短板必须齐备，否则又会退回去自算。
    """
    # v2.9：快照组装移到任务管理器（路由只做转发）
    from services.advisor.task_manager import _snapshot

    state = {
        "job": "后端开发", "city_a": "杭州", "city_b": "郑州",
        "jobs": _real_jobs(3), "costs": [_cost()],
        "incomes": [IncomeResult(
            city="杭州", salary_min=10000, salary_max=15000, rent=3000, living=2000,
            conservative=5000, optimistic=10000, salary_estimated=False, estimated=False,
        )],
        "citations": [], "plan": [], "current_step": -1,
    }
    payload = _snapshot(state)["confidence"]
    level = payload[0]["level"]

    assert payload[0]["city"] == "杭州"
    assert level == reporter._confidence(state, "杭州")["level"]
    assert f"**可信度：{level}**" in reporter._fmt_confidence(state)
    assert {"total", "scores", "weakest", "note"} <= payload[0].keys()


def test_report_omits_weakest_when_all_dimensions_strong():
    """
    三项都满分时不存在「短板」。

    曾输出「短板：薪资 1.00 分 → 等级不超过「强」」—— 读者会以为评分算错了。
    """
    state = {
        "job": "后端开发", "city_a": "杭州", "city_b": "杭州",
        # 样本给到 30 条，薪资维度才能真到 1.00（薄样本会被 0.55/0.75 封顶）
        "jobs": _real_jobs(SALARY_MID_N), "costs": [_cost()],
        "incomes": [IncomeResult(
            city="杭州", salary_min=10000, salary_max=15000, rent=3000, living=2000,
            conservative=5000, optimistic=10000, salary_estimated=False, estimated=False,
        )],
        "citations": [],
    }
    text = reporter._fmt_confidence(state)

    assert "**可信度：强**" in text
    assert "- 短板：无" in text


def test_salary_dimension_capped_by_sample_size():
    """薪资维度必须能分辨样本量：12 条与 196 条不该同分。

    旧公式只要 5 条真实样本就满 1.00，于是全量统计做完也看不出差别 ——
    报告等级永远停在同一个档，「样本够不够」这件事等于没被表达。
    """
    from services.advisor.confidence import salary_dimension
    from services.advisor.contract import SALARY_CAP_MID, SALARY_CAP_THIN

    assert salary_dimension(1, 1) == 0.40, "孤证仍低于薄样本封顶"
    assert salary_dimension(SALARY_THIN_N - 1, SALARY_THIN_N - 1) == SALARY_CAP_THIN
    assert salary_dimension(SALARY_THIN_N, SALARY_THIN_N) == SALARY_CAP_MID
    assert salary_dimension(SALARY_MID_N - 1, SALARY_MID_N - 1) == SALARY_CAP_MID
    assert salary_dimension(SALARY_MID_N, SALARY_MID_N) == 1.0
    assert salary_dimension(196, 196) == 1.0


def test_report_survives_when_one_section_fails(monkeypatch):
    """
    两段自然语言并行生成。并行不能变成新的故障点：
    一段失败（chat_text 已内部兜底）时，另一段和所有代码渲染的数字必须照常出现。
    """
    def fake_chat_text(llm, system, user, default="", tag=""):
        # 模拟「要点生成失败、分析正常」—— chat_text 失败时返回 default
        return default if tag == "report-highlights" else "<分析正文>"

    monkeypatch.setattr(reporter, "get_llm_by_type", lambda *a, **k: None)
    monkeypatch.setattr(reporter, "chat_text", fake_chat_text)

    state = {
        "job": "后端开发", "city_a": "杭州", "city_b": "郑州",
        "jobs": _real_jobs(3),
        "costs": [_cost()],
        "incomes": [IncomeResult(
            city="杭州", salary_min=10000, salary_max=15000, rent=3000, living=2000,
            conservative=5000, optimistic=10000, salary_estimated=False, estimated=False,
        )],
        "citations": [],
    }
    out = reporter.render_report(state)

    assert "<分析正文>" in out
    assert "未能生成要点" in out          # 失败段走默认值，不是空白
    assert "数据可信度与可比性" in out     # 代码渲染部分不受影响（v2.4.3 起为第 3 段）
    assert "## 5 对比表" in out            # 8 段结构：对比表由代码生成
    assert "5,000" in out                 # 可支配收入数字仍在
