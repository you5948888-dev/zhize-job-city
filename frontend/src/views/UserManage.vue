<template>
  <div class="page-user-manage">
    <div class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Admin</span>
        <h1>用户管理</h1>
        <p class="page-sub">
          共 {{ total }} 个账号。改角色、重置密码、删除账号都会写入操作日志。
        </p>
      </div>
      <div class="head-actions">
        <el-button size="small" :loading="loading" @click="loadUsers">刷新</el-button>
      </div>
    </div>

    <!-- 列表失败与身份获取失败都要留在页面上：拿不到 currentUserId 时不能假装「没有自己」 -->
    <div v-if="loadError || meError" class="load-error">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        :title="meError || loadError"
        description="表格可能仍为上次结果或为空；未确认当前账号前已禁用改角色与删除操作"
      />
      <el-button size="small" :loading="loading" @click="reloadAll">重试加载</el-button>
    </div>

    <el-card class="block">
      <div class="toolbar">
        <el-input
          v-model="filters.q"
          placeholder="搜索用户名"
          clearable
          maxlength="50"
          style="width: 220px"
          @keyup.enter="reload"
          @clear="reload"
        />
        <el-select v-model="filters.role" style="width: 140px" @change="reload">
          <el-option label="全部角色" value="" />
          <el-option label="管理员" value="admin" />
          <el-option label="普通用户" value="user" />
        </el-select>
        <el-button type="primary" size="small" :loading="loading" @click="reload">查询</el-button>
        <div class="toolbar-right">
          <el-button
            type="danger"
            plain
            size="small"
            :disabled="!meReady || !selection.length"
            @click="openBatch('selected')"
          >
            删除选中（{{ selection.length }}）
          </el-button>
          <el-button type="danger" plain size="small" :disabled="!meReady" @click="openBatch('filters')">
            按条件清理
          </el-button>
        </div>
      </div>

      <el-table
        :data="users"
        v-loading="loading"
        stripe
        row-key="id"
        @selection-change="onSelectionChange"
      >
        <template #empty>
          <div class="table-empty">
            <p v-if="loadError">账号列表未加载成功，请使用上方「重试加载」</p>
            <template v-else-if="hasFilters">
              <p>没有符合当前筛选条件的账号</p>
              <el-button size="small" @click="clearFilters">清空筛选</el-button>
            </template>
            <p v-else>还没有账号</p>
          </div>
        </template>

        <!-- 自己和管理员不可勾选：批量删除最容易出的事故就是把自己删了 -->
        <el-table-column type="selection" width="46" :selectable="canSelect" />
        <el-table-column prop="id" label="ID" width="70" />

        <el-table-column label="用户名" min-width="160">
          <template #default="{ row }">
            <span>{{ row.username }}</span>
            <el-tag v-if="row.id === currentUserId" size="small" effect="plain" class="self-tag">我</el-tag>
          </template>
        </el-table-column>

        <el-table-column label="角色" width="110">
          <template #default="{ row }">
            <el-tag :type="row.role === 'admin' ? 'danger' : 'info'" size="small" effect="plain">
              {{ row.role === 'admin' ? '管理员' : '普通用户' }}
            </el-tag>
          </template>
        </el-table-column>

        <!-- 使用情况决定「这个账号是不是僵尸号」，也是删除前影响面的预览 -->
        <el-table-column label="使用情况" min-width="240">
          <template #default="{ row }">
            <div class="usage">
              <span>会话 <em>{{ row.conversations }}</em></span>
              <span>消息 <em>{{ row.messages }}</em></span>
              <span>简历 <em>{{ row.resumes }}</em></span>
              <span>文件 <em>{{ row.files }}</em></span>
              <span>模型 <em>{{ row.llm_calls }}</em> 次 / <em>{{ fmtTokens(row.tokens) }}</em> token</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="注册时间" width="150">
          <template #default="{ row }">{{ row.created_at || '—' }}</template>
        </el-table-column>

        <el-table-column label="最近活跃" width="150">
          <template #default="{ row }">{{ row.last_active || '—' }}</template>
        </el-table-column>

        <el-table-column label="操作" width="250" fixed="right">
          <template #default="{ row }">
            <el-tooltip
              :disabled="row.id !== currentUserId"
              content="不能修改自己的角色：误降级后将无法进入管理页"
              placement="top"
            >
              <span>
                <el-button
                  size="small"
                  text
                  :disabled="row.id === currentUserId || !meReady || roleBusyId != null || deleteBusyId != null"
                  :loading="roleBusyId === row.id"
                  @click="toggleRole(row)"
                >
                  {{ row.role === 'admin' ? '降为普通' : '设为管理员' }}
                </el-button>
              </span>
            </el-tooltip>

            <el-button
              size="small"
              text
              :disabled="roleBusyId != null || deleteBusyId != null"
              @click="openReset(row)"
            >
              重置密码
            </el-button>

            <el-tooltip
              :disabled="row.id !== currentUserId"
              content="不能删除自己"
              placement="top"
            >
              <span>
                <el-button
                  size="small"
                  text
                  type="danger"
                  :disabled="row.id === currentUserId || !meReady || deleteBusyId != null || roleBusyId != null"
                  :loading="deleteBusyId === row.id"
                  @click="removeUser(row)"
                >
                  删除
                </el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="filters.page"
          v-model:page-size="filters.pageSize"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="loadUsers"
          @size-change="reload"
        />
      </div>
    </el-card>

    <!-- 批量删除：先预览影响面，再输入 DELETE 执行 -->
    <el-dialog v-model="batch.visible" title="批量删除账号" width="600px">
      <el-radio-group v-model="batch.scope" class="batch-scope" :disabled="batch.loading" @change="batch.preview = null">
        <el-radio-button value="selected" :disabled="!batch.selectedIds.length">
          选中的 {{ batch.selectedIds.length }} 个
        </el-radio-button>
        <el-radio-button value="filters">按条件筛选</el-radio-button>
      </el-radio-group>

      <div v-if="batch.scope === 'filters'" class="batch-form">
        <el-input v-model="batch.q" maxlength="50" :disabled="batch.loading" placeholder="用户名包含（如 advroute）" clearable />
        <el-select v-model="batch.role" :disabled="batch.loading" placeholder="角色">
          <el-option label="全部角色" value="" />
          <el-option label="普通用户" value="user" />
          <el-option label="管理员" value="admin" />
        </el-select>
        <el-date-picker
          v-model="batch.createdBefore"
          type="date"
          value-format="YYYY-MM-DD"
          :disabled="batch.loading"
          placeholder="注册时间早于（可选）"
        />
        <el-checkbox v-model="batch.onlyEmpty" :disabled="batch.loading">
          只删没有使用痕迹的账号（无会话 / 简历 / 文件 / token）
        </el-checkbox>
      </div>

      <div v-if="batch.preview" class="batch-summary">
        <p>
          匹配 <b>{{ batch.preview.matched }}</b> 个，将删除
          <b>{{ batch.preview.deletable }}</b> 个
          <span v-if="batch.preview.with_data">
            · 其中 <b>{{ batch.preview.with_data }}</b> 个有使用数据，会一并删除
          </span>
        </p>
        <p
          v-if="batch.preview.protected_admins.length || batch.preview.protected_self.length"
          class="muted"
        >
          保护跳过：
          <span v-if="batch.preview.protected_self.length">
            自己 {{ batch.preview.protected_self.join('、') }}
          </span>
          <span v-if="batch.preview.protected_admins.length">
            ；管理员 {{ batch.preview.protected_admins.join('、') }}
          </span>
        </p>
        <p v-if="batch.preview.samples.length" class="muted">
          示例：{{ batch.preview.samples.join('、') }}{{ batch.preview.deletable > 10 ? ' 等' : '' }}
        </p>
      </div>

      <el-input
        v-if="batch.preview && batch.preview.deletable"
        v-model="batch.confirm"
        class="confirm-input"
        placeholder="输入 DELETE 以确认执行"
      />
      <p class="dialog-tip">
        删除会连带清理会话、文件、简历、行为与 token 记录；操作日志保留（仅解除账号关联）。
      </p>

      <template #footer>
        <el-button @click="batch.visible = false">取消</el-button>
        <el-button :loading="batch.loading" @click="previewBatch">预览影响</el-button>
        <el-button
          type="danger"
          :disabled="batch.confirm !== 'DELETE' || !batch.preview || !batch.preview.deletable"
          :loading="batch.loading"
          @click="executeBatch"
        >
          执行删除
        </el-button>
      </template>
    </el-dialog>

    <!-- 重置密码 -->
    <el-dialog v-model="resetDialog.visible" title="重置密码" width="440px">
      <p class="dialog-tip">
        为 <b>{{ resetDialog.username }}</b> 设置新密码。留空则生成 12 位临时密码。
      </p>
      <el-input
        v-model="resetDialog.password"
        placeholder="留空自动生成（至少 6 位）"
        show-password
        clearable
        maxlength="100"
      />
      <template #footer>
        <el-button @click="resetDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="resetDialog.loading" @click="submitReset">确定</el-button>
      </template>
    </el-dialog>

    <!-- 生成结果：只显示这一次 -->
    <el-dialog v-model="resultDialog.visible" title="新密码（仅显示一次）" width="440px">
      <div class="pwd-result">
        <code>{{ resultDialog.password }}</code>
        <el-button size="small" text type="primary" @click="copyPassword">复制</el-button>
      </div>
      <p class="dialog-tip">关闭后无法再次查看，请立即转告该用户。</p>
      <template #footer>
        <el-button type="primary" @click="resultDialog.visible = false">我已保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../utils/api.js'

