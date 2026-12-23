#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""城市择居 · 一键自检（selfcheck）

对齐《城市择居_需求分析与实现.md》§5.4 的 33 条验收项（AC 编号沿用 v2.0 基线，未重编）。

用法：
    python scripts/selfcheck.py                     # 跑 A+B 级
    python scripts/selfcheck.py --level A,B,C       # 全跑
    python scripts/selfcheck.py --report out/selfcheck.md
    python scripts/selfcheck.py --docs-only         # 只做文档一致性
    python scripts/selfcheck.py --list              # 列出所有检查项

设计原则（与需求基线 §0 一致）：
1. 四态结果：PASS / FAIL / BLOCKED / NOT RUN —— 不存在"基本通过"
2. 每条结果必须带证据；证据为空一律视为 NOT RUN
3. 未注册的 AC 一律 NOT RUN，绝不默认通过
4. 文档一致性属于验收范围（文档与实现同等重要）
"""

from __future__ import annotations

import argparse
import re
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

# ---------------------------------------------------------------- 基础设施

class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"      # 依赖未就绪（无 key / 无库 / 无网络）
    NOT_RUN = "NOT RUN"      # 未执行或未实现


@dataclass
class Result:
    ac: str
    title: str
    level: str               # A / B / C
    method: str              # 自动化 / 演练 / 人工评审 / 单元测试 / 文档
    status: Status
    evidence: str
    note: str = ""


REGISTRY: dict[str, dict] = {}


def check(ac: str, title: str, level: str, method: str):
    """注册一个检查项。level: A/B/C；method: 自动化/演练/人工评审/单元测试/文档。"""
    def deco(fn):
        REGISTRY[ac] = {"title": title, "level": level, "method": method, "fn": fn}
        return fn
    return deco


def ok(evidence: str, note: str = "") -> tuple[Status, str, str]:
    return Status.PASS, evidence, note


def bad(evidence: str, note: str = "") -> tuple[Status, str, str]:
    return Status.FAIL, evidence, note


def skip(reason: str) -> tuple[Status, str, str]:
    return Status.NOT_RUN, "", reason


def blocked(reason: str) -> tuple[Status, str, str]:
    return Status.BLOCKED, "", reason


# ---------------------------------------------------------------- 纯函数（被测对象）
# 这些函数是"点位设计定稿"里规则的参考实现，供自检调用；
# 真实实现应放在 src/ 里，这里保持零依赖以便随时可跑。

TIER_DEDUCT = {"一线": 0.26, "新一线": 0.23, "二线": 0.21, "其他": 0.19}


def monthly_equiv(salary: float, pay_months: int = 12) -> int:
    """P51 月等效：薪资 × 发薪月数 ÷ 12，四舍五入到元。"""
    months = pay_months if 12 <= pay_months <= 24 else 12
    return int(round(salary * months / 12))


def infer_unit(v: float) -> tuple[float | None, str]:
    """P38 单位反推：用"换算后是否落在 3000–200000"反推单位，不靠数值大小猜。

    返回 (月薪, 标记)。标记取值：
      "monthly"       原样月薪
      "annual"        按元/年 ÷12 换算（须在报告里标"按年薪换算"）
      "annual_wan"    按万/年 ×10000/12 换算
      "unresolved"    无法判定，应丢弃
    注意：>200000 一律按年薪换算——因为 250000 作为月薪（年薪 300 万）极罕见，
    作为年薪（25 万/年 → 20833/月）更常见；关键是**换算后必须打标**，不能静默。
    """
    lo, hi = 3000, 200_000
    if 1000 <= v <= hi:
        return float(v), "monthly"
    if v < 1000:
        guess = v * 10000 / 12                      # 万/年
        if lo <= guess <= hi:
            return float(round(guess)), "annual_wan"
        guess = v / 12                              # 元/年
        return (float(round(guess)), "annual") if lo <= guess <= hi else (None, "unresolved")
    guess = v / 12                                  # 元/年
    return (float(round(guess)), "annual") if lo <= guess <= hi else (None, "unresolved")


def count_samples(items: list[dict]) -> tuple[int, int]:
    """P59 样本口径：返回 (items_n, domains_n)，同域名算 1。"""
    domains = {i.get("domain") for i in items if i.get("domain")}
    return len(items), len(domains)


def split_rent_by_caliber(rents: list[dict]) -> dict:
    """P30 租金分组：合租 / 整租一居分开统计，不混算。"""
    shared = [r["amount"] for r in rents if r.get("caliber") == "rent_shared"]
    onebr = [r["amount"] for r in rents if r.get("caliber") == "rent_1br"]
    out = {}
    if len(shared) >= 3:
        out["used"] = "rent_shared"
        out["value"] = statistics.median(shared)
    elif len(onebr) >= 3:
        out["used"] = "rent_1br"
        out["value"] = statistics.median(onebr)
    elif shared or onebr:
        out["used"] = "merged"
        out["value"] = statistics.median(shared + onebr)
        out["insufficient"] = True
    else:
        out["used"] = None
        out["value"] = None
    return out


def living_from_total(total: float, tier: str) -> float:
    """P31 消费：总额来源必须扣居住项，否则房租被扣两次。"""
    return round(total * (1 - TIER_DEDUCT.get(tier, TIER_DEDUCT["其他"])))


def dispersion_factor(cands: list[float]) -> tuple[float, str]:
    """P30 离散度：<2 正常 / 2–3 降权 0.7 / ≥3 不计多源。"""
    if not cands or min(cands) <= 0:
        return 1.0, "normal"
    spread = max(cands) / min(cands)
    if spread >= 3:
        return 0.0, "no_multi_source"
    if spread >= 2:
        return 0.7, "discounted"
    return 1.0, "normal"


def dispatcher_guard(plan: list[dict]) -> str:
    """P19 启动断言：全 pending 时必须派发采集，不得返回报告。"""
    if not plan:
        return "report"                                  # 无计划才允许兜底报告
    if any(s.get("status") in ("pending", "failed") for s in plan):
        return "collect"
    return "report"


def check_identity(cons_a: int, cons_b: int, sal_a: int, sal_b: int,
                   cost_a: int, cost_b: int) -> bool:
    """P55 差额恒等式：保守差 = 薪资差 − 总成本差。"""
    return (cons_a - cons_b) == (sal_a - sal_b) - (cost_a - cost_b)


def disposable(salary_net: int, rent: int | None, living: int | None) -> tuple[int | None, str]:
    """P56 缺失与负数：缺失不得按 0 计入；负数不截断。"""
    if rent is None or living is None:
        return None, "missing"
    return salary_net - rent - living, "ok"


# ---------------------------------------------------------------- 可执行检查（9 条）

@check("AC-06", "报告每个金额可由原始样本复算，误差 0", "A", "自动化")
def ac06(_ctx):
    a = check_identity(cons_a=18620, cons_b=20420, sal_a=23000, sal_b=23500,
                       cost_a=4380, cost_b=3080)
    b = check_identity(cons_a=18620, cons_b=20420, sal_a=23000, sal_b=23500,
                       cost_a=4380, cost_b=9999)
    return ok(f"恒等式成立用例=True；篡改用例=False（应为 False）") if (a and not b) \
        else bad(f"恒等式判定异常: a={a} b={b}")


@check("AC-17", "合租与整租样本不混算中位数", "A", "自动化")
def ac17(_ctx):
    rents = ([{"amount": 1800, "caliber": "rent_shared"},
              {"amount": 2000, "caliber": "rent_shared"},
              {"amount": 2200, "caliber": "rent_shared"}] +
             [{"amount": 4500, "caliber": "rent_1br"},
              {"amount": 4800, "caliber": "rent_1br"}])
    r = split_rent_by_caliber(rents)
    return ok(f"used={r['used']} value={r['value']}（混算会得 2200，正确应为 2000）") \
        if r["used"] == "rent_shared" and r["value"] == 2000 \
        else bad(f"分组失败: {r}")


@check("AC-18", "13 薪月等效正确（10000×13÷12=10833）", "B", "单元测试")
def ac18(_ctx):
    got = monthly_equiv(10000, 13)
    bad_months = monthly_equiv(10000, 30)          # 越界应按 12
    return ok(f"13薪={got}；月数越界(30)→{bad_months}（应为 10000）") \
        if got == 10833 and bad_months == 10000 else bad(f"13薪={got} 越界={bad_months}")


@check("AC-22", "租金缺失不按 0 计算，必须走先验或标数据不足", "B", "自动化")
def ac22(_ctx):
    v, why = disposable(13332, rent=None, living=3200)
    neg, _ = disposable(5000, rent=3000, living=3000)
    return ok(f"缺失→{v}({why})；负数保留={neg}") \
        if v is None and neg == -1000 else bad(f"缺失={v} 负数={neg}")


@check("AC-25", "消费来源为总额时已扣居住项，note 写出算式", "A", "自动化")
def ac25(_ctx):
    raw = 30000
    net = living_from_total(raw, "一线")
    return ok(f"总额 {raw} × (1−0.26) = {net}") if net == 22200 \
        else bad(f"扣减异常: {net}")


@check("AC-26", "可信度与多源按 domains_n 计（同域名 3 条不算多源）", "A", "自动化")
def ac26(_ctx):
    same = [{"domain": "a.com"}, {"domain": "a.com"}, {"domain": "a.com"}]
    diff = [{"domain": "a.com"}, {"domain": "b.com"}, {"domain": "c.com"}]
    i1, d1 = count_samples(same)
    i2, d2 = count_samples(diff)
    return ok(f"同域: items={i1} domains={d1}；多域: items={i2} domains={d2}") \
        if (i1, d1) == (3, 1) and (i2, d2) == (3, 3) else bad(f"{i1},{d1} / {i2},{d2}")


@check("AC-27", "单位反推：30-50→25000–41667；250000→20833 且标 annual；3-5k·14薪→3500–5833", "B", "单元测试")
def ac27(_ctx):
    lo, f_lo = infer_unit(30)
    hi, f_hi = infer_unit(50)
    high, f_high = infer_unit(250000)
    eq_lo, eq_hi = monthly_equiv(3000, 14), monthly_equiv(5000, 14)
    cond = (lo == 25000 and f_lo == "annual_wan"
            and hi == 41667 and f_hi == "annual_wan"
            and high == 20833 and f_high == "annual"      # 换算必须打标，不能静默
            and eq_lo == 3500 and eq_hi == 5833)
    return ok(f"30→{lo}({f_lo}), 50→{hi}({f_hi}), 250000→{high}({f_high}), "
              f"3k×14→{eq_lo}, 5k×14→{eq_hi}") \
        if cond else bad(f"30→{lo}({f_lo}), 50→{hi}({f_hi}), "
                         f"250000→{high}({f_high}), 14薪={eq_lo}~{eq_hi}")


@check("AC-28", "启动断言：plan 全 pending 时调度不得返回报告", "A", "单元测试")
def ac28(_ctx):
    plan = [{"status": "pending"} for _ in range(4)]
    got = dispatcher_guard(plan)
    empty = dispatcher_guard([])
    done = dispatcher_guard([{"status": "done"}] * 4)
    return ok(f"全pending→{got}；空计划→{empty}；全done→{done}") \
        if got == "collect" and empty == "report" and done == "report" \
        else bad(f"pending→{got}, empty→{empty}, done→{done}")


@check("AC-29", "离散度 ≥3 不计多源；2–3 可信度 ×0.7", "B", "自动化")
def ac29(_ctx):
    f1, t1 = dispersion_factor([1550, 2500, 1882])
    f2, t2 = dispersion_factor([800, 1200, 3000])
    return ok(f"1.61x→{t1}({f1})；3.75x→{t2}({f2})") \
        if (t1, f1) == ("normal", 1.0) and (t2, f2) == ("no_multi_source", 0.0) \
        else bad(f"{t1}:{f1} / {t2}:{f2}")


# ---------------------------------------------------------------- 真实实现一致性

@check("AC-30", "自检参考实现与 backend 真实实现一致（防两份规则漂移）", "A", "自动化")
def ac30(_ctx):
    """本文件顶部的纯函数是「随时可跑」的参考实现，真实实现在 backend/services/advisor。

    两份规则一旦漂移，自检会永远 PASS 而线上永远算错 —— 所以必须逐条对拍。
    """
    backend = Path(__file__).resolve().parent.parent / "backend"
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    try:
        from services.advisor import calc as real_calc
        from services.advisor import dispatcher as real_disp
        from services.advisor import provenance as real_prov
    except Exception as exc:                       # noqa: BLE001
        return blocked(f"无法导入 backend.services.advisor: {type(exc).__name__}: {exc}")

    diffs: list[str] = []

    def same(name, mine, theirs, args) -> None:
        try:
            a, b = mine(*args), theirs(*args)
        except Exception as exc:                   # noqa: BLE001
            diffs.append(f"{name}{args} 抛异常 {type(exc).__name__}")
            return
        if a != b:
            diffs.append(f"{name}{args}: 参考={a} 真实={b}")

    same("monthly_equiv", monthly_equiv, real_calc.monthly_equiv, (10000, 13))
    same("infer_unit", infer_unit, real_calc.infer_unit, (30,))
    same("infer_unit", infer_unit, real_calc.infer_unit, (250000,))
    same("count_samples", count_samples, real_calc.count_samples,
         ([{"domain": "a.com"}] * 3,))
    same("living_from_total", living_from_total, real_calc.living_from_total, (30000, "一线"))
    same("dispersion_factor", dispersion_factor, real_calc.dispersion_factor,
         ([800, 1200, 3000],))
    same("disposable", disposable, real_calc.disposable, (13332, None, 3200))
    same("dispatcher_guard", dispatcher_guard, real_disp.dispatcher_guard,
         ([{"status": "pending"}] * 4,))
    same("check_identity", check_identity, real_calc.check_identity,
         (18620, 20420, 23000, 23500, 4380, 3080))

    rents = [{"amount": 1800, "caliber": "rent_shared"},
             {"amount": 2000, "caliber": "rent_shared"},
             {"amount": 2200, "caliber": "rent_shared"},
             {"amount": 4500, "caliber": "rent_1br"}]
    mine, real = split_rent_by_caliber(rents), real_calc.split_rent_by_caliber(rents)
    if (mine["used"], mine["value"]) != (real["used"], real["value"]):
        diffs.append(f"split_rent_by_caliber: 参考={mine} 真实={real}")

    for text, lo, hi in (("7-8k", 7000, 8000), ("30-36万", 300000, 360000),
                         ("1,650", 1650, 1650)):
        if not real_prov.pair_in_source(lo, hi, text):
            diffs.append(f"pair_in_source({lo},{hi},\"{text}\") 真实实现未命中")

    if diffs:
        return bad(f"{len(diffs)} 处与真实实现不一致", "；".join(diffs[:6]))
    return ok("9 个纯函数 + 3 组回验变体与 backend 真实实现逐条一致")


@check("AC-31", "假数据出 8 段报告且数字可复算（S1 判据）", "A", "自动化")
def ac31(_ctx):
    """S1 判据：**假数据也能出 8 段报告，且数字与假数据一致**（采集先 mock）。

    只跑代码渲染路径（第 4、7 段给固定文本），所以不联网、不调 LLM。
    """
    backend = Path(__file__).resolve().parent.parent / "backend"
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    try:
        from services.advisor import report_sections
        from services.advisor.agents.reporter import confidence_payload
        from services.advisor.graph import bridge
        from services.advisor.graph.state import CityCost, IncomeResult, JobPosting
    except Exception as exc:                       # noqa: BLE001
        return blocked(f"无法导入 backend.services.advisor: {type(exc).__name__}: {exc}")

    jobs = [JobPosting(city=c, company=f"公司{i}", title="后端开发工程师",
                       salary_min=15000, salary_max=25000,
                       url=f"https://www.zhipin.com/{c}/{i}", source="web")
            for c in ("杭州", "郑州") for i in range(3)]
    costs = [CityCost(city=c, rent=3000, living=2500, rent_samples=2, living_samples=2,
                      rent_estimated=False, living_estimated=False)
             for c in ("杭州", "郑州")]
    incomes = [IncomeResult(city=c, salary_min=15000, salary_max=25000, rent=3000, living=2500,
                            conservative=9500, optimistic=19500,
                            salary_estimated=False, estimated=False)
               for c in ("杭州", "郑州")]
    state = {"job": "后端开发", "city_a": "杭州", "city_b": "郑州", "jobs": jobs,
             "costs": costs, "incomes": incomes,
             "citations": [{"title": "岗位页", "url": "https://www.zhipin.com/job/1"}]}

    conf_rows = confidence_payload(state)
    runs = bridge.build_run_results(state, conf_rows=conf_rows)
    out = report_sections.render(state=state, runs=runs, conf_rows=conf_rows,
                                 highlights="- 杭州中位可支配更高", analysis="### 分析\n略。",
                                 gates=[], duration_ms=1234)
    sections = bridge.markdown_to_sections(out)

    problems = []
    if len(sections) != 8:
        problems.append(f"段数={len(sections)}（应为 8）")
    # 假数据每岗中点 (15000+25000)/2 = 20000，减租金 3000、消费 2500 → 14,500
    if "14,500" not in out:
        problems.append("数字与假数据不一致（应含 14,500）")
    if out.index("## 3 ") > out.index("## 5 "):
        problems.append("第 3 段排到了第 5 段之后")
    if "总耗时：1.2s" not in out:
        problems.append("执行记录缺失")
    return ok("8 段齐全，含 14,500，第 3 段在第 5 段之前，执行记录 1.2s") \
        if not problems else bad("；".join(problems))


# ---------------------------------------------------------------- A 级证据（pytest 单点真源）

_AC_EVIDENCE: dict[str, tuple[Status, str, str]] | None = None
AC_EVIDENCE_FILE = "tests/test_ac_evidence.py"


def _ac_evidence() -> dict[str, tuple[Status, str, str]]:
    """跑一次 `backend/tests/test_ac_evidence.py`，按 junit-xml 解析每个用例的结论。

    为什么不自检脚本自己复写断言：同一规则两份实现必然漂移 —— AC-30 就是为这件事
    存在的。这里只负责「执行 + 取证」，PASS / FAIL 一律由 pytest 判定。
    整文件只跑一次（结果缓存），6 条 AC 共用同一批证据。
    """
    global _AC_EVIDENCE
    if _AC_EVIDENCE is not None:
        return _AC_EVIDENCE

    backend = Path(__file__).resolve().parent.parent / "backend"
    if not (backend / AC_EVIDENCE_FILE).exists():
        _AC_EVIDENCE = {}
        return _AC_EVIDENCE

    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "ac_evidence.xml"
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", AC_EVIDENCE_FILE, "-q", "--no-header",
                 "-p", "no:cacheprovider", f"--junit-xml={xml_path}"],
                cwd=str(backend), capture_output=True, text=True, timeout=900,
            )
        except (OSError, subprocess.SubprocessError) as exc:      # noqa: BLE001
            _AC_EVIDENCE = {"__error__": blocked(
                f"无法执行 {AC_EVIDENCE_FILE}: {type(exc).__name__}: {exc}")}
            return _AC_EVIDENCE

        if not xml_path.exists():
            tail = (proc.stdout or proc.stderr or "").strip().splitlines()
            reason = tail[-1] if tail else f"退出码 {proc.returncode}，无输出"
            _AC_EVIDENCE = {"__error__": blocked(f"pytest 未产出结果：{reason}")}
            return _AC_EVIDENCE

        out: dict[str, tuple[Status, str, str]] = {}
        for case in ET.parse(xml_path).getroot().iter("testcase"):
            name = case.get("name") or ""
            secs = case.get("time") or "?"
            problems = list(case.findall("failure")) + list(case.findall("error"))
            skipped = case.findall("skipped")
            if problems:
                msg = (problems[0].get("message") or "").strip().splitlines()
                out[name] = bad(f"{name} 失败（{secs}s）", (msg[0] if msg else "")[:200])
            elif skipped:
                why = (skipped[0].get("message") or "skipped").strip().splitlines()
                out[name] = blocked(f"{name} 未执行：{(why[0] if why else '')[:160]}")
            else:
                out[name] = ok(f"{name} 通过（{secs}s）")
        _AC_EVIDENCE = out
        return _AC_EVIDENCE


def _ac_case(prefix: str) -> tuple[Status, str, str]:
    """按用例名前缀取一条 AC 的结论；找不到时保持 NOT RUN，绝不默认通过。"""
    evidence = _ac_evidence()
    if "__error__" in evidence:
        return evidence["__error__"]
    for name, result in evidence.items():
        if name.startswith(prefix):
            return result
    return skip(f"未在 {AC_EVIDENCE_FILE} 中找到 {prefix}* 用例")


@check("AC-04", "进入计算的每个非估值数字 verify_level ≥ L3", "A", "自动化")
def ac04(_ctx):
    return _ac_case("test_ac04_")


@check("AC-07", "断网/无 key 仍产出报告且 100% 带估值标记", "A", "演练")
def ac07(_ctx):
    return _ac_case("test_ac07_")


@check("AC-08a", "重做 ≤2 / 节点 ≤50 / 墙钟 ≤240s", "A", "自动化")
def ac08a(_ctx):
    return _ac_case("test_ac08a_")


@check("AC-11", "同输入两次运行确定性部分一致", "A", "自动化")
def ac11(_ctx):
    return _ac_case("test_ac11_")


@check("AC-12", "异常响应不含堆栈/SQL/内网地址", "A", "自动化")
def ac12(_ctx):
    return _ac_case("test_ac12_")


@check("AC-13", "并发 429 + 四路径释放", "A", "自动化")
def ac13(_ctx):
    return _ac_case("test_ac13_")


# ---------------------------------------------------------------- 需接入系统的检查（NOT RUN）

SYSTEM_CHECKS = [
    ("AC-01", "闲聊不产生任何搜索 / LLM 采集调用", "B", "自动化", "需接入 graph：跑 chat 用例并统计 llm_calls/search_calls"),
    ("AC-02", "要素缺失输出 clarify 且带格式示例", "B", "自动化", "需接入 N2：断言 intent=clarify 且 reply 含示例"),
    ("AC-03a", "跨层恒 4 步；同层/回流限措辞；同城拒答", "B", "自动化", "需接入 N2b/N3：四种类型各跑一次"),
    ("AC-03b", "同城裁剪为租金+通勤（P2）", "C", "自动化", "P2 功能，本版不测"),
    ("AC-05", "有效引用 ≥4 且全部通过链接存活", "B", "自动化", "需接入 N7/N10：统计 citations 并复核 link_ok"),
    ("AC-08b", "20 次采样 P95 ≤180s", "C", "演练", "需 20 次真实运行采样"),
    ("AC-08c", "预算不足不得重做（retry_blocked_budget）", "C", "自动化", "需注入剩余预算=2 的场景"),
    ("AC-09", "单城异常不影响另一城", "B", "自动化", "需注入某城 adapter 异常"),
    ("AC-10", "报告显著标注口径", "B", "人工评审", "需两人独立核对报告 §2 段"),
    ("AC-14", "未收录城市不拒服务，走先验并标注", "B", "自动化", "需用未收录城市跑一次"),
    ("AC-15", "可信度弱时含限定语，来源取自 note", "C", "人工评审", "需构造弱档报告并核对措辞"),
    ("AC-16", "edited_plan 不被重新规划覆盖", "B", "自动化", "需构造带 edited_plan 的人审输入"),
    ("AC-19", "同层区间大幅重叠时输出'钱不是决定因素'", "B", "自动化", "需构造重叠样本"),
    ("AC-20", "不可比档位禁止结论句", "B", "自动化", "需正则扫结论词"),
    ("AC-21", "报告含可比性档位与未通过判据", "C", "人工评审", "需核对报告 §3 段"),
    ("AC-23a", "回流：含隐性补贴清单 ∧ 无结论句 ∧ 不可比", "B", "自动化", "需回流输入跑一次"),
    ("AC-23b", "同城：返回明确拒答文案", "B", "自动化", "需同城输入跑一次"),
    ("AC-24", "报告列出未计入项清单", "B", "人工评审", "需核对报告 §2 段"),
]


# ---------------------------------------------------------------- 文档一致性（DOC-01）

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
DELIVERY_DOCS = [
    "README.md",
    # 2026-11-04 并档：需求基线（D1–D12 / 边界清单 / 非功能 / 33 条 AC）已并入本文 §5，
    # 原《设计总纲》《四系统融合方案》《流程与架构》《合并需求分析》《点位设计定稿》已删除。
    # 这里只列**当前存在**的交付文档 —— 列已删文件会让 DOC-01 一直报「文件缺失」。
    "城市择居_需求分析与实现.md",
    "城市择居_验收交付文档.md",
    "城市择居_测试与自检报告.md",
]
# (旧值片段, 正确值, 说明)
LEGACY = [
    ("≤20 次", "32", "搜索上限"),
    ("每城 ≥2 条真实", "≥3", "岗位达标线"),
    ("samples_n", "items_n / domains_n", "样本数字段"),
    ("55 个点位", "73", "点位总数"),
    ("29 条验收", "33", "验收项数"),
]
# 出现这些词的行视为"历史描述/修订记录"，允许出现旧值
HISTORY_CTX = ("v1.0", "旧值", "附录 C", "已取代", "作废", "应为", "改为", "原实现", "历史")


@check("DOC-01", "交付文档参数一致性（旧值不得作为当前规格出现）", "A", "文档")
def doc01(_ctx):
    problems, scanned = [], 0
    for name in DELIVERY_DOCS:
        p = DOCS_DIR / name
        if not p.exists():
            problems.append(f"{name}: 文件缺失")
            continue
        scanned += 1
        in_revision_log = False
        for lineno, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            # 修订记录（附录 C）本身就是"旧值 → 新值"的对照表，整段豁免
            if line.startswith("## "):
                in_revision_log = "附录 C" in line or "修订记录" in line
            if in_revision_log:
                continue
            if any(t in line for t in HISTORY_CTX):
                continue
            for legacy, correct, what in LEGACY:
                if legacy in line:
                    problems.append(f"{name}:{lineno} {what} 出现旧值「{legacy}」，应为 {correct}")
    if problems:
        shown = "；".join(problems[:8]) + ("…" if len(problems) > 8 else "")
        return bad(f"扫描 {scanned} 份，发现 {len(problems)} 处", shown)
    return ok(f"扫描 {scanned} 份交付文档，未发现旧值当规格使用")


# ---------------------------------------------------------------- 执行与报告

def run(levels: set[str], docs_only: bool = False) -> list[Result]:
    results: list[Result] = []

    if docs_only:
        fn = REGISTRY["DOC-01"]["fn"]
        st, ev, note = fn({})
        results.append(Result("DOC-01", REGISTRY["DOC-01"]["title"], "A", "文档", st, ev, note))
        return results

    for ac, meta in REGISTRY.items():
        if meta["level"] not in levels:
            continue
        try:
            st, ev, note = meta["fn"]({})
        except Exception as exc:                      # noqa: BLE001
            st, ev, note = Status.FAIL, "", f"检查抛异常: {type(exc).__name__}: {exc}"
        results.append(Result(ac, meta["title"], meta["level"], meta["method"], st, ev, note))

    for ac, title, level, method, reason in SYSTEM_CHECKS:
        if level not in levels:
            continue
        results.append(Result(ac, title, level, method, Status.NOT_RUN, "", reason))

    return results


def summarize(results: list[Result]) -> dict:
    total = len(results)
    counts = {s: sum(1 for r in results if r.status == s) for s in Status}
    by_level: dict[str, dict] = {}
    for lv in ("A", "B", "C"):
        sub = [r for r in results if r.level == lv]
        if not sub:
            continue
        by_level[lv] = {
            "total": len(sub),
            "pass": sum(1 for r in sub if r.status == Status.PASS),
            "fail": sum(1 for r in sub if r.status == Status.FAIL),
            "not_run": sum(1 for r in sub if r.status in (Status.NOT_RUN, Status.BLOCKED)),
        }

    a = by_level.get("A", {"pass": 0, "fail": 0, "not_run": 0, "total": 0})
    b = by_level.get("B", {"pass": 0, "fail": 0, "not_run": 0, "total": 0})

    if a["fail"] > 0:
        verdict = f"不建议交付（A 级有 {a['fail']} 条 FAIL）"
    elif a["not_run"] > 0:
        verdict = f"未完成验证（A 级还有 {a['not_run']}/{a['total']} 条未执行）"
    elif b["total"] and b["pass"] / b["total"] < 0.8:
        verdict = f"有条件交付（B 级通过率 {b['pass']}/{b['total']}）"
    else:
        verdict = "建议交付"

    return {"total": total, "counts": counts, "by_level": by_level, "verdict": verdict}


def to_markdown(results: list[Result], summary: dict) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# 城市择居 · 自检输出",
        "",
        f"> 生成时间：{now}｜检查项：{summary['total']}｜"
        f"PASS {summary['counts'][Status.PASS]} / FAIL {summary['counts'][Status.FAIL]} / "
        f"BLOCKED {summary['counts'][Status.BLOCKED]} / NOT RUN {summary['counts'][Status.NOT_RUN]}",
        "",
        f"**结论：{summary['verdict']}**",
        "",
        "> 本文件由 `scripts/selfcheck.py` 生成，**须原样贴入《测试与自检报告》§3 的证据列**，不得手写。",
        "",
        "## 结果矩阵",
        "",
        "| ID | 验收项 | 级别 | 方法 | 结果 | 证据 / 未执行原因 |",
        "|---|---|---|---|---|---|",
    ]
    order = {"A": 0, "B": 1, "C": 2}
    for r in sorted(results, key=lambda x: (order.get(x.level, 9), x.ac)):
        ev = (r.evidence or r.note or "—").replace("|", "\\|")
        lines.append(f"| {r.ac} | {r.title} | {r.level} | {r.method} | {r.status.value} | {ev} |")

    lines += ["", "## 分级通过率", "", "| 级别 | 通过 | 总数 | 未执行 | 判定 |", "|---|---|---|---|---|"]
    for lv, s in summary["by_level"].items():
        if lv == "A":
            need, met = "100%（A 级必过）", (s["pass"] == s["total"])
        elif lv == "B":
            need, met = "≥80%", (s["total"] and s["pass"] / s["total"] >= 0.8)
        else:
            need, met = "记录即可", True
        if s["fail"]:
            flag = "⚠️ 不达标"
        elif not met and s["not_run"]:
            flag = "⏳ 未完成"
        elif not met:
            flag = "⚠️ 不达标"
        else:
            flag = "✅ 达标"
        lines.append(f"| {lv} | {s['pass']} | {s['total']} | {s['not_run']} | {flag}（要求 {need}） |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="城市择居 · 一键自检")
    ap.add_argument("--level", default="A,B", help="要跑的级别，逗号分隔（默认 A,B）")
    ap.add_argument("--report", default="", help="输出 Markdown 报告路径")
    ap.add_argument("--docs-only", action="store_true", help="只做文档一致性检查")
    ap.add_argument("--list", action="store_true", help="列出所有检查项")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")     # Windows GBK 控制台防炸
        except Exception:                                # noqa: BLE001
            pass

    if args.list:
        for ac, m in REGISTRY.items():
            print(f"{ac:8s} [{m['level']}] {m['method']:6s} {m['title']}")
        for ac, title, level, method, _ in SYSTEM_CHECKS:
            print(f"{ac:8s} [{level}] {method:6s} {title}")
        return 0

    levels = {x.strip().upper() for x in args.level.split(",") if x.strip()}
    results = run(levels, docs_only=args.docs_only)
    summary = summarize(results)

    for r in sorted(results, key=lambda x: x.ac):
        mark = {Status.PASS: "✔", Status.FAIL: "✘", Status.BLOCKED: "◻", Status.NOT_RUN: "·"}[r.status]
        print(f"{mark} {r.ac:8s} {r.status.value:8s} {r.title}")
        if r.status in (Status.FAIL, Status.BLOCKED):
            if r.evidence:
                print(f"    → {r.evidence}")
            if r.note:
                for part in r.note.split("；"):
                    print(f"    · {part}")

    c = summary["counts"]
    print(f"\n合计 {summary['total']}：PASS {c[Status.PASS]} / FAIL {c[Status.FAIL]} / "
          f"BLOCKED {c[Status.BLOCKED]} / NOT RUN {c[Status.NOT_RUN]}")
    print(f"结论：{summary['verdict']}")

    if args.report:
        out = Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(to_markdown(results, summary), encoding="utf-8")
        print(f"报告已写入：{out}")

    return 0 if summary["counts"][Status.FAIL] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
