# -*- coding: utf-8 -*-
"""
AI 聊天服务 - RAG 问答核心逻辑
流程：用户提问 → 语义检索 → 拼接上下文 → 调用 LLM → 流式返回

v2 重构：
  - 通过 services.llm.provider 抽象层调用 LLM，解耦 MiMo 硬编码
  - 提供 SSE 事件分类辅助：token / rag_context / sources / done / error
  - 兼容旧版 call_llm_stream / call_llm 函数签名
"""
import json
import base64
import re
from collections import OrderedDict
from pathlib import Path
from typing import AsyncGenerator, Generator
from sqlalchemy.orm import Session

from core.config import settings
from core.exceptions import ModelCallException
from core.logger import get_logger
from models.job import Job
from models.conversation import Conversation, Message
from models.file import UploadedFile
from services.rag.rag_service import search_relevant_jobs
from services.rag.enhancements import build_enhanced_query
from services.llm.provider import get_provider
from services.llm.concurrency import llm_slot

logger = get_logger("chat_service")


# ===== SSE 事件辅助 =====

def sse_event(event_type: str, data: dict) -> str:
    """
    构造标准 SSE 事件字符串。
    事件类型：
      - token: 流式 token
      - rag_context: 检索到的岗位上下文
      - sources: 引用来源（岗位卡片列表）
      - done: 完成
      - error: 错误
    """
    payload = {"type": event_type, **data}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def sse_token(token: str) -> str:
    return sse_event("token", {"token": token})


def _job_field(job, name: str, default=""):
    """
    统一读取岗位字段。

    两条链路传进来的形态不同：
      - RAG 检索：SQLAlchemy ORM 对象
      - Agent 工具：JSON 化的 dict
    两边必须走同一套取字段逻辑，否则 Agent 模式的卡片会和 RAG 模式缺字段。
    """
    value = job.get(name) if isinstance(job, dict) else getattr(job, name, None)
    return default if value is None else value


def build_sources_payload(jobs: list) -> list:
    """
    把岗位对象序列化成 sources 摘要。

    SSE 推送与落库共用这一份实现：如果两边各写一套字段，
    必然出现"实时看到的卡片"与"刷新后的卡片"字段不一致。
    """
    sources = []
    for i, job in enumerate(jobs, 1):
        sources.append({
            "index": i,
            # job_id / job_url 用于前端点击定位到具体岗位：
            # 只给标题和公司的话，用户看到"参考岗位[1]"也无从查证
            "job_id": _job_field(job, "id", None),
            "job_url": _job_field(job, "job_url", "") or "",
            "job_title": _job_field(job, "job_title", ""),
            "company": _job_field(job, "company", ""),
            "city": _job_field(job, "city", ""),
            "salary": _job_field(job, "salary", "") or "面议",
            "job_type": _job_field(job, "job_type", ""),
            "skills": (_job_field(job, "skills", "") or "")[:200],
        })
    return sources


def dump_sources(jobs: list) -> str:
    """序列化为入库文本（messages.sources 列）"""
    if not jobs:
        return None
    return json.dumps(build_sources_payload(jobs), ensure_ascii=False)


def load_sources(raw) -> list:
    """
    从入库文本还原。脏数据不能让整个会话列表接口 500，
    解析失败时降级为空列表（前端就是少几张卡片）。
    """
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return data if isinstance(data, list) else []


def sse_rag_context(jobs: list) -> str:
    """构造检索结果事件，前端可渲染为岗位卡片"""
    return sse_event("sources", {"sources": build_sources_payload(jobs)})


def split_text_for_embedding(text: str, max_len: int = 500) -> list:
    """长文本分段"""
    if len(text) <= max_len:
        return [text]
    segments = []
    current = ""
    for char in text:
        current += char
        if len(current) >= max_len and char in "。！？\n":
            segments.append(current.strip())
            current = ""
    if current:
        segments.append(current.strip())
    return segments


