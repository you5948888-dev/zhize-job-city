# -*- coding: utf-8 -*-
"""
智能问答接口 - RAG + LLM 流式输出 + 图片/多模态 + 模型切换 + 推荐问题
"""
import asyncio
import json
import threading
import time
from datetime import datetime
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from core.config import settings
from core.deps import get_db, get_current_user
from core.exceptions import (
    AppException,
    BadRequestException,
    ExceptionFactory,
    NotFoundException,
)
from core.logger import get_logger
from models.user import User
from models.conversation import Conversation, Message
from schemas.conversation import (
    ConversationCreate, ConversationUpdate, ConversationResponse,
    MessageResponse, ChatRequest, RecommendResponse,
)
from services import chat_service, log_service
from services.llm.concurrency import llm_slot
from services.rag.rag_service import sync_jobs_to_chroma, get_chroma_stats

router = APIRouter(prefix="/api/chat", tags=["智能问答"])
logger = get_logger("chat_route")


# ==================== 模型列表 ====================

@router.get("/models")
def list_models(user: User = Depends(get_current_user)):
    """获取可用模型列表（含是否支持视觉）"""
    return {"models": chat_service.get_available_models()}


# ==================== v2.0 Agent 工具列表 ====================

@router.get("/agent/tools")
def list_agent_tools(user: User = Depends(get_current_user)):
    """获取 Agent 可用工具列表（v2.0）"""
    if not settings.AGENT_ENABLED:
        return {"enabled": False, "tools": []}
    from services.agent_service import TOOLS
    return {
        "enabled": True,
        "max_iterations": settings.AGENT_MAX_ITERATIONS,
        "tools": [
            {
                "name": name,
                "description": t["description"],
                "parameters": t["parameters"],
            }
            for name, t in TOOLS.items()
        ],
    }


# ==================== v2.0 RAG 增强配置 ====================

@router.get("/rag/enhancements")
def rag_enhancements_status(user: User = Depends(get_current_user)):
    """获取 RAG 增强策略状态（多轮上下文 / HyDE）"""
    return {
        "multi_turn_history": settings.RAG_MULTI_TURN_HISTORY,
        "hyde_enabled": settings.RAG_HYDE_ENABLED,
        "agent_enabled": settings.AGENT_ENABLED,
        "agent_max_iterations": settings.AGENT_MAX_ITERATIONS,
    }


# ==================== 会话管理 ====================

@router.post("/conversations")
def create_conversation(
    req: ConversationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    request: Request = None,
):
    """创建问答会话"""
    # 不传模型时用 settings.DEFAULT_MODEL（按凭证就绪情况动态选择），
    # 不能信赖 schema/ORM 里写死的 "mimo-v2.5" —— 那个名字在没配 MiMo key 的
    # 环境下一发消息就是 401，且与 /chat/models 里置顶的可用模型对不上
    model_name = req.model_name or settings.DEFAULT_MODEL

    # 校验 model_name 合法
    valid_names = {m["name"] for m in chat_service.get_available_models()}
    if model_name not in valid_names:
        raise BadRequestException(f"不支持的模型: {model_name}")

    conv = Conversation(
        user_id=user.id,
        title=req.title,
        model_name=model_name,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)

    # 关键操作日志
    try:
        log_service.add_log(
            db, "create_conv",
            user_id=user.id, username=user.username,
            message=f"创建会话#{conv.id}: {conv.title}",
            request_method="POST", request_path="/api/chat/conversations",
            ip_address=request.client.host if request and request.client else None,
            status_code=200,
        )
    except Exception:
        logger.debug("create_conversation 处忽略异常", exc_info=True)

    return {
        "id": conv.id,
        "title": conv.title,
        "model_name": conv.model_name,
        "created_at": str(conv.created_at),
        "updated_at": str(conv.updated_at),
    }


@router.get("/conversations")
def list_conversations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """会话列表"""
    convs = (
        db.query(Conversation)
        .filter(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": c.id,
            "title": c.title,
            "model_name": c.model_name,
            "created_at": str(c.created_at),
            "updated_at": str(c.updated_at),
        }
        for c in convs
    ]


