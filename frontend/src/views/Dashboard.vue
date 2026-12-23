<template>
  <div class="zz-page dashboard-page zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Overview</span>
        <h1>数据总览</h1>
        <p>
          全库岗位采集概况
          <span v-if="updatedAt" class="updated">· 更新于 {{ updatedAt }}</span>
          <!-- 用量入口：token_usages 之前只写不读，用户看不到自己消耗了多少 -->
          <span v-if="usage" class="usage-hint">
            · 近 {{ usage.days }} 天模型调用 {{ usage.total.requests }} 次 /
            {{ formatTokens(usage.total.total_tokens) }} tokens（估算）
          </span>
        </p>
      </div>
      <div class="zz-head-actions">
        <el-select v-model="palette" size="small" class="palette-select" @change="onPaletteChange">
          <el-option
            v-for="item in paletteList"
            :key="item.key"
            :label="item.label"
            :value="item.key"
          />
        </el-select>
        <el-button size="small" :loading="loading" @click="loadAll">
          <el-icon><Refresh /></el-icon> 刷新数据
        </el-button>
        <el-button size="small" type="primary" @click="$router.push('/jobs')">进入岗位库</el-button>
      </div>
    </header>

    <!-- 局部失败也要说清：图表保留上次结果或为空，时间不能装作刚更新 -->
    <div v-if="loadError" class="load-error">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        :title="loadError"
        description="图表可能仍为上次结果或为空，更新时间未更新"
      />
      <el-button size="small" :loading="loading" @click="loadAll">重试加载</el-button>
    </div>

    <!-- 概览卡片 -->
    <div class="stat-grid">
      <div v-for="card in statCards" :key="card.key" class="stat-card zz-tone" :class="card.tone" :style="{ '--tone': card.color }">
        <div class="stat-top">
          <span class="stat-label">{{ card.label }}</span>
          <span class="stat-icon" :style="{ color: card.color }">
            <el-icon><component :is="card.icon" /></el-icon>
          </span>
        </div>
        <div class="stat-value zz-num">{{ card.value }}</div>
        <div class="stat-foot">{{ card.hint }}</div>
      </div>
    </div>

    <el-row :gutter="16" class="chart-row">
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="chart-card zz-tone tone-violet" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>岗位类型分布</span>
              <span class="card-sub">{{ typeSubtitle }}</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="typeChart" class="chart chart-sm"></div>
            <div v-if="chartEmpty.type" class="chart-empty">
              <el-empty description="暂无岗位类型数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="chart-card zz-tone tone-blue" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>薪资区间分布</span>
              <span class="card-sub">按月等效薪资下限分档（N 薪已折算）</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="salaryDistChart" class="chart chart-sm"></div>
            <div v-if="chartEmpty.salary" class="chart-empty">
              <el-empty description="暂无薪资分布数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="chart-card zz-tone tone-teal" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>招聘量 Top 10 公司</span>
              <span class="card-sub">岗位条数</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="companyChart" class="chart chart-sm"></div>
            <div v-if="chartEmpty.company" class="chart-empty">
              <el-empty description="暂无公司招聘数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="chart-row">
      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-green" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>技能组合 Top 10</span>
              <span class="card-sub">经常同时出现的技能对</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="skillComboChart" class="chart"></div>
            <div v-if="chartEmpty.skill" class="chart-empty">
              <el-empty description="暂无技能组合数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-orange" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>平台对比</span>
              <span class="card-sub">岗位量 / 平均月薪</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="platformCompareChart" class="chart"></div>
            <div v-if="chartEmpty.platform" class="chart-empty">
              <el-empty description="暂无平台对比数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="chart-row">
      <el-col :span="24">
        <el-card shadow="never" class="chart-card zz-tone tone-blue" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>城市岗位分布 Top 10</span>
              <span class="card-sub">点击柱子可直接跳到对应城市的岗位列表</span>
            </div>
          </template>
          <div class="chart-shell">
            <div ref="cityChart" class="chart chart-sm"></div>
            <div v-if="chartEmpty.city" class="chart-empty">
              <el-empty description="暂无城市分布数据" :image-size="64">
                <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
              </el-empty>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Refresh, DataLine, TrendCharts, OfficeBuilding, Aim } from '@element-plus/icons-vue'