def build_rag_context(
    db: Session,
    question: str,
    top_k: int = 10,
    history_messages: list = None,
) -> tuple:
    """
    RAG 检索：找到最相关的岗位，组装成上下文文本。
    返回 (context_text, jobs)，jobs 可用于 SSE sources 事件。

    v2.0 增强：
      - 支持传入历史消息，触发多轮上下文检索 + HyDE 重写
      - 增强失败自动降级到原 question
    """
    if not question or not question.strip():
        return "", []

    # 检索链路的任何失败（BGE/Chroma 不可用、增强查询异常、查库失败）都降级为
    # 「无 RAG 上下文」，不能把整条对话打成 500：RAG 是回答增强，不是聊天前置条件。
    try:
        if history_messages:
            search_query = build_enhanced_query(question, history_messages)
        else:
            search_query = question

        job_ids = search_relevant_jobs(search_query, top_k=top_k)
        if not job_ids:
            return "", []
        # 按 job_ids 顺序保留相关性排序
        jobs = db.query(Job).filter(Job.id.in_(job_ids)).all()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"RAG 检索失败，降级为无上下文回答: {e}")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            logger.debug("RAG 降级回滚会话失败", exc_info=True)
        return "", []

    job_map = {j.id: j for j in jobs}
    ordered_jobs = [job_map[jid] for jid in job_ids if jid in job_map]
    if not ordered_jobs:
        return "", []
    context_parts = []
    for i, job in enumerate(ordered_jobs, 1):
        part = (
            f"[岗位{i}] {job.job_title} | {job.company} | {job.city} | "
            f"{job.salary or '面议'} | {job.job_type or ''} | "
            f"学历:{job.education or '不限'} | 经验:{job.experience or '不限'} | "
            f"技能:{job.skills or '无'}"
        )
        context_parts.append(part)
    return "\n".join(context_parts), ordered_jobs


def analyze_question_type(question: str) -> str:
    q = question.lower()
    if any(kw in q for kw in ["对比", "比较", "区别", "差异"]):
        return "comparison"
    elif any(kw in q for kw in ["统计", "多少", "占比", "比例", "排名"]):
        return "statistics"
    elif any(kw in q for kw in ["薪资", "工资", "待遇", "多少钱"]):
        return "salary"
    elif any(kw in q for kw in ["技能", "要求", "需要会"]):
        return "skill"
    elif any(kw in q for kw in ["城市", "北京", "上海", "杭州", "深圳"]):
        return "city"
    else:
        return "general"


def check_question_scope(user_message: str, has_image: bool = False) -> tuple:
    """检查问题是否在岗位分析范围内。如果有图片，可以适当放宽"""
    if has_image:
        # 有图片时允许直接基于图片分析
        return True, ""
    msg = user_message.strip().lower()
    off_topic_keywords = [
        "天气", "新闻", "股票", "小说", "电影", "音乐", "游戏",
        "菜谱", "做菜", "翻译", "写诗", "讲故事", "笑话",
        "数学题", "物理", "化学", "历史", "地理",
        "代码生成", "写代码", "编程题", "算法题",
        "帮我写", "帮我做", "生成图片", "画图",
    ]
    job_keywords = [
        "岗位", "实习", "校招", "社招", "工作", "职位", "招聘",
        "薪资", "工资", "待遇", "公司", "城市", "技能", "学历",
        "经验", "简历", "面试", "求职", "就业", "春招", "秋招",
        "大模型", "ai", "人工智能", "python", "算法", "开发",
        "agent", "rag", "llm", "nlp", "机器学习", "深度学习",
        "对比", "分析", "统计", "分布", "趋势", "排名", "图片",
    ]
    if len(msg) < 5:
        return True, ""
    has_job_keyword = any(kw in msg for kw in job_keywords)
    has_off_topic = any(kw in msg for kw in off_topic_keywords)
    if has_off_topic and not has_job_keyword:
        return False, "我只能回答与岗位招聘、求职、实习相关的问题。"
    return True, ""


def _encode_image_to_base64(file_path: str, mime_type: str) -> str:
    """读取本地图片文件，转 base64 data URL"""
    p = Path(file_path)
    if not p.exists():
        return ""
    with open(p, "rb") as f:
        raw = f.read()
    b64 = base64.b64encode(raw).decode("utf-8")
    return f"data:{mime_type or 'image/png'};base64,{b64}"


def _build_multimodal_content(text: str, image_url: str) -> list:
    """组装多模态 content（文本 + 图片）"""
    content = []
    if image_url:
        content.append({"type": "image_url", "image_url": {"url": image_url}})
    if text and text.strip():
        content.append({"type": "text", "text": text})
    if not text or not text.strip():
        content.append({"type": "text", "text": "请根据图片内容，结合岗位分析知识库回答相关问题。"})
    return content


