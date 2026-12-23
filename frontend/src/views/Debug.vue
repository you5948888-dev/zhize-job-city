<template>
  <div class="debug-page zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Diagnostics</span>
        <h1>调试面板</h1>
        <p>健康检查、向量库同步与后端日志，写操作仅管理员可用</p>
      </div>
    </header>

    <el-row :gutter="16">
      <!-- 系统状态 -->
      <el-col :span="8">
        <el-card shadow="never">
          <template #header>系统状态</template>
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="健康检查">
              <el-tag :type="healthTagType" size="small">
                {{ healthLabel }}
              </el-tag>
              <div v-if="healthError" class="rag-error">
                <span>{{ healthError }}</span>
                <el-button size="small" link type="primary" @click="checkHealth">重试</el-button>
              </div>
            </el-descriptions-item>
            <el-descriptions-item label="数据库">MySQL 8.0</el-descriptions-item>
            <el-descriptions-item label="向量库">
              <el-tag v-if="ragError" type="danger" size="small">检测失败</el-tag>
              <el-tag v-else-if="ragStatus === null" type="info" size="small">检测中...</el-tag>
              <el-tag v-else :type="ragStatus.count > 0 ? 'success' : 'warning'" size="small">
                ChromaDB ({{ ragStatus.count }} 条)
              </el-tag>
              <div v-if="ragError" class="rag-error">
                <span>{{ ragError }}</span>
                <el-button size="small" link type="primary" @click="checkRag">重试</el-button>
              </div>
            </el-descriptions-item>
          </el-descriptions>
        </el-card>
      </el-col>

      <!-- 操作 -->
      <el-col :span="16">
        <el-card shadow="never">
          <template #header>操作</template>
          <el-space wrap>
            <el-button @click="checkHealth" :loading="loadingHealth">检查健康</el-button>
            <el-button @click="checkRag" :loading="loadingRag">检查向量库</el-button>
            <el-button type="warning" @click="syncRag" :loading="syncingRag" :disabled="!isAdmin">
              同步数据到向量库
            </el-button>
            <el-dropdown v-if="isAdmin" @command="clearLogs" style="margin-left: 8px">
              <el-button type="danger" :loading="clearingLogs">
                清理日志<el-icon class="el-icon--right"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item :command="30">清理 30 天前日志</el-dropdown-item>
                  <el-dropdown-item :command="90">清理 90 天前日志</el-dropdown-item>
                  <el-dropdown-item :command="0" divided>清空全部日志</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </el-space>
          <!-- 同步失败与「检测失败」分开：只影响本次操作，向量库状态标签保持上次检测结果 -->
          <div v-if="syncError" class="rag-error sync-error">
            <span>{{ syncError }}</span>
            <el-button size="small" link type="primary" :loading="syncingRag" @click="syncRag">重试同步</el-button>
          </div>
        </el-card>
      </el-col>
    </el-row>


    <el-row :gutter="16" style="margin-top: 16px">
      <!-- 最近任务 -->
      <el-col :span="12">
        <el-card shadow="never">
          <template #header>最近采集任务</template>
          <el-table :data="tasks" size="small" max-height="300" v-loading="tasksLoading">
            <el-table-column prop="id" label="ID" width="50" />
            <el-table-column prop="platform" label="平台" width="80" />
            <el-table-column prop="status" label="状态" width="80">
              <template #default="{ row }">
                <el-tag :type="statusType(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="collected_count" label="数量" width="60" />
            <el-table-column prop="created_at" label="时间" />
            <template #empty>
              <div class="table-empty">
                <template v-if="tasksError">
                  <span>{{ tasksError }}</span>
                  <el-button size="small" link type="primary" @click="loadTasks">重试</el-button>
                </template>
                <span v-else>{{ tasksLoading ? '正在加载采集任务...' : '暂无采集任务' }}</span>
              </div>
            </template>
          </el-table>
        </el-card>
      </el-col>

      <!-- 日志 -->
      <el-col :span="12">
        <el-card shadow="never">
          <template #header>
            <div style="display:flex;justify-content:space-between;align-items:center">
              <span>后端日志</span>
              <el-button text size="small" @click="refreshLogs" :loading="loadingLogs">
                <el-icon><Refresh /></el-icon> 刷新
              </el-button>
            </div>
          </template>
          <!-- 告警条：ERROR 聚合（core/alerting.py）后落库，近 24h 有就摆在最上面 -->
          <el-alert
            v-if="alertInfo.count > 0"
            type="error"
            :closable="false"
            show-icon
            style="margin-bottom: 8px; cursor: pointer"
            :title="`近 ${alertInfo.hours} 小时有 ${alertInfo.count} 条告警，点击查看`"
            @click="showAlerts"
          />
          <el-alert
            v-if="alertError"
            type="warning"
            :closable="false"
            show-icon
            style="margin-bottom: 8px"
            :title="alertError"
          />
          <!-- 筛选 -->
          <div class="log-filter">
            <el-select v-model="logFilter.operation_type" clearable placeholder="操作类型" size="small" style="width: 150px">
              <el-option v-for="op in operationTypes" :key="op" :label="op" :value="op" />
            </el-select>
            <el-select v-model="logFilter.level" clearable placeholder="级别" size="small" style="width: 100px">
              <el-option label="INFO" value="info" />
              <el-option label="WARN" value="warn" />
              <el-option label="ERROR" value="error" />
            </el-select>
            <el-input
              v-model="logFilter.trace_id"
              clearable
              placeholder="trace_id（支持前缀）"
              size="small"
              style="width: 200px"
              @keyup.enter="onLogSearch"
            />
            <el-button size="small" type="primary" @click="onLogSearch">查询</el-button>
            <el-button size="small" :type="isAlertView ? 'danger' : ''" @click="showAlerts">
              只看告警
            </el-button>
          </div>
          <div v-if="logsError" class="logs-error">
            <el-alert type="error" :closable="false" show-icon :title="logsError" />
            <el-button size="small" :loading="loadingLogs" @click="loadLogs">重试</el-button>
          </div>
          <div class="log-area">
            <div v-for="log in logs" :key="log.id" class="log-line">
              <span class="log-time">{{ log.created_at }}</span>
              <span :class="['log-level', (log.level || '').toUpperCase()]">{{ log.level }}</span>
              <span class="log-op">[{{ log.operation_type }}]</span>
              <!-- trace 是首选检索键：点一下就能把这一个请求的所有行捞出来 -->
              <span
                v-if="log.trace_id"
                class="log-trace"
                title="点击按该 trace_id 过滤"
                @click="filterByTrace(log.trace_id)"
              >{{ log.trace_id }}</span>
              <span>{{ log.message }}</span>
            </div>
            <div v-if="logs.length === 0" class="log-empty">
              {{ logsError ? '日志加载失败，请点上方重试' : '暂无日志' }}
            </div>
          </div>
          <!-- 分页 -->
          <div class="log-pagination">
            <el-pagination
              v-model:current-page="logFilter.page"
              v-model:page-size="logFilter.page_size"
              :total="logTotal"
              :page-sizes="[20, 50, 100]"
              layout="total, prev, pager, next"
              small
              @current-change="loadLogs"
              @size-change="loadLogs"
            />
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, Refresh } from '@element-plus/icons-vue'
import api from '../utils/api.js'
import { isAdmin as checkIsAdmin } from '../utils/auth.js'

