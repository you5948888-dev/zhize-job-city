<template>
  <div class="zz-page stats-page zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Analytics</span>
        <h1>统计分析</h1>
        <p>点击任意柱子或扇区，可直接带着该条件跳到岗位库</p>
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
          <el-icon><Refresh /></el-icon> 刷新统计
        </el-button>
      </div>
    </header>

    <div v-if="loadError" class="load-error">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        :title="loadError"
        description="图表可能仍为上次结果或为空，刷新未完成"
      />
      <el-button size="small" :loading="loading" @click="loadAll">重试加载</el-button>
    </div>

    <el-row :gutter="16" class="chart-row">
      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-blue" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>各平台岗位数量</span>
              <span class="card-sub">点击扇区跳到该平台岗位</span>
            </div>
          </template>
          <div v-show="!empty.platforms" ref="platformChart" class="chart"></div>
          <el-empty v-if="empty.platforms" description="暂无平台数据" :image-size="80">
            <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
          </el-empty>
        </el-card>
      </el-col>

      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-green" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>热门技能 Top 15</span>
              <span class="card-sub">按岗位出现频次</span>
            </div>
          </template>
          <div v-show="!empty.skills" ref="skillChart" class="chart"></div>
          <el-empty v-if="empty.skills" description="暂无技能数据" :image-size="80">
            <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
          </el-empty>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="chart-row">
      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-teal" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>城市岗位分布</span>
              <span class="card-sub">点击城市查看岗位</span>
            </div>
          </template>
          <div v-show="!empty.cities" ref="cityChart" class="chart"></div>
          <el-empty v-if="empty.cities" description="暂无城市数据" :image-size="80">
            <el-button size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
          </el-empty>
        </el-card>
      </el-col>

      <el-col :xs="24" :md="12">
        <el-card shadow="never" class="chart-card zz-tone tone-orange" v-loading="loading">
          <template #header>
            <div class="card-head">
              <span>各城市月薪分布</span>
              <span class="card-sub">{{ salarySub }}</span>
            </div>
          </template>

          <!-- 维度筛选：大类与用工身份是正交维度，可以叠加（「杭州后端 · 校招」） -->
          <div class="salary-filters">
            <el-select
              v-model="salaryFamily"
              size="small"
              clearable
              placeholder="全部大类"
              class="salary-filter"
            >
              <el-option
                v-for="f in salaryFamilies"
                :key="f.key"
                :label="f.name"
                :value="f.key"
              />
            </el-select>
            <el-select
              v-model="salaryJobType"
              size="small"
              clearable
              placeholder="全部用工身份"
              class="salary-filter"
            >
              <el-option v-for="t in SALARY_JOB_TYPES" :key="t" :label="t" :value="t" />
            </el-select>
          </div>

          <div v-show="!empty.salary" ref="salaryChart" class="chart"></div>
          <el-empty v-if="empty.salary" :description="salaryEmptyText" :image-size="80">
            <el-button v-if="salaryFamily || salaryJobType" size="small" @click="clearSalaryFilters">清空筛选</el-button>
            <el-button v-else size="small" @click="$router.push('/crawl')">去采集岗位</el-button>
          </el-empty>
          <p v-if="salaryHint" class="salary-hint">{{ salaryHint }}</p>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, ref, reactive, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Refresh } from '@element-plus/icons-vue'
import api from '../utils/api.js'
import { initChart, chartTheme, barGradient } from '../utils/chart.js'
import { platformColor } from '../utils/platform.js'
import { useTheme } from '../composables/useTheme.js'
import { useChartPalette } from '../composables/useChartPalette.js'

const router = useRouter()
const loading = ref(false)
const loadError = ref('')
const empty = reactive({ platforms: false, skills: false, cities: false, salary: false })

// ---- 薪资图的维度筛选 ----
// 与后端 `schemas/job.py` 的 JOB_TYPES 对齐（5 值）。顺序按人群规模，社招在前
const SALARY_JOB_TYPES = ['社招', '校招', '实习', '兼职', '外包']
// 与后端 `advisor/contract.DEFAULT_MIN_N` 对齐：低于这个数打星号，不装成「一个分布」
const SALARY_MIN_N = 20