def _resolve_model(conv_model: str, req_model: str | None, has_image: bool) -> str:
    """
    决定最终使用的模型名：
    - 有图片：强制用视觉模型
    - req_model 指定则用指定的（需在可用列表中）
    - 否则回退到会话模型
    """
    # 1. 有图片 → 强制视觉模型
    if has_image:
        return settings.VISION_MODEL
    # 2. 请求指定模型
    if req_model:
        for m in settings.AVAILABLE_MODELS:
            if m["name"] == req_model:
                # 未开通的模型（如 QWEN_VL_ENABLED=false 时的视觉模型）即使请求里带了
                # 名字也不能采用，否则每次必然 401；与下方会话模型分支同一口径，继续回落
                if m.get("available", True):
                    return req_model
                break
    # 3. 会话模型
    if conv_model:
        for m in settings.AVAILABLE_MODELS:
            if m["name"] == conv_model:
                # 历史会话可能绑着一个凭证已失效的模型（如早期默认的 mimo-v2.5），
                # 继续沿用它只会每次 401，这里直接回落到可用的默认模型
                if m.get("available", True):
                    return conv_model
                break
    return settings.DEFAULT_MODEL


def resolve_image_from_db(db: Session, user_id: int, image_id: int | None) -> UploadedFile | None:
    """根据 image_id 校验并获取图片记录"""
    if not image_id:
        return None
    img = db.query(UploadedFile).filter(
        UploadedFile.id == image_id,
        UploadedFile.user_id == user_id,
    ).first()
    if not img:
        return None
    if img.file_type != "image":
        return None
    return img


def build_messages(
    db: Session,
    conv_id: int,
    user_message: str,
    image_id: int | None = None,
    target_model: str = settings.DEFAULT_MODEL,
    exclude_message_id: int | None = None,
) -> tuple:
    """
    构建发送给 LLM 的消息列表：
    - 如果有图片，用户消息用多模态 content，使用本地文件 base64 发送

    v2.0 改造：
      - system prompt 改用 settings.PROMPT_TEMPLATES（配置化）
      - build_rag_context 传入历史消息触发多轮上下文 + HyDE

    Args:
        exclude_message_id: 需要从历史里排除的消息 ID。
            调用方通常已经先把本轮用户消息写库了，若不再排除，
            它会同时出现在「历史」和末尾的「当前消息」里，
            导致同一句话被发给 LLM 两遍（也会污染多轮查询增强）。

    Returns:
        (messages, target_model, has_image, rag_jobs)
        rag_jobs 即本次真正注入 prompt 的检索结果，
        调用方应直接用它推 SSE sources，不要另起一次检索（否则来源会不一致）
    """
    # 先取会话归属用户，会话不存在时降级为 0（避免链式 .first().user_id 空指针）
    owner_id = 0
    if image_id and conv_id:
        conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
        owner_id = conv.user_id if conv else 0
    img_record = resolve_image_from_db(db, owner_id, image_id) if image_id else None
    has_image = img_record is not None

    # 1. 历史消息（最近 9 条，避免超长）
    # 按 id 倒序而不是 created_at：同一秒内插入的多条消息 created_at 相同，
    # 排序结果不稳定，会导致「历史里出现多少条」不可复现
    hist_query = db.query(Message).filter(Message.conversation_id == conv_id)
    if exclude_message_id is not None:
        hist_query = hist_query.filter(Message.id != exclude_message_id)
    history = hist_query.order_by(Message.id.desc()).limit(9).all()
    history.reverse()

    # v2.0: 把历史消息转成 dict 列表，传给 build_rag_context 触发多轮上下文增强
    history_for_rag = [
        {"role": m.role, "content": m.content}
        for m in history
        if m.role in ("user", "assistant") and m.content
    ]

    # 2. RAG 检索（v2.0: 带历史消息做增强查询）
    rag_context, rag_jobs = build_rag_context(db, user_message, history_messages=history_for_rag)

    # 3. 系统提示（v2.0: 改用 PROMPT_TEMPLATES 配置）
    if has_image:
        system_prompt = settings.get_prompt("vision")
    elif rag_context:
        system_prompt = settings.get_prompt("rag", rag_context=rag_context)
    else:
        system_prompt = settings.get_prompt("no_rag")

    messages = [{"role": "system", "content": system_prompt}]

    # 历史消息
    for msg in history:
        if msg.role == "system":
            continue
        # 历史消息中如果有图片，简化处理（不再重新传图）
        hist = {"role": msg.role, "content": msg.content}
        messages.append(hist)

    # 当前用户消息
    if has_image:
        # img_record.file_path 形如 uploads/images/xxx.png（相对于项目根=backend父目录）
        # 实际绝对路径 = backend/uploads/images/xxx.png （settings.UPLOAD_DIR=backend/uploads）
        # 做两层兼容
        candidates = []
        raw = Path(img_record.file_path)
        if raw.is_absolute():
            candidates.append(raw)
        else:
            # upload_service 记录 file_path = uploads/images/xxx 相对于 backend 上级目录（即项目根）
            from core.config import BASE_DIR as _BASE  # backend/core → 项目根=backend.parent
            candidates.append(_BASE.parent / raw)
            # 同时兼容 raw 是 images/xxx (不含 uploads 前缀)
            candidates.append(Path(settings.UPLOAD_DIR) / raw)
            # 如果上传服务写的就是 uploads/... 下
            candidates.append(Path(settings.UPLOAD_DIR).parent / raw)
        abs_path = None
        for c in candidates:
            if c.exists():
                abs_path = c
                break
        if abs_path is None:
            # 兜底：按 settings.UPLOAD_DIR + stored_name 拼
            abs_path = Path(settings.UPLOAD_DIR) / "images" / img_record.stored_name
        b64_url = _encode_image_to_base64(str(abs_path), img_record.mime_type or "image/png")
        mm_content = _build_multimodal_content(user_message, b64_url)
        messages.append({"role": "user", "content": mm_content})
    else:
        messages.append({"role": "user", "content": user_message})

    return messages, target_model, has_image, rag_jobs


