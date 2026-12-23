# -*- coding: utf-8 -*-
"""智能问答页守卫（第 57 轮，gap-list #86/#87）。"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _chat_src() -> str:
    return (FRONTEND / "views" / "Chat.vue").read_text(encoding="utf-8")


def test_chat_load_and_rag_failures_do_not_look_empty():
    """A3/B3/F2（gap-list #86）：加载/检测失败给出可见原因与重试，不伪装空会话/空库。"""
    src = _chat_src()
    tpl = src.split("</script>")[0]

    for name in ("conversationsError", "messagesError", "ragError", "modelsError"):
        assert f"const {name} = ref('')" in src, f"缺少 {name}"

    err_fn = src.split("function errorText(error)")[1].split("const conversations")[0]
    assert "ECONNABORTED" in err_fn and "请求超时，请稍后重试" in err_fn
    assert "details.window_seconds" in err_fn

    models_fn = src.split("async function loadModels()")[1].split("function modelLabel")[0]
    assert "api.get('/chat/models', { silent: true })" in models_fn
    assert "模型列表加载失败：" in models_fn

    conv_fn = src.split("async function loadConversations()")[1].split("function openCreateDialog")[0]
    assert "api.get('/chat/conversations', { silent: true })" in conv_fn
    assert "会话列表加载失败：" in conv_fn

    select_fn = src.split("async function selectConv(convId)")[1].split("async function deleteConv")[0]
    assert "messagesLoading.value = true" in select_fn
    assert "messagesLoading.value = false" in select_fn
    assert "api.get(`/chat/conversations/${convId}/messages`, { silent: true })" in select_fn
    assert "消息加载失败：" in select_fn

    rag_fn = src.split("async function checkRagStatus()")[1].split("async function syncRag()")[0]
    assert "api.get('/chat/rag/stats', { silent: true })" in rag_fn
    assert "向量库状态检测失败：" in rag_fn
    assert "ragError.value = ''" in rag_fn

    sync_fn = src.split("async function syncRag()")[1].split("function scrollToBottom")[0]
    assert "if (ragSyncing.value) return" in sync_fn
    assert "{ silent: true }" in sync_fn
    assert "向量库同步失败：" in sync_fn

    assert 'v-if="ragError"' in tpl, "检测失败仍会显示「向量库为空」引导同步"
    assert 'v-else-if="messagesError"' in tpl, "消息加载失败会落到欢迎页"
    assert 'v-else-if="messages.length === 0"' in tpl
    assert tpl.index('v-else-if="messagesError"') < tpl.index('v-else-if="messages.length === 0"'), (
        "错误分支必须排在空会话欢迎页之前"
    )
    assert "重试加载" in tpl and "重试检测向量库" in tpl
    assert 'v-if="conversationsError"' in tpl and 'v-if="modelsError"' in tpl
    assert "暂无会话，点击上方创建" in tpl


def test_chat_send_aborts_on_image_failure_and_guards_actions():
    """A1/A2/A3/C1/F1（gap-list #87）：写操作防重、图片上传失败不丢图继续发送。"""
    src = _chat_src()
    tpl = src.split("</script>")[0]

    assert "const deletingConvId = ref(null)" in src
    assert "const uploadingImage = ref(false)" in src

    create_fn = src.split("async function createConv()")[1].split("async function onModelChange")[0]
    assert "if (creating.value) return" in create_fn
    assert "silent: true" in create_fn
    assert "创建会话失败：" in create_fn

    delete_fn = src.split("async function deleteConv(conv)")[1].split("// ============== 图片上传")[0]
    assert "if (deletingConvId.value) return" in delete_fn
    assert delete_fn.index("deletingConvId.value = conv.id") < delete_fn.index("ElMessageBox.confirm")
    assert "消息记录也会一并删除" in delete_fn
    assert "silent: true" in delete_fn
    assert "删除会话失败：" in delete_fn
    assert "deletingConvId.value = null" in delete_fn

    upload_fn = src.split("async function uploadPendingImage()")[1].split("// ============== 发送消息")[0]
    assert "silent: true" in upload_fn
    assert "catch" not in upload_fn, "uploadPendingImage 吞掉错误后返回 null，发送端无法中止"
    assert "throw new Error" in upload_fn

    send_fn = src.split("async function sendMessage(text)")[1].split("// 点击来源卡片")[0]
    assert "if (streaming.value || uploadingImage.value) return" in send_fn
    assert "uploadingImage.value = true" in send_fn
    assert "图片上传失败：" in send_fn and "errorText(e)" in send_fn
    assert send_fn.index("图片上传失败：") < send_fn.index("messages.value.push({"), (
        "图片上传失败后仍继续推入用户消息并发送"
    )

    assert ':loading="deletingConvId === conv.id"' in tpl
    assert ':disabled="!!deletingConvId"' in tpl
    assert '@click.stop="deleteConv(conv)"' in tpl
    assert ':disabled="streaming || uploadingImage"' in tpl