const salaryFamily = ref('')
const salaryJobType = ref('')
const salaryFamilies = ref([])      // 只含「有薪资样本」的族，由 /stats/salary/families 提供
const salaryUnclassified = ref(0)   // 未归类但有薪资的条数：选具体族时会被排除
const salaryCityCount = ref(0)
const salaryWeakCount = ref(0)
// 本图里做过「月等效折算」的原始行数（13/14/15 薪 → ×N/12）。
// 必须披露：岗位表里的薪资是月基薪，读者拿它对中位数会永远差 8%~25%
const salaryAdjustedCount = ref(0)
// 无筛选时的城市集合：用来算「筛掉之后有几个城市消失了」，否则用户分不清
// 「这个城市没有该大类岗位」和「有但样本不足没画」
let salaryBaselineCities = null
// 上次取族清单时用的用工身份：变了才重取，避免每次重绘都多打一次接口
let salaryFamiliesForType = null
// 薪资维度请求序号：切筛选/切主题并发时，过期响应会把旧族清单或旧城市数据写回页面
let salarySeq = 0
// 整页重载序号：切主题/换色板/刷新/重试并发触发 loadAll 时，旧平台/技能/城市响应不得回写
let loadSeq = 0

const salarySub = computed(() => {
  const scope = []
  if (salaryFamily.value) {
    const hit = salaryFamilies.value.find((f) => f.key === salaryFamily.value)
    scope.push(hit ? hit.name : salaryFamily.value)
  }
  if (salaryJobType.value) scope.push(salaryJobType.value)
  const prefix = scope.length ? `${scope.join(' · ')} · ` : ''
  return `${prefix}P25–P75 / 中位数 · 元每月（已按年发薪月数折算） · 仅统计样本 ≥ 3 条的城市`
})

const salaryEmptyText = computed(() => (
  salaryFamily.value || salaryJobType.value
    ? '当前筛选下暂无薪资数据，可清空筛选查看全部'
    : '暂无薪资数据'
))

function clearSalaryFilters() {
  salaryFamily.value = ''
  salaryJobType.value = ''
}

function loadErrorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : '请检查网络后重试'
}

const salaryHint = computed(() => {
  const lines = []
  if (salaryAdjustedCount.value > 0) {
    lines.push(`已把 ${salaryAdjustedCount.value} 条 N 薪岗位折算为月等效（月基薪 × 月数 ÷ 12）`)
  }
  if (salaryFamily.value && salaryUnclassified.value > 0) {
    lines.push(`已排除 ${salaryUnclassified.value} 条未归类岗位（标题认不出大类）`)
  }
  if (salaryFamily.value && salaryBaselineCities) {
    const missing = salaryBaselineCities.size - salaryCityCount.value
    if (missing > 0) lines.push(`另有 ${missing} 个城市样本不足 3 条，未展示`)
  }
  if (salaryWeakCount.value > 0) {
    lines.push(`* 表示样本不足 ${SALARY_MIN_N} 条，代表值波动较大，仅供参考`)
  }
  return lines.join(' · ')
})

const platformChart = ref(null)
const skillChart = ref(null)
const cityChart = ref(null)
const salaryChart = ref(null)

const chartInstances = []
const resizeHandlers = []
let chartByEl = new WeakMap()

const { theme } = useTheme()
const { palette, list: paletteList, set: setPaletteKey } = useChartPalette()

// canvas 不会跟着 CSS 变量改色，切主题后重绘一次
watch(theme, async () => {
  await nextTick()
  loadAll()
})

// 换期刊色板同理，需要重绘才能生效
watch(palette, async () => {
  await nextTick()
  loadAll()
})

