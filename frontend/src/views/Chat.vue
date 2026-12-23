<template>
  <div class="chat-page">
    <el-container class="chat-shell zz-tone tone-violet" style="height: calc(100vh - 120px)">
      <!-- 会话列表侧边栏 -->
      <el-aside width="260px" class="conv-aside">
        <div class="conv-header">
          <el-button type="primary" size="small" @click="openCreateDialog" :loading="creating">
            <el-icon><Plus /></el-icon> 新会话
          </el-button>
        </div>

        <!-- 新会话对话框：可选模型 -->
        <el-dialog v-model="createDialogVisible" title="创建新会话" width="380px">
          <el-form label-width="80px">
            <el-form-item label="会话标题">
              <el-input v-model="newConvTitle" placeholder="新会话" maxlength="60" show-word-limit />
            </el-form-item>
            <el-form-item label="选择模型">
              <el-select v-model="newConvModel" style="width: 100%">
                <el-option
                  v-for="m in availableModels"
                  :key="m.name"
                  :label="modelOptionLabel(m)"
                  :value="m.name"
                  :disabled="m.available === false"
                >
                  <div style="display:flex;flex-direction:column;line-height:1.4">
                    <div>{{ m.label }}<span v-if="m.supports_vision" style="color:var(--zz-signal);margin-left:4px">支持图片</span></div>
                    <div style="font-size:12px;color:var(--zz-txt-3)">{{ m.description }}</div>
                  </div>
                </el-option>
              </el-select>
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="createDialogVisible = false">取消</el-button>
            <el-button type="primary" @click="createConv" :loading="creating">确定</el-button>
          </template>
        </el-dialog>

        <div class="conv-list">
          <div
            v-for="conv in conversations"
            :key="conv.id"
            :class="['conv-item', { active: currentConvId === conv.id }]"
            @click="selectConv(conv.id)"
          >
            <div style="flex:1;min-width:0">
              <div class="conv-title" :title="conv.title">{{ conv.title }}</div>
              <div class="conv-meta">
                <el-tag size="small" type="info" effect="plain">{{ modelLabel(conv.model_name) }}</el-tag>
                <span class="conv-time">{{ formatDate(conv.updated_at) }}</span>
              </div>
            </div>
            <el-button
              text
              size="small"
              class="conv-delete"
              @click.stop="deleteConv(conv)"
              :loading="deletingConvId === conv.id"
              :disabled="!!deletingConvId"
              title="删除"
            >
              <el-icon><Delete /></el-icon>
            </el-button>
          </div>
          <!-- 模型列表加载失败要在侧栏可见，否则下拉为空看起来像「没有模型可用」 -->
          <div v-if="modelsError" class="conv-empty">
            <span>{{ modelsError }}</span>
            <el-button size="small" link type="primary" @click="loadModels">重试</el-button>
          </div>
          <div v-if="conversationsError" class="conv-empty">
            <span>{{ conversationsError }}</span>
            <el-button size="small" link type="primary" @click="loadConversations">重试</el-button>
          </div>
          <div v-else-if="conversations.length === 0" class="conv-empty">
            暂无会话，点击上方创建
          </div>
        </div>
      </el-aside>

      <!-- 聊天区 -->
      <el-container>
        <el-main class="chat-main">
          <!-- 会话顶部：会话标题 + 当前模型切换 + Agent 模式开关 -->
          <div v-if="currentConv" class="conv-top-bar">
            <div class="conv-top-title">
              <strong>{{ currentConv.title }}</strong>
            </div>
            <div class="conv-top-actions">
              <span style="color:var(--zz-txt-3);font-size:12px;margin-right:6px">当前模型</span>
              <el-select
                v-model="currentModel"
                size="small"
                style="width: 220px"
                @change="onModelChange"
              >
                <el-option
                  v-for="m in availableModels"
                  :key="m.name"
                  :label="modelOptionLabel(m)"
                  :value="m.name"
                  :disabled="m.available === false"
                />
              </el-select>
              <el-tooltip
                content="Agent 模式：LLM 通过 Function Calling 自主调用查岗位/统计/薪资接口（v2.0 新功能）"
                placement="bottom"
              >
                <el-switch
                  v-model="agentMode"
                  size="small"
                  inline-prompt
                  active-text="Agent"
                  inactive-text="RAG"
                  style="margin-left: 12px"
                />
              </el-tooltip>
            </div>
          </div>

          <!-- RAG 同步/检测失败放在各自独立的提示条，避免同步失败覆盖检测状态 -->
          <div v-if="ragError" class="rag-banner">
            <el-alert
              :title="ragError"
              type="warning"
              show-icon
              :closable="false"
            >
              <template #default>
                <el-button size="small" @click="checkRagStatus" :loading="ragStatus.loading">
                  重试检测向量库
                </el-button>
              </template>
            </el-alert>
          </div>
          <div v-if="syncError" class="rag-banner">
            <el-alert
              :title="syncError"
              type="error"
              show-icon
              :closable="false"
            >
              <template #default>
                <el-button size="small" @click="syncRag" :loading="ragSyncing">
                  重试同步向量库
                </el-button>
              </template>
            </el-alert>
          </div>
          <div v-else-if="ragStatus.count === 0 && !ragStatus.loading" class="rag-banner">
            <el-alert
              title="向量库为空，请先同步数据以启用智能问答"
              type="warning"
              show-icon
              :closable="false"
            >
              <template #default>
                <el-button size="small" type="primary" @click="syncRag" :loading="ragSyncing">
                  同步岗位数据到向量库
                </el-button>
              </template>
            </el-alert>
          </div>
          <div v-else-if="ragStatus.count > 0" class="rag-info">
            <el-tag type="success" size="small">向量库: {{ ragStatus.count }} 条岗位</el-tag>
          </div>

          <!-- 消息区 -->
          <div class="messages" ref="messagesRef">
            <!-- 消息加载失败不能落到欢迎页：看起来像「这个会话是空的」，实际是没加载到 -->
            <div v-if="messagesLoading" class="messages-status">
              <el-icon class="is-loading"><Loading /></el-icon>
              <span>正在加载会话消息…</span>
            </div>
            <div v-else-if="messagesError" class="messages-status">
              <el-alert :title="messagesError" type="error" show-icon :closable="false" />
              <el-button size="small" @click="selectConv(currentConvId)">重试加载</el-button>
            </div>
            <!-- 空会话：欢迎 + 6 个推荐问题 -->
            <div v-else-if="messages.length === 0" class="welcome">
              <span class="welcome-eyebrow">Ask the job library</span>
              <h3>把岗位库当成一个可以对话的数据库</h3>
              <p>每次回答都会标注引用了哪几个岗位，可回溯到原始招聘页。</p>
              <div class="example-questions">
                <el-button
                  v-for="q in welcomeQuestions"
                  :key="q"
                  text
                  class="example-q"
                  @click="sendMessage(q)"
                >{{ q }}</el-button>
              </div>
            </div>

            <div
              v-for="msg in messages"
              :key="msg.id"
              :class="['message', msg.role]"
            >
              <!-- 图片（用户附带的图片先显示） -->
              <div v-if="msg.image_url" class="msg-image-wrap" :class="msg.role">
                <el-image
                  :src="msg.image_url"
                  :preview-src-list="[msg.image_url]"
                  fit="contain"
                  style="max-width: 300px; max-height: 300px; border-radius: 8px"
                  preview-teleported
                />
              </div>
              <div class="msg-content" v-if="msg.content" v-html="renderMarkdown(msg.content)"></div>
              <!-- 该轮回答引用的岗位：来自后端落库的 sources，刷新/切会话后依然可回溯 -->
              <div v-if="msg.sources && msg.sources.length" class="rag-sources-card">
                <div class="rag-sources-title">
                  <el-icon><InfoFilled /></el-icon>
                  <span>参考了 {{ msg.sources.length }} 个岗位</span>
                </div>
                <div class="rag-sources-list">
                  <div
                    v-for="s in msg.sources"
                    :key="s.index"
                    class="rag-source-item"
                    :class="{ clickable: !!s.job_url }"
                    :title="s.job_url ? '点击打开原始招聘页' : '该岗位未提供原始链接'"
                    @click="openSource(s)"
                  >
                    <span class="src-idx">[{{ s.index }}]</span>
                    <span class="src-title">{{ s.job_title }}</span>
                    <span class="src-company">{{ s.company }}</span>
                    <el-tag size="small" effect="plain">{{ s.city }}</el-tag>
                    <el-tag size="small" type="warning" effect="plain">{{ s.salary }}</el-tag>
                  </div>
                </div>
              </div>
              <div class="msg-meta">
                <el-tag v-if="msg.model_name && msg.role === 'assistant'" size="small" type="info" effect="plain">
                  {{ modelLabel(msg.model_name) }}
                </el-tag>
                <span class="msg-time">{{ formatTime(msg.created_at) }}</span>
              </div>
            </div>

            <!-- 正在输入 -->
            <div v-if="streaming" class="message assistant">
              <!-- v2.0 Agent 工具调用中提示 -->
              <div v-if="agentRunning" class="agent-running-card">
                <el-icon class="is-loading"><Loading /></el-icon>
                <span>Agent 正在调用工具获取岗位数据...</span>
              </div>
              <!-- 首 token 之前（RAG 检索 + 模型思考，实测约 2~8 秒）不能只显示空白 -->
              <div v-else-if="!streamingContent" class="agent-running-card">
                <el-icon class="is-loading"><Loading /></el-icon>
                <span>{{ phaseText }}</span>
              </div>
              <!-- RAG 检索来源卡片 -->
              <div v-if="ragSources.length" class="rag-sources-card">
                <div class="rag-sources-title">
                  <el-icon><InfoFilled /></el-icon>
                  <span>已检索到 {{ ragSources.length }} 个相关岗位</span>
                </div>
                <div class="rag-sources-list">
                  <div
                    v-for="s in ragSources"
                    :key="s.index"
                    class="rag-source-item"
                    :class="{ clickable: !!s.job_url }"
                    :title="s.job_url ? '点击打开原始招聘页' : '该岗位未提供原始链接'"
                    @click="openSource(s)"
                  >
                    <span class="src-idx">[{{ s.index }}]</span>
                    <span class="src-title">{{ s.job_title }}</span>
                    <span class="src-company">{{ s.company }}</span>
                    <el-tag size="small" effect="plain">{{ s.city }}</el-tag>
                    <el-tag size="small" type="warning" effect="plain">{{ s.salary }}</el-tag>
                    <el-tag v-if="s.job_type" size="small" type="info" effect="plain">{{ s.job_type }}</el-tag>
                  </div>
                </div>
              </div>
              <div class="msg-content" v-if="streamingContent" v-html="renderMarkdown(streamingContent)"></div><span class="cursor" v-if="streamingContent">|</span>
            </div>
          </div>

          <!-- 推荐问题（输入框上方） -->
          <div v-if="recommendations.length > 0" class="recommendations">
            <el-button
              v-for="q in recommendations"
              :key="q"
              size="small"
              text
              @click="sendMessage(q)"
            >{{ q }}</el-button>
          </div>

          <!-- 图片预览（上传待发送） -->
          <div v-if="pendingImage" class="pending-image">
            <el-image
              :src="pendingImage.preview"
              fit="contain"
              style="width: 120px; height: 120px; border-radius: 8px; border: 1px solid var(--zz-line)"
            />
            <div class="pending-image-info">
              <div class="pending-image-name">{{ pendingImage.name }}</div>
              <div class="pending-image-size">{{ formatSize(pendingImage.size) }}</div>
            </div>
            <el-button
              text
              type="danger"
              class="pending-image-remove"
              @click="removePendingImage"
              title="移除图片"
            >
              <el-icon><Close /></el-icon>
            </el-button>
          </div>

          <!-- 输入区 -->
          <div class="input-area" v-if="currentConvId">
            <el-button
              class="upload-btn"
              :disabled="streaming || uploadingImage"
              @click="triggerImageUpload"
              title="上传图片（jpg/png/gif/webp，最大10MB）"
            >
              <el-icon><Picture /></el-icon>
            </el-button>
            <input
              type="file"
              ref="imageInputRef"
              accept="image/jpeg,image/png,image/gif,image/webp"
              style="display:none"
              @change="onImageSelected"
            />
            <el-input
              v-model="inputText"
              placeholder="输入你的问题... (Enter 发送, Shift+Enter 换行)"
              :disabled="streaming || uploadingImage"
              @keydown.enter.exact.prevent="sendMessage()"
              :rows="2"
              type="textarea"
              resize="none"
            >
            </el-input>
            <el-button
              v-if="!streaming"
              type="primary"
              :disabled="uploadingImage || (!inputText.trim() && !pendingImage)"
              @click="sendMessage()"
              class="send-btn"
            >
              发送
            </el-button>
            <!-- 生成过程中给出中止出口：此前只能干等，长回答时用户毫无控制权 -->
            <el-button
              v-else
              type="danger"
              plain
              @click="stopStreaming()"
              class="send-btn"
            >
              停止生成
            </el-button>
          </div>
          <!-- 无会话时的输入区：原来只有一句"请先创建一个会话"，
               既与中间欢迎页重复，又没有给出任何行动入口 -->
          <div v-else class="no-conv-hint">
            <el-button type="primary" @click="openCreateDialog">新建会话</el-button>
            <span class="hint-text">创建后即可开始提问</span>
          </div>
        </el-main>
      </el-container>
    </el-container>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Picture, Plus, Delete, Close, InfoFilled, Loading } from '@element-plus/icons-vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import api from '../utils/api.js'