def test_chat_sse_buffers_lines_and_handles_401():
    """#88/#89：SSE 必须按行缓冲解码，401 要清登录态回登录页。"""
    src = _chat_src()
    send_fn = src.split("async function sendMessage(text)")[1].split("// 点击来源卡片")[0]

    assert "import { clearAuth, getToken } from '../utils/auth.js'" in src
    assert "const chunk = decoder.decode(value)" not in send_fn, (
        "仍按 chunk 直接解码：跨 chunk 的 JSON 行与中文多字节会被截断"
    )
    assert "chunk.split('\\n')" not in send_fn, "仍按 chunk 直接切行"
    assert "let buffer = ''" in send_fn
    assert "buffer += decoder.decode(value, { stream: true })" in send_fn, (
        "decode 未传 { stream: true }，多字节字符跨 chunk 会变成替换符"
    )
    assert "buffer = lines.pop() || ''" in send_fn, "未保留不完整行到下一次 chunk"
    assert "for (const line of lines) handleSseLine(line)" in send_fn
    assert "buffer += decoder.decode()" in send_fn, "流结束未 flush 解码器并处理末尾事件"
    assert "handleSseLine" in send_fn and "JSON.parse(line.slice(6))" in send_fn
    assert "sources: ragSources.value.slice()" in send_fn, "done 分支仍须挂 sources"

    not_ok = send_fn.split("if (!response.ok)")[1].split("const reader")[0]
    assert "response.status === 401" in not_ok, "SSE 401 未单独处理"
    assert "clearAuth()" in not_ok, "SSE 401 未清理登录态"
    assert "window.location.href = '/login'" in not_ok, "SSE 401 未跳转登录页"
    assert "typeof errData.detail === 'string'" in not_ok, "未兼容 FastAPI 字符串 detail"
    assert not_ok.index("response.status === 401") < not_ok.index("ElMessage.error(errMsg)"), (
        "401 分支必须先于普通错误弹窗"
    )


def test_chat_sse_429_includes_rate_limit_window():
    """A3/F1（#103）：对话 SSE 命中限流 429 要带上限与等待窗宽，不能只弹裸 message。"""
    src = _chat_src()
    send_fn = src.split("async function sendMessage(text)")[1].split("// 点击来源卡片")[0]
    not_ok = send_fn.split("if (!response.ok)")[1].split("const reader")[0]

    assert "errData.details" in not_ok
    assert "response.status === 429" in not_ok
    assert "details.window_seconds" in not_ok
    assert "上限 ${details.limit} 次 / ${details.window_seconds} 秒" in not_ok