import { initChart, chartTheme, barGradient } from '../utils/chart.js'
import { platformColor } from '../utils/platform.js'
import { useTheme } from '../composables/useTheme.js'
import { useChartPalette } from '../composables/useChartPalette.js'
import api from '../utils/api.js'

const router = useRouter()

const loading = ref(false)
const updatedAt = ref('')
const loadError = ref('')
const overview = ref({})
// 个人用量（后端只给本人）：字段是估算值，界面上必须带「估算」字样
const usage = ref(null)
// 各图表是否有数据：无数据时用空态覆盖空白图区并给采集入口（与 loading 遮罩兼容：
// 图表容器始终挂载，ECharts 不会在 display:none 的 0 尺寸容器上初始化）
const chartEmpty = ref({
  type: false,
  salary: false,
  company: false,
  skill: false,
  platform: false,
  city: false,
})

// 首屏/刷新/重试/切主题/换色板都会并发触发 loadAll：序号不匹配的旧响应不得回写数据、图表与加载态
let loadSeq = 0

async function loadUsage(seq = loadSeq) {
  try {
    // 拦截器已把 response.data 解包成响应体；再解构 { data } 会拿到 undefined，用量提示永不显示
    const data = await api.get('/chat/usage/summary', { params: { days: 30 }, silent: true })
    if (seq !== loadSeq) return
    usage.value = data
  } catch {
    if (seq !== loadSeq) return
    usage.value = null // 用量是附加信息，失败不打断总览
  }
}

function formatTokens(n) {
  if (!n) return '0'
  return n >= 10000 ? `${(n / 10000).toFixed(1)} 万` : String(n)
}

const typeChart = ref(null)
const salaryDistChart = ref(null)
const companyChart = ref(null)
const skillComboChart = ref(null)
const platformCompareChart = ref(null)
const cityChart = ref(null)

const chartInstances = []
const resizeHandlers = []
// 刷新时同一个 DOM 上不能重复 init，否则 ECharts 会叠加实例并报 warning
let chartByEl = new WeakMap()

/**
 * 类型图副标题：顺带把「工作方式」的分布说出来。
 * 远程/混合现在是独立维度，不进类型饼图（否则「远程实习」只能二选一），
 * 但它是有价值的信息，压在副标题里比新开一张图更省版面。
 */
const typeSubtitle = computed(() => {
  const modes = overview.value.work_mode_stats || {}
  const extra = Object.entries(modes)
    .filter(([name]) => name && name !== '现场')
    .map(([name, count]) => `${name} ${count}`)
  return extra.length
    ? `用工身份 · ${extra.join(' / ')}`
    : '用工身份：实习 / 校招 / 社招 / 兼职 / 外包'
})

const internshipPercent = computed(() => {
  const total = overview.value.total || 0
  if (!total) return 0
  const intern = overview.value.type_stats?.['实习'] || 0
  return Math.round((intern / total) * 100)
})

// 首次加载中或加载失败时 total 为空：此时显示「—」，不能把「没拿到」显示成真实的 0 / 0%
const hasOverview = computed(() => overview.value.total != null)

function loadErrorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : '请检查网络后重试'
}

const statCards = computed(() => {
  const ready = hasOverview.value
  return [
    {
      key: 'total',
      label: '岗位总数',
      value: ready ? overview.value.total : '—',
      hint: '库内累计采集',
      icon: DataLine,
      tone: 'tone-blue',
      color: 'var(--zz-signal)',
    },
    {
      key: 'today',
      label: '今日新增',
      value: ready ? (overview.value.today_count ?? 0) : '—',
      hint: '自今日 00:00 起',
      icon: TrendCharts,
      tone: 'tone-teal',
      color: 'var(--zz-cyan)',
    },
    {
      key: 'platform',
      label: '采集平台',
      value: ready ? (overview.value.platform_count ?? 0) : '—',
      hint: '至少有一条岗位的平台',
      icon: OfficeBuilding,
      tone: 'tone-violet',
      color: 'var(--zz-violet)',
    },
    {
      key: 'intern',
      label: '实习岗位占比',
      value: ready ? `${internshipPercent.value}%` : '—',
      hint: '实习 / 全部岗位',
      icon: Aim,
      tone: 'tone-orange',
      color: 'var(--zz-amber)',
    },
  ]
})

const { theme } = useTheme()
const { palette, list: paletteList, set: setPaletteKey } = useChartPalette()