// 维度筛选只重画薪资图，其余三张与筛选无关，不该跟着发请求
watch([salaryFamily, salaryJobType], async ([, jobType]) => {
  const seq = ++salarySeq
  loadError.value = ''
  if (jobType !== salaryFamiliesForType) {
    try {
      await loadSalaryFamilies(jobType, seq)
    } catch (e) {
      // 已被更新的筛选取代：错误也属于那轮，不写进当前页面
      if (seq !== salarySeq) return
      loadError.value = `薪资筛选选项加载失败：${loadErrorText(e)}`
      return
    }
    if (seq !== salarySeq) return
    // 换身份后原族可能一条样本都没有：清空选择让它回到「全部大类」，
    // 否则用户会停在一张空图前，而界面上明明是选中的
    if (salaryFamily.value
      && !salaryFamilies.value.some((f) => f.key === salaryFamily.value)) {
      salaryFamily.value = ''
      return              // 上面这次赋值会再触发一轮 watch，本次不重复请求
    }
  }
  if (seq !== salarySeq) return
  try {
    await loadSalaryStats(seq)
  } catch (e) {
    if (seq !== salarySeq) return
    loadError.value = `薪资分布加载失败：${loadErrorText(e)}`
  }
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
  // 本次重载拿一个序号：期间若修改了薪资筛选，旧的薪资请求不得再写回
  const salaryToken = ++salarySeq
  resizeHandlers.forEach((h) => window.removeEventListener('resize', h))
  resizeHandlers.length = 0
  try {
    // 族清单先于薪资图：副标题要显示族的中文名，且筛选后可能把失效的族清空
    const tasks = [
      ['薪资选项', () => loadSalaryFamilies(undefined, salaryToken)],
      ['平台分布', loadPlatformStats],
      ['技能排行', loadSkillStats],
      ['城市分布', loadCityStats],
    ]
    const results = await Promise.allSettled(tasks.map(([, fn]) => fn(seq)))
    if (seq !== loadSeq) return
    const failed = tasks.filter((_, i) => results[i].status === 'rejected')
    const reasons = results.filter((r) => r.status === 'rejected').map((r) => r.reason)
    // 筛选已变：薪资图由筛选 watcher 接管，这里不再用旧 token 发请求
    if (salaryToken === salarySeq) {
      try {
        await loadSalaryStats(salaryToken)
      } catch (e) {
        failed.push(['薪资分布'])
        reasons.push(e)
      }
    }
    if (seq !== loadSeq) return
    if (failed.length) {
      loadError.value = `部分数据加载失败（${failed.map(([name]) => name).join('、')}）：${loadErrorText(reasons[0])}`
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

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

function goJobs(query) {
  router.push({ path: '/jobs', query })
}

async function loadPlatformStats(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/platforms', { silent: true })
    if (seq !== loadSeq) return
    if (!data || !data.length) {
      empty.platforms = true
      return
    }
    empty.platforms = false
    await nextTick()
    if (seq !== loadSeq) return
    mount(
      platformChart.value,
      {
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
            radius: ['42%', '68%'],
            center: ['50%', '44%'],
            itemStyle: { borderColor: t.panel, borderWidth: 2 },
            // 平台份额极不均衡（BOSS 一家占八成），常驻标签会叠在一起，
            // 只留交互态标签，静态信息交给底部图例
            label: { show: false },
            labelLine: { show: false },
            emphasis: {
              scale: true,
              scaleSize: 6,
              label: {
                show: true,
                formatter: '{b}\n{c} 条',
                fontSize: 12,
                fontWeight: 600,
                color: '#e9eef4',
              },
            },
            // 平台扇区用各平台 App 的品牌色，看颜色就知道是哪家
            data: data.map((d) => ({
              name: d.platform,
              value: d.count,
              itemStyle: { color: platformColor(d.platform) },
            })),
          },
        ],
      },
      (params) => params?.name && goJobs({ platform: params.name })
    )
  } catch (e) {
    console.error(e)
    throw e
  }
}

async function loadSkillStats(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/skills', { params: { top_n: 15 }, silent: true })
    if (seq !== loadSeq) return
    if (!data || !data.length) {
      empty.skills = true
      return
    }
    empty.skills = false
    await nextTick()
    if (seq !== loadSeq) return
    const rows = data.slice().reverse()
    mount(
      skillChart.value,
      {
        tooltip: { trigger: 'axis', ...t.tooltip, formatter: '{b}<br/>{c} 个岗位' },
        grid: { left: 8, right: 32, top: 12, bottom: 8, containLabel: true },
        xAxis: { type: 'value', ...t.axis },
        yAxis: {
          type: 'category',
          data: rows.map((d) => d.skill),
          ...t.axis,
          splitLine: { show: false },
          axisLabel: { ...t.axis.axisLabel, width: 110, overflow: 'truncate' },
        },
        series: [
          {
            type: 'bar',
            barWidth: '58%',
            data: rows.map((d) => d.count),
            itemStyle: { color: barGradient(t.colors[3]), borderRadius: [0, 4, 4, 0] },
            label: { show: true, position: 'right', color: t.textDim, fontSize: 10 },
          },
        ],
      },
      (params) => params?.name && goJobs({ skill: params.name })
    )
  } catch (e) {
    console.error(e)
    throw e
  }
}

