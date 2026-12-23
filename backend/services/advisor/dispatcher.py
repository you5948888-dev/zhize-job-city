# -*- coding: utf-8 -*-
"""调度枢纽（P17–P19 / 融合方案 §6）：全链路**唯一决策点**。

节点本体只打日志、**不改 state**；路由由条件边函数决定。理由很实际：
如果每个执行节点自己决定下一步，调度逻辑会散在 4 个节点里，改顺序要改多处。

四步判断，**顺序不可交换**：
    ① 预算触顶          → 报告（提前收尾）
    ② 有 done 未评估    → 评估（评估优先于下一步）
    ③ 有 pending/failed → 按 role 派发
    ④ 全部 done         → 报告

预算必须排第一，否则会出现「预算已耗尽 → 仍跑一次评估 → 评估说重做 →
又跑一次采集」的越界。`current_step` **不参与路由**：只用于 UI 显示。
"""
from __future__ import annotations

from services.advisor.contract import StepRole, StepStatus

ROLE_FIELDS = {
    StepRole.JOBS: "jobs",
    StepRole.RENT: "costs",
    StepRole.LIVING: "costs",
    StepRole.CALC: "incomes",
}


def _get(step, key, default=None):
    if isinstance(step, dict):
        return step.get(key, default)
    return getattr(step, key, default)


def _status(step) -> str:
    s = _get(step, "status", "pending")
    return getattr(s, "value", s) or "pending"


def _role(step) -> str:
    r = _get(step, "role") or _get(step, "target") or ""
    return getattr(r, "value", r)


def _evaluated(step) -> bool:
    """评估标记：score 为 None 表示从未打过（0.0 是合法分数，不能当未评估）。"""
    score = _get(step, "score", None)
    if score is None:
        return False
    return bool(_get(step, "evaluated", True))


def sanitize_plan(plan: list) -> tuple[list, list[str]]:
    """假完成检测（P19）：`done` 但 `execution_res` 为空 → 重置 pending + warning。

    以前 `done` + 空结果会被当成成功，报告里就是一行空白结论，
    而调度再也不会重选它。这是"静默错误"的典型样本。
    """
    warnings: list[str] = []
    out = []
    for i, s in enumerate(plan or []):
        st = _status(s)
        res = _get(s, "execution_res", "")
        if st == "done" and not _has_res(s, res):
            if isinstance(s, dict):
                s = {**s, "status": "pending"}
            else:
                s = s.model_copy(deep=True, update={"status": StepStatus.PENDING})
            warnings.append(f"步骤{i + 1} 标记完成但结果为空，已重置为 pending")
        out.append(s)
    return out, warnings


def _has_res(step, res) -> bool:
    if res not in (None, "", [], {}):
        return True
    # 兼容旧状态：结果写在 jobs/costs/incomes 里，步骤本身没有 execution_res。
    # 旧 dict 用 role，真实 Step 用 target —— 两者都代表「结果在 state 里」。
    role = _get(step, "role") or _get(step, "target")
    return bool(_get(step, "retry", 0) is not None and role)


def route(state: dict) -> str:
    """返回 `report / evaluate / collect / calc`。"""
    budget = state.get("budget")
    if budget is not None:
        ok = budget.ok() if hasattr(budget, "ok") else True
        if not ok:
            return "report"

    plan = state.get("plan") or []
    if not plan:
        return "report"                       # 无计划才允许兜底报告

    # ② 评估优先：先处理脏数据，再往下走，否则未评估的数据会一直堆到最后
    for s in plan:
        if _status(s) == "done" and not _evaluated(s):
            return "evaluate"

    # ③ 派发：role 决定去哪，标题/序号不参与
    for s in plan:
        if _status(s) in ("pending", "failed"):
            return "calc" if _role(s) == StepRole.CALC.value else "collect"

    return "report"


def dispatcher_guard(plan: list) -> str:
    """启动断言（AC-28）：`plan` 全 pending 时**必须派发**，不得返回报告。

    只用作自检/守门，不参与主链路路由（主链路用 route）。
    """
    if not plan:
        return "report"
    if any(_status(s) in ("pending", "failed") for s in plan):
        return "collect"
    return "report"


def next_role(state: dict) -> str:
    """当前要派发的 role（空串表示不派发）。"""
    for s in state.get("plan") or []:
        if _status(s) in ("pending", "failed"):
            return _role(s)
    return ""


def budget_exhausted_note(state: dict) -> str:
    budget = state.get("budget")
    reason = getattr(budget, "exhausted", "") if budget is not None else ""
    if not reason:
        return ""
    label = {"node": "节点执行次数", "time": "墙钟", "call": "外部调用次数"}.get(reason, reason)
    return f"因超出预算（{label}上限）提前结束，缺少部分数据"