// canvas 里的颜色不会跟着 CSS 变量走，切主题后重绘一遍
watch(theme, async () => {
  await nextTick()
  loadAll()
})

// 换期刊色板同样需要重绘
watch(palette, async () => {
  await nextTick()
  loadAll()
})

function onPaletteChange(key) {
  setPaletteKey(key)
}

onMounted(async () => {
  await nextTick()
  await loadAll()
})

onUnmounted(() => {
  chartInstances.forEach((c) => c && c.dispose())
  resizeHandlers.forEach((h) => window.removeEventListener('resize', h))
  chartInstances.length = 0
  resizeHandlers.length = 0
  chartByEl = new WeakMap()
})

async function loadAll() {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  // 刷新/重试/切主题/换色板都走这里：用量提示同步重拉，不 await 以免拖慢总览
  loadUsage(seq)
  // 每次刷新都会重新 mount，旧的 resize 监听要先摘掉，否则累积成多个
  resizeHandlers.forEach((h) => window.removeEventListener('resize', h))
  resizeHandlers.length = 0
  try {
    const tasks = [
      ['岗位概况', loadOverview],
      ['公司排行', loadCompanies],
      ['技能组合', loadSkillCombinations],
      ['平台对比', loadPlatformComparison],
      ['城市分布', loadCities],
    ]
    const results = await Promise.allSettled(tasks.map(([, fn]) => fn(seq)))
    if (seq !== loadSeq) return
    const failed = tasks.filter((_, i) => results[i].status === 'rejected')
    if (failed.length) {
      const reason = results.find((r) => r.status === 'rejected')?.reason
      loadError.value = `部分数据加载失败（${failed.map(([name]) => name).join('、')}）：${loadErrorText(reason)}`
    } else {
      updatedAt.value = new Date().toTimeString().slice(0, 5)
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

/** 统一挂载：每个图表都走这里，避免每处重复写 init/push/resize */
function mount(el, option, onClick) {
  if (!el) return null
  const prev = chartByEl.get(el)
  if (prev) {
    prev.dispose()
    const index = chartInstances.indexOf(prev)
    if (index >= 0) chartInstances.splice(index, 1)
  }
  const chart = initChart(el)
  chart.setOption(option, true)
  if (onClick) chart.on('click', onClick)
  chartInstances.push(chart)
  chartByEl.set(el, chart)
  const handler = () => chart.resize()
  resizeHandlers.push(handler)
  window.addEventListener('resize', handler)
  return chart
}

async function loadOverview(seq) {
  try {
    const data = await api.get('/jobs/stats/dashboard', { silent: true })
    if (seq !== loadSeq) return
    overview.value = data
    const stats = data || {}
    chartEmpty.value.type = Object.keys(stats.type_stats || {}).length === 0
    chartEmpty.value.salary = (stats.salary_distribution || []).length === 0
    await nextTick()
    if (seq !== loadSeq) return
    renderTypeChart()
    renderSalaryDistChart()
  } catch (e) {
    console.error(e)
    throw e
  }
}

function renderTypeChart() {
  const t = chartTheme()
  if (!typeChart.value || !overview.value.type_stats) return
  const data = Object.entries(overview.value.type_stats).map(([name, value]) => ({ name, value }))
  if (!data.length) return
  mount(typeChart.value, {
    color: t.colors,
    tooltip: { trigger: 'item', ...t.tooltip, formatter: '{b}<br/>{c} 条（{d}%）' },
    legend: {
      bottom: 0,
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: t.text, fontSize: 11 },
    },
    series: [
      {
        type: 'pie',
        radius: ['46%', '70%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: t.panel, borderWidth: 3 },
        label: { show: false },
        emphasis: {
          label: { show: true, fontSize: 14, fontWeight: 600, formatter: '{b}\n{c}' },
        },
        data,
      },
    ],
  })
}

function renderSalaryDistChart() {
  const t = chartTheme()
  if (!salaryDistChart.value || !overview.value.salary_distribution) return
  const dist = overview.value.salary_distribution
  mount(salaryDistChart.value, {
    tooltip: { trigger: 'axis', ...t.tooltip },
    grid: { left: 12, right: 16, top: 20, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: dist.map((d) => d.range),
      ...t.axis,
      splitLine: { show: false },
      axisLabel: { ...t.axis.axisLabel, interval: 0, fontSize: 10 },
    },
    yAxis: { type: 'value', ...t.axis },
    series: [
      {
        type: 'bar',
        barWidth: '52%',
        data: dist.map((d) => d.count),
        itemStyle: { color: barGradient(t.colors[0], true), borderRadius: [4, 4, 0, 0] },
      },
    ],
  })
}

async function loadCompanies(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/companies', { params: { top_n: 10 }, silent: true })
    if (seq !== loadSeq) return
    const rows = (data || []).slice(0, 10).reverse()
    chartEmpty.value.company = rows.length === 0
    if (!rows.length) return
    mount(companyChart.value, {
      tooltip: { trigger: 'axis', ...t.tooltip },
      grid: { left: 8, right: 24, top: 12, bottom: 8, containLabel: true },
      xAxis: { type: 'value', ...t.axis },
      yAxis: {
        type: 'category',
        data: rows.map((d) => d.company),
        ...t.axis,
        splitLine: { show: false },
        axisLabel: { ...t.axis.axisLabel, width: 96, overflow: 'truncate' },
      },
      series: [
        {
          type: 'bar',
          barWidth: '56%',
          data: rows.map((d) => d.count),
          itemStyle: { color: barGradient(t.colors[2]), borderRadius: [0, 4, 4, 0] },
          label: { show: true, position: 'right', color: t.text, fontSize: 11 },
        },
      ],
    })
  } catch (e) {
    console.error(e)
    throw e
  }
}

async function loadSkillCombinations(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/skill-combinations', { params: { top_n: 10 }, silent: true })
    if (seq !== loadSeq) return
    const rows = (data || []).slice(0, 10).reverse()
    chartEmpty.value.skill = rows.length === 0
    if (!rows.length) return
    mount(skillComboChart.value, {
      tooltip: { trigger: 'axis', ...t.tooltip },
      grid: { left: 8, right: 28, top: 12, bottom: 8, containLabel: true },
      xAxis: { type: 'value', ...t.axis },
      yAxis: {
        type: 'category',
        data: rows.map((d) => d.skill_pair),
        ...t.axis,
        splitLine: { show: false },
        axisLabel: { ...t.axis.axisLabel, width: 150, overflow: 'truncate' },
      },
      series: [
        {
          type: 'bar',
          barWidth: '56%',
          data: rows.map((d) => d.count),
          itemStyle: { color: barGradient(t.colors[3]), borderRadius: [0, 4, 4, 0] },
        },
      ],
    })
  } catch (e) {
    console.error(e)
    throw e
  }
}

async function loadPlatformComparison(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/platform-comparison', { silent: true })
    if (seq !== loadSeq) return
    chartEmpty.value.platform = !data || !data.length
    if (!data || !data.length) return
    mount(platformCompareChart.value, {
      color: t.colors,
      tooltip: { trigger: 'axis', ...t.tooltip, axisPointer: { type: 'shadow' } },
      legend: {
        bottom: 0,
        icon: 'circle',
        itemWidth: 8,
        itemHeight: 8,
        textStyle: { color: t.text, fontSize: 11 },
      },
      grid: { left: 12, right: 16, top: 20, bottom: 42, containLabel: true },
      xAxis: {
        type: 'category',
        data: data.map((d) => d.platform),
        ...t.axis,
        splitLine: { show: false },
        axisLabel: { ...t.axis.axisLabel, interval: 0, fontSize: 10 },
      },
      yAxis: [
        { type: 'value', name: '岗位数', nameTextStyle: { color: t.textDim, fontSize: 10 }, ...t.axis },
        { type: 'value', name: '元/月', nameTextStyle: { color: t.textDim, fontSize: 10 }, ...t.axis, splitLine: { show: false } },
      ],
      series: [
        {
          name: '岗位数',
          type: 'bar',
          barWidth: '42%',
          // 每根柱子用对应平台的品牌色，跨图也能对上号
          data: data.map((d) => ({
            value: d.count,
            itemStyle: { color: barGradient(platformColor(d.platform), true) },
          })),
          itemStyle: { borderRadius: [4, 4, 0, 0] },
        },
        {
          name: '平均月等效下限',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 6,
          data: data.map((d) => d.avg_salary_min),
          itemStyle: { color: t.colors[4] },
          lineStyle: { width: 2 },
        },
        {
          name: '平均月等效上限',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 6,
          data: data.map((d) => d.avg_salary_max),
          itemStyle: { color: t.colors[1] },
          lineStyle: { width: 2, type: 'dashed' },
        },
      ],
    })
  } catch (e) {
    console.error(e)
    throw e
  }
}

