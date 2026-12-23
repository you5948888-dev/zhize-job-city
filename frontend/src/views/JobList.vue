<template>
  <div class="zz-page job-page zz-rise">
    <!-- 页头：一眼看清「有多少数据、能做什么」 -->
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Job Library</span>
        <h1>岗位库</h1>
        <p>
          共 <b class="zz-num">{{ total }}</b> 条命中岗位
          <template v-if="options.state.loaded">
            · 库内覆盖 <b class="zz-num">{{ options.state.cities.length }}</b> 个城市 /
            <b class="zz-num">{{ options.state.platforms.length }}</b> 个平台
          </template>
          <span v-if="activeChips.length"> · 已启用 {{ activeChips.length }} 个筛选条件</span>
        </p>
      </div>
      <div class="zz-head-actions">
        <el-button size="small" :loading="options.state.loading" @click="reloadOptions">
          <el-icon><Refresh /></el-icon> 同步筛选项
        </el-button>
        <el-button size="small" :loading="exporting === 'csv'" :disabled="!!exporting" @click="exportData('csv')">导出 CSV</el-button>
        <el-button size="small" type="primary" :loading="exporting === 'excel'" :disabled="!!exporting" @click="exportData('excel')">导出 Excel</el-button>
        <el-button
          v-if="isAdmin"
          size="small"
          type="danger"
          plain
          :loading="batchDeleting"
          :disabled="selectedJobs.length === 0 || batchDeleting"
          @click="batchDelete"
        >
          <el-icon><Delete /></el-icon> 批量删除{{ selectedJobs.length ? ` (${selectedJobs.length})` : '' }}
        </el-button>
        <el-button v-if="isAdmin" size="small" type="warning" plain @click="openCleanup">
          按日期清理
        </el-button>
      </div>
    </header>

    <!-- 筛选区：下拉全部可搜索，岗位/关键词/技能还能直接输入新值 -->
    <section class="filter-panel zz-tone tone-blue">
      <div class="filter-grid">
        <!-- 岗位族：直接按族过滤（命中入库时算好的 jobs.job_family），
             不必在「岗位」下拉里逐条翻同族写法。族是上位条件，
             选中后自动清掉具体岗位，避免「族 + 族外岗位」筛出 0 条 -->
        <div class="field">
          <label>岗位族</label>
          <el-select
            v-model="filters.job_family"
            filterable
            clearable
            placeholder="全部岗位族"
            @change="onFamilyChange"
          >
            <el-option
              v-for="g in familyOptions"
              :key="g.value"
              :label="g.label"
              :value="g.value"
            />
          </el-select>
        </div>

        <div class="field field-wide">
          <label>岗位</label>
          <!-- 一个控件两档用法：
               ① 直接点族节点 = 按族筛选（落到 filters.job_family）；
               ② 展开族再点写法 = 按具体标题筛选（落到 filters.job_title）。
               30 个族 × 每族几十种写法，全展开是几百项，所以族默认折叠。
               两者的互斥映射在 titlePick 里，避免「族 + 族外岗位」交集为空。 -->
          <el-tree-select
            v-model="titlePick"
            :data="jobTitleTree"
            :filter-node-method="filterJobTitleNode"
            :render-after-expand="false"
            filterable
            allow-create
            default-first-option
            clearable
            check-strictly
            placeholder="选岗位族，或展开选具体岗位"
          />
        </div>

        <div class="field">
          <label>关键词</label>
          <el-input
            v-model="filters.keyword"
            clearable
            placeholder="岗位 / 公司 / 技能"
            @keyup.enter="searchJobs"
          />
        </div>

        <div class="field">
          <label>城市</label>
          <el-select v-model="filters.city" filterable allow-create clearable placeholder="全部城市">
            <el-option
              v-for="c in cityChoices"
              :key="c.value"
              :label="c.label"
              :value="c.value"
            >
              <span>{{ c.label }}</span>
              <span class="opt-count zz-num">{{ c.count }}</span>
            </el-option>
          </el-select>
        </div>

        <div class="field">
          <label>平台</label>
          <el-select v-model="filters.platform" filterable clearable placeholder="全部平台">
            <el-option
              v-for="p in options.platformOptions.value"
              :key="p.value"
              :label="p.label"
              :value="p.value"
            >
              <span>{{ p.label }}</span>
              <span class="opt-count zz-num">{{ p.count }}</span>
            </el-option>
          </el-select>
        </div>

        <div class="field">
          <label>类型</label>
          <el-select v-model="filters.job_type" filterable clearable placeholder="不限">
            <el-option v-for="t in options.state.jobTypes" :key="t" :label="t" :value="t" />
          </el-select>
        </div>

        <div class="field">
          <label>工作方式</label>
          <el-select v-model="filters.work_mode" filterable clearable placeholder="不限">
            <el-option v-for="m in options.state.workModes" :key="m" :label="m" :value="m" />
          </el-select>
        </div>

        <div class="field">
          <label>经验</label>
          <el-select v-model="filters.experience" filterable clearable placeholder="不限">
            <el-option v-for="e in options.state.experiences" :key="e" :label="e" :value="e" />
          </el-select>
        </div>

        <div class="field">
          <label>学历</label>
          <el-select v-model="filters.education" filterable clearable placeholder="不限">
            <el-option v-for="e in options.state.educations" :key="e" :label="e" :value="e" />
          </el-select>
        </div>

        <div class="field">
          <label>技能</label>
          <el-select
            v-model="filters.skill"
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="选热门技能或输入"
          >
            <el-option v-for="s in options.state.skills" :key="s" :label="s" :value="s" />
          </el-select>
        </div>

        <div class="field field-salary">
          <label>月薪</label>
          <div class="salary-range">
            <el-input-number
              v-model="filters.salary_min"
              :min="0"
              :step="1000"
              :controls="false"
              placeholder="最低"
            />
            <span class="range-dash">—</span>
            <el-input-number
              v-model="filters.salary_max"
              :min="0"
              :step="1000"
              :controls="false"
              placeholder="最高"
            />
          </div>
        </div>
      </div>

      <div class="filter-footer">
        <div class="filter-hint">
          <template v-if="options.state.error">
            <span class="hint-error">筛选项同步失败：{{ options.state.error }}</span>
            <el-button
              type="primary"
              link
              size="small"
              :loading="options.state.loading"
              @click="reloadOptions"
            >重试同步筛选项</el-button>
          </template>
          <template v-else>
            下拉均支持输入检索；岗位、关键词、技能还可以直接输入库中暂未出现的值
          </template>
        </div>
        <div class="filter-actions">
          <el-button type="primary" :loading="loading" @click="searchJobs">
            <el-icon><Search /></el-icon> 查询
          </el-button>
          <el-button @click="resetFilters">重置</el-button>
        </div>
      </div>
    </section>

    <!-- 已生效条件：用 chip 展示，逐个可摘 -->
    <div v-if="activeChips.length" class="active-bar">
      <span class="active-label">当前筛选</span>
      <el-tag
        v-for="chip in activeChips"
        :key="chip.key"
        closable
        effect="plain"
        class="active-chip"
        @close="clearChip(chip.key)"
      >{{ chip.label }}</el-tag>
      <el-button text size="small" class="clear-all" @click="resetFilters">清空全部</el-button>
    </div>

    <!-- 从个性化推荐跳转过来时定位到的岗位 -->
    <div v-if="highlightJob" class="highlight-banner">
      <el-icon class="hl-icon"><Aim /></el-icon>
      <span class="hl-label">定位岗位</span>
      <strong class="hl-title">{{ highlightJob.job_title }}</strong>
      <span class="hl-company">{{ highlightJob.company }}</span>
      <el-tag size="small" effect="plain">{{ highlightJob.city }}</el-tag>
      <span class="hl-salary zz-num">{{ highlightJob.salary || '薪资面议' }}</span>
      <a v-if="highlightJob.job_url" :href="highlightJob.job_url" target="_blank" class="hl-link">原始页面</a>
      <el-button text size="small" class="hl-close" @click="clearHighlight">取消定位</el-button>
    </div>

    <!-- 结果表 -->
    <el-card class="table-card zz-tone tone-blue" shadow="never">
      <template #header>
        <div class="table-header">
          <div class="table-title">
            <span>筛选结果</span>
            <span class="table-count zz-num">{{ total }}</span>
          </div>
          <div class="table-tools">
            <el-select v-model="sortValue" size="small" class="sort-select">
              <el-option
                v-for="s in sortOptions"
                :key="s.value"
                :label="s.label"
                :value="s.value"
              />
            </el-select>
            <el-button size="small" text @click="searchJobs">
              <el-icon><Refresh /></el-icon> 刷新
            </el-button>
          </div>
        </div>
      </template>

      <div v-if="searchError" class="search-error-bar">
        <span>
          {{ searchError }}<template v-if="jobs.length">；下方仍为上一次成功加载的结果</template>
        </span>
        <el-button type="primary" link size="small" @click="searchJobs">重试搜索</el-button>
      </div>

      <el-table
        :data="jobs"
        v-loading="loading"
        stripe
        style="width: 100%"
        max-height="calc(100vh - 420px)"
        :row-class-name="rowClassName"
        @selection-change="onSelectionChange"
      >
        <template #empty>
          <el-empty :description="searchError || '没有符合条件的岗位'">
            <el-button v-if="searchError" type="primary" @click="searchJobs">重试搜索</el-button>
            <el-button v-else @click="resetFilters">清空筛选条件</el-button>
          </el-empty>
        </template>

        <el-table-column v-if="isAdmin" type="selection" width="44" fixed />
        <el-table-column prop="platform" label="平台" width="108" fixed>
          <template #default="{ row }">
            <span class="platform-chip" :style="platformChipStyle(row.platform)">
              <i></i>{{ row.platform }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="job_title" label="岗位名称" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <a v-if="row.job_url" :href="row.job_url" target="_blank" class="job-link">{{ row.job_title }}</a>
            <span v-else class="job-title-plain">{{ row.job_title }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="company" label="公司" min-width="150" show-overflow-tooltip />
        <el-table-column prop="city" label="城市" width="86">
          <template #default="{ row }">
            <span class="city-cell">{{ row.city || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="salary" label="薪资" width="126">
          <template #default="{ row }">
            <span class="salary-cell zz-num">{{ row.salary || '面议' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="job_type" label="类型" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.job_type" size="small" :type="jobTypeTag(row.job_type)" effect="plain">{{ row.job_type }}</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="work_mode" label="工作方式" width="92">
          <template #default="{ row }">
            <!-- 「现场」是绝大多数，标成灰色文字；只有混合/远程值得一眼看见 -->
            <el-tag
              v-if="row.work_mode && row.work_mode !== '现场'"
              size="small"
              type="success"
              effect="plain"
            >{{ row.work_mode }}</el-tag>
            <span v-else class="muted">{{ row.work_mode || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="education" label="学历" width="80">
          <template #default="{ row }">
            <span>{{ row.education || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="experience" label="经验" width="92">
          <template #default="{ row }">
            <span>{{ row.experience || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="skills" label="技能标签" min-width="220">
          <template #default="{ row }">
            <span v-if="!parseSkills(row.skills).length" class="muted">—</span>
            <template v-else>
              <el-tag
                v-for="skill in parseSkills(row.skills)"
                :key="skill"
                size="small"
                type="info"
                effect="plain"
                class="skill-tag"
              >{{ skill }}</el-tag>
              <span v-if="skillOverflow(row.skills)" class="skill-more zz-num">+{{ skillOverflow(row.skills) }}</span>
            </template>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="采集时间" width="128">
          <template #default="{ row }">
            <span class="time-cell zz-num">{{ formatDate(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="isAdmin" label="操作" width="76" fixed="right">
          <template #default="{ row }">
            <el-button
              type="danger"
              size="small"
              text
              :loading="deletingJobId === row.id"
              :disabled="!!deletingJobId"
              @click="deleteJob(row)"
            >删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="filters.page"
          v-model:page-size="filters.page_size"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="searchJobs"
          @size-change="onPageSizeChange"
        />
      </div>
    </el-card>

    <!-- 按日期清理：岗位有时效性，过期 JD 会让岗位数 / 薪资样本 / 技能词频一起虚高 -->
    <el-dialog v-model="cleanup.visible" title="按日期清理岗位" width="560px" append-to-body>
      <el-alert type="warning" :closable="false" show-icon style="margin-bottom: 14px;">
        过期岗位会让「岗位数 / 薪资样本 / 技能词频」一起虚高。请先预览命中条数，删除后不可恢复。
      </el-alert>
      <el-form label-width="100px">
        <el-form-item label="删除方式">
          <el-radio-group v-model="cleanup.mode" @change="resetPreview">
            <el-radio-button label="day">指定某天</el-radio-button>
            <el-radio-button label="range">日期范围</el-radio-button>
            <el-radio-button label="older">N 天前</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="cleanup.mode === 'day'" label="入库日期">
          <el-date-picker
            v-model="cleanup.day"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            @change="resetPreview"
          />
        </el-form-item>
        <el-form-item v-else-if="cleanup.mode === 'range'" label="入库区间">
          <el-date-picker
            v-model="cleanup.range"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            @change="resetPreview"
          />
        </el-form-item>
        <el-form-item v-else label="早于">
          <el-input-number v-model="cleanup.days" :min="1" :max="3650" @change="resetPreview" />
          <span style="margin-left: 8px;">天前入库</span>
        </el-form-item>
        <el-form-item label="限定范围">
          <el-select
            v-model="cleanup.platform"
            clearable
            placeholder="全部平台"
            style="width: 150px;"
            @change="resetPreview"
          >
            <el-option v-for="p in options.state.platforms" :key="p" :label="p" :value="p" />
          </el-select>
          <el-select
            v-model="cleanup.city"
            filterable
            clearable
            placeholder="全部城市"
            style="width: 150px; margin-left: 8px;"
            @change="resetPreview"
          >
            <el-option v-for="c in options.state.cities" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
      </el-form>

      <div
        v-if="cleanup.preview"
        style="margin-top: 4px; padding: 10px 12px; border-radius: 8px; background: var(--el-fill-color-lighter, #f5f7fa); max-height: 180px; overflow: auto;"
      >
        <p style="margin: 0 0 6px;">
          命中 <b class="zz-num">{{ cleanup.preview.count }}</b> 条
          <span style="color: var(--el-text-color-secondary); font-size: 12px;">
            （{{ cleanup.preview.condition }}）
          </span>
        </p>
        <!-- 时间口径：绝大多数岗位没有发布日期，清理实际按入库时间走。
             不说清楚，用户会以为删掉的是「过期岗位」 -->
        <p
          v-if="cleanup.preview.date_basis"
          style="margin: 0 0 8px; font-size: 12px; color: var(--el-text-color-secondary);"
        >
          {{ cleanup.preview.date_basis.note }}
        </p>
        <ul
          v-if="cleanup.preview.samples.length"
          style="margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.7;"
        >
          <li v-for="s in cleanup.preview.samples" :key="s.id">
            {{ s.job_title }} · {{ s.company }} · {{ s.city }}
            <span style="color: var(--el-text-color-secondary);">{{ s.created_at }}</span>
          </li>
        </ul>
        <p v-else style="margin: 0; color: var(--el-text-color-secondary);">没有符合条件的岗位</p>
      </div>

      <template #footer>
        <el-button @click="cleanup.visible = false">取消</el-button>
        <el-button :loading="cleanup.loading" :disabled="cleanupDeleting" @click="previewCleanup">预览条数</el-button>
        <el-button
          type="danger"
          :loading="cleanupDeleting"
          :disabled="cleanup.loading || cleanupDeleting || !cleanup.preview || !cleanup.preview.count"
          @click="confirmCleanup"
        >
          删除 {{ cleanup.preview?.count || 0 }} 条
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Search, Refresh, Aim } from '@element-plus/icons-vue'
import api from '../utils/api.js'
import { clearAuth, getToken, isAdmin as checkIsAdmin } from '../utils/auth.js'
import { useJobOptions } from '../composables/useJobOptions.js'
import { platformChipStyle } from '../utils/platform.js'

const route = useRoute()
const router = useRouter()
const options = useJobOptions()

const isAdmin = ref(checkIsAdmin())
const loading = ref(false)
const jobs = ref([])
const total = ref(0)
const selectedJobs = ref([])
const highlightId = ref(null)
const highlightJob = ref(null)
// 高亮岗位详情请求序号：快速切换/清空高亮时丢弃过期响应，避免横幅标题与当前定位不一致
let highlightSeq = 0
const searchError = ref('')
// 搜索请求序号：连续改筛选/翻页时旧响应晚到不得覆盖新结果与分页
let searchSeq = 0
const exporting = ref('')
const deletingJobId = ref(null)
const batchDeleting = ref(false)
const cleanupDeleting = ref(false)

// 统一错误原因：后端 message 或字符串 detail（429 附窗宽）/ 超时 / 网络失败可读回退
function errorText(error, fallback = '请检查网络后重试') {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const status = error?.response?.status
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  if (typeof detail === 'string' && detail.trim()) {
    const details = data?.details || {}
    if (status === 429 && details.window_seconds) {
      return `${detail}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
    }
    return detail
  }
  if (status) return `${fallback} (${status})`
  return fallback
}

/** 与后端 JobFilter 一一对应的筛选条件 */
function createFilters() {
  return {
    platform: '',
    city: '',
    job_family: '',
    job_title: '',
    keyword: '',
    education: '',
    experience: '',
    job_type: '',
    work_mode: '',
    skill: '',
    salary_min: null,
    salary_max: null,
    page: 1,
    page_size: 20,
    sort_by: 'created_at',
    sort_order: 'desc',
  }
}

const filters = reactive(createFilters())

const sortOptions = [
  { label: '最新采集', value: 'created_at:desc' },
  { label: '薪资从高到低', value: 'salary_max:desc' },
  { label: '薪资从低到高', value: 'salary_min:asc' },
  { label: '最新入库', value: 'id:desc' },
]

const sortValue = computed({
  get: () => `${filters.sort_by}:${filters.sort_order}`,
  set: (value) => {
    const [by, order] = String(value).split(':')
    filters.sort_by = by
    filters.sort_order = order
    filters.page = 1
    searchJobs()
  },
})

const FAMILY_TOKEN = '__family__:'

/**
 * 岗位族 → 写法 的两层树。
 *
 * 族节点**可选**：点它就是「按族筛选」。族名不能直接当标题 LIKE
 * （`like_safe_aliases` 会剔除裸英文别名，「后端开发」搜不到「Java开发」），
 * 所以族节点选中的值先编码成 `__family__:<key>`，再由 `titlePick` 拆到
 * `filters.job_family` 上，由后端按 `jobs.job_family` 列精确过滤。
 */
const jobTitleTree = computed(() =>
  options.jobFamilyGroups.value.map((g) => {
    // 认不出族的标题会自成一组（key 为空，组名就是标题原文）。这类组只有 1 个写法，
    // 再套一层「展开才能选」等于让用户为了一个选项多点一次 —— 直接当叶子。
    if (!g.key || g.titles.length <= 1) {
      const only = g.titles[0] || { value: g.label, count: g.count }
      return {
        value: only.value,
        label: only.count ? `${only.value}（${only.count}）` : only.value,
        familyLabel: g.label,
      }
    }
    return {
      value: `${FAMILY_TOKEN}${g.key}`,
      label: g.count ? `${g.label}（${g.count}）` : g.label,
      children: g.titles.map((t) => ({
        value: t.value,
        label: t.count ? `${t.value}（${t.count}）` : t.value,
        familyLabel: g.label,
      })),
    }
  }),
)

/**
 * 「岗位」树的取值映射：族节点 → `filters.job_family`，具体写法 → `filters.job_title`。
 *
 * 两者互斥是刻意的：留着「后端开发」又选「大模型应用开发」，交集为空，
 * 用户只会觉得筛选坏了。清空时两个一起清，避免控件回显和实际条件不一致。
 */
const titlePick = computed({
  get() {
    return filters.job_family ? `${FAMILY_TOKEN}${filters.job_family}` : filters.job_title
  },
  set(value) {
    const raw = typeof value === 'string' ? value : ''
    if (!raw) {
      filters.job_family = ''
      filters.job_title = ''
      return
    }
    if (raw.startsWith(FAMILY_TOKEN)) {
      filters.job_family = raw.slice(FAMILY_TOKEN.length)
      filters.job_title = ''
      return
    }
    filters.job_title = raw
    filters.job_family = ''
  },
})

/**
 * 「岗位族」下拉的选项：只取能认出来的族（key 为空的是未归类标题组），
 * 带库内条数，按条数多的排前面 —— 与「岗位」下拉同源（`job_family_groups`）。
 */
const familyOptions = computed(() =>
  (options.jobFamilyGroups.value || [])
    .filter((g) => g.key)
    .map((g) => ({
      value: g.key,
      name: g.label,
      label: g.count ? `${g.label}（${g.count}）` : g.label,
    })),
)

/**
 * 选族后清掉具体岗位：族是上位条件，两者同时留着多半筛出 0 条
 * （选了「后端开发」又留着「大模型应用开发」，交集为空，看起来像 bug）。
 */
function onFamilyChange(value) {
  if (value) filters.job_title = ''
}

/**
 * 搜索时「族名命中」要保留整族。
 *
 * 只按标题自身匹配的话，输入「后端」会得到一个空的后端开发节点 ——
 * 族名对上了，但每种写法里都没有「后端」二字，看起来像这个族没数据。
 */
function filterJobTitleNode(value, data) {
  if (!value) return true
  const kw = String(value).toLowerCase()
  const self = String(data.label || '').toLowerCase()
  const family = String(data.familyLabel || '').toLowerCase()
  return self.includes(kw) || (family !== '' && family.includes(kw))
}

/** 城市候选：库里有真实数据时只列真实城市，避免给用户 0 结果的假选项 */
const cityChoices = computed(() => {
  const real = options.cityOptionsWithData.value
  return real.length ? real : options.cityOptions.value
})

const activeChips = computed(() => {
  const chips = []
  const push = (key, label) => chips.push({ key, label })
  if (filters.job_family) {
    // chip 里用族名而不是 key（backend → 后端开发）
    const g = familyOptions.value.find((f) => f.value === filters.job_family)
    push('job_family', `岗位族：${g ? g.name : filters.job_family}`)
  }
  if (filters.job_title) push('job_title', `岗位：${filters.job_title}`)
  if (filters.keyword) push('keyword', `关键词：${filters.keyword}`)
  if (filters.city) push('city', `城市：${filters.city}`)
  if (filters.platform) push('platform', `平台：${filters.platform}`)
  if (filters.job_type) push('job_type', `类型：${filters.job_type}`)
  if (filters.work_mode) push('work_mode', `工作方式：${filters.work_mode}`)
  if (filters.experience) push('experience', `经验：${filters.experience}`)
  if (filters.education) push('education', `学历：${filters.education}`)
  if (filters.skill) push('skill', `技能：${filters.skill}`)
  if (filters.salary_min !== null && filters.salary_min !== undefined && filters.salary_min !== '') {
    push('salary_min', `月薪 ≥ ${filters.salary_min}`)
  }
  if (filters.salary_max !== null && filters.salary_max !== undefined && filters.salary_max !== '') {
    push('salary_max', `月薪 ≤ ${filters.salary_max}`)
  }
  return chips
})

const QUERY_KEYS = ['platform', 'city', 'job_family', 'job_title', 'keyword', 'job_type', 'work_mode', 'experience', 'education', 'skill']

onMounted(async () => {
  options.load()
  readQuery()
  await searchJobs()
})

// 从统计页点城市柱、从推荐页点「查看详情」时，本页可能已经挂载，
// 只靠 onMounted 读 query 会没反应，所以这里跟着路由变化再同步一次
watch(
  () => route.query,
  () => {
    if (readQuery()) {
      filters.page = 1
      searchJobs()
    }
  }
)

/** 把 URL query 灌进筛选条件，返回是否发生了变化 */
function readQuery() {
  const query = route.query || {}
  let changed = false
  for (const key of QUERY_KEYS) {
    const raw = Array.isArray(query[key]) ? query[key][0] : query[key]
    // URL 里没带的条件要清空：从 /jobs?city=杭州 点侧栏回 /jobs，或浏览器前进后退到无参地址时，
    // 只写非空值会留下旧筛选，地址栏与列表对不上，刷新后才恢复
    const next = typeof raw === 'string' ? raw : ''
    if (next !== filters[key]) {
      filters[key] = next
      changed = true
    }
  }
  const rawHighlight = Array.isArray(query.highlight) ? query.highlight[0] : query.highlight
  const hl = Number(rawHighlight)
  if (hl) {
    if (hl !== highlightId.value) {
      highlightId.value = hl
      loadHighlight(hl)
    }
  } else if (highlightId.value != null) {
    highlightSeq += 1
    highlightId.value = null
    highlightJob.value = null
  }
  return changed
}

async function loadHighlight(id) {
  const seq = ++highlightSeq
  try {
    // silent：岗位可能已被清理，404 只静默放弃定位，不能让全局拦截器弹一条 toast
    const job = await api.get(`/jobs/${id}`, { silent: true })
    if (seq !== highlightSeq) return
    highlightJob.value = job
  } catch {
    if (seq !== highlightSeq) return
    // 岗位可能已被删除，静默放弃定位即可
    highlightJob.value = null
  }
}

function clearHighlight() {
  highlightSeq += 1
  highlightId.value = null
  highlightJob.value = null
  const query = { ...route.query }
  delete query.highlight
  router.replace({ query })
}

async function reloadOptions() {
  await options.refresh()
  if (options.state.error) ElMessage.warning(options.state.error)
  else ElMessage.success(`筛选项已同步：${options.state.cities.length} 城 / ${options.state.jobFamilyGroups.length} 个岗位族`)
}

function buildParams() {
  const params = { ...filters }
  Object.keys(params).forEach((key) => {
    if (params[key] === '' || params[key] === null || params[key] === undefined) delete params[key]
  })
  return params
}

async function searchJobs() {
  const seq = ++searchSeq
  loading.value = true
  searchError.value = ''
  try {
    const data = await api.post('/jobs/search', buildParams(), { silent: true })
    // 请求期间筛选又变了：过期结果不得覆盖当前列表，URL 也不由它回写
    if (seq !== searchSeq) return
    jobs.value = data.items || []
    total.value = data.total || 0
    syncQuery()
  } catch (e) {
    if (seq !== searchSeq) return
    // 不能只 console.error：旧列表与旧 total 留在页面上会被当成这次的结果
    searchError.value = `岗位搜索失败：${errorText(e)}`
  } finally {
    if (seq === searchSeq) loading.value = false
  }
}

/** 筛选条件写回 URL：刷新、收藏、发给同事都能复现同一屏结果 */
function syncQuery() {
  const query = {}
  for (const key of QUERY_KEYS) {
    if (filters[key]) query[key] = filters[key]
  }
  if (highlightId.value) query.highlight = String(highlightId.value)
  const same = JSON.stringify(query) === JSON.stringify(route.query || {})
  if (!same) router.replace({ query }).catch(() => {})
}

function onPageSizeChange() {
  filters.page = 1
  searchJobs()
}

function resetFilters() {
  Object.assign(filters, createFilters())
  highlightSeq += 1
  highlightId.value = null
  highlightJob.value = null
  selectedJobs.value = []
  router.replace({ query: {} }).catch(() => {})
  searchJobs()
}

function clearChip(key) {
  if (key === 'salary_min' || key === 'salary_max') filters[key] = null
  else filters[key] = ''
  filters.page = 1
  searchJobs()
}

function parseSkills(skills) {
  if (!skills) return []
  // 历史数据里的分隔符不统一：分号、逗号、顿号、竖线都出现过
  return String(skills)
    .split(/[;；,，、|]/)
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 4)
}

function skillOverflow(skills) {
  if (!skills) return 0
  const all = String(skills).split(/[;；,，、|]/).map((s) => s.trim()).filter(Boolean)
  return all.length > 4 ? all.length - 4 : 0
}

async function exportData(format) {
  if (exporting.value) return
  exporting.value = format
  try {
    const token = getToken()
    const resp = await fetch(`/api/jobs/export/${format}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(buildParams()),
    })

    if (!resp.ok) {
      if (resp.status === 401) {
        // 与 api.js 拦截器同口径：会话过期清登录态并回登录页
        clearAuth()
        window.location.href = '/login'
        return
      }
      let errData = null
      try {
        errData = await resp.json()
      } catch {}
      ElMessage.error(errorText({ response: { status: resp.status, data: errData } }, '导出失败'))
      return
    }

    const blob = await resp.blob()
    const url = window.URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `jobs.${format === 'excel' ? 'xlsx' : 'csv'}`
    a.click()
    window.URL.revokeObjectURL(url)

    // 后端有 10000 行上限，超限只导前 N 条。以前这里无条件弹「导出成功」，
    // 用户拿到 1 万条以为拿了全量 —— 截断必须显式告知，不能让日志替用户知情
    const rows = resp.headers.get('X-Export-Rows')
    const total = resp.headers.get('X-Export-Total')
    const truncated = resp.headers.get('X-Export-Truncated') === 'true'
    if (truncated) {
      ElMessage.warning(`已导出前 ${rows} 条（共匹配 ${total} 条），请用筛选收窄范围后重试`)
    } else {
      ElMessage.success(rows ? `导出成功（${rows} 条）` : '导出成功')
    }
  } catch (e) {
    ElMessage.error(`导出失败：${errorText(e)}`)
  } finally {
    exporting.value = ''
  }
}

function jobTypeTag(type) {
  // 与后端 JOB_TYPES 一一对应；未知值走 info，不静默当成「社招」
  const map = { 实习: 'warning', 校招: 'success', 社招: '', 兼职: 'info', 外包: 'danger' }
  return map[type] ?? 'info'
}

function rowClassName({ row }) {
  return row.id === highlightId.value ? 'row-highlight' : ''
}

function formatDate(value) {
  if (!value) return '—'
  return String(value).replace('T', ' ').slice(5, 16)
}

function onSelectionChange(selection) {
  selectedJobs.value = selection
}

// 清理预览请求序号：条件变化/重开弹窗作废在途预览，旧响应不得写回（否则确认框文案与实际删除条件不一致）
let cleanupPreviewSeq = 0

/** 按日期清理的状态（岗位有时效性：过期 JD 会虚高岗位数、薪资样本与技能词频） */
const cleanup = reactive({
  visible: false,
  mode: 'day',        // day=指定某天 / range=日期范围 / older=N 天前
  day: '',
  range: [],
  days: 30,
  platform: '',
  city: '',
  loading: false,
  preview: null,
})

function openCleanup() {
  cleanupPreviewSeq += 1
  Object.assign(cleanup, {
    visible: true, mode: 'day', day: '', range: [], days: 30,
    platform: '', city: '', preview: null, loading: false,
  })
}

function resetPreview() {
  cleanupPreviewSeq += 1
  cleanup.preview = null
  cleanup.loading = false
}

/** 组装删除条件：与后端 JobBatchDeleteRequest 一一对应（date 用 YYYY-MM-DD 字符串） */
function buildCleanupPayload() {
  const payload = {}
  if (cleanup.mode === 'day') {
    if (!cleanup.day) throw new Error('请选择要删除的入库日期')
    payload.created_from = cleanup.day
    payload.created_to = cleanup.day
  } else if (cleanup.mode === 'range') {
    if (!Array.isArray(cleanup.range) || cleanup.range.length !== 2) {
      throw new Error('请选择日期范围')
    }
    payload.created_from = cleanup.range[0]
    payload.created_to = cleanup.range[1]
  } else {
    payload.older_than_days = cleanup.days
  }
  if (cleanup.platform) payload.platform = cleanup.platform
  if (cleanup.city) payload.city = cleanup.city
  return payload
}

async function previewCleanup() {
  if (cleanup.loading) return
  let payload
  try {
    payload = buildCleanupPayload()
  } catch (e) {
    ElMessage.warning(e.message)
    return
  }
  const seq = ++cleanupPreviewSeq
  cleanup.loading = true
  try {
    const data = await api.post('/jobs/batch/preview', payload)
    // 等待期间条件变了（resetPreview/openCleanup 已作废本次请求）：旧预览不得写回
    if (seq !== cleanupPreviewSeq) return
    cleanup.preview = data
  } catch {
    if (seq !== cleanupPreviewSeq) return
    cleanup.preview = null   // 错误提示由请求拦截器统一弹
  } finally {
    if (seq === cleanupPreviewSeq) cleanup.loading = false
  }
}

async function confirmCleanup() {
  if (cleanupDeleting.value) return
  const count = cleanup.preview?.count || 0
  if (!count) return
  // 确认框弹出前占位：连点不会叠出多个确认框并发删除
  cleanupDeleting.value = true
  try {
    await ElMessageBox.confirm(
      `将永久删除 ${count} 条岗位（${cleanup.preview.condition}），删除后无法恢复。确定继续？`,
      '确认删除',
      { confirmButtonText: `删除 ${count} 条`, cancelButtonText: '取消', type: 'warning' },
    )
    cleanup.loading = true
    const res = await api.delete('/jobs/batch', { data: buildCleanupPayload(), silent: true })
    ElMessage.success(`已删除 ${res?.deleted_count ?? count} 条岗位`)
    cleanup.visible = false
    cleanup.preview = null
    selectedJobs.value = []
    await options.refresh()
    searchJobs()
  } catch (e) {
    // 用户取消不提示；请求失败（拦截器被 silent 关闭）在此给出原因
    if (e !== 'cancel' && e !== 'close') {
      ElMessage.error(`清理失败：${errorText(e)}`)
    }
  } finally {
    cleanup.loading = false
    cleanupDeleting.value = false
  }
}

async function deleteJob(row) {
  if (deletingJobId.value) return
  deletingJobId.value = row.id
  try {
    await ElMessageBox.confirm(`确定删除岗位"${row.job_title}"?`, '警告', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
    await api.delete(`/jobs/${row.id}`, { silent: true })
    ElMessage.success('删除成功')
    await options.refresh()
    searchJobs()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') {
      ElMessage.error(`删除失败：${errorText(e)}`)
    }
  } finally {
    deletingJobId.value = null
  }
}

async function batchDelete() {
  if (batchDeleting.value) return
  batchDeleting.value = true
  try {
    await ElMessageBox.confirm(`确定删除选中的 ${selectedJobs.value.length} 个岗位?`, '警告', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
    const ids = selectedJobs.value.map((j) => j.id)
    await api.delete('/jobs/batch', { data: { job_ids: ids }, silent: true })
    ElMessage.success(`成功删除 ${ids.length} 个岗位`)
    selectedJobs.value = []
    await options.refresh()
    searchJobs()
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') {
      ElMessage.error(`批量删除失败：${errorText(e)}`)
    }
  } finally {
    batchDeleting.value = false
  }
}
</script>

<style scoped>
.job-page {
  padding-bottom: 8px;
}

/* ---------- 筛选区 ---------- */
.search-error-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid var(--el-color-danger-light-5, #fbc4c4);
  border-radius: 8px;
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
  font-size: 13px;
}

.filter-panel {
  background: var(--zz-surface);
  border: 1px solid var(--zz-line);
  border-top: 3px solid var(--tone, var(--zz-signal));
  border-radius: var(--zz-radius);
  box-shadow: var(--zz-shadow-sm);
  padding: 16px 18px 12px;
  margin-bottom: 14px;
}

.filter-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px 14px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.field-wide {
  grid-column: span 2;
}

.field-salary {
  grid-column: span 2;
}

.field > label {
  font-family: var(--zz-font-ui);
  font-size: 12px;
  letter-spacing: 0.01em;
  color: var(--zz-txt-3);
  font-weight: 500;
}

.field :deep(.el-select),
.field :deep(.el-tree-select),
.field :deep(.el-input) {
  width: 100%;
}

.salary-range {
  display: flex;
  align-items: center;
  gap: 6px;
}

.salary-range :deep(.el-input-number) {
  flex: 1;
  min-width: 0;
}

.range-dash {
  color: var(--zz-txt-3);
}

.opt-count {
  float: right;
  margin-left: 20px;
  color: var(--zz-txt-3);
  font-size: 12px;
}



.filter-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--zz-line);
}

.filter-hint {
  font-size: 12px;
  color: var(--zz-txt-3);
  line-height: 1.5;
}

.hint-error {
  color: var(--el-color-danger);
}

.filter-actions {
  display: flex;
  gap: 8px;
}

/* ---------- 已生效条件 ---------- */
.active-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 8px 12px;
  background: var(--zz-surface-muted);
  border: 1px solid var(--zz-line-soft);
  border-radius: var(--zz-radius-sm);
}

.active-label {
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--zz-ink-soft);
  font-weight: 600;
}

.active-chip {
  background: var(--zz-surface);
}

.clear-all {
  margin-left: auto;
  color: var(--zz-ink-soft);
}

/* ---------- 定位岗位 ---------- */
.highlight-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 12px 16px;
  border-radius: var(--zz-radius-sm);
  border: 1px solid var(--zz-signal);
  background: var(--zz-signal-soft);
  font-size: 13px;
}

.hl-icon {
  color: var(--zz-accent);
}

.hl-label {
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--zz-accent);
  font-weight: 600;
}

.hl-title {
  color: var(--zz-ink);
}

.hl-company,
.hl-salary {
  color: var(--zz-ink-regular);
}

.hl-link {
  color: var(--zz-accent);
  text-decoration: none;
}

.hl-link:hover {
  text-decoration: underline;
}

.hl-close {
  margin-left: auto;
  color: var(--zz-ink-soft);
}

/* ---------- 结果表 ---------- */
.table-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.table-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 14px;
  color: var(--zz-ink);
}

.table-count {
  font-size: 20px;
  font-weight: 700;
  color: var(--zz-accent);
}

.table-tools {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sort-select {
  width: 148px;
}

.job-link {
  color: var(--zz-ink);
  text-decoration: none;
  border-bottom: 1px solid transparent;
  transition: color 0.18s, border-color 0.18s;
}

.job-link:hover {
  color: var(--zz-accent);
  border-bottom-color: var(--zz-accent);
}

.job-title-plain {
  color: var(--zz-ink);
}

.city-cell {
  color: var(--zz-ink-regular);
}

.salary-cell {
  color: var(--zz-accent-deep);
  font-weight: 600;
}

.muted {
  color: var(--zz-txt-3);
}

.skill-tag {
  margin: 2px 4px 2px 0;
}

.skill-more {
  font-size: 11px;
  color: var(--zz-txt-3);
}

.time-cell {
  color: var(--zz-ink-soft);
  font-size: 12px;
}

.pagination {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
}

:deep(.row-highlight) {
  --el-table-tr-bg-color: var(--zz-signal-soft);
}

:deep(.row-highlight td:first-child) {
  box-shadow: inset 2px 0 0 var(--zz-signal);
}

@media (max-width: 1280px) {
  .filter-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .filter-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .field-wide,
  .field-salary {
    grid-column: span 2;
  }
}
</style>
