/**
 * 岗位筛选选项的单一数据源。
 *
 * 背景：「岗位浏览」的筛选、采集管理的「关键词/城市」、个性化推荐的偏好城市，
 * 原先各自维护一份写死的城市/关键词数组，库里采到新城市、新岗位名之后，
 * 这些下拉里永远看不到 —— 用户以为「没同步」，实际是前端根本没去问后端。
 *
 * 现在统一从这里取：拉一次 /api/jobs/filter-options，会话内共享，
 * 超过 STALE_MS 自动视为过期（采集完成后可主动 refresh）。
 *
 * 约束：接口失败时保留上一次数据，只标记 error，不能把下拉清空。
 */
import { reactive, computed } from 'vue'
import api from '../utils/api.js'

/** 常用城市：库里还没有数据时仍然让用户能选（采集是「先选后采」） */
export const DEFAULT_CITIES = [
  '北京', '上海', '深圳', '广州', '杭州', '成都', '南京', '武汉',
  '西安', '苏州', '长沙', '重庆', '天津', '郑州', '青岛', '厦门',
]

/** 常用采集关键词：库里没有匹配岗位时的兜底候选 */
export const DEFAULT_KEYWORDS = [
  '大模型应用开发', 'AI应用开发', 'Agent开发', '智能体开发',
  '大模型算法工程师', 'AI工程师', '大模型工程师', 'RAG开发',
  'LangChain开发', 'LLM应用开发', 'AIGC开发', 'Python开发',
  '算法工程师', '后端开发', '数据分析',
]

/**
 * 兜底枚举：只在接口失败且从未成功加载过时用。
 * 真源是后端 services/salary_parser.py 的 JOB_TYPES / WORK_MODES ——
 * 前端曾经自己写死一份 3 项，结果 Dashboard 饼图有「外包/兼职/远程」、
 * 下拉里没有，选了必定 0 条。这里只是断网时的最后一块遮羞布，别往里加业务规则。
 */
const DEFAULT_JOB_TYPES = ['实习', '校招', '社招', '兼职', '外包']
const DEFAULT_WORK_MODES = ['现场', '混合', '远程']
const STALE_MS = 60 * 1000

const state = reactive({
  loading: false,
  loaded: false,
  error: '',
  updatedAt: 0,

  platforms: [],
  platformCounts: {},
  cities: [],
  cityCounts: {},
  jobTitles: [],
  // 族分组视图：筛选下拉用（同族归组，选中值仍是原写法），
  // 与 jobTitles（采集关键词，精确写法）分开，互不影响
  jobFamilyGroups: [],
  crawlFamilyGroups: [],
  skills: [],
  educations: [],
  experiences: [],
  jobTypes: DEFAULT_JOB_TYPES,
  workModes: DEFAULT_WORK_MODES,
  companySizes: [],
})

let inflight = null
let requestSeq = 0

/**
 * 失败原因：超时 / 429 窗宽 / 后端 message 或字符串 detail / 网络失败可读回退。
 * 请求走 silent 后，拦截器不再弹全局 toast，由调用页就地展示该原因。
 */
function optionErrorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请检查网络后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  if (typeof detail === 'string' && detail.trim()) {
    const details = data?.details || {}
    if (error?.response?.status === 429 && details.window_seconds) {
      return `${detail}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
    }
    return detail
  }
  return '筛选选项加载失败，请检查网络后重试'
}

/** 去重合并，保持先出现的顺序（真实数据在前，兜底候选在后） */
function mergeUnique(...groups) {
  const seen = new Set()
  const out = []
  for (const group of groups) {
    for (const item of group || []) {
      const value = typeof item === 'string' ? item : item?.value
      if (!value || seen.has(value)) continue
      seen.add(value)
      out.push(value)
    }
  }
  return out
}

async function load(force = false) {
  const fresh = state.loaded && Date.now() - state.updatedAt < STALE_MS
  if (!force && fresh) return state
  // 普通调用复用已在途请求；强制刷新（采集完成 / 删除后）必须发新请求：
  // 复用旧请求会把它在操作前拉到的旧候选当成最新结果，还盖上新的 updatedAt，
  // 60 秒内都不再重拉，新岗位名/城市看不到
  if (!force && inflight) return inflight
  const seq = ++requestSeq
  state.loading = true
  const request = api
    .get('/jobs/filter-options', { silent: true })
    .then((data) => {
      // 已被更新的强制刷新取代：旧响应不得覆盖新候选
      if (seq !== requestSeq) return state
      state.platforms = data.platforms || []
      state.platformCounts = data.platform_counts || {}
      state.cities = data.cities || []
      state.cityCounts = data.city_counts || {}
      state.jobTitles = data.job_titles || []
      state.jobFamilyGroups = data.job_family_groups || []
      // 采集页专用：族表全集（含库里 0 条的族）。老接口没有这个字段时，
      // 采集页会退回 jobFamilyGroups —— 少几个候选，但不至于整块消失
      state.crawlFamilyGroups = data.crawl_family_groups || []
      state.skills = data.skills || []
      state.educations = data.educations || []
      state.experiences = data.experiences || []
      state.jobTypes = (data.job_types && data.job_types.length ? data.job_types : DEFAULT_JOB_TYPES)
      state.workModes = (data.work_modes && data.work_modes.length ? data.work_modes : DEFAULT_WORK_MODES)
      state.companySizes = data.company_sizes || []
      state.loaded = true
      state.error = ''
      state.updatedAt = Date.now()
      return state
    })
    .catch((e) => {
      if (seq !== requestSeq) return state
      // 保留旧数据，只记错误：接口抖一下不该让筛选框变成空白；
      // 展示由各页面的 error 提示条/文案负责（请求已 silent，避免双弹）
      state.error = optionErrorText(e)
      return state
    })
    .finally(() => {
      if (seq !== requestSeq) return
      state.loading = false
      inflight = null
    })

  inflight = request
  return inflight
}

/**
 * 城市候选项：真实城市按岗位数降序，再补上「库里还没有」的常用城市。
 * count 为 0 的项在下拉里显示为灰色提示，避免和真实数据混淆。
 */
function cityChoices({ includeDefaults = true } = {}) {
  const list = includeDefaults ? mergeUnique(state.cities, DEFAULT_CITIES) : [...state.cities]
  return list.map((city) => ({
    value: city,
    label: city,
    count: state.cityCounts[city] || 0,
    hasData: !!state.cityCounts[city],
  }))
}

/** 采集关键词候选：库里出现过的岗位名 + 高频技能 + 常用词 */
function keywordChoices() {
  return mergeUnique(state.jobTitles, state.skills, DEFAULT_KEYWORDS)
}

export function useJobOptions() {
  const cityOptions = computed(() => cityChoices())
  const cityOptionsWithData = computed(() => cityChoices({ includeDefaults: false }))
  const keywordOptions = computed(() => keywordChoices())
  /**
   * 岗位筛选下拉：按族分组（不是合并）。
   * 后端没返回分组视图时退回一层「全部岗位」的分组（老接口兼容），不让下拉变空。
   */
  const jobFamilyGroups = computed(() => {
    const groups = state.jobFamilyGroups || []
    if (groups.length) return groups
    return [{ label: '全部岗位', count: 0, titles: state.jobTitles.map((t) => ({ value: t, count: 0 })) }]
  })
  /**
   * 采集页的岗位族候选：族表全集（含库里 0 条的族）。
   *
   * 与筛选下拉**故意不同源**：筛选只能给库内有的族（选 0 条的族会筛出空列表），
   * 而采集要的正是「库里还没有的族」—— 不给候选就只能手输关键词，
   * 手输的词又不会展开成同族写法，新族永远采不进来。
   * 老接口没有 `crawl_family_groups` 时退回筛选那份，退化成旧行为而不是空列表。
   */
  const crawlFamilyGroups = computed(() =>
    (state.crawlFamilyGroups && state.crawlFamilyGroups.length
      ? state.crawlFamilyGroups
      : state.jobFamilyGroups) || []
  )
  const platformOptions = computed(() =>
    mergeUnique(state.platforms).map((p) => ({
      value: p,
      label: p,
      count: state.platformCounts[p] || 0,
    }))
  )
  const isEmpty = computed(() => state.loaded && state.jobTitles.length === 0)

  return {
    state,
    load,
    refresh: () => load(true),
    cityOptions,
    cityOptionsWithData,
    keywordOptions,
    jobFamilyGroups,
    crawlFamilyGroups,
    platformOptions,
    isEmpty,
  }
}