def test_chat_send_failure_resets_agent_state_and_uses_readable_reason():
    """A3/B3/F1（#104）：发送异常要复位 agentRunning，网络失败给可读原因而非 Failed to fetch。"""
    src = _chat_src()
    tpl = src.split("</script>")[0]
    send_fn = src.split("async function sendMessage(text)")[1].split("// 点击来源卡片")[0]

    assert "ElMessage.error('发送失败: ' + e.message)" not in send_fn
    catch_tail = send_fn.split("} catch (e) {")[-1]
    assert "e?.name === 'TypeError'" in catch_tail
    assert "请检查网络后重试" in catch_tail
    assert "ElMessage.error('发送失败：' + reason)" in catch_tail
    assert "agentRunning.value = false" in catch_tail, "发送异常后 Agent 状态残留，下一轮会误显工具调用中"

    select_fn = src.split("async function selectConv(convId)")[1].split("async function deleteConv")[0]
    abort_block = select_fn.split("if (abortController) {")[1].split("}")[0]
    assert "agentRunning.value = false" in abort_block, "切换会话中止流时未复位 agentRunning"
    assert "Agent 正在调用工具获取岗位数据" in tpl


def test_chat_select_conv_discards_stale_messages_and_loading():
    """C1/C2（gap-list #109）：快速切换会话时，先发后至的消息响应不得覆盖当前会话。"""
    src = _chat_src()

    assert "let selectSeq = 0" in src
    select_fn = src.split("async function selectConv(convId)")[1].split("async function deleteConv")[0]
    assert "const seq = ++selectSeq" in select_fn
    assert "if (seq !== selectSeq) return" in select_fn, "缺少过期响应丢弃"
    assert select_fn.count("if (seq !== selectSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert select_fn.index("if (seq !== selectSeq) return") < select_fn.index("messages.value = data"), (
        "过期响应会覆盖当前会话的消息"
    )
    assert select_fn.index("if (seq !== selectSeq) return") < select_fn.index("消息加载失败："), (
        "过期请求失败会污染当前会话的错误态"
    )
    assert "if (seq === selectSeq) messagesLoading.value = false" in select_fn, (
        "旧请求的 finally 会提前结束新会话的加载态"
    )


def test_chat_delete_current_conv_invalidates_inflight():
    """C1/C2（gap-list #110）：删除当前会话要中止在途流式回复与消息加载，不能回写已删会话。"""
    src = _chat_src()

    delete_fn = src.split("async function deleteConv(conv)")[1].split("// ============== 图片上传")[0]
    assert "selectSeq += 1" in delete_fn, "删除当前会话未使在途消息加载失效"
    assert "messagesLoading.value = false" in delete_fn
    assert "abortController.abort()" in delete_fn, "删除当前会话未中止在途 SSE 流"
    assert "abortController = null" in delete_fn
    assert "streaming.value = false" in delete_fn
    assert "agentRunning.value = false" in delete_fn
    assert "recommendations.value = []" in delete_fn
    assert delete_fn.index("selectSeq += 1") < delete_fn.index("currentConvId.value = null"), (
        "失效标记要在清空当前会话之前置位"
    )
    assert delete_fn.index("abortController.abort()") < delete_fn.index("await loadConversations()"), (
        "中止流必须发生在刷新列表（可能自动选中下一个会话）之前"
    )


def test_chat_recommendations_are_silent_and_ignore_stale():
    """A3/G1（gap-list #111）：推荐问题加载失败不弹全局 toast，过期响应不串台。"""
    src = _chat_src()

    rec_fn = src.split("async function loadRecommendations()")[1].split("async function checkRagStatus")[0]
    assert "const convId = currentConvId.value" in rec_fn
    assert "api.get(`/chat/conversations/${convId}/recommend`, { silent: true })" in rec_fn, (
        "推荐问题请求非 silent：失败时全局拦截器会弹出与页面无关的 toast"
    )
    assert "if (currentConvId.value !== convId) return" in rec_fn, "缺少会话切换后的过期响应校验"
    assert rec_fn.index("if (currentConvId.value !== convId) return") < rec_fn.index(
        "recommendations.value = data.questions"
    ), "旧会话推荐问题会写到新会话下"
    assert "api.get(`/chat/conversations/${currentConvId.value}/recommend`)" not in src


