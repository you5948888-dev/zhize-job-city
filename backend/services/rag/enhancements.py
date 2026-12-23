# -*- coding: utf-8 -*-
"""
RAG 增强模块（v2.0）

实现两种 RAG 检索增强策略，提升多轮对话与模糊问题的召回率：

1. 多轮上下文检索（multi_turn_query）
   - 把最近 N 轮历史对话拼接到当前问题，组成一个增强 query
   - 解决「那它的薪资呢？」这类指代消解问题
   - 例：query = "北京 AI 工程师薪资 | 用户:那它的薪资呢? assistant:你是指哪个岗位?"
   
2. HyDE 查询重写（hyde_rewrite）
   - Hypothetical Document Embeddings 假设性文档嵌入
   - 让 LLM 先生成一段「假设答案」作为检索 query
   - 假设答案含丰富关键词（公司/城市/薪资/技能），embedding 后与岗位向量更接近
   - 论文: https://arxiv.org/abs/2212.10496

降级策略：
  - LLM 调用失败 → 返回原 query（不影响主流程）
  - 配置关闭 → 直接返回原 query
"""
import re
from typing import List, Optional

from core.config import settings
from core.logger import get_logger

logger = get_logger("rag.enhancements")


def multi_turn_query(
    question: str,
    history_messages: List[dict],
    max_turns: int = None,
) -> str:
    """
    多轮上下文检索：把最近 N 轮历史消息拼接到 query。

    Args:
        question: 当前用户问题
        history_messages: 历史消息列表，每项 {"role": "user/assistant", "content": "..."}
        max_turns: 取最近几轮（None 则读 settings.RAG_MULTI_TURN_HISTORY）

    Returns:
        增强后的 query 字符串。失败或关闭时返回原 question。
    """
    if max_turns is None:
        max_turns = settings.RAG_MULTI_TURN_HISTORY
    # 0 或负数 → 关闭多轮上下文
    if max_turns <= 0:
        return question
    if not history_messages:
        return question

    # 取最近 max_turns * 2 条消息（一轮 = user + assistant）
    # 不要求 >= 2 条，单条历史也拼接（虽然不完整，但比丢失上下文好）
    recent = history_messages[-(max_turns * 2):] if history_messages else []

    if not recent:
        return question

    # 拼接：每条消息截断 100 字避免 query 过长影响 embedding
    parts = [question]
    for msg in recent:
        role = msg.get("role", "")
        content = (msg.get("content") or "")[:100]
        if not content:
            continue
        if role == "user":
            parts.append(f"用户:{content}")
        elif role == "assistant":
            parts.append(f"助手:{content}")

    enhanced = " | ".join(parts)
    logger.info(f"多轮上下文增强 query: 原={question[:50]!r} → 增强={enhanced[:120]!r}")
    return enhanced


def hyde_rewrite(question: str, llm_caller=None) -> str:
    """
    HyDE 查询重写：让 LLM 生成「假设性回答」作为检索 query。

    Args:
        question: 用户原始问题
        llm_caller: 可选的 LLM 调用函数，签名为 f(messages: list) -> str
                    未传则使用 services.llm.provider.get_provider

    Returns:
        重写后的 query（假设性回答文本）。失败时返回原 question。
    """
    if not settings.RAG_HYDE_ENABLED:
        return question
    if not question or not question.strip():
        return question

    try:
        if llm_caller is None:
            from services.llm.provider import get_provider
            provider = get_provider(settings.DEFAULT_MODEL)
            llm_caller = provider.chat

        prompt = settings.get_prompt("hyde", question=question)
        messages = [
            {"role": "system", "content": "你是一个岗位数据库检索助手，根据用户问题生成假设性回答用于向量检索。"},
            {"role": "user", "content": prompt},
        ]
        # 用低温度保证稳定
        hyde_text = llm_caller(messages, temperature=0.3, max_tokens=400)
        hyde_text = (hyde_text or "").strip()

        if not hyde_text or len(hyde_text) < 20:
            # 太短说明 LLM 没正常生成，降级
            logger.warning(f"HyDE 生成内容过短，降级到原 query: {hyde_text!r}")
            return question

        logger.info(f"HyDE 重写 query: 原={question[:50]!r} → 重写={hyde_text[:80]!r}")
        return hyde_text

    except Exception as e:
        logger.warning(f"HyDE 重写失败，降级到原 query: {e}")
        return question


def build_enhanced_query(
    question: str,
    history_messages: List[dict],
    use_hyde: bool = True,
) -> str:
    """
    组合增强：多轮上下文 → HyDE 重写。

    策略：
      1. 先用多轮上下文拼接得到 enhanced_query
      2. 如果开启 HyDE，再用 HyDE 重写 enhanced_query
         （让 LLM 基于带上下文的 query 生成假设性文档）
      3. 任何步骤失败都降级到上一步结果

    Args:
        question: 当前用户问题
        history_messages: 历史消息
        use_hyde: 是否启用 HyDE（受 settings.RAG_HYDE_ENABLED 控制）

    Returns:
        最终用于向量检索的 query
    """
    # 第 1 步：多轮上下文（失败降级到原 question）
    try:
        query = multi_turn_query(question, history_messages)
    except Exception as e:
        logger.warning(f"多轮上下文增强失败，使用原 query: {e}")
        query = question

    # 第 2 步：HyDE 重写（失败降级到第 1 步结果）
    if use_hyde and settings.RAG_HYDE_ENABLED:
        try:
            query = hyde_rewrite(query)
        except Exception as e:
            logger.warning(f"HyDE 重写失败，使用多轮上下文结果: {e}")

    return query