const loading = ref(false)
const loadError = ref('')
const meError = ref('')
// 搜索/角色筛选/分页/刷新可并发触发：序号不匹配的旧响应不得覆盖当前列表与加载态
let usersSeq = 0
const users = ref([])
const total = ref(0)
const currentUserId = ref(null)
// 未确认当前账号前，不知道哪一行是「自己」：改角色/删除一律禁用（后端也会拦，但界面不能装作能点）
const meReady = ref(false)
// 写操作在途标记：防连点弹出多个确认框/发出两次请求
const roleBusyId = ref(null)
const deleteBusyId = ref(null)

function apiErrorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : '请检查网络后重试'
}

const filters = reactive({ q: '', role: '', page: 1, pageSize: 20 })
const hasFilters = computed(() => filters.q.trim() !== '' || filters.role !== '')

function clearFilters() {
  filters.q = ''
  filters.role = ''
  reload()
}

const resetDialog = reactive({
  visible: false, userId: null, username: '', password: '', loading: false,
})
const resultDialog = reactive({ visible: false, password: '' })

// 批量删除：先预览影响面，再执行
const selection = ref([])
const batch = reactive({
  visible: false,
  scope: 'selected',
  selectedIds: [],
  q: '',
  role: '',
  createdBefore: '',
  onlyEmpty: true,
  preview: null,
  confirm: '',
  loading: false,
})