def test_chat_send_discards_stale_conversation_and_keeps_controller():
    """C1/A1（#133）：图片上传期间切换会话不得把草稿发到新会话；旧流收尾不清新流控制器；离页中止 SSE。"""
    src = _chat_src()
    send_fn = src.split("async function sendMessage(text)")[1].split("// 点击来源卡片")[0]

    assert "const convId = currentConvId.value" in send_fn
    assert "if (currentConvId.value !== convId) return" in send_fn, "上传期间切会话后仍把旧草稿发到新会话"
    assert send_fn.index("await uploadPendingImage()") < send_fn.index("if (currentConvId.value !== convId) return"), (
        "会话一致性校验必须在图片上传完成后"
    )
    assert "const controller = new AbortController()" in send_fn
    assert "abortController = controller" in send_fn
    assert "signal: controller.signal" in send_fn
    assert "if (abortController === controller) abortController = null" in send_fn, (
        "旧流 finally 无条件清空 abortController，会清掉新流的控制器"
    )
    assert "fetch(`/api/chat/conversations/${convId}/messages`" in send_fn

    lifecycle = src.split("onUnmounted(() => {")[1].split("// 会话切换时同步 model 选择")[0]
    assert "abortController.abort()" in lifecycle, "离开页面未中止在途 SSE 流"

    upload_fn = src.split("async function uploadPendingImage()")[1].split("// ============== 发送消息")[0]
    assert "const pending = pendingImage.value" in upload_fn
    assert "pendingImage.value.id = data.id" not in upload_fn, "上传期间清空 pendingImage 后对 null 赋值会抛错"


def test_chat_model_change_stale_guard_and_rollback():
    """A1/A3/G1（#134）：模型切换响应只写回原会话，连续切换只认最后一次，失败回滚下拉。"""
    src = _chat_src()
    assert "let modelChangeSeq = 0" in src

    fn = src.split("async function onModelChange(val)")[1].split("async function selectConv")[0]
    assert "const convId = currentConvId.value" in fn
    assert "const conv = conversations.value.find((x) => x.id === convId)" in fn
    assert "const prev = conv?.model_name || ''" in fn
    assert "const seq = ++modelChangeSeq" in fn
    assert "api.patch(`/chat/conversations/${convId}`, { model_name: val }, { silent: true })" in fn
    assert fn.count("if (seq !== modelChangeSeq) return") >= 2, "成功与失败分支都要丢弃过期模型切换"
    assert fn.index("await api.patch") < fn.index("if (seq !== modelChangeSeq) return"), (
        "序号校验必须发生在请求返回之后"
    )
    assert "conversations.value.find((x) => x.id === currentConvId.value)" not in fn, (
        "响应写回时按当前会话查找，会把旧会话的模型名写到新会话上"
    )
    assert "if (currentConvId.value === convId && prev) currentModel.value = prev" in fn, (
        "保存失败后未回滚下拉选择"
    )


def test_chat_sync_error_is_separate_and_retryable():
    """A1/A3（#135）：向量库同步失败不覆盖检测错误、不重复 toast，提示条提供重试同步。"""
    src = _chat_src()
    tpl = src.split("</script>")[0]

    assert "const syncError = ref('')" in src
    sync_fn = src.split("async function syncRag()")[1].split("function scrollToBottom")[0]
    assert "ragError.value" not in sync_fn, "同步失败仍改写检测错误状态"
    assert "ElMessage.error" not in sync_fn, "同步失败同时弹 toast 与提示条重复"
    assert "syncError.value = ''" in sync_fn
    assert "syncError.value = `向量库同步失败：${errorText(e)}`" in sync_fn

    assert 'v-if="syncError"' in tpl
    assert "重试同步向量库" in tpl
    banner = tpl.split('v-if="syncError"')[1][:350]
    assert '@click="syncRag"' in banner and ':loading="ragSyncing"' in banner