const health = ref({})
const healthError = ref('')
const healthLabel = computed(() => {
  if (healthError.value) return '检查失败'
  if (health.value?.status === 'ok') return '正常'
  return health.value?.status ? '异常' : '检测中...'
})
const healthTagType = computed(() => {
  if (healthError.value) return 'danger'
  if (!health.value?.status) return 'info'
  return health.value.status === 'ok' ? 'success' : 'danger'
})
const ragStatus = ref(null)
const ragError = ref('')
const tasks = ref([])
const tasksLoading = ref(false)
const tasksError = ref('')
const logs = ref([])
const logTotal = ref(0)
const loadingLogs = ref(false)
const logsError = ref('')
const alertError = ref('')
// 分页/筛选/刷新可并发触发：旧响应不得覆盖当前查询结果与告警概览
let logsSeq = 0
let alertSeq = 0
const logFilter = ref({
  operation_type: '',
  level: '',
  trace_id: '',
  page: 1,
  page_size: 20,
})
const operationTypes = [
  // 与后端实际落库的 operation_type 对齐（日志服务 OP_TYPE_MAP + 中间件/路由写入）
  'login', 'logout', 'register',
  'user_role', 'user_reset_password', 'user_delete',
  'chat', 'create_conv', 'delete_conv', 'rag_sync',
  'upload_file', 'upload_image',
  'job_list', 'crawl_start', 'crawl_cancel',
  'system_other', 'log_query', 'alert',
]
// 告警概览：ERROR 以前只写文件，没人主动翻；这里把「近 24h 几条」摆在面板最上面
const alertInfo = ref({ count: 0, hours: 24 })
const isAlertView = computed(() => logFilter.value.operation_type === 'alert')
const loadingHealth = ref(false)
const loadingRag = ref(false)
const syncingRag = ref(false)
const syncError = ref('')
const clearingLogs = ref(false)
const isAdmin = ref(checkIsAdmin())