// 预览之后只要条件变了，旧预览与已输入的 DELETE 都不再对应当前范围：
// 必须重新预览，否则「执行删除」会按新条件删掉与屏幕摘要不符的账号
let batchVersion = 0
watch(
  () => [batch.scope, batch.q, batch.role, batch.createdBefore, batch.onlyEmpty],
  () => {
    batch.preview = null
    batch.confirm = ''
    batchVersion += 1
  },
)

function fmtTokens(value) {
  const n = Number(value || 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return String(n)
}

async function loadUsers() {
  const seq = ++usersSeq
  loading.value = true
  try {
    const res = await api.get('/auth/users', {
      params: {
        // 后端 q 的 max_length=50：入口已用 maxlength 拦住，这里再做 trim/slice 兜底
        q: filters.q.trim().slice(0, 50),
        role: filters.role,
        page: filters.page,
        page_size: filters.pageSize,
      },
      silent: true,
    })
    if (seq !== usersSeq) return
    users.value = res.items || []
    total.value = res.total || 0
    loadError.value = ''
  } catch (e) {
    if (seq !== usersSeq) return
    // 不能保留旧列表假装是这次筛选的结果；错误留在页面上并给重试
    users.value = []
    total.value = 0
    loadError.value = `用户列表加载失败：${apiErrorText(e)}`
  } finally {
    if (seq === usersSeq) loading.value = false
  }
}

function reload() {
  filters.page = 1
  loadUsers()
}

async function loadMe() {
  try {
    const me = await api.get('/auth/me', { silent: true })
    currentUserId.value = me.id
    meReady.value = true
    meError.value = ''
  } catch (e) {
    // 身份拿不到时 currentUserId 为 null，行内「不能删除自己/不能改自己角色」判断会失效
    currentUserId.value = null
    meReady.value = false
    meError.value = `当前账号信息加载失败（已暂时禁用改角色与删除）：${apiErrorText(e)}`
  }
}

async function reloadAll() {
  await Promise.all([loadMe(), loadUsers()])
}

async function toggleRole(row) {
  if (roleBusyId.value != null || deleteBusyId.value != null) return
  const target = row.role === 'admin' ? 'user' : 'admin'
  const label = target === 'admin' ? '管理员' : '普通用户'
  roleBusyId.value = row.id
  try {
    await ElMessageBox.confirm(
      `确定将「${row.username}」设为${label}？`,
      '修改角色',
      { type: 'warning', confirmButtonText: '确定', cancelButtonText: '取消' },
    )
  } catch (e) {
    roleBusyId.value = null
    return
  }
  try {
    await api.put(`/auth/users/${row.id}/role`, { role: target })
    ElMessage.success(`已将 ${row.username} 设为${label}`)
    await loadUsers()
  } catch (e) {
    // 后端会拦「最后一个管理员」等情况并给出具体原因
  } finally {
    roleBusyId.value = null
  }
}

function openReset(row) {
  resetDialog.userId = row.id
  resetDialog.username = row.username
  resetDialog.password = ''
  resetDialog.visible = true
}

async function submitReset() {
  if (resetDialog.loading) return
  const pwd = resetDialog.password.trim()
  if (pwd && pwd.length < 6) {
    ElMessage.warning('新密码至少 6 位；留空将自动生成临时密码')
    return
  }
  resetDialog.loading = true
  try {
    const res = await api.post(`/auth/users/${resetDialog.userId}/reset-password`, {
      password: pwd || null,
    })
    resetDialog.visible = false
    resultDialog.password = res.password
    resultDialog.visible = true
  } catch (e) {
    // 拦截器已提示
  } finally {
    resetDialog.loading = false
  }
}

async function copyPassword() {
  try {
    await navigator.clipboard.writeText(resultDialog.password)
    ElMessage.success('已复制')
  } catch (e) {
    ElMessage.warning('浏览器不允许自动复制，请手动选择')
  }
}

async function removeUser(row) {
  if (deleteBusyId.value != null || roleBusyId.value != null) return
  const impact = [
    `会话 ${row.conversations} 条`,
    `简历 ${row.resumes} 份`,
    `文件 ${row.files} 个`,
    `token 记录 ${row.llm_calls} 条`,
  ].join('、')
  deleteBusyId.value = row.id
  try {
    await ElMessageBox.confirm(
      `确定删除「${row.username}」？该账号的${impact}将一并删除，且不可恢复。`,
      '删除账号',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch (e) {
    deleteBusyId.value = null
    return
  }
  try {
    const res = await api.delete(`/auth/users/${row.id}`)
    ElMessage.success(
      `已删除 ${res.username}：会话 ${res.conversations_deleted} 条 / 文件 ${res.files_deleted} 个`,
    )
    // 删掉当前页最后一条时回退一页，避免停在空白页
    if (users.value.length === 1 && filters.page > 1) filters.page -= 1
    await loadUsers()
  } catch (e) {
    // 拦截器已提示
  } finally {
    deleteBusyId.value = null
  }
}

function canSelect(row) {
  return meReady.value && row.id !== currentUserId.value && row.role !== 'admin'
}

function onSelectionChange(rows) {
  selection.value = rows
}

function openBatch(scope) {
  batch.scope = scope
  batch.selectedIds = selection.value.map((row) => row.id)
  batch.q = filters.q
  batch.role = filters.role
  batch.createdBefore = ''
  batch.onlyEmpty = true
  batch.preview = null
  batch.confirm = ''
  batch.visible = true
}

function batchPayload() {
  if (batch.scope === 'selected') {
    return { ids: batch.selectedIds, dry_run: true }
  }
  return {
    q: (batch.q || '').trim().slice(0, 50),
    role: batch.role,
    created_before: batch.createdBefore || null,
    only_empty: batch.onlyEmpty,
    dry_run: true,
  }
}

async function previewBatch() {
  if (batch.loading) return
  if (batch.scope === 'selected' && !batch.selectedIds.length) {
    ElMessage.warning('请先在表格里勾选账号')
    return
  }
  const version = batchVersion
  const payload = batchPayload()
  batch.loading = true
  try {
    const res = await api.post('/auth/users/batch-delete', payload)
    if (version !== batchVersion) {
      ElMessage.info('条件已变化，请重新预览影响')
      return
    }
    batch.preview = res
    batch.confirm = ''
    if (!res.deletable) ElMessage.info('没有可删除的账号（可能都被保护或筛选为空）')
  } catch (e) {
    // 拦截器已提示
  } finally {
    batch.loading = false
  }
}

async function executeBatch() {
  if (batch.loading || batch.confirm !== 'DELETE') return
  if (!batch.preview || !batch.preview.deletable) {
    ElMessage.warning('请先预览影响并确认可删除数量')
    return
  }
  batch.loading = true
  try {
    const res = await api.post('/auth/users/batch-delete', {
      ...batchPayload(),
      dry_run: false,
      confirm: 'DELETE',
    })
    ElMessage.success(`已删除 ${res.deleted} 个账号`)
    batch.visible = false
    selection.value = []
    filters.page = 1
    loadUsers()
  } catch (e) {
    // 拦截器已提示
  } finally {
    batch.loading = false
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.load-error {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
}

.load-error :deep(.el-alert) {
  flex: 1;
}

.zz-page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  margin-bottom: 18px;
}

.zz-page-head h1 {
  margin: 6px 0 6px;
  font-family: var(--zz-font-display);
  font-size: 24px;
  font-weight: 700;
  color: var(--zz-txt);
}

.page-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--zz-txt-3);
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}

.toolbar-right {
  display: flex;
  gap: 8px;
  margin-left: auto;
}

.self-tag {
  margin-left: 6px;
}

.batch-scope {
  margin-bottom: 14px;
}

.batch-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 12px;
}

.batch-summary {
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: var(--zz-radius-sm);
  background: var(--zz-amber-soft);
  font-size: 12.5px;
  line-height: 1.7;
}

.batch-summary p {
  margin: 0;
}

.batch-summary .muted {
  color: var(--zz-txt-3);
}

.confirm-input {
  margin-bottom: 6px;
}

.usage {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  font-size: 12.5px;
  color: var(--zz-txt-3);
}

.usage em {
  font-style: normal;
  color: var(--zz-txt);
  font-variant-numeric: tabular-nums;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.table-empty {
  padding: 16px 0;
  text-align: center;
  font-size: 13px;
  color: var(--zz-txt-3);
}

.table-empty p {
  margin: 0 0 10px;
}

.dialog-tip {
  margin: 0 0 10px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--zz-txt-3);
}

.pwd-result {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: var(--zz-radius-sm);
  background: var(--zz-amber-soft);
}

.pwd-result code {
  font-family: var(--zz-font-mono);
  font-size: 15px;
  letter-spacing: 0.04em;
  color: var(--zz-txt);
}
</style>
