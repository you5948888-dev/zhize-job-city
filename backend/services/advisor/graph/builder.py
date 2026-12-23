"""图的组装与编译。

    START → router ─(chat)→ chat → END
                └─(research)→ planner → review → pick ─┬─(search)→ research → qcheck ─┬─(重做)→ research
                                                       │                              └─(通过)→ pick
                                                       ├─(calc)→ calc ────────────────────────→ pick
                                                       └─(全部完成)→ report → END
"""
import logging

from langgraph.graph import END, StateGraph

from services.advisor.graph.edges import after_quality_check, dispatch_after_pick, route_intent
from services.advisor.graph.nodes import (
    calculator_node,
    chat_node,
    human_review_node,
    pick_step_node,
    planner_node,
    quality_check_node,
    reporter_node,
    researcher_node,
    router_node,
)
from services.advisor.graph.state import State

logger = logging.getLogger(__name__)

_builder = StateGraph(State)

# ---- 节点 ----
_builder.add_node("router", router_node)          # 意图分流
_builder.add_node("chat", chat_node)              # 闲聊直答
_builder.add_node("planner", planner_node)        # 固定 4 步计划
_builder.add_node("review", human_review_node)    # 人工审核（可选）
_builder.add_node("pick", pick_step_node)         # 步骤调度器
_builder.add_node("research", researcher_node)    # 搜索型 agent 入口
_builder.add_node("calc", calculator_node)        # 计算型 agent（纯代码）
_builder.add_node("qcheck", quality_check_node)   # 质量检查
_builder.add_node("report", reporter_node)        # 报告产出

# ---- 边 ----
_builder.set_entry_point("router")
_builder.add_conditional_edges("router", route_intent, {"chat": "chat", "plan": "planner"})
_builder.add_edge("chat", END)
_builder.add_edge("planner", "review")
_builder.add_edge("review", "pick")
_builder.add_conditional_edges(
    "pick", dispatch_after_pick,
    {"research": "research", "calc": "calc", "report": "report"},
)
_builder.add_edge("research", "qcheck")
_builder.add_conditional_edges("qcheck", after_quality_check, {"research": "research", "pick": "pick"})
_builder.add_edge("calc", "pick")
_builder.add_edge("report", END)

graph = _builder.compile()
logger.info("[graph] 多智能体图编译完成")