async function loadCities(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/cities', { params: { top_n: 10 }, silent: true })
    if (seq !== loadSeq) return
    chartEmpty.value.city = !data || !data.length
    if (!data || !data.length) return
    mount(
      cityChart.value,
      {
        tooltip: { trigger: 'axis', ...t.tooltip, formatter: '{b}<br/>{c} 个岗位' },
        grid: { left: 12, right: 20, top: 20, bottom: 8, containLabel: true },
        xAxis: {
          type: 'category',
          data: data.map((d) => d.city),
          ...t.axis,
          splitLine: { show: false },
          axisLabel: { ...t.axis.axisLabel, interval: 0 },
        },
        yAxis: { type: 'value', ...t.axis },
        series: [
          {
            type: 'bar',
            barWidth: '46%',
            data: data.map((d) => d.count),
            itemStyle: { color: barGradient(t.colors[0], true), borderRadius: [4, 4, 0, 0] },
            emphasis: { itemStyle: { color: t.colors[2] } },
          },
        ],
      },
      (params) => {
        // 图 → 表的联动：点城市直接带筛选条件跳到岗位库
        if (params?.name) router.push({ path: '/jobs', query: { city: params.name } })
      }
    )
  } catch (e) {
    console.error(e)
    throw e
  }
}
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