def call_llm_stream(
    messages: list,
    model_name: str = settings.DEFAULT_MODEL,
) -> Generator[str, None, None]:
    """
    流式调用 LLM（同步版），逐 token 返回。

    注意：同步版会阻塞调用线程，只适合在线程池里跑（如 CLI、后台任务）。
    Web 请求请用 `call_llm_stream_async`，否则 SSE 长连接会一直占着一个线程。
    """
    provider = get_provider(model_name)
    yield from provider.chat_stream(messages, temperature=0.7, max_tokens=2048)


async def call_llm_stream_async(
    messages: list,
    model_name: str = settings.DEFAULT_MODEL,
) -> AsyncGenerator[str, None]:
    """
    流式调用 LLM（异步版），供 SSE 接口使用。

    与同步版的唯一区别是底层用 `httpx.AsyncClient`：
    等待模型吐 token 的时间不再占用线程池线程，并发数由事件循环决定。

    外层套并发闸门：IP 限流是「每分钟多少次」，管不住同一瞬间几十个 SSE 长连接
    一起打内网模型。槽位用尽时抛 429（由路由转成 SSE error 事件）。
    闸门只约束在途请求数，不排队堆内存。
    """
    provider = get_provider(model_name)
    async with llm_slot():
        async for token in provider.chat_stream_async(
            messages, temperature=0.7, max_tokens=2048
        ):
            yield token


def call_llm(messages: list, model_name: str = settings.DEFAULT_MODEL) -> str:
    """
    非流式调用 LLM，返回完整回答。
    通过 Provider 抽象层调用。
    """
    provider = get_provider(model_name)
    return provider.chat(messages, temperature=0.7, max_tokens=2048)


def validate_response(response: str, rag_context: str) -> str:
    if not response:
        return response
    warning = ""
    import re
    fake_stats = re.findall(r"(\d+\.?\d*)%\s*的?岗位", response)
    if fake_stats and "检索" not in response and "数据" not in response:
        warning += "\n\n⚠️ 注意：上述百分比数据未经数据库验证，请以实际采集数据为准。"
    if any(kw in response for kw in ["据我所知", "据最新消息", "据报道", "业内消息"]):
        warning += "\n\n⚠️ 注意：以上信息非来自本系统数据库，仅供参考。"
    has_reference = bool(re.search(r"\[岗位\d+\]", response))
    has_conclusion = any(kw in response for kw in ["数据显示", "统计表明", "分析结果"])
    if has_conclusion and not has_reference and rag_context:
        warning += "\n\n⚠️ 注意：以上结论未引用具体岗位数据，请谨慎参考。"
    return response + warning