@router.delete("/conversations/{conv_id}")
def delete_conversation(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    request: Request = None,
):
    """删除会话"""
    conv = db.query(Conversation).filter(
        Conversation.id == conv_id,
        Conversation.user_id == user.id,
    ).first()
    if not conv:
        raise NotFoundException("会话不存在")
    title = conv.title
    db.delete(conv)
    db.commit()
    # 清掉推荐问题缓存：conv_id 会被自增复用，不清的话新会话可能拿到旧会话的追问
    chat_service.clear_recommendation_cache(conv_id)

    try:
        log_service.add_log(
            db, "delete_conv",
            user_id=user.id, username=user.username,
            message=f"删除会话#{conv_id}: {title}",
            request_method="DELETE", request_path=f"/api/chat/conversations/{conv_id}",
            ip_address=request.client.host if request and request.client else None,
            status_code=200,
        )
    except Exception:
        logger.debug("delete_conversation 处忽略异常", exc_info=True)
    return {"message": "已删除"}


@router.patch("/conversations/{conv_id}")
def update_conversation(
    conv_id: int,
    req: ConversationUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """更新会话（标题/模型名）"""
    conv = db.query(Conversation).filter(
        Conversation.id == conv_id,
        Conversation.user_id == user.id,
    ).first()
    if not conv:
        raise NotFoundException("会话不存在")

    updated = []
    if req.title is not None:
        conv.title = req.title[:200]
        updated.append("title")
    if req.model_name is not None:
        # 校验模型在可选列表中
        valid_names = [m["name"] for m in settings.AVAILABLE_MODELS]
        if req.model_name not in valid_names:
            raise BadRequestException(f"不支持的模型: {req.model_name}")
        conv.model_name = req.model_name
        updated.append("model_name")

    db.commit()
    db.refresh(conv)
    return {
        "id": conv.id,
        "title": conv.title,
        "model_name": conv.model_name,
        "updated_fields": updated,
    }


# ==================== 消息 ====================

@router.get("/conversations/{conv_id}/messages")
def list_messages(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取会话消息列表（含图片信息和模型名）"""
    conv = db.query(Conversation).filter(
        Conversation.id == conv_id,
        Conversation.user_id == user.id,
    ).first()
    if not conv:
        raise NotFoundException("会话不存在")

    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conv_id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "image_id": m.image_id,
            "image_url": m.image_url,
            "model_name": m.model_name,
            # 带上当轮引用的岗位，历史消息才能还原"参考岗位"卡片
            "sources": chat_service.load_sources(m.sources),
            "created_at": str(m.created_at),
        }
        for m in messages
    ]


# ==================== 流式收尾的落库辅助 ====================


def _persist_reply(
    conv_id: int,
    content: str,
    model_name: str,
    sources_json,
    uid: int,
    uname: str,
    prompt_len: int,
    completion_len: int,
    start_ts,
    agent_mode: bool,
    request,
    note: str = "",
) -> None:
    """
    落库：AI 回复 + TokenUsage + 操作日志。

    刻意新建独立 Session —— SSE 生成器现在跑在**事件循环**上，
    而请求级 session 属于线程池里的另一个线程，SQLAlchemy Session 不允许跨线程共享。
    """
    from database.session import SessionLocal
    from models.token_usage import TokenUsage

    db2 = SessionLocal()
    try:
        ai_msg = Message(
            conversation_id=conv_id,
            role="assistant",
            content=content,
            model_name=model_name,
            sources=sources_json,
        )
        db2.add(ai_msg)
        conv = db2.query(Conversation).filter(Conversation.id == conv_id).first()
        if conv:
            conv.updated_at = datetime.now()
        db2.commit()
        ai_msg_id = ai_msg.id

        dur = int((datetime.now() - start_ts).total_seconds() * 1000)

        try:
            log_service.add_log(
                db2, "chat",
                user_id=uid, username=uname,
                message=note or f"会话#{conv_id} 调用模型 {model_name} (agent={agent_mode})",
                request_method="POST",
                request_path=f"/api/chat/conversations/{conv_id}/messages",
                request_params={
                    "content_len": prompt_len,
                    "model": model_name,
                    "agent_mode": agent_mode,
                },
                status_code=200,
                duration_ms=dur,
                ip_address=request.client.host if request and request.client else None,
            )
        except Exception:
            logger.debug("_persist_reply 处忽略异常", exc_info=True)

        # 粗略估算：中文约 1.5 字符/token
        try:
            p_tok = max(1, int(prompt_len / 1.5))
            c_tok = max(1, int(completion_len / 1.5))
            db2.add(TokenUsage(
                user_id=uid,
                conversation_id=conv_id,
                message_id=ai_msg_id,
                platform=settings.get_model_by_name(model_name)[0],
                model_name=model_name,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                total_tokens=p_tok + c_tok,
                duration_ms=dur,
                call_type="agent" if agent_mode else "chat",
            ))
            db2.commit()
        except Exception as tu_e:
            logger.warning(f"写入 TokenUsage 失败（不影响主流程）: {tu_e}")
    finally:
        db2.close()


@router.get("/usage/summary")
def get_usage_summary(
    days: int = Query(30, ge=1, le=365, description="统计窗口（天）"),
    scope: str = Query("self", pattern="^(self|all)$", description="self=仅本人，all=全站（仅管理员）"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Token 用量汇总：总量 + 按模型 + 按天 + 按调用类型。

    普通用户只能看自己（`scope=self` 恒成立）；`scope=all` 仅管理员可用，
    越权时返回 403 而不是静默降级为 self —— 静默降级会让管理员以为看到了全站。

    不返回金额：`estimated_cost` 字段从未赋值，且单价表需要运维配置。
    只给 token 数并附 `token_note` 说明是估算口径。
    """
    from services.usage_service import usage_summary

    if scope == "all" and current_user.role != "admin":
        raise ExceptionFactory.forbidden("仅管理员可查看全站用量")

    user_id = None if scope == "all" else current_user.id
    return usage_summary(db, user_id=user_id, days=days)


async def _stream_agent(
    user_message: str,
    history: list,
    model_name: str,
    collected_jobs: list,
    usage: dict = None,
):
    """
    把同步的 Agent 生成器桥接成异步流。

    为什么用「专用线程 + 队列」而不是 `asyncio.to_thread`：
      Agent 内部要连续访问同一个 DB Session（Session 非线程安全），
      必须让整段流程固定在一个线程里跑；同时又要保持逐 token 流式输出。
      用 `loop.call_soon_threadsafe` 把 token 推回事件循环即可两者兼得。
    """
    from database.session import SessionLocal

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    seen: set = set()

    def _collect(hit_jobs):
        for j in hit_jobs:
            jid = j.get("id") if isinstance(j, dict) else getattr(j, "id", None)
            if jid is None or jid in seen:
                continue
            seen.add(jid)
            collected_jobs.append(j)

    def _worker():
        db2 = SessionLocal()
        try:
            from services.agent_service import agent_chat_stream

            for token in agent_chat_stream(
                db2, user_message, history, model_name=model_name,
                on_jobs=_collect, usage=usage,
            ):
                loop.call_soon_threadsafe(queue.put_nowait, ("token", token))
            loop.call_soon_threadsafe(queue.put_nowait, ("end", None))
        except Exception as e:  # noqa: BLE001
            loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
        finally:
            db2.close()

    threading.Thread(target=_worker, daemon=True, name="agent-stream").start()

    while True:
        kind, payload = await queue.get()
        if kind == "token":
            yield payload
        elif kind == "end":
            return
        else:
            raise RuntimeError(payload)


# ==================== 发送消息（RAG + LLM 流式 + 支持图片 + 指定模型） ====================

@router.post("/conversations/{conv_id}/messages")
def send_message(
    conv_id: int,
    req: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    request: Request = None,
):
    """发送消息并获取 AI 回复（SSE 流式）
    - content: 文本内容（可选，有图片时可以为空）
    - image_id: 可选，附带图片ID（来自上传接口）
    - model_name: 可选，本次调用指定模型名（覆盖会话默认；有图片时强制视觉模型）
    """
    conv = db.query(Conversation).filter(
        Conversation.id == conv_id,
        Conversation.user_id == user.id,
    ).first()
    if not conv:
        raise NotFoundException("会话不存在")

    # 校验图片
    img_record = None
    if req.image_id:
        img_record = chat_service.resolve_image_from_db(db, user.id, req.image_id)
        if not img_record:
            raise BadRequestException("图片不存在或不属于当前用户")

    # 文本或图片至少一个
    if not req.content.strip() and not img_record:
        raise BadRequestException("文本与图片不能同时为空")

    # 决定实际模型
    effective_model = chat_service.pick_effective_model(conv, req.model_name, req.image_id)
    has_image = img_record is not None

    # 保存用户消息（含 image_id/image_url）
    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        content=req.content,
        image_id=(img_record.id if img_record else None),
        image_url=(img_record.file_url if img_record else None),
    )
    db.add(user_msg)
    conv.updated_at = datetime.now()
    db.commit()
    # 立刻取标量：generate() 执行时 user_msg 可能已与 Session 解绑
    user_msg_id = user_msg.id

    start_ts = datetime.now()
    # 提前取出标量：generate() 是在响应真正开始后才被迭代的，
    # 那时 user 可能已与 Session 解绑，再访问 user.id 会抛
    # DetachedInstanceError —— TokenUsage 一直写不进去正是这个原因
    uid = user.id
    uname = user.username

    # ---- 预构建：仍在线程池线程内执行，可安全使用请求级 Session ----
    # 这些操作含数据库查询与向量检索（几十~几百毫秒），放进异步生成器会阻塞事件循环；
    # 放在这里则随路由一起跑在线程池，天然安全。
    is_valid, reject_reason = chat_service.check_question_scope(
        req.content, has_image=has_image
    )
    use_agent = bool(req.agent_mode and settings.AGENT_ENABLED and not has_image)

    messages = None
    preset_jobs: list = []
    history_for_agent: list = []

    # 检索 + 上下文构建计时。此前整条问答链路只有中间件一个「总耗时」，
    # 12.4s 的请求分不清是向量检索慢还是模型慢，优化全靠猜
    prep_started = time.monotonic()

    if is_valid and use_agent:
        # 排除本轮已落库的用户消息，避免被当成历史再传一遍；用 id 排序保证稳定
        history_msgs = (
            db.query(Message)
            .filter(Message.conversation_id == conv_id, Message.id != user_msg_id)
            .order_by(Message.id.desc())
            .limit(6)
            .all()
        )
        history_msgs.reverse()
        history_for_agent = [
            {"role": m.role, "content": m.content}
            for m in history_msgs
            if m.role in ("user", "assistant") and m.content
        ]
    elif is_valid:
        messages, _, _, preset_jobs = chat_service.build_messages(
            db, conv_id, req.content, image_id=req.image_id, target_model=effective_model,
            exclude_message_id=user_msg_id,
        )

    if is_valid:
        logger.info(
            f"[chat] 会话#{conv_id} 检索+上下文 {time.monotonic() - prep_started:.2f}s，"
            f"命中 {len(preset_jobs)} 条岗位（model={effective_model}, agent={use_agent}）"
        )

    async def generate():
        """
        SSE 流式生成（事件分类协议，**异步版**）。

        异步的意义：LLM 吐 token 的几十秒里不再占用线程池线程。
        此前这里用同步生成器，一个用户聊天就锁死一个线程（池子上限 40）。
        """
        full_response: list = []
        rag_jobs = list(preset_jobs)
        # Agent 模式下工具判定调用的用量回填（RAG 模式保持为空）
        agent_usage: dict = {}
        # 首字延迟（TTFT）与流式总耗时：用户感知的"慢"几乎全是这两段
        stream_started = time.monotonic()
        first_token_at: float | None = None

        try:
            # 拒识：不进入流式对话，直接回一句并落库
            if not is_valid:
                yield chat_service.sse_token(reject_reason)
                await asyncio.to_thread(
                    _persist_reply,
                    conv_id, reject_reason, effective_model, None,
                    uid, uname, len(req.content), len(reject_reason),
                    # 拒识没走任何模型分支，记 False 而不是请求里的 agent_mode
                    start_ts, False, request,
                    "拒识：问题超出岗位分析范围",
                )
                yield chat_service.sse_event("done", {"model": effective_model})
                return

            # v2.0: Agent 模式分支（Function Calling 调用工具）
            if use_agent:
                yield chat_service.sse_event("agent_start", {"model": effective_model})

                # Agent 内部是同步调用且连续使用同一 Session（Session 非线程安全），
                # 因此整段固定在一个专用线程里跑，再用队列把 token 推回事件循环：
                # 既保持逐 token 流式，又不把请求级 Session 跨线程使用
                agent_jobs: list = []
                # 工具判定的非流式调用也要计入用量，否则 agent 模式的 token 统计
                # 只算最后一段流式输出，成本被严重低估
                #
                # 并发闸门：Agent 不走 call_llm_stream_async，它内部是 2~N 次模型调用
                # （每轮工具判定 + 收尾流式），不在这里预约就等于完全不限流。
                # 语义按「一次用户请求占一个槽」整段持有。
                # 必须在**事件循环里**持有：Agent 线程里 acquire asyncio.Semaphore 会炸，
                # concurrency.py 的 get_running_loop() 在线程里也拿不到循环。
                async with llm_slot():
                    async for token in _stream_agent(
                        req.content, history_for_agent, effective_model, agent_jobs, agent_usage
                    ):
                        full_response.append(token)
                        if first_token_at is None:
                            first_token_at = time.monotonic()
                        yield chat_service.sse_token(token)

                if agent_jobs:
                    # 与落库共用同一批数据，保证「实时卡片」与「历史回放」完全一致
                    rag_jobs = agent_jobs[:10]
                    yield chat_service.sse_rag_context(rag_jobs)
            else:
                # 常规 RAG 模式：messages 与 sources 已在路由体内构建（同源，且只检索一次）
                if rag_jobs:
                    yield chat_service.sse_rag_context(rag_jobs)

                # 异步流式调用：等待 token 的几十秒里不占用线程池线程
                async for token in chat_service.call_llm_stream_async(
                    messages, model_name=effective_model
                ):
                    full_response.append(token)
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    yield chat_service.sse_token(token)

            # 落库（AI 回复 + TokenUsage + 操作日志）：
            # 统一走 _persist_reply，它内部新建独立 Session。
            # 生成器现在跑在事件循环上，请求级 Session 属于线程池里的另一个线程，不能跨线程用。
            ai_content = chat_service.validate_response("".join(full_response), req.content)
            await asyncio.to_thread(
                _persist_reply,
                conv_id, ai_content, effective_model,
                chat_service.dump_sources(rag_jobs),
                uid, uname,
                # Agent 模式的工具判定调用是「同一批上下文反复重发」，字符数要累加，
                # 否则 TokenUsage 里只有最后一段流式输出，账单和实际差好几倍
                len(req.content) + agent_usage.get("prompt_chars", 0),
                len(ai_content) + agent_usage.get("completion_chars", 0),
                # 记实际走的分支，不是请求参数：AGENT_ENABLED=false 时请求仍带 agent_mode，
                # 记 req.agent_mode 会让日志显示「走了 agent」而实际是 RAG
                start_ts, use_agent, request,
            )

            elapsed = time.monotonic() - stream_started
            ttft = (first_token_at - stream_started) if first_token_at else -1.0
            logger.info(
                f"[chat] 会话#{conv_id} 完成：首字 {ttft:.2f}s，流式 {elapsed:.2f}s，"
                f"输出 {len(ai_content)} 字（model={effective_model}, agent={use_agent}）"
            )

            yield chat_service.sse_event("done", {"model": effective_model})

        except Exception as e:
            # 不把内部异常细节回传前端
            logger.error(f"流式失败: {e}", exc_info=True)
            # 业务异常（限流排队超时 / 配置缺失）的 message 本来就是写给用户看的：
            # 一律压成「AI 回复失败」会让 429 看起来像模型挂了，用户只会重试更猛
            text = (
                e.message if isinstance(e, AppException)
                else "AI 回复失败，请稍后重试"
            )
            yield chat_service.sse_event("error", {"error": text})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ==================== 推荐问题 ====================

@router.get("/conversations/{conv_id}/recommend", response_model=RecommendResponse)
def get_recommendations(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取推荐问题
    - 空会话：6 个预设通用问题
    - 有历史：AI 生成 3 个追问
    """
    conv = db.query(Conversation).filter(
        Conversation.id == conv_id,
        Conversation.user_id == user.id,
    ).first()
    if not conv:
        raise NotFoundException("会话不存在")

    questions = chat_service.get_recommendations(db, conv_id)
    return RecommendResponse(questions=questions)


# ==================== RAG 管理 ====================

@router.post("/rag/sync")
def sync_rag(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    request: Request = None,
):
    """同步 MySQL 岗位数据到 ChromaDB（仅管理员）"""
    from core.exceptions import PermissionException
    if user.role != "admin":
        raise PermissionException("需要管理员权限")

    count = sync_jobs_to_chroma(db)
    try:
        log_service.add_log(
            db, "rag_sync",
            user_id=user.id, username=user.username,
            message=f"同步 {count} 条岗位到向量库",
            request_method="POST", request_path="/api/chat/rag/sync",
            status_code=200,
            ip_address=request.client.host if request and request.client else None,
        )
    except Exception:
        logger.debug("sync_rag 处忽略异常", exc_info=True)
    return {"message": f"同步完成，共 {count} 条岗位数据写入向量库"}


@router.get("/rag/stats")
def rag_stats(user: User = Depends(get_current_user)):
    """查看 RAG 向量库状态"""
    return get_chroma_stats()