async function loadCityStats(seq) {
  const t = chartTheme()
  try {
    const data = await api.get('/jobs/stats/cities', { params: { top_n: 15 }, silent: true })
    if (seq !== loadSeq) return
    if (!data || !data.length) {
      empty.cities = true
      return
    }
    empty.cities = false
    await nextTick()
    if (seq !== loadSeq) return
    mount(
      cityChart.value,
      {
        tooltip: { trigger: 'axis', ...t.tooltip, formatter: '{b}<br/>{c} 个岗位' },
        grid: { left: 12, right: 16, top: 20, bottom: 8, containLabel: true },
        xAxis: {
          type: 'category',
          data: data.map((d) => d.city),
          ...t.axis,
          splitLine: { show: false },
          axisLabel: { ...t.axis.axisLabel, interval: 0, rotate: 30 },
        },
        yAxis: { type: 'value', ...t.axis },
        series: [
          {
            type: 'bar',
            barWidth: '48%',
            data: data.map((d) => d.count),
            itemStyle: { color: barGradient(t.colors[0], true), borderRadius: [4, 4, 0, 0] },
            emphasis: { itemStyle: { color: t.colors[2] } },
          },
        ],
      },
      (params) => params?.name && goJobs({ city: params.name })
    )
  } catch (e) {
    console.error(e)
    throw e
  }
}

/** 大类下拉的选项：只含「有薪资样本」的族，避免选到空图 */
async function loadSalaryFamilies(jobType = salaryJobType.value, seq = salarySeq) {
  try {
    const data = await api.get('/jobs/stats/salary/families', {
      params: jobType ? { job_type: jobType } : {},
      silent: true,
    })
    // 过期响应：筛选已又改过，旧族清单写进去会让下拉与图对不上
    if (seq !== salarySeq) return
    salaryFamilies.value = data?.families || []
    salaryUnclassified.value = data?.unclassified || 0
    salaryFamiliesForType = jobType
  } catch (e) {
    console.error(e)
    if (seq !== salarySeq) return
    throw e
  }
}