.updated {
  color: var(--zz-txt-3);
  font-family: var(--zz-font-ui);
}

.usage-hint {
  color: var(--zz-txt-3);
  font-family: var(--zz-font-ui);
  font-variant-numeric: tabular-nums;
}

/* ---------- 概览卡 ---------- */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

/* 卡片做成「仪表读数面板」：直角标记 + 一层极淡的信号色扫光 */
/* 榆视卡：顶部主题色边 + 顶部同色淡底，白卡片不再一片惨白 */
.stat-card {
  position: relative;
  padding: 18px 18px 16px;
  background: linear-gradient(180deg, var(--tone-tint, var(--zz-panel)) 0%, var(--zz-panel) 66%);
  border: 1px solid var(--zz-line);
  border-top: 3px solid var(--tone, var(--zz-signal));
  border-radius: var(--zz-radius);
  overflow: hidden;
  transition: border-color 0.24s ease, transform 0.24s ease;
}

.stat-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  width: 46px;
  height: 3px;
  background: var(--tone, var(--zz-signal));
}

.stat-card::after {
  content: '';
  position: absolute;
  right: 0;
  bottom: 0;
  width: 46px;
  height: 1px;
  background: var(--zz-line-strong);
}

.stat-card:hover {
  transform: translateY(-2px);
  border-color: var(--zz-line-strong);
}

.stat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.stat-label {
  font-family: var(--zz-font-ui);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.02em;
  color: var(--zz-txt-3);
}

.stat-icon {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  background: var(--tone-tint, var(--zz-panel-2));
  color: var(--tone, var(--zz-txt-3));
}

.stat-value {
  margin-top: 14px;
  font-family: var(--zz-font-display);
  font-size: 38px;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1;
  color: var(--zz-txt);
}

.stat-foot {
  margin-top: 8px;
  font-family: var(--zz-font-ui);
  font-size: 11.5px;
  letter-spacing: 0.01em;
  color: var(--zz-txt-3);
}

/* ---------- 图表卡 ---------- */
.chart-row {
  margin-bottom: 16px;
}

.chart-card :deep(.el-card__body) {
  padding: 10px 14px 14px;
}

.card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.card-sub {
  font-size: 11.5px;
  font-weight: 400;
  color: var(--zz-txt-3);
}

.palette-select {
  width: 148px;
}

.chart {
  height: 300px;
}

.chart-sm {
  height: 280px;
}

.chart-shell {
  position: relative;
}

/* 空态覆盖图区而不是卸载图表容器：容器保持可测量，ECharts 不会在 0 尺寸上初始化 */
.chart-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--zz-panel);
  z-index: 1;
}

@media (max-width: 1100px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .stat-grid {
    grid-template-columns: 1fr;
  }
}
</style>
