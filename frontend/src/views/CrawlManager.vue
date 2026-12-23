<template>
  <div class="zz-page crawl-page zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Crawl Console</span>
        <h1>采集管理</h1>
        <p>
          关键词与城市候选直接来自库内已采集的数据
          <template v-if="options.state.loaded">
            （<b class="zz-num">{{ options.state.jobTitles.length }}</b> 个岗位名 /
            <b class="zz-num">{{ options.state.cities.length }}</b> 个城市）
          </template>
          ，库里没有的也可以直接输入。
        </p>
      </div>
      <div class="zz-head-actions">
        <el-button size="small" :loading="options.state.loading" @click="reloadOptions">
          <el-icon><Refresh /></el-icon> 同步候选
        </el-button>
      </div>
    </header>

    <!-- 初次 options.load() 失败时只记了 state.error，页面此前只在手动同步后才提示 -->
    <div v-if="options.state.error" class="load-error">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        :title="`采集候选加载失败：${options.state.error}（下拉暂用常用词与默认城市）`"
      />
      <el-button size="small" :loading="options.state.loading" @click="reloadOptions">重试同步候选</el-button>
    </div>

    <!-- 创建任务 -->
    <el-card shadow="never" class="create-card zz-tone tone-blue">
      <template #header>
        <div class="card-head">
          <span>创建采集任务</span>
          <span class="card-sub">每轮采集会按平台策略限速，建议单次 20~200 条</span>
        </div>
      </template>

      <div class="form-grid">
        <div class="field">
          <label>平台</label>
          <el-select v-model="form.platform" @change="onPlatformChange">
            <el-option v-for="p in platforms" :key="p" :label="p" :value="p" />
          </el-select>
          <div v-if="needsLogin" class="form-tip warn">该平台需先预热登录</div>
          <div v-else class="form-tip ok">无需登录，可直接采集</div>
        </div>

        <div class="field">
          <label>目标数量</label>
          <el-input
            v-model.number="form.target_count"
            type="number"
            :min="1"
            :max="1000"
            placeholder="建议 20-200"
          />
          <div class="presets">
            <button
              v-for="item in targetPresets"
              :key="item.value"
              type="button"
              class="preset"
              :class="{ active: form.target_count === item.value }"
              @click="form.target_count = item.value"
            >{{ item.label }}</button>
          </div>
        </div>

        <div class="field">
          <label>浏览器模式</label>
          <div class="switch-line">
            <el-switch v-model="form.headless" />
            <span class="switch-text">{{ form.headless ? '无头（后台运行）' : '可见窗口（便于观察）' }}</span>
          </div>
        </div>

        <div class="field field-actions">
          <label>&nbsp;</label>
          <div class="action-row">
            <el-button type="warning" plain :loading="logining" :disabled="!needsLogin" @click="preheatLogin">
              <el-icon><User /></el-icon> 预热登录
            </el-button>
            <el-button type="primary" :loading="creating" @click="createTask">
              <el-icon><VideoPlay /></el-icon> 开始采集
            </el-button>
            <el-button text :loading="testing" @click="testConnection">
              <el-icon><Connection /></el-icon> 测试连通
            </el-button>
          </div>
        </div>
      </div>

      <div class="form-grid form-grid-lower">
        <div class="field">
          <label>
            关键词
            <span class="label-hint">可多选；选岗位族会自动展开成多个写法（个数按配置，见下方预览）</span>
          </label>
          <el-select
            v-model="form.keywords"
            multiple
            filterable
            allow-create
            default-first-option
            collapse-tags
            collapse-tags-tooltip
            placeholder="输入关键词后回车"
          >
            <!-- 按岗位族：库里同一个岗位有十几种写法（大模型应用开发 / LLM应用工程师 /
                 AIGC应用开发 / Agent开发），只搜一个词永远采不全。选中族名后由后端按
                 CRAWL_KEYWORDS_PER_FAMILY（默认 6）展开成多个搜索词 —— 这里不写死数字，
                 调参后文案才不会跟着说谎；实际展开结果在下方明示，请求量放大要让人先知道。 -->
            <el-option-group
              v-if="familyGroups.length"
              label="按岗位族（选中后自动展开成多个搜索词）"
            >
              <el-option
                v-for="g in familyGroups"
                :key="`family:${g.label}`"
                :label="g.label"
                :value="g.label"
              >
                <span>{{ g.label }}</span>
                <span class="opt-count">{{ g.crawl_keywords.join(' / ') }}</span>
              </el-option>
            </el-option-group>
            <!-- 族内「其余写法」：族名展开只覆盖前几个高频写法，长尾写法在这里单勾。
                 单勾**不会展开**（按原样搜），所以想采全又不想把请求数翻几倍时用这组。 -->
            <el-option-group
              v-if="familyExtraKeywords.length"
              label="岗位族的其他写法（单勾，按原样搜，不展开）"
            >
              <el-option
                v-for="kw in familyExtraKeywords"
                :key="`famkw:${kw}`"
                :label="kw"
                :value="kw"
              />
            </el-option-group>
            <el-option
              v-for="kw in keywordChoices"
              :key="kw"
              :label="kw"
              :value="kw"
            />
          </el-select>
          <p v-if="expandPreview.length" class="label-hint family-preview">
            将按岗位族展开（请求数约等于搜索词数）：
            <b v-for="p in expandPreview" :key="p.label">
              {{ p.label }} → {{ p.words.join('、') }}（{{ p.words.length }} 个）
            </b>
          </p>
        </div>

        <div class="field">
          <label>
            城市
            <span class="label-hint">带数字的是库内已有岗位数</span>
          </label>
          <el-select
            v-model="form.cities"
            multiple
            filterable
            allow-create
            default-first-option
            collapse-tags
            collapse-tags-tooltip
            placeholder="选择或输入城市后回车"
          >
            <el-option
              v-for="c in cityChoices"
              :key="c.value"
              :label="c.label"
              :value="c.value"
            >
              <span>{{ c.label }}</span>
              <span class="opt-count zz-num">{{ c.hasData ? c.count : '暂无' }}</span>
            </el-option>
          </el-select>
        </div>
      </div>
    </el-card>

    <!-- 连通性测试结果 -->
    <el-alert
      v-if="testResult"
      :title="testResult.success ? '连通性测试通过' : '连通性测试失败'"
      :type="testResult.success ? 'success' : 'error'"
      :closable="true"
      show-icon
      class="test-alert"
      @close="testResult = null"
    >
      <template #default>
        <pre class="test-message">{{ testResult.message }}</pre>
      </template>
    </el-alert>

    <!-- 任务列表 -->
    <el-card shadow="never" class="task-card zz-tone tone-teal">
      <template #header>
        <div class="card-head">
          <span>采集任务</span>
          <el-button text size="small" @click="loadTasks()" :loading="loadingTasks">
            <el-icon><Refresh /></el-icon> 刷新
          </el-button>
        </div>
      </template>

      <div v-if="tasksError" class="load-error tasks-error">
        <el-alert type="warning" :closable="false" show-icon :title="tasksError" />
        <el-button size="small" :loading="loadingTasks" @click="loadTasks()">重试加载</el-button>
      </div>

      <el-empty
        v-if="!tasks.length && !loadingTasks"
        :description="tasksError ? '采集任务加载失败，请点击上方重试' : '暂无采集任务'"
      />

      <el-table v-else :data="tasks" v-loading="loadingTasks" style="width: 100%">
        <el-table-column prop="id" label="ID" width="64">
          <template #default="{ row }">
            <span class="zz-num muted-id">#{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="platform" label="平台" width="112">
          <template #default="{ row }">
            <span class="platform-chip" :style="platformChipStyle(row.platform)">
              <i></i>{{ row.platform }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="96">
          <template #default="{ row }">
            <span class="status-pill" :class="'is-' + (row.status || 'pending')">
              <i class="status-dot"></i>{{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="进度" width="190">
          <template #default="{ row }">
            <el-progress
              v-if="row.status === 'running'"
              :percentage="progressOf(row)"
              :stroke-width="8"
              :show-text="false"
              color="var(--zz-signal)"
            />
            <span v-if="row.status === 'running'" class="progress-text zz-num">
              {{ row.collected_count || 0 }} / {{ row.target_count }}
            </span>
            <span v-else class="zz-num">{{ row.collected_count || 0 }} / {{ row.target_count }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="keywords" label="关键词" min-width="200" show-overflow-tooltip />
        <el-table-column prop="cities" label="城市" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="city-text">{{ row.cities || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="error_message" label="错误信息" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.error_message" class="error-text">{{ row.error_message }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="150">
          <template #default="{ row }">
            <span class="time-cell zz-num">{{ formatTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="96" fixed="right">
          <template #default="{ row }">
            <!-- 只有「还会继续跑」的状态才给取消：pending 也算（排队中同样该能停），
                 其余（completed/failed/cancelled）一律给删除，否则取消按钮点了没有意义 -->
            <el-button
              v-if="row.status === 'running' || row.status === 'pending'"
              type="danger"
              size="small"
              text
              :loading="cancellingId === row.id"
              :disabled="!!cancellingId || !!deletingId"
              @click="cancelTask(row.id)"
            >取消</el-button>
            <el-button
              v-else
              type="danger"
              size="small"
              text
              :loading="deletingId === row.id"
              :disabled="!!cancellingId || !!deletingId"
              @click="deleteTask(row)"
            >删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { VideoPlay, Refresh, User, Connection } from '@element-plus/icons-vue'
import api from '../utils/api.js'
import { isLoggedIn as checkIsLoggedIn } from '../utils/auth.js'
import { useJobOptions, DEFAULT_KEYWORDS, DEFAULT_CITIES } from '../composables/useJobOptions.js'
import { platformChipStyle } from '../utils/platform.js'

const router = useRouter()
const options = useJobOptions()

const isLoggedIn = ref(checkIsLoggedIn())
const creating = ref(false)
const logining = ref(false)
const loadingTasks = ref(false)
const testing = ref(false)
const tasks = ref([])
const tasksError = ref('')
const cancellingId = ref(null)
const deletingId = ref(null)
const testResult = ref(null)

/** 爬虫能力清单：这是代码里的适配器，不是库里的数据，所以保持固定 */
const platforms = ['BOSS直聘', '猎聘', '牛客', '实习僧', '智联', '前程无忧']

const targetPresets = [
  { label: '10', value: 10 },
  { label: '20', value: 20 },
  { label: '50', value: 50 },
  { label: '100', value: 100 },
  { label: '150', value: 150 },
  { label: '200', value: 200 },
]

const needsLoginPlatforms = ['BOSS直聘', '猎聘', '智联', '前程无忧']

const form = ref({
  platform: 'BOSS直聘',
  keywords: DEFAULT_KEYWORDS.slice(0, 4),
  cities: DEFAULT_CITIES.slice(0, 4),
  target_count: 50,
  headless: false,
})

const needsLogin = computed(() => needsLoginPlatforms.includes(form.value.platform))

/** 关键词候选：库内真实岗位名 + 高频技能 + 常用词 */
const keywordChoices = computed(() => options.keywordOptions.value)

/**
 * 岗位族：选中族名时后端会展开成 `crawl_keywords` 里的几个写法。
 * 只保留后端给了展开结果的组 —— 老接口没有这个字段时整块不出现。
 */
const familyGroups = computed(() =>
  // 采集页用 crawlFamilyGroups（族表全集，含库里 0 条的族）：
  // 库里没有的族才是最需要去采的，只看「库内已出现的族」会形成死循环 ——
  // 新族永远不出现 → 永远选不到 → 永远采不回来
  (options.crawlFamilyGroups.value || options.jobFamilyGroups.value || []).filter(
    // g.key 为空的是「认不出族」的标题组，塞进族选项只会让人误以为能展开
    (g) => g.key && g.crawl_keywords && g.crawl_keywords.length
  )
)

/**
 * 已选的族名会展开成什么：请求数近似 ×N，必须让人在点「开始采集」之前看见。
 * 只是预览，真正的展开由后端做（一处实现，API 直调也一致）。
 */
const expandPreview = computed(() => {
  const byLabel = new Map(familyGroups.value.map((g) => [g.label, g.crawl_keywords]))
  return (form.value.keywords || [])
    .filter((kw) => byLabel.has(kw))
    .map((kw) => ({ label: kw, words: byLabel.get(kw) }))
})

/**
 * 族内「其余写法」：`all_keywords` 去掉会被自动展开的那几个。
 *
 * 解决的是「按族采集关键词不全」：族名只展开前 N 个高频写法（省请求），
 * 长尾写法（LLM应用工程师 / AIGC应用开发 / 提示词工程师…）以前在界面上根本看不见，
 * 用户以为采全了其实没有。这里把它们列为可单独勾选的词，勾了按原样搜、不展开。
 */
const familyExtraKeywords = computed(() => {
  const out = []
  const seen = new Set()
  for (const g of familyGroups.value) {
    const expanded = new Set(g.crawl_keywords || [])
    for (const w of g.all_keywords || []) {
      if (expanded.has(w) || seen.has(w)) continue
      seen.add(w)
      out.push(w)
    }
  }
  return out
})

/** 城市候选：真实城市按岗位数排序，末尾补齐常用城市（显示为「暂无」） */
const cityChoices = computed(() => options.cityOptions.value)

function errorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : '请检查网络后重试'
}

function onPlatformChange() {
  testResult.value = null
}

async function reloadOptions() {
  await options.refresh()
  if (options.state.error) ElMessage.warning(options.state.error)
  else ElMessage.success(`候选已同步：${options.state.jobTitles.length} 个岗位名 / ${options.state.cities.length} 个城市`)
}

let refreshTimer = null
let prevStatuses = new Map()
// 任务列表请求序号与在途标记：5 秒轮询与慢响应重叠时，
// 旧快照晚到会把任务状态写回更早的值，甚至重复触发「采集完成」提示
let tasksSeq = 0
let tasksInFlight = false
// 卸载闸：离开页面时在途轮询返回后不能再写状态或把「采集完成」提示弹到别的页面
let disposed = false

onMounted(() => {
  disposed = false
  options.load()
  loadTasks()
  refreshTimer = setInterval(() => loadTasks(true), 5000)
})

onUnmounted(() => {
  disposed = true
  if (refreshTimer) clearInterval(refreshTimer)
})

async function testConnection() {
  if (testing.value) return
  testing.value = true
  testResult.value = null
  try {
    const res = await api.get('/jobs/crawl/tasks', { silent: true })
    testResult.value = {
      success: true,
      message: `后端连接正常\n当前有 ${Array.isArray(res) ? res.length : 0} 个采集任务`,
    }
  } catch (e) {
    testResult.value = {
      success: false,
      message: `后端连接失败：${errorText(e)}\n请确认后端已启动 (python main.py)，或稍后重试`,
    }
  } finally {
    testing.value = false
  }
}

async function createTask() {
  if (creating.value) return
  if (!isLoggedIn.value) {
    ElMessage.warning('请先登录后再开始采集')
    router.push('/login')
    return
  }
  if (!form.value.keywords.length) {
    ElMessage.warning('请至少选择一个关键词')
    return
  }
  if (!form.value.cities.length) {
    ElMessage.warning('请至少选择一个城市')
    return
  }
  // 空输入 / 非数字会落到区间提示；50.5 这类小数通过区间但后端 int 校验会 422
  const target = form.value.target_count
  if (!Number.isFinite(target) || target < 1 || target > 1000) {
    ElMessage.warning('目标数量应在 1-1000 之间')
    return
  }
  if (!Number.isInteger(target)) {
    ElMessage.warning('目标数量需为整数')
    return
  }

  creating.value = true
  try {
    const res = await api.post('/jobs/crawl', form.value, { silent: true })
    ElMessage.success(`采集任务 #${res.id} 已创建并启动`)
    loadTasks()
  } catch (e) {
    ElMessage.error(`创建任务失败：${errorText(e)}`)
  } finally {
    creating.value = false
  }
}

async function preheatLogin() {
  if (logining.value) return
  if (!isLoggedIn.value) {
    ElMessage.warning('请先登录')
    return
  }
  if (!needsLogin.value) {
    ElMessage.info(`${form.value.platform} 无需登录，可直接采集`)
    return
  }

  // 先占位再弹确认框：否则连点会叠出多个确认框，用户点一次却开多个浏览器
  logining.value = true
  try {
    await ElMessageBox.confirm(
      `即将打开浏览器进行 ${form.value.platform} 登录。\n\n操作步骤：\n1. 浏览器弹出后，请在浏览器中完成扫码/密码登录\n2. 页面出现「退出登录 / 我的简历」等字样后，系统会自动检测并保存登录态\n3. 最长等待 2 分钟；中途若关掉浏览器，会立即结束并提示是否登录成功\n\n注意：必须检测到登录成功才会保存。若超时或提前关闭窗口而未登录成功，将明确提示失败，需要重新预热——未登录直接采集会采到 0 条。`,
      '预热登录确认',
      {
        confirmButtonText: '开始登录',
        cancelButtonText: '取消',
        type: 'warning',
      }
    )
    // 后端最长等 120 秒（CHECK_TIMEOUT），这里给 130 秒留余量：
    // 比后端短会让前端先超时报错，而浏览器其实还在等用户扫码
    await api.post('/jobs/crawl/login', { platform: form.value.platform }, { timeout: 130000, silent: true })
    ElMessage.success(`${form.value.platform} 登录态已保存，现在可以开始采集`)
  } catch (e) {
    if (e === 'cancel' || e?.message === 'cancel') return
    const status = e.response?.status
    if (status === 408 || e.code === 'ECONNABORTED') {
      ElMessage.warning('登录超时，请重试')
    } else {
      ElMessage.error(`登录失败：${errorText(e)}`)
    }
  } finally {
    logining.value = false
  }
}

async function loadTasks(isPolling = false) {
  if (!isLoggedIn.value) return
  if (!isPolling && loadingTasks.value) return
  // 上一次请求还没回来时轮询直接跳过：重叠的旧快照会覆盖新状态；
  // 手动刷新仍允许并抢占序号，旧轮询响应回来后作废
  if (isPolling && tasksInFlight) return
  tasksInFlight = true
  if (!isPolling) loadingTasks.value = true
  const seq = ++tasksSeq
  try {
    // 5 秒轮询失败不能走拦截器弹窗：那会每 5 秒弹一次错误 toast
    const res = await api.get('/jobs/crawl/tasks', { silent: true })
    if (disposed) return
    if (seq !== tasksSeq) return
    tasks.value = Array.isArray(res) ? res : []
    tasksError.value = ''
    detectTaskFinished()
  } catch (e) {
    if (disposed) return
    if (seq !== tasksSeq) return
    // 保留旧列表，失败原因显示在任务卡片顶部并可重试
    tasksError.value = `采集任务加载失败：${errorText(e)}`
  } finally {
    if (seq === tasksSeq) tasksInFlight = false
    if (!isPolling) loadingTasks.value = false
  }
}

/**
 * 任务从 running 变 completed 时，库里的岗位/城市/岗位名都变了，
 * 顺手刷新一次候选，否则用户下一次建任务看到的还是旧数据。
 */
function detectTaskFinished() {
  let justFinished = false
  for (const task of tasks.value) {
    const prev = prevStatuses.get(task.id)
    if (prev === 'running' && task.status === 'completed') justFinished = true
    prevStatuses.set(task.id, task.status)
  }
  if (justFinished) {
    options.refresh()
    ElMessage.success('采集完成，筛选候选已同步')
  }
}

async function cancelTask(taskId) {
  if (cancellingId.value || deletingId.value) return
  cancellingId.value = taskId
  try {
    // 后端返回的 message 说明真实结果：线程已退出时是「已标记为已取消」，
    // 不能统一写死「已取消」—— 用户会以为采集是被主动停下的，其实进程早没了
    const data = await api.post(`/jobs/crawl/tasks/${taskId}/cancel`, undefined, { silent: true })
    ElMessage.success(data?.message || '已取消')
    await loadTasks()
  } catch (e) {
    ElMessage.error(`取消失败：${errorText(e)}`)
  } finally {
    cancellingId.value = null
  }
}

async function deleteTask(row) {
  if (deletingId.value || cancellingId.value) return
  deletingId.value = row.id
  try {
    try {
      await ElMessageBox.confirm(
        `确定删除采集任务 #${row.id}？该任务采集的 ${row.collected_count || 0} 条岗位将一并删除，且不可恢复。`,
        '删除确认',
        {
          confirmButtonText: '确定删除',
          cancelButtonText: '取消',
          type: 'warning',
        }
      )
    } catch (e) {
      return
    }
    const data = await api.delete(`/jobs/crawl/tasks/${row.id}`, { params: { cascade: true }, silent: true })
    ElMessage.success(`删除成功（岗位 ${data.jobs_deleted || 0} 条）`)
    await options.refresh()
    await loadTasks()
  } catch (e) {
    ElMessage.error(`删除失败：${errorText(e)}`)
  } finally {
    deletingId.value = null
  }
}

function progressOf(row) {
  return Math.min(100, Math.round(((row.collected_count || 0) / (row.target_count || 1)) * 100))
}

function statusLabel(status) {
  const map = {
    pending: '等待中',
    running: '采集中',
    completed: '已完成',
    failed: '失败',
    cancelled: '已取消',
  }
  return map[status] || status || '未知'
}

function formatTime(value) {
  if (!value) return '—'
  return String(value).replace('T', ' ').slice(5, 16)
}
</script>

<style scoped>
.create-card {
  margin-bottom: 16px;
}

.card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.card-sub {
  font-size: 12px;
  font-weight: 400;
  color: var(--zz-txt-3);
}

.form-grid {
  display: grid;
  grid-template-columns: 1.1fr 1fr 0.9fr 1.6fr;
  gap: 16px 18px;
}

.form-grid-lower {
  grid-template-columns: 1fr 1fr;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px dashed var(--zz-line);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.field > label {
  font-family: var(--zz-font-ui);
  font-size: 12px;
  letter-spacing: 0.01em;
  color: var(--zz-txt-3);
  font-weight: 500;
}

.label-hint {
  margin-left: 6px;
  letter-spacing: 0;
  font-weight: 400;
  color: var(--zz-txt-3);
}

/* 族展开预览：让人在点「开始采集」前就知道会多发几倍请求 */
.family-preview {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  margin: 6px 0 0;
  font-size: 12px;
}

.family-preview b {
  font-weight: 500;
  color: var(--zz-txt-2);
}

.field :deep(.el-select),
.field :deep(.el-input) {
  width: 100%;
}

.form-tip {
  font-size: 12px;
}

.form-tip.warn {
  color: var(--el-color-warning);
}

.form-tip.ok {
  color: var(--el-color-success);
}

.presets {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.preset {
  border: 1px solid var(--zz-line);
  background: var(--zz-surface);
  color: var(--zz-ink-soft);
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  cursor: pointer;
  font-family: var(--zz-font-mono);
  transition: all 0.16s ease;
}

.preset:hover {
  border-color: var(--zz-accent);
  color: var(--zz-accent);
}

.preset.active {
  background: var(--zz-signal);
  border-color: var(--zz-signal);
  color: var(--zz-signal-ink);
  font-weight: 700;
}

.switch-line {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-top: 4px;
}

.switch-text {
  font-size: 12px;
  color: var(--zz-ink-soft);
}

.field-actions {
  justify-content: flex-end;
}

.action-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.opt-count {
  float: right;
  margin-left: 20px;
  color: var(--zz-txt-3);
  font-size: 12px;
}

.test-alert {
  margin-bottom: 16px;
}

.test-message {
  margin: 0;
  font-size: 12px;
  white-space: pre-wrap;
  font-family: var(--zz-font-mono);
}

.task-card {
  margin-bottom: 8px;
}

.load-error {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.load-error :deep(.el-alert) {
  flex: 1;
}

.tasks-error {
  margin-bottom: 8px;
}

.muted {
  color: var(--zz-txt-3);
}

.muted-id {
  color: var(--zz-txt-3);
  font-size: 12px;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--zz-ink-regular);
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--zz-txt-3);
}

.status-pill.is-running .status-dot {
  background: var(--el-color-warning);
  box-shadow: 0 0 0 3px rgba(255, 179, 71, 0.18);
  animation: pulse 1.4s ease-in-out infinite;
}

.status-pill.is-completed .status-dot {
  background: var(--el-color-success);
}

.status-pill.is-failed .status-dot {
  background: var(--el-color-danger);
}

.status-pill.is-cancelled .status-dot {
  background: var(--zz-txt-3);
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}

.progress-text {
  display: inline-block;
  margin-left: 8px;
  font-size: 12px;
  color: var(--zz-ink-soft);
}

.city-text {
  color: var(--zz-ink-soft);
  font-size: 12px;
}

.error-text {
  color: var(--el-color-danger);
}

.time-cell {
  color: var(--zz-ink-soft);
  font-size: 12px;
}

@media (max-width: 1200px) {
  .form-grid {
    grid-template-columns: 1fr 1fr;
  }

  .field-actions {
    justify-content: flex-start;
  }
}

@media (max-width: 760px) {
  .form-grid,
  .form-grid-lower {
    grid-template-columns: 1fr;
  }
}
</style>