onMounted(async () => {
  await checkHealth()
  await checkRag()
  await loadTasks()
  if (isAdmin.value) {
    // 用户管理已独立成 /users 页面，调试面板只负责日志与系统检查
    await loadLogs()
    await loadAlertSummary()
  }
})

function onLogSearch() {
  logFilter.value.page = 1
  loadLogs()
}

function errorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : '请检查网络后重试'
}

async function loadLogs() {
  if (!isAdmin.value) return
  const seq = ++logsSeq
  loadingLogs.value = true
  try {
    const params = { page: logFilter.value.page, page_size: logFilter.value.page_size }
    if (logFilter.value.operation_type) params.operation_type = logFilter.value.operation_type
    if (logFilter.value.level) params.level = logFilter.value.level
    if (logFilter.value.trace_id) params.trace_id = logFilter.value.trace_id.trim()
    const data = await api.get('/logs', { params, silent: true })
    if (seq !== logsSeq) return
    logs.value = data.items || []
    logTotal.value = data.total || 0
    logsError.value = ''
  } catch (e) {
    if (seq !== logsSeq) return
    logs.value = []
    logTotal.value = 0
    logsError.value = `日志加载失败：${errorText(e)}`
  } finally {
    if (seq === logsSeq) loadingLogs.value = false
  }
}

async function loadAlertSummary() {
  if (!isAdmin.value) return
  const seq = ++alertSeq
  try {
    const data = await api.get('/logs/alerts/summary', { params: { hours: 24, limit: 5 }, silent: true })
    if (seq !== alertSeq) return
    alertInfo.value = { count: data.count || 0, hours: data.hours || 24 }
    alertError.value = ''
  } catch (e) {
    if (seq !== alertSeq) return
    // 概览失败不能伪装成「0 条告警」
    alertInfo.value = { count: 0, hours: 24 }
    alertError.value = `告警概览加载失败（可能有未展示的告警）：${errorText(e)}`
  }
}

async function refreshLogs() {
  await Promise.all([loadLogs(), loadAlertSummary()])
}

/** 一键切到「只看告警」：再点一次取消 */
function showAlerts() {
  logFilter.value.operation_type = isAlertView.value ? '' : 'alert'
  logFilter.value.level = ''
  logFilter.value.trace_id = ''
  onLogSearch()
}

/** 点日志行里的 trace：把这次请求的所有行捞出来 */
function filterByTrace(traceId) {
  if (!traceId) return
  logFilter.value.trace_id = traceId
  logFilter.value.operation_type = ''
  onLogSearch()
}

async function checkHealth() {
  loadingHealth.value = true
  try {
    const resp = await fetch('/health')
    if (!resp.ok) throw new Error(`服务返回 ${resp.status}`)
    health.value = await resp.json()
    healthError.value = ''
  } catch (e) {
    health.value = {}
    const reason = e?.name === 'TypeError'
      ? '请检查网络连接后重试'
      : (e?.message || '请检查网络后重试')
    healthError.value = `健康检查失败：${reason}`
  } finally {
    loadingHealth.value = false
  }
}