# ---- 推荐问题缓存 ----
# /recommend 每次都要非流式调一次 LLM 生成 3 个追问，实测 2.4~3.0s
# （logs/app.log 17:44:26 / 17:44:37 / 17:44:43 连续三次）。
# 前端在每次流式 done 后拉一次、切换会话又拉一次，而**消息数不变时结果必然相同**，
# 重复调用纯属白等 + 白付 token。
# key 用 (conv_id, msg_count)：消息数一变自动失效，不需要手动清缓存。
_RECOMMEND_CACHE: "OrderedDict[tuple[int, int], list[str]]" = OrderedDict()
_RECOMMEND_CACHE_MAX = 500


def _remember_recommendations(key: tuple[int, int], questions: list[str]) -> None:
    """写缓存 + LRU 淘汰。单进程多线程下靠 GIL 足够，不需要额外加锁。"""
    _RECOMMEND_CACHE[key] = list(questions)
    _RECOMMEND_CACHE.move_to_end(key)
    while len(_RECOMMEND_CACHE) > _RECOMMEND_CACHE_MAX:
        _RECOMMEND_CACHE.popitem(last=False)


def clear_recommendation_cache(conv_id: int | None = None) -> None:
    """删会话时清掉相关缓存，避免 conv_id 被复用后串味。"""
    if conv_id is None:
        _RECOMMEND_CACHE.clear()
        return
    for key in [k for k in _RECOMMEND_CACHE if k[0] == conv_id]:
        _RECOMMEND_CACHE.pop(key, None)


def get_recommendations(db: Session, conv_id: int) -> list:
    """生成推荐问题
    - 空会话: 6 个预设通用问题（零成本，不缓存）
    - 有历史: 让 AI 生成 3 个追问（进程内按 (会话, 消息数) 缓存）
    """
    msg_count = db.query(Message).filter(Message.conversation_id == conv_id).count()

    if msg_count == 0:
        return [
            "大模型岗位普遍要求什么技能？",
            "北京和上海的AI实习机会哪个更多？",
            "实习岗位和校招岗位的薪资差距大吗？",
            "哪些公司在招 AI 方向的实习生？",
            "需要会 PyTorch 的岗位多吗？",
            "AI 工程师常见的学历与经验要求是怎样的？",
        ]

    cache_key = (conv_id, msg_count)
    cached = _RECOMMEND_CACHE.get(cache_key)
    if cached is not None:
        _RECOMMEND_CACHE.move_to_end(cache_key)
        logger.info(f"[recommend] 会话#{conv_id} 命中缓存（msg_count={msg_count}）")
        return list(cached)

    # 按 id 倒序而不是 created_at：同一秒内插入的 user/assistant 消息 created_at 相同，
    # 排序不稳定会把助手回答排到用户问题前面，追问就基于错乱上下文生成；
    # 与 build_messages 读取历史的口径保持一致
    history = (
        db.query(Message)
        .filter(Message.conversation_id == conv_id)
        .order_by(Message.id.desc())
        .limit(4)
        .all()
    )
    history.reverse()

    context = "\n".join([f"{m.role}: {m.content[:200]}" for m in history])

    messages = [
        {
            "role": "system",
            "content": settings.get_prompt("recommend"),
        },
        {"role": "user", "content": f"最近对话:\n{context}\n\n请生成 3 个与岗位相关的追问:"},
    ]

    try:
        response = call_llm(messages)
        questions = [q.strip() for q in response.strip().split("\n") if q.strip()]
        cleaned = []
        for q in questions:
            if len(q) > 80:
                continue
            # 去掉编号开头 "1. " "1、" "- " 等
            q = re.sub(r"^\s*[\d]+[\.、\)]\s*", "", q)
            q = re.sub(r"^\s*[-*]\s+", "", q)
            q = q.strip()
            if q:
                cleaned.append(q)
        result = cleaned[:3]
        if result:
            _remember_recommendations(cache_key, result)
        return result
    except Exception as e:
        # 失败结果不缓存：下一次可能就成功了，把兜底文案缓存住会让用户一直看到它
        logger.warning(f"生成推荐问题失败: {e}")
        return ["还有哪些热门技能？", "薪资最高的城市是哪个？", "哪个平台的岗位最多？"]


def get_available_models() -> list:
    """返回可用模型列表"""
    return [dict(m) for m in settings.AVAILABLE_MODELS]


def pick_effective_model(conv: Conversation, req_model: str | None, image_id: int | None) -> str:
    """对外暴露：根据会话 + 请求参数 + 是否有图片决定实际模型"""
    return _resolve_model(conv.model_name if conv else settings.DEFAULT_MODEL, req_model, bool(image_id))
