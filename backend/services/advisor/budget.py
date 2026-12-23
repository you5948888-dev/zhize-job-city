# -*- coding: utf-8 -*-
"""预算三上限（P20 / AC-08a / AC-08c）。

只有 `recursion_limit` 不够：搜索源变慢时 50 次节点执行能跑 10 分钟；
缺「外部调用次数上限」，成本仍然不可控。三个上限缺一不可：

| 上限 | 值 | 触顶标记 |
|---|---|---|
| 节点执行数 | 50 | `budget_exhausted=node` |
| 墙钟 | 240s（P95 目标 180s） | `budget_exhausted=time` |
| 外部调用 | 搜索 32 / LLM 16 / 抓取 20 | `budget_exhausted=call` |

**退避与限速等待必须计入墙钟**：用单调时钟的绝对截止时间，每个 sleep 后重查。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from services.advisor.contract import (
    MAX_FETCH_CALLS,
    MAX_LLM_CALLS,
    MAX_NODES,
    MAX_SEARCH_CALLS,
    MAX_RETRY,
    SCORE_THRESHOLD,
    WALL_CLOCK_S,
)

# 一次完整重采的粗估调用量（搜索 + 抓取 + 少量 LLM）。预算不足时不许重做：
# 第 2 次重做跑到一半断供，数据比第 1 次更少（比不重做更差）。
COST_OF_FULL_ATTEMPT = 12


@dataclass
class Budget:
    max_nodes: int = MAX_NODES
    wall_clock_s: float = WALL_CLOCK_S
    max_search: int = MAX_SEARCH_CALLS
    max_llm: int = MAX_LLM_CALLS
    max_fetch: int = MAX_FETCH_CALLS

    nodes: int = 0
    search: int = 0
    llm: int = 0
    fetch: int = 0
    exhausted: str = ""                       # node / time / call / ""
    started: float = field(default_factory=time.monotonic)
    # 两城并行时同一个 Budget 会被两个线程 tick，必须加锁；
    # Lock 不参与比较与 repr（否则 dataclass 的 == / 日志都会出问题）
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    # —— 墙钟 ——
    @property
    def deadline(self) -> float:
        return self.started + self.wall_clock_s

    def remaining_s(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def time_left(self) -> bool:
        return self.remaining_s() > 0

    # —— 计数 ——
    def tick_node(self) -> bool:
        with self._lock:
            self.nodes += 1
            if self.nodes > self.max_nodes:
                self.exhausted = self.exhausted or "node"
        return self.ok()

    def tick(self, kind: str, n: int = 1) -> bool:
        """记账一次外部调用。`kind ∈ {search, llm, fetch}`。返回「还能继续吗」。"""
        with self._lock:
            setattr(self, kind, getattr(self, kind) + n)
            if (kind == "search" and self.search > self.max_search) or \
               (kind == "llm" and self.llm > self.max_llm) or \
               (kind == "fetch" and self.fetch > self.max_fetch):
                self.exhausted = self.exhausted or "call"
        return self.ok()

    def ok(self) -> bool:
        if self.exhausted:
            return False
        if not self.time_left():
            self.exhausted = "time"
            return False
        return True

    # —— 重做门禁 ——
    def remaining_calls(self) -> int:
        return max(0, (self.max_search - self.search) + (self.max_fetch - self.fetch))

    def allow_retry(self, *, score: float, attempt: int,
                    cost: int = COST_OF_FULL_ATTEMPT) -> tuple[bool, str]:
        """重做三条件（AC-08c）：分数 + 次数 + 剩余预算。三条件全满足才重做。"""
        if score >= SCORE_THRESHOLD:
            return False, "score_ok"
        if attempt >= MAX_RETRY:
            return False, "retry_exhausted"
        if self.remaining_calls() < cost or self.remaining_s() < 20:
            return False, "retry_blocked_budget"
        return True, ""

    def note(self) -> str:
        return (f"节点 {self.nodes}/{self.max_nodes}，"
                f"搜索 {self.search}/{self.max_search}，LLM {self.llm}/{self.max_llm}，"
                f"抓取 {self.fetch}/{self.max_fetch}，"
                f"剩余 {self.remaining_s():.0f}s")


# ============================================================ 线程本地作用域
#
# 记账点分散在搜索 / 抓取 / LLM 三个工具层，而它们不该知道「这次研究属于谁」。
# 用线程本地作用域传 Budget：节点入口 bind 一次，工具层 charge 一次。
# 两城并行时必须显式传同一个 Budget 给子线程（ThreadPoolExecutor 不继承作用域）。

_SCOPE = threading.local()


def bind(budget: "Budget | None") -> None:
    _SCOPE.budget = budget


def current() -> "Budget | None":
    return getattr(_SCOPE, "budget", None)


def charge(kind: str, n: int = 1) -> bool:
    """记一次外部调用；返回「还能继续吗」。没绑预算（单测 / CLI 直调）一律放行。"""
    budget = current()
    if budget is None:
        return True
    return budget.tick(kind, n)


def charge_node() -> bool:
    budget = current()
    return True if budget is None else budget.tick_node()