async function checkRag() {
  loadingRag.value = true
  try {
    ragStatus.value = await api.get('/chat/rag/stats', { silent: true })
    ragError.value = ''
  } catch (e) {
    // 检测失败不能显示成「ChromaDB (0 条)」——那是合法空库，不是请求失败
    ragStatus.value = null
    ragError.value = `向量库状态检测失败：${errorText(e)}`
  } finally {
    loadingRag.value = false
  }
}

async function syncRag() {
  if (syncingRag.value) return
  syncingRag.value = true
  syncError.value = ''
  try {
    const data = await api.post('/chat/rag/sync', null, { silent: true })
    ElMessage.success(data.message)
    await checkRag()
  } catch (e) {
    // 同步失败不是检测失败：只写本操作的错误行，不改向量库状态标签，也不再额外弹 toast 重复同一句
    syncError.value = `向量库同步失败：${errorText(e)}`
  } finally {
    syncingRag.value = false
  }
}

async function loadTasks() {
  tasksLoading.value = true
  try {
    tasks.value = await api.get('/jobs/crawl/tasks', { silent: true })
    tasksError.value = ''
  } catch (e) {
    tasks.value = []
    tasksError.value = `采集任务加载失败：${errorText(e)}`
  } finally {
    tasksLoading.value = false
  }
}

async function clearLogs(days) {
  if (clearingLogs.value) return
  const tip = days === 0 ? '将清空全部日志，此操作不可恢复' : `将删除 ${days} 天前的日志`
  clearingLogs.value = true
  try {
    try {
      await ElMessageBox.confirm(`${tip}，确定继续?`, '清理日志', {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch (e) {
      return
    }
    // 清理请求失败也要给出可读原因，不依赖拦截器（已 silent）
    const data = await api.delete('/logs', { params: { days }, silent: true }).catch((e) => {
      ElMessage.error(`清理日志失败：${errorText(e)}`)
      throw e
    })
    ElMessage.success(`已清理 ${data.deleted_count} 条日志`)
    // 清理后刷新日志列表与告警概览，否则删掉告警日志后顶部条还挂着旧数量
    logFilter.value.page = 1
    await refreshLogs()
  } catch (e) {
    // 用户取消或错误已就地提示
  } finally {
    clearingLogs.value = false
  }
}

function statusType(status) {
  const map = { pending: 'info', running: 'warning', completed: 'success', failed: 'danger', cancelled: 'info' }
  return map[status] || ''
}
</script>

<style scoped>
.log-area {
  height: 300px;
  overflow-y: auto;
  font-family: 'Courier New', monospace;
  font-size: 12px;
  background: #1e1e1e;
  color: #d4d4d4;
  padding: 8px;
  border-radius: 4px;
}
.log-filter {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}
.logs-error {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}
.logs-error :deep(.el-alert) {
  flex: 1;
}
.log-pagination {
  margin-top: 8px;
  display: flex;
  justify-content: flex-end;
}
.log-line { margin-bottom: 2px; line-height: 1.5; }
.log-time { color: #6a9955; margin-right: 8px; }
.log-level { margin-right: 8px; font-weight: bold; }
.log-op { color: #c586c0; margin-right: 8px; }
/* trace_id 可点：点一下就按这个 id 过滤，比「按时间点猜」可靠得多 */
.log-trace {
  color: #4ec9b0;
  margin-right: 8px;
  cursor: pointer;
  text-decoration: underline dotted;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}
.log-trace:hover { color: #ffffff; }
.log-level.INFO { color: #4fc1ff; }
.log-level.WARN { color: #dcdcaa; }
.log-level.ERROR { color: #f44747; }
.log-empty { color: var(--zz-txt-2); text-align: center; padding: 40px; }
.table-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  color: var(--zz-txt-2);
  padding: 16px 0;
}
.rag-error {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-top: 4px;
  color: var(--el-color-danger);
  font-size: 12px;
}
.sync-error {
  margin-top: 10px;
}
</style>