async function loadSalaryStats(seq = salarySeq) {
  const t = chartTheme()
  try {
    const params = {}
    if (salaryFamily.value) params.family = salaryFamily.value
    if (salaryJobType.value) params.job_type = salaryJobType.value
    const data = (await api.get('/jobs/stats/salary', { params, silent: true })) || []
    // 过期响应：期间切了筛选/重载，旧数据会覆盖当前筛选下的图与说明数字
    if (seq !== salarySeq) return

    // 无筛选时记一份基线：后面才能说清「筛掉之后少了几个城市」，
    // 否则「城市消失了」和「这个城市没有该大类岗位」在界面上无法区分
    if (!salaryFamily.value && !salaryJobType.value) {
      salaryBaselineCities = new Set(data.map((d) => d.city))
    }
    salaryCityCount.value = data.length
    salaryWeakCount.value = data.filter((d) => d.sufficient === false).length
    salaryAdjustedCount.value = data.reduce((sum, d) => sum + (d.months_adjusted || 0), 0)

    if (!data.length) {
      empty.salary = true
      return
    }
    empty.salary = false
    await nextTick()
    // nextTick 期间可能又切了筛选：渲染前再确认一次，避免旧薪资图盖住新筛选
    if (seq !== salarySeq) return

    const bandColor = t.colors[2]
    // P25–P75 用「透明底座 + 差值堆叠」画成区间带：两个独立柱子会被读成
    // 「这个城市的薪资有两档」，而区间表达的是「中间 50% 落在哪」
    const bandBase = data.map((d) => ({ value: d.p25 ?? 0 }))
    const bandSpan = data.map((d) => ({
      value: d.p25 != null && d.p75 != null ? Math.max(0, d.p75 - d.p25) : 0,
      itemStyle: {
        color: bandColor,
        // 样本不足时降透明度：留着可见（否则用户以为没数据），
        // 但不给「这条线很确切」的观感
        opacity: d.sufficient === false ? 0.22 : 0.5,
        borderRadius: [3, 3, 0, 0],
      },
    }))
    const p50 = data.map((d) => ({
      value: d.median,
      itemStyle: { color: d.sufficient === false ? t.textDim : bandColor },
      symbolSize: d.sufficient === false ? 5 : 7,
    }))

    mount(
      salaryChart.value,
      {
        // 完全自定义 tooltip：区间带是两条堆叠柱，series.value 读出来只是差值，
        // 真正想给人看的是 P25 / P75 / P50 / n 这几个数
        tooltip: {
          trigger: 'axis',
          ...t.tooltip,
          axisPointer: { type: 'shadow' },
          formatter: (items) => {
            const row = data[items?.[0]?.dataIndex ?? 0] || {}
            const weak = row.sufficient === false ? `，不足 ${SALARY_MIN_N} 条` : ''
            const lines = [`${row.city}（样本 ${row.count ?? 0} 条${weak}）`]
            if (row.p25 != null && row.p75 != null) {
              lines.push(`P25–P75：${Math.round(row.p25)} – ${Math.round(row.p75)} 元/月`)
            }
            lines.push(`中位数 P50：${Math.round(row.median ?? 0)} 元/月`)
            if (row.mean_mid != null) {
              lines.push(`均值（与 P50 同源）：${Math.round(row.mean_mid)} 元/月`)
            }
            lines.push(
              `平均下限/上限：${Math.round(row.avg_min ?? 0)} / ${Math.round(row.avg_max ?? 0)} 元/月`,
            )
            return lines.join('<br/>')
          },
        },
        legend: {
          bottom: 0,
          icon: 'circle',
          itemWidth: 8,
          itemHeight: 8,
          textStyle: { color: t.text, fontSize: 11 },
          // 只给三项进图例：区间带的两条堆叠柱不该出现在图例里
          data: ['中位数 P50', '平均下限', '平均上限'],
          // 均值与分位不同源（上下限各自均值 vs 月中点分位），默认关闭；
          // 并排常显会被读成「均值 vs 中位数」的分布差别
          selected: { 平均下限: false, 平均上限: false },
        },
        grid: { left: 12, right: 16, top: 24, bottom: 48, containLabel: true },
        xAxis: {
          type: 'category',
          data: data.map((d) => d.city),
          ...t.axis,
          splitLine: { show: false },
          axisLabel: {
            ...t.axis.axisLabel,
            interval: 0,
            rotate: 30,
            // 星号比「把柱子调浅」更容易被看见，也与图下方的说明一一对应
            formatter: (value, index) => (data[index]?.sufficient === false ? `${value}*` : value),
          },
        },
        yAxis: { type: 'value', name: '元/月', nameTextStyle: { color: t.textDim, fontSize: 10 }, ...t.axis },
        series: [
          {
            name: 'P25',
            type: 'bar',
            stack: 'band',
            barWidth: '34%',
            data: bandBase,
            silent: true,
            tooltip: { show: false },
            itemStyle: { color: 'transparent' },
          },
          {
            name: 'P25–P75',
            type: 'bar',
            stack: 'band',
            barWidth: '34%',
            data: bandSpan,
            tooltip: { show: false },
          },
          {
            // 中位数才是「典型岗位给多少」，均值会被少数高薪岗拉偏（实测兼职 2 条就能拉爆）
            name: '中位数 P50',
            type: 'line',
            smooth: true,
            data: p50,
            lineStyle: { width: 2, color: bandColor },
            itemStyle: { color: bandColor },
          },
          {
            name: '平均下限',
            type: 'bar',
            barWidth: '20%',
            data: data.map((d) => d.avg_min),
            itemStyle: { color: barGradient(t.colors[4], true), borderRadius: [3, 3, 0, 0] },
          },
          {
            name: '平均上限',
            type: 'bar',
            barWidth: '20%',
            data: data.map((d) => d.avg_max),
            itemStyle: { color: barGradient(t.colors[1], true), borderRadius: [3, 3, 0, 0] },
          },
        ],
      },
      (params) => params?.name && goJobs({ city: params.name })
    )
  } catch (e) {
    console.error(e)
    if (seq !== salarySeq) return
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
  font-size: 11px;
  font-weight: 400;
  color: var(--zz-txt-3);
}

.palette-select {
  width: 148px;
}

/* ---------- 薪资图的维度筛选 ---------- */
.salary-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
}

.salary-filter {
  width: 132px;
}

/* 口径与样本量的说明：字号压到最小，但必须在图旁边而不是 tooltip 里 ——
   不看 tooltip 的人占了大多数，而「这些数字代表什么」不能靠悬停才知道 */
.salary-hint {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--zz-txt-4);
}

.chart {
  height: 300px;
}
</style>