import { clearAuth, getToken } from '../utils/auth.js'

// marked 配置：加 break（单个换行也转 <br>）+ mangle（转义更稳）
marked.setOptions({
  breaks: true,
  gfm: true
})

const conversations = ref([])
const conversationsError = ref('')
const deletingConvId = ref(null)
const currentConvId = ref(null)
const messages = ref([])
const messagesLoading = ref(false)
const messagesError = ref('')
const inputText = ref('')
const streaming = ref(false)
const streamingContent = ref('')
// 首 token 之前的阶段提示：RAG 检索 + 模型思考实测 2~8 秒，
// 这段时间界面此前完全空白，用户会以为没发出去
const phaseText = ref('正在检索岗位库并组织回答…')
// RAG 检索到的岗位来源（用于渲染来源卡片）
const ragSources = ref([])
const creating = ref(false)
const recommendations = ref([])
const messagesRef = ref(null)
const ragSyncing = ref(false)
const ragStatus = ref({ count: 0, loading: true })

// 统一错误原因：超时 / 429 窗宽 / 后端 message 或字符串 detail，网络失败可读回退
function errorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  if (typeof detail !== 'string' || !detail.trim()) return '请检查网络后重试'
  const details = data?.details || {}
  if (error?.response?.status === 429 && details.window_seconds) {
    return `${detail}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
  }
  return detail
}
const ragError = ref('')
const syncError = ref('')
const uploadingImage = ref(false)
const modelsError = ref('')

// 模型
const availableModels = ref([])
// 不预设具体模型名：由 loadModels 选第一个「已配置凭证」的模型。
// 硬编码成 mimo-v2.5 时，一旦该平台的 key 失效，用户新建会话就会直接收到 401
const currentModel = ref('')
// v2.0 Agent 模式开关
const agentMode = ref(false)
// 是否正在 Agent 工具调用中
const agentRunning = ref(false)

// 新会话对话框
const createDialogVisible = ref(false)
const newConvTitle = ref('')
const newConvModel = ref('')

// 待发送图片
const pendingImage = ref(null)  // { file, preview, name, size, id? }
const imageInputRef = ref(null)

// SSE 流取消控制器（切换会话时中止旧流，避免无限转圈与脏数据）
let abortController = null
// 会话消息加载序号：快速切换/删除会话时丢弃过期响应，避免旧消息写到新会话下
let selectSeq = 0
// 切换模型请求序号：连续切换或切换会话期间，旧响应不得写错会话或覆盖新选择
let modelChangeSeq = 0

// 欢迎页固定 6 个问题（和后端空会话推荐保持一致）
const welcomeQuestions = [
  '大模型岗位普遍要求什么技能？',
  '北京和上海的AI实习机会哪个更多？',
  '实习岗位和校招岗位的薪资差距大吗？',
  '哪些公司在招 AI 方向的实习生？',
  '需要会 PyTorch 的岗位多吗？',
  'AI 工程师常见的学历与经验要求是怎样的？',
]

const currentConv = computed(() =>
  conversations.value.find((c) => c.id === currentConvId.value) || null
)

onMounted(async () => {
  await loadModels()
  await loadConversations()
  await checkRagStatus()
})

// 离开页面必须中止在途 SSE：否则后台继续读流、写死组件状态，错误事件还会把 toast 弹到别的页面
onUnmounted(() => {
  if (abortController) {
    abortController.abort()
    abortController = null
  }
})

// 会话切换时同步 model 选择
watch(currentConv, (c) => {
  if (c) {
    currentModel.value = c.model_name || 'mimo-v2.5'
  }
})

async function loadModels() {
  try {
    const data = await api.get('/chat/models', { silent: true })
    availableModels.value = data.models || []
    modelsError.value = ''
    // 选第一个已配置凭证的模型（available 为 false 的选了必然 401）
    const firstOk = availableModels.value.find((m) => m.available !== false)
    if (firstOk) {
      if (!newConvModel.value) newConvModel.value = firstOk.name
      if (!currentModel.value) currentModel.value = firstOk.name
    }
  } catch (e) {
    modelsError.value = `模型列表加载失败：${errorText(e)}`
  }
}

function modelLabel(name) {
  const m = availableModels.value.find((x) => x.name === name)
  return m ? m.label : name
}

/**
 * 下拉项文案：凭证缺失的模型明确标出，避免用户选了之后只收到 401
 * @param {object} m 后端 /chat/models 返回的模型项
 * @returns {string}
 */
function modelOptionLabel(m) {
  const base = m.label + (m.supports_vision ? ' · 视觉' : '')
  // 「未配置」不准确：视觉模型可能是配了凭证但网关未开通（QWEN_VL_ENABLED=false）
  return m.available === false ? `${base}（暂不可用）` : base
}

async function loadConversations() {
  try {
    conversations.value = await api.get('/chat/conversations', { silent: true })
    conversationsError.value = ''
    if (conversations.value.length > 0 && !currentConvId.value) {
      selectConv(conversations.value[0].id)
    }
  } catch (e) {
    // 加载失败不能显示成「暂无会话，点击上方创建」
    conversationsError.value = `会话列表加载失败：${errorText(e)}`
    console.error(e)
  }
}

function openCreateDialog() {
  newConvTitle.value = '新会话'
  // 优先选已配置凭证的模型，全部未配置时退回第一项（后端仍会兜底到 DEFAULT_MODEL）
  const firstOk = availableModels.value.find((m) => m.available !== false)
  newConvModel.value = firstOk?.name || availableModels.value[0]?.name || ''
  createDialogVisible.value = true
}

async function createConv() {
  if (creating.value) return
  creating.value = true
  try {
    const data = await api.post('/chat/conversations', {
      title: newConvTitle.value || '新会话',
      model_name: newConvModel.value,
    }, { silent: true })
    createDialogVisible.value = false
    await loadConversations()
    selectConv(data.id)
  } catch (e) {
    ElMessage.error(`创建会话失败：${errorText(e)}`)
  } finally {
    creating.value = false
  }
}

async function onModelChange(val) {
  // 更新会话的模型名（仅当前会话内使用，发送消息时会带上 model_name）
  const convId = currentConvId.value
  if (!convId) return
  const conv = conversations.value.find((x) => x.id === convId)
  const prev = conv?.model_name || ''
  const seq = ++modelChangeSeq
  try {
    await api.patch(`/chat/conversations/${convId}`, { model_name: val }, { silent: true })
    // 连续切换模型：只认最后一次；会话切换期间的响应仍写回它原本所属的会话
    if (seq !== modelChangeSeq) return
    if (conv) conv.model_name = val
    modelsError.value = ''
  } catch (e) {
    if (seq !== modelChangeSeq) return
    // 保存失败回滚下拉，否则界面显示新模型而会话记录仍是旧模型
    if (currentConvId.value === convId && prev) currentModel.value = prev
    ElMessage.error(`切换模型失败：${errorText(e)}`)
  }
}

async function selectConv(convId) {
  // 取消正在进行的 SSE 流，避免旧流写入新会话或无限转圈
  if (abortController) {
    abortController.abort()
    abortController = null
    streaming.value = false
    streamingContent.value = ''
    agentRunning.value = false
  }
  const seq = ++selectSeq
  currentConvId.value = convId
  messages.value = []
  recommendations.value = []
  pendingImage.value = null
  messagesError.value = ''
  messagesLoading.value = true
  try {
    const data = await api.get(`/chat/conversations/${convId}/messages`, { silent: true })
    // 请求期间已切换到别的会话（或该会话被删除）：过期响应不得覆盖当前消息区
    if (seq !== selectSeq) return
    messages.value = data
    await nextTick()
    scrollToBottom()
    loadRecommendations()
  } catch (e) {
    if (seq !== selectSeq) return
    // 失败要留在消息区并给重试，不能落到「欢迎 + 推荐问题」假装是空会话
    messagesError.value = `消息加载失败：${errorText(e)}`
    console.error(e)
  } finally {
    if (seq === selectSeq) messagesLoading.value = false
  }
}

async function deleteConv(conv) {
  if (deletingConvId.value) return
  deletingConvId.value = conv.id
  try {
    await ElMessageBox.confirm(
      `确定删除会话「${conv.title}」？该会话的全部消息记录也会一并删除，且不可恢复。`,
      '确认删除',
      { type: 'warning', confirmButtonText: '确定删除', cancelButtonText: '取消' }
    )
    await api.delete(`/chat/conversations/${conv.id}`, { silent: true })
    if (currentConvId.value === conv.id) {
      // 删除当前会话：让在途的消息加载与流式回复一并失效，
      // 否则旧响应/旧流回来还会把已删会话的消息写回页面、继续产出回复
      selectSeq += 1
      messagesLoading.value = false
      if (abortController) {
        abortController.abort()
        abortController = null
        streaming.value = false
        streamingContent.value = ''
        agentRunning.value = false
      }
      currentConvId.value = null
      messages.value = []
      messagesError.value = ''
      recommendations.value = []
    }
    await loadConversations()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') {
      ElMessage.error(`删除会话失败：${errorText(e)}`)
    }
  } finally {
    deletingConvId.value = null
  }
}

// ============== 图片上传 ==============

function triggerImageUpload() {
  if (!currentConvId.value) {
    ElMessage.warning('请先创建会话')
    return
  }
  if (imageInputRef.value) {
    imageInputRef.value.value = ''
    imageInputRef.value.click()
  }
}

function onImageSelected(e) {
  const file = e.target.files?.[0]
  if (!file) return
  // 校验
  const MAX = 10 * 1024 * 1024
  const allowExts = ['jpg', 'jpeg', 'png', 'gif', 'webp']
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  if (!allowExts.includes(ext)) {
    ElMessage.error('仅支持 jpg / jpeg / png / gif / webp 图片')
    return
  }
  if (file.size > MAX) {
    ElMessage.error('图片大小不能超过 10MB')
    return
  }
  const reader = new FileReader()
  reader.onload = () => {
    pendingImage.value = {
      file,
      preview: reader.result,
      name: file.name,
      size: file.size,
      id: null,
    }
  }
  reader.readAsDataURL(file)
}

function removePendingImage() {
  pendingImage.value = null
}

function formatSize(bytes) {
  if (!bytes) return '0B'
  if (bytes < 1024) return bytes + 'B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + 'KB'
  return (bytes / 1024 / 1024).toFixed(2) + 'MB'
}

async function uploadPendingImage() {
  const pending = pendingImage.value
  if (!pending) return null
  // 已上传的话直接返回 id
  if (pending.id) return pending.id
  const formData = new FormData()
  formData.append('file', pending.file)
  const data = await api.post('/upload/image', formData, { silent: true })
  if (!data?.id) throw new Error('服务未返回图片 ID')
  // 上传期间用户切走会话会清空 pendingImage：只写本地对象，避免对 null 赋值抛 TypeError
  pending.id = data.id
  return data.id
}

// ============== 发送消息 ==============

async function sendMessage(text) {
  const content = (text || inputText.value || '').trim()
  const pending = pendingImage.value
  const hasImage = !!pending
  if (!content && !hasImage) return
  if (streaming.value || uploadingImage.value) return
  const convId = currentConvId.value
  if (!convId) {
    ElMessage.warning('请先创建会话')
    return
  }

  // 先上传图片：失败必须中止发送，否则 image_id 为 null，
  // 界面看似带图发出、实际后端没有图片（刷新后图消失）
  let image_id = null
  if (hasImage) {
    uploadingImage.value = true
    try {
      image_id = await uploadPendingImage()
    } catch (e) {
      ElMessage.error('图片上传失败：' + errorText(e))
      return
    } finally {
      uploadingImage.value = false
    }
    // 上传期间切换了会话（或当前会话被删）：这次发送作废，不能把旧会话的草稿发到新会话
    if (currentConvId.value !== convId) return
  }

  inputText.value = ''
  const image_url = hasImage ? pending.preview : null

  // 添加用户消息到界面
  messages.value.push({
    id: Date.now(),
    role: 'user',
    content: content,
    image_id,
    image_url,
    created_at: new Date().toISOString(),
  })

  // 移除待发送图片
  pendingImage.value = null

  await nextTick()
  scrollToBottom()

  // SSE 流式请求
  streaming.value = true
  streamingContent.value = ''
  phaseText.value = '正在检索岗位库并组织回答…'
  const usedModel = currentModel.value

  // 清空上一次的检索来源
  ragSources.value = []

  const controller = new AbortController()
  abortController = controller
  try {
    const token = getToken()
    const response = await fetch(`/api/chat/conversations/${convId}/messages`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`,
      },
      body: JSON.stringify({
        content,
        image_id,
        model_name: usedModel,
        agent_mode: agentMode.value && !hasImage,  // v2.0: Agent 模式（有图片时禁用）
      }),
      signal: controller.signal,
    })

    if (!response.ok) {
      const errText = await response.text()
      let errMsg = `请求失败 (${response.status})`
      try {
        const errData = JSON.parse(errText)
        errMsg = errData.message || (typeof errData.detail === 'string' ? errData.detail : '') || errMsg
        const details = errData.details || {}
        if (response.status === 429 && details.window_seconds) {
          errMsg += `（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
        }
      } catch {}
      if (response.status === 401) {
        // 与 api.js 拦截器同口径：会话过期必须清登录态并回登录页，
        // 不能只弹一句「请求失败 (401)」让用户留在页面上反复点发送
        clearAuth()
        streaming.value = false
        agentRunning.value = false
        window.location.href = '/login'
        return
      }
      ElMessage.error(errMsg)
      streaming.value = false
      agentRunning.value = false
      return
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    // 行缓冲：网络 chunk 可能在任意字节处切开（一行 JSON 或一个中文多字节字符中间），
    // 直接按 chunk split('\n') 解析会把半截 JSON 丢弃（空 catch 静默吞掉），
    // 表现为回答缺字或 done/error/sources 事件整条丢失
    let buffer = ''

    const handleSseLine = (rawLine) => {
      const line = rawLine.replace(/\r$/, '')
      if (!line.startsWith('data: ')) return
      let data
      try {
        data = JSON.parse(line.slice(6))
      } catch (e) {
        // 非 JSON data 行（如 keep-alive）跳过即可；半截 JSON 已由行缓冲挡在上一步
        return
      }
      // 兼容新事件分类协议（type=token/sources/done/error）
      // 与旧协议（直接 token/done/error 字段）
      const eventType = data.type || (data.token ? 'token' : data.done ? 'done' : data.error ? 'error' : data.sources ? 'sources' : '')
      if (eventType === 'token' || data.token) {
        streamingContent.value += data.token
        // 正文都开始输出了，「正在调用工具」的提示还挂着就是状态不同步：
        // Agent 的工具调用阶段不产 token，首个 token 即最终回答开始
        agentRunning.value = false
        scrollToBottom()
      } else if (eventType === 'sources' || data.sources) {
        // 检索到的岗位来源，渲染为可折叠卡片
        ragSources.value = data.sources || []
        // 检索已落地、生成还没开始：此时文案还停在「正在检索」会显得卡住
        if (ragSources.value.length) {
          phaseText.value = `已检索到 ${ragSources.value.length} 个相关岗位，正在生成回答…`
        }
      } else if (eventType === 'agent_start') {
        // v2.0: Agent 模式启动，显示工具调用提示
        agentRunning.value = true
        ragSources.value = []  // Agent 模式不显示 RAG sources
      } else if (eventType === 'done' || data.done) {
        messages.value.push({
          id: Date.now() + 1,
          role: 'assistant',
          content: streamingContent.value,
          model_name: data.model || usedModel,
          // 与 stopStreaming() 保持一致：不挂 sources 的话，本轮检索到的岗位卡片
          // 会随着 streaming 结束凭空消失（刷新后又出现，因为后端落了库）
          sources: ragSources.value.slice(),
          created_at: new Date().toISOString(),
        })
        streamingContent.value = ''
        streaming.value = false
        agentRunning.value = false
        loadRecommendations()
        loadConversations()
      } else if (eventType === 'error' || data.error) {
        ElMessage.error(data.error)
        streaming.value = false
        agentRunning.value = false
      }
    }

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      // 最后一段没有换行符，可能仍是半行，留到下次 chunk 拼完整再解析
      buffer = lines.pop() || ''
      for (const line of lines) handleSseLine(line)
    }
    // 流结束：flush 解码器内部残留的多字节序列，并处理末尾没有换行符的最后一个事件
    buffer += decoder.decode()
    if (buffer.trim()) {
      for (const line of buffer.split('\n')) handleSseLine(line)
    }
  } catch (e) {
    // 用户切换会话主动取消，不提示错误
    if (e && e.name === 'AbortError') {
      // 状态已由 selectConv 重置，无需额外处理
    } else {
      const reason = e?.name === 'TypeError'
        ? '请检查网络后重试'
        : (e?.message || '请检查网络后重试')
      ElMessage.error('发送失败：' + reason)
      streaming.value = false
      agentRunning.value = false
    }
  } finally {
    // 只有仍是当前流才清控制器：旧流收尾不能把用户已发起的新流控制器清掉
    if (abortController === controller) abortController = null
  }

  scrollToBottom()
}

// 点击来源卡片定位到具体岗位：有原始链接就新窗口打开，没有就明确告知
function openSource(source) {
  if (source?.job_url) {
    window.open(source.job_url, '_blank', 'noopener,noreferrer')
    return
  }
  ElMessage.info('该岗位未提供原始招聘链接')
}

// 中断正在生成的回答：已产出的内容保留为一条消息，不让用户白等一场
function stopStreaming() {
  if (abortController) {
    abortController.abort()
    abortController = null
  }
  streaming.value = false
  agentRunning.value = false
  if (streamingContent.value.trim()) {
    messages.value.push({
      id: Date.now(),
      role: 'assistant',
      content: streamingContent.value,
      model_name: currentModel.value,
      // 把本轮流式期间收到的 sources 一并挂到这条消息上，
      // 否则一旦 streaming 结束、ragSources 被清空，卡片就凭空消失
      sources: ragSources.value.slice(),
      created_at: new Date().toISOString(),
    })
  }
  streamingContent.value = ''
  ragSources.value = []
}

async function loadRecommendations() {
  const convId = currentConvId.value
  if (!convId) return
  try {
    // 推荐问题是附加信息：silent 避免全局拦截器在失败时弹出与页面无关的错误 toast
    const data = await api.get(`/chat/conversations/${convId}/recommend`, { silent: true })
    // 响应回来时会话可能已切换：只在仍是同一会话时写入，避免旧推荐串台
    if (currentConvId.value !== convId) return
    recommendations.value = data.questions || []
  } catch (e) {
    // ignore
  }
}

async function checkRagStatus() {
  ragStatus.value.loading = true
  try {
    const data = await api.get('/chat/rag/stats', { silent: true })
    ragStatus.value = { count: data.count || 0, loading: false }
    ragError.value = ''
  } catch (e) {
    // 检测失败不能置 count=0：那会被当成「向量库为空」并引导用户去同步
    ragStatus.value = { count: 0, loading: false }
    ragError.value = `向量库状态检测失败：${errorText(e)}`
  }
}

async function syncRag() {
  if (ragSyncing.value) return
  ragSyncing.value = true
  syncError.value = ''
  try {
    const data = await api.post('/chat/rag/sync', null, { silent: true })
    ElMessage.success(data.message)
    await checkRagStatus()
  } catch (e) {
    // 同步失败单独记录：不改写 ragError（检测失败状态），也不叠 toast，提示条里给重试同步入口
    syncError.value = `向量库同步失败：${errorText(e)}`
  } finally {
    ragSyncing.value = false
  }
}

function scrollToBottom() {
  nextTick(() => {
    if (messagesRef.value) {
      messagesRef.value.scrollTop = messagesRef.value.scrollHeight
    }
  })
}

function renderMarkdown(text) {
  if (!text) return ''
  // 用 marked 解析完整 markdown（标题/列表/表格/代码块/粗斜体/链接等）
  // 再用 DOMPurify 清洗，防止 XSS
  const html = marked.parse(text)
  return DOMPurify.sanitize(html, {
    ADD_ATTR: ['target']  // 允许链接 target="_blank"
  })
}

function formatTime(timeStr) {
  if (!timeStr) return ''
  return timeStr.substring(11, 16)
}

function formatDate(timeStr) {
  if (!timeStr) return ''
  // 简化：只显示 MM-DD HH:mm
  const s = timeStr.replace('T', ' ')
  return s.substring(5, 16)
}
</script>

<style scoped>
.chat-page > :deep(.el-container) {
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius);
  overflow: hidden;
  background: var(--zz-panel);
}

/* 顶边主题色要压过上面的 1px 边框，选择器得更具体 */
.chat-page > :deep(.el-container.chat-shell) {
  border-top: 3px solid var(--zz-violet);
}

.chat-page { height: 100%; }

.conv-aside {
  background: var(--zz-surface-muted);
  border-right: 1px solid var(--zz-line);
  border-radius: var(--zz-radius) 0 0 var(--zz-radius);
  display: flex;
  flex-direction: column;
}

.conv-header {
  padding: 14px 12px;
  border-bottom: 1px solid var(--zz-line-soft);
}

.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.conv-item {
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
  transition: background 0.2s;
  gap: 8px;
}

.conv-item:hover { background: rgba(25, 29, 34, 0.05); }
.conv-item.active {
  background: var(--zz-accent-soft);
  box-shadow: inset 3px 0 0 var(--zz-accent);
  padding-left: 9px;
}

.conv-title {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.conv-meta {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
}

.conv-time {
  color: var(--zz-txt-3);
  margin-left: auto;
}

.conv-delete { opacity: 0; transition: opacity 0.2s; }
.conv-item:hover .conv-delete { opacity: 1; }

.conv-empty {
  text-align: center;
  color: var(--zz-txt-3);
  padding: 20px;
  font-size: 13px;
}

.chat-main {
  display: flex;
  flex-direction: column;
  padding: 12px 16px 16px;
  background: var(--zz-panel);
  min-height: 0;
}

.conv-top-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 4px 10px;
  border-bottom: 1px solid var(--zz-line-soft);
  margin-bottom: 10px;
}

.conv-top-title { font-size: 15px; }
.conv-top-actions { display: flex; align-items: center; }

.rag-banner { margin-bottom: 12px; }
.rag-info { margin-bottom: 8px; }

.messages {
  flex: 1;
  overflow-y: auto;
  padding: 12px 0;
  min-height: 0;
}

.welcome {
  text-align: center;
  margin-top: 48px;
  color: var(--zz-ink-soft);
}
.welcome-eyebrow {
  display: block;
  margin-bottom: 10px;
  font-size: 10px;
  letter-spacing: 0.26em;
  text-transform: uppercase;
  color: var(--zz-accent);
  font-weight: 600;
}
.welcome h3 {
  font-family: var(--zz-font-display);
  font-size: 26px;
  font-weight: 700;
  color: var(--zz-ink);
  margin-bottom: 10px;
}
.welcome p { font-size: 13px; }

.example-questions {
  margin-top: 24px;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  max-width: 760px;
  margin-left: auto;
  margin-right: auto;
}
.example-q {
  font-size: 13px;
  color: var(--zz-ink-regular);
  border: 1px solid var(--zz-line) !important;
  border-radius: 999px !important;
  padding: 7px 15px !important;
  background: var(--zz-surface);
  transition: all 0.2s ease;
}
.example-q:hover {
  border-color: var(--zz-accent) !important;
  color: var(--zz-accent);
  background: var(--zz-accent-soft);
  transform: translateY(-1px);
}

.message {
  margin-bottom: 18px;
  max-width: 80%;
}

.message.user {
  margin-left: auto;
  text-align: right;
}

.message.user .msg-content {
  background: var(--zz-signal);
  color: var(--zz-signal-ink);
  font-weight: 500;
  border-radius: 14px 14px 2px 14px;
  padding: 10px 15px;
  display: inline-block;
  text-align: left;
  box-shadow: 0 10px 22px -18px rgba(192, 68, 44, 0.9);
}

.message.assistant .msg-content {
  background: var(--zz-panel-2);
  border: 1px solid var(--zz-line-soft);
  color: var(--zz-ink);
  border-radius: 14px 14px 14px 2px;
  padding: 12px 16px;
  display: inline-block;
  line-height: 1.7;
}

.msg-image-wrap {
  margin-bottom: 6px;
}
.msg-image-wrap.user {
  text-align: right;
}
.msg-image-wrap.user :deep(.el-image) {
  display: inline-block;
}

.msg-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  justify-content: flex-start;
}
.message.user .msg-meta {
  justify-content: flex-end;
}

.msg-time {
  font-size: 11px;
  color: var(--zz-txt-3);
}

.cursor {
  animation: blink 0.8s infinite;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

.recommendations {
  padding: 8px 0 4px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pending-image {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  background: var(--zz-panel-2);
  border: 1px dashed var(--zz-txt-4);
  border-radius: 8px;
  margin: 8px 0;
  position: relative;
}

.pending-image-info {
  flex: 1;
  font-size: 13px;
  color: var(--zz-txt-2);
}
.pending-image-size {
  color: var(--zz-txt-3);
  font-size: 12px;
  margin-top: 2px;
}

.pending-image-remove {
  align-self: flex-start;
}

.input-area {
  display: flex;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px solid var(--zz-line-soft);
  align-items: flex-end;
}

.upload-btn {
  height: 56px;
  width: 56px;
  font-size: 20px;
  border-radius: var(--zz-radius-sm);
  border: 1px solid var(--zz-line);
  color: var(--zz-ink-soft);
}

.send-btn {
  height: 56px;
}

.no-conv-hint {
  text-align: center;
  color: var(--zz-txt-3);
  padding: 40px;
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
}
.hint-text {
  color: var(--zz-txt-3);
  font-size: 13px;
}

:deep(.msg-content) {
  word-break: break-word;
}

:deep(.msg-content p) {
  margin: 0 0 8px 0;
}
:deep(.msg-content p:last-child) {
  margin-bottom: 0;
}

:deep(.msg-content h1),
:deep(.msg-content h2),
:deep(.msg-content h3),
:deep(.msg-content h4),
:deep(.msg-content h5),
:deep(.msg-content h6) {
  margin: 12px 0 6px 0;
  font-weight: 600;
  line-height: 1.4;
}
:deep(.msg-content h1) { font-size: 18px; }
:deep(.msg-content h2) { font-size: 16px; }
:deep(.msg-content h3) { font-size: 15px; }
:deep(.msg-content h4) { font-size: 14px; }
:deep(.msg-content h5),
:deep(.msg-content h6) { font-size: 13px; }

:deep(.msg-content ul),
:deep(.msg-content ol) {
  margin: 6px 0;
  padding-left: 22px;
}
:deep(.msg-content li) {
  margin: 2px 0;
}

:deep(.msg-content strong) {
  font-weight: 600;
}

:deep(.msg-content em) {
  font-style: italic;
}

:deep(.msg-content code) {
  background: var(--zz-hover-wash);
  padding: 2px 5px;
  border-radius: 4px;
  font-size: 13px;
  font-family: 'Consolas', 'Monaco', monospace;
}

:deep(.msg-content pre) {
  background: #1e1e1e;
  color: #d4d4d4;
  padding: 10px 12px;
  border-radius: 6px;
  overflow-x: auto;
  margin: 8px 0;
  font-size: 13px;
}
:deep(.msg-content pre code) {
  background: transparent;
  padding: 0;
  color: inherit;
  font-size: inherit;
}

:deep(.msg-content blockquote) {
  border-left: 3px solid var(--zz-signal);
  padding-left: 10px;
  margin: 8px 0;
  color: var(--zz-txt-2);
  background: rgba(64,158,255,0.05);
}

:deep(.msg-content table) {
  border-collapse: collapse;
  margin: 8px 0;
  font-size: 13px;
  display: block;
  overflow-x: auto;
}
:deep(.msg-content th),
:deep(.msg-content td) {
  border: 1px solid var(--zz-line-strong);
  padding: 5px 10px;
  text-align: left;
}
:deep(.msg-content th) {
  background: var(--zz-panel-2);
  font-weight: 600;
}

:deep(.msg-content a) {
  color: var(--zz-signal);
  text-decoration: none;
}
:deep(.msg-content a:hover) {
  text-decoration: underline;
}

:deep(.msg-content hr) {
  border: none;
  border-top: 1px solid var(--zz-line-strong);
  margin: 10px 0;
}

/* RAG 检索来源卡片 */
.rag-sources-card {
  background: var(--zz-surface-muted);
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-sm);
  padding: 10px 12px;
  margin-bottom: 10px;
  max-height: 240px;
  overflow-y: auto;
}

/* v2.0 Agent 工具调用中提示 */
.agent-running-card {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--zz-signal-soft);
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-sm);
  padding: 10px 14px;
  margin-bottom: 10px;
  color: var(--zz-accent-deep);
  font-size: 13px;
}
.agent-running-card .el-icon.is-loading {
  animation: rotating 1.5s linear infinite;
}
@keyframes rotating {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
.rag-sources-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--zz-txt-3);
  margin-bottom: 8px;
}
.rag-sources-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rag-source-item {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  padding: 4px 6px;
  background: var(--zz-panel-3);
  border-radius: 4px;
  border: 1px solid var(--zz-line);
}
.rag-source-item.clickable {
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}
.rag-source-item.clickable:hover {
  border-color: var(--zz-accent);
  background: var(--zz-accent-soft);
}
.rag-source-item .src-idx {
  color: var(--zz-accent);
  font-weight: 600;
  min-width: 28px;
}
.rag-source-item .src-title {
  font-weight: 500;
  color: var(--zz-ink);
}
.rag-source-item .src-company {
  color: var(--zz-txt-2);
}
.messages-status {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  color: var(--zz-txt-3);
  padding: 12px 0;
}
.messages-status :deep(.el-alert) {
  width: 100%;
}
.conv-empty .el-button {
  margin-left: 6px;
}
</style>
