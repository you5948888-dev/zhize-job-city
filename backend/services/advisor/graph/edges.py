"""条件边：整个多智能体流程的调度逻辑全部集中在这里。

三条边决定了所有「谁先谁后 / 要不要重做」：
- route_intent      研究 or 闲聊
- dispatch_after_pick  搜索步 vs 计算步 vs 收尾
- after_quality_check  重做 vs 继续
"""
from services.advisor.config import env_float, env_int
from services.advisor.contract import MAX_RETRY as DEFAULT_MAX_RETRY
from services.advisor.contract import SCORE_THRESHOLD as DEFAULT_SCORE_THRESHOLD
from services.advisor.graph.state import State

# 默认值取 contract：以前 nodes / edges 各写一份 0.6，改一处另一处不跟
SCORE_THRESHOLD = env_float("SCORE_THRESHOLD", DEFAULT_SCORE_THRESHOLD)
MAX_RETRY = env_int("MAX_RETRY", DEFAULT_MAX_RETRY)


def route_intent(state: State) -> str:
    """chat / reject 都直接回复，不进规划与采集（AC-02 / AC-03a）。

    reject 是同城或三城以上——它的共同点是「继续算必然错」，
    所以和闲聊走同一个出口：零采集、零落库。
    """
    return "chat" if state.get("intent") in ("chat", "reject") else "plan"


def dispatch_after_pick(state: State) -> str:
    idx = state.get("current_step", -1)
    if idx < 0 or idx >= len(state.get("plan") or []):
        return "report"
    step = state["plan"][idx]
    return "research" if step.step_type == "search" else "calc"


def after_quality_check(state: State) -> str:
    step = state["plan"][state["current_step"]]
    if step.score < SCORE_THRESHOLD and step.retry < MAX_RETRY:
        return "research"      # 回到 researcher 重做同一步
    return "pick"              # 通过，或已达重做上限（保留结果继续）
