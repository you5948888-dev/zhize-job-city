<template>
  <div class="city-research zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">{{ historyMode ? 'Archive' : 'City Decision' }}</span>
        <h1>{{ historyMode ? '历史研究报告' : '城市择居' }}</h1>
        <p v-if="historyMode">共 {{ history.total }} 份，按时间倒序 · 点任意一行载入报告</p>
        <p v-else>采集两城岗位、租金与消费，算清可支配收入再做比较</p>
      </div>
      <div class="zz-head-actions">
        <template v-if="historyMode">
          <el-input
            v-model="historyKeyword"
            class="history-search"
            size="default"
            clearable
            placeholder="搜索标题或城市"
          />
          <el-button @click="backToResearch">返回研究</el-button>
        </template>
        <el-button v-else :loading="loadingHistory" @click="openHistory">历史报告</el-button>
      </div>
    </header>

    <!-- 历史列表是独立视图而不是窄抽屉：4 列信息塞进 440px 必然挤成一段文字 -->
    <section v-if="historyMode" class="history-view">
      <el-card>
        <div v-loading="loadingHistory">
          <el-result
            v-if="historyError"
            icon="warning"
            :title="historyError"
            sub-title="可能是请求过于频繁，稍后重试即可"
          >
            <template #extra>
              <el-button size="small" :loading="loadingHistory" @click="openHistory">重试</el-button>
            </template>
          </el-result>
          <el-empty v-else-if="!history.items.length" :image-size="72" description="还没有历史报告" />
          <el-table
            v-else
            :data="filteredHistory"
            :row-class-name="historyRowClass"
            class="history-table"
            @row-click="(row) => loadReport(row.id)"
          >
            <el-table-column label="标题" min-width="300">
              <template #default="{ row }">
                <span class="h-title">{{ row.title || row.question }}</span>
                <span v-if="currentReportId === row.id" class="h-current">当前</span>
              </template>
            </el-table-column>
            <el-table-column label="城市对" width="190">
              <template #default="{ row }">{{ row.city_a }} vs {{ row.city_b }}</template>
            </el-table-column>
            <el-table-column label="耗时" width="90" align="right">
              <template #default="{ row }">
                <span class="zz-num">{{ row.duration_ms ? (row.duration_ms / 1000).toFixed(0) + 's' : '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="180">
              <template #default="{ row }"><span class="zz-num">{{ row.created_at }}</span></template>
            </el-table-column>
            <el-table-column label="操作" width="180" align="right">
              <template #default="{ row }">
                <el-button
                  link
                  size="small"
                  :loading="renamingId === row.id"
                  :disabled="historyBusy"
                  @click.stop="renameReport(row)"
                >改名</el-button>
                <el-button
                  link
                  size="small"
                  :loading="exportingId === row.id"
                  :disabled="historyBusy"
                  @click.stop="exportReport(row.id, 'md')"
                >导出</el-button>
                <el-button
                  link
                  size="small"
                  type="danger"
                  :loading="removingId === row.id"
                  :disabled="historyBusy"
                  @click.stop="removeReport(row)"
                >删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-card>
    </section>

    <template v-else>
    <!-- 输入区 -->
    <el-card class="block zz-tone tone-blue">
      <template #header>
        <div class="card-head">
          <span>研究条件</span>
          <div class="head-right">
            <el-tooltip v-if="health" :content="coverageText" placement="top">
              <el-tag size="small" :type="health.jobdb_available ? 'success' : 'info'" effect="plain">
                本地岗位库{{ health.jobdb_available ? '可用' : '不可用' }} · 搜索源 {{ health.search_api }}
              </el-tag>
            </el-tooltip>
          </div>
        </div>
      </template>

      <div class="ask-row">
        <el-input
          v-model="question"
          size="large"
          maxlength="200"
          show-word-limit
          placeholder="例如：做后端开发，去杭州还是郑州？"
          :disabled="running"
          @keyup.enter="start"
        />
        <el-button type="primary" size="large" :loading="running" :disabled="!question.trim()" @click="start">
          {{ running ? '研究进行中…' : '开始研究' }}
        </el-button>
      </div>

      <div class="examples">
        <span class="examples-label">试试：</span>
        <el-button
          v-for="q in examples"
          :key="q"
          size="small"
          text
          type="primary"
          :disabled="running"
          @click="pickExample(q)"
        >{{ q }}</el-button>
      </div>

      <!-- 测算面板：研究是「先采数据再对比」，这里回答更前置的问题 —— 我到底需要多少钱。
           放在研究条件里而不是独立页面，因为用户是带着一个金额来的，看完可以立刻改问题 -->
      <el-collapse v-model="estPanels" class="est-collapse">
        <el-collapse-item name="est">
          <template #title>
            <span class="est-title">先算笔账：需要多少税前月薪？</span>
            <span class="est-hint">房租 + 消费 + 储蓄目标，反解税前收入</span>
          </template>

          <div class="est-form">
            <label class="est-field">
              <span class="est-label">房租 / 月</span>
              <el-input-number v-model="est.rent" :min="0" :step="500" :controls="false" />
            </label>
            <label class="est-field">
              <span class="est-label">日常消费 / 月</span>
              <el-input-number v-model="est.living" :min="0" :step="200" :controls="false" />
            </label>
            <label class="est-field">
              <span class="est-label">储蓄目标 / 月</span>
              <el-input-number v-model="est.saving" :min="0" :step="500" :controls="false" />
            </label>
            <label class="est-field">
              <span class="est-label">年发薪月数</span>
              <el-input-number v-model="est.payMonths" :min="12" :max="24" :step="1" :controls="false" />
            </label>
            <label class="est-field">
              <span class="est-label">城市（可选）</span>
              <el-select v-model="estCity" clearable filterable placeholder="不做对照可不填">
                <el-option v-for="c in estCities" :key="c" :label="c" :value="c" />
              </el-select>
            </label>
            <label class="est-field">
              <span class="est-label">岗位（可选）</span>
              <el-input v-model="estJob" maxlength="20" placeholder="如 后端开发" />
            </label>
          </div>

          <div class="est-actions">
            <el-button type="primary" :loading="estLoading" @click="runEstimate">测算</el-button>
            <span class="est-tip">同时填城市与岗位，才会附带本地岗位库的薪资对照</span>
          </div>

          <div v-if="estError" class="est-error">{{ estError }}</div>

          <div v-if="estResult" class="est-result">
            <div class="est-figure">
              <div class="est-label">需要税前月薪</div>
              <div class="est-value zz-num">
                {{ fmtMoney(estResult.required_monthly_gross) }}<span class="est-unit">元</span>
              </div>
              <div class="est-sub">
                年 {{ fmtMoney(estResult.required_annual_gross) }} 元 ·
                储蓄率 {{ pct(estResult.saving_rate) }}%
                <template v-if="estResult.pay_months > 12">
                  · {{ estResult.pay_months }} 薪折算月固定
                  {{ fmtMoney(estResult.monthly_fixed_by_pay_months) }} 元
                </template>
              </div>
            </div>

            <div class="est-rows">
              <div v-for="row in estResult.breakdown" :key="row.item" class="est-row">
                <span class="est-row-name">{{ row.item }}</span>
                <span class="zz-num">{{ fmtMoney(row.amount) }} 元</span>
                <span class="est-share">{{ pct(row.share) }}%</span>
              </div>
              <div class="est-identity">{{ estResult.identity && estResult.identity.text }}</div>
            </div>

            <div v-if="estResult.market" class="est-market">
              <template v-if="estResult.market.available">
                <div class="est-market-head">
                  本地库对照 · {{ estResult.market.city }} · {{ estResult.market.job }}
                  <span class="est-market-n">样本 {{ estResult.market.n }} 条</span>
                </div>
                <div class="est-market-nums">
                  <span>P25 {{ fmtMoney(estResult.market.p25) }}</span>
                  <span>中位 {{ fmtMoney(estResult.market.p50) }}</span>
                  <span>P75 {{ fmtMoney(estResult.market.p75) }}</span>
                </div>
                <div class="est-market-gap">{{ marketGapText(estResult.market) }}</div>
              </template>
              <div v-else class="est-market-note">{{ estResult.market.note }}</div>
            </div>

            <div v-if="estResult.warnings && estResult.warnings.length" class="est-warn">
              <div v-for="w in estResult.warnings" :key="w">· {{ w }}</div>
            </div>
            <div class="est-caliber">{{ estResult.caliber }}</div>
          </div>
        </el-collapse-item>
      </el-collapse>

      <el-alert
        v-if="chatReply"
        type="info"
        :closable="false"
        show-icon
        :title="chatReply"
        style="margin-top: 12px"
      />
      <el-alert
        v-if="error"
        type="error"
        :closable="false"
        show-icon
        :title="error"
        style="margin-top: 12px"
      />
    </el-card>

    <!-- 计划进度 -->
    <el-card v-if="plan.length" class="block">
      <template #header>
        <div class="card-head">
          <span>研究计划与进度</span>
          <div class="head-tags">
            <!-- 单步最长要跑一分多钟且中途没有任何事件，秒数就是「在跑还是卡死」的唯一答案 -->
            <el-tag v-if="running" size="small" type="primary" effect="plain">
              已运行 {{ elapsedSec }} 秒
            </el-tag>
            <el-tag v-else-if="elapsedSec" size="small" type="info" effect="plain">
              本次耗时 {{ elapsedSec }} 秒
            </el-tag>
            <el-tag v-if="syncing" size="small" type="warning" effect="plain">后台同步中</el-tag>
            <!-- 任务脱离页面之后，用户更需要一个止损入口：
                 发错问题不必干等三分钟、烧掉二十来次搜索额度 -->
            <el-button
              v-if="running"
              link
              type="danger"
              size="small"
              :loading="stopping"
              :disabled="stopping"
              @click="stopTask"
            >
              停止研究
            </el-button>
          </div>
        </div>
      </template>
      <div v-for="s in plan" :key="s.index" class="plan-row">
        <el-icon v-if="s.status === 'done'" class="ok"><CircleCheckFilled /></el-icon>
        <el-icon v-else-if="running && s.index - 1 === currentStep" class="doing is-loading"><Loading /></el-icon>
        <el-icon v-else class="wait"><Clock /></el-icon>
        <span class="plan-title">
          <el-tag size="small" :type="s.step_type === 'search' ? 'primary' : 'warning'" effect="plain">
            {{ s.step_type === 'search' ? '搜索' : '计算' }}
          </el-tag>
          {{ s.title }}
        </span>
        <el-tag v-if="s.step_type === 'search' && s.status === 'done'" size="small" type="info" effect="plain">
          质量分 {{ s.score }}
        </el-tag>
        <el-tag v-if="s.retry" size="small" type="warning" effect="plain">重做 {{ s.retry }} 次</el-tag>
      </div>
      <!-- 最近一条后端日志：含「[耗时] research[job] 78.3s」，让用户看到上一步到底花了多久 -->
      <div v-if="running && lastLog" class="last-log">{{ lastLog }}</div>
    </el-card>

    <!-- 城市对比 -->
    <el-card v-if="comparison.length" class="block">
      <template #header>
        <div class="card-head">
          <span>可支配收入对比</span>
          <span class="formula">可支配收入 = 月薪 − 月租金 − 月消费</span>
        </div>
      </template>
      <!-- 不加 border：竖线会把 7 列表格切成网格，全站表格规范是「横向松、纵向紧、无竖线」 -->
      <el-table :data="comparison" stripe>
        <el-table-column prop="city" label="城市" width="100" />
        <!-- 样本量必须挨着数字：3 条算出来的中位数和 12 条看着一样精确 -->
        <el-table-column label="样本" width="130">
          <template #default="{ row }">
            <span class="num-sub">{{ row.sample.n }} 条<template v-if="row.sample.companies"> · {{ row.sample.companies }} 家</template></span>
            <el-tag v-if="row.sample.n < PROB_SAMPLE_MIN" size="small" type="warning" effect="plain" class="sample-warn">
              偏少
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="月薪（元/月，下限/上限）" width="165">
          <template #default="{ row }">{{ fmtMoney(row.salaryMin) }} / {{ fmtMoney(row.salaryMax) }}</template>
        </el-table-column>
        <el-table-column label="月租金（元）" width="105">
          <template #default="{ row }">{{ fmtMoney(row.rent) }}</template>
        </el-table-column>
        <el-table-column label="月消费（元）" width="105">
          <template #default="{ row }">{{ fmtMoney(row.living) }}</template>
        </el-table-column>
        <!-- 只突出中位：保守与乐观相差 4 倍时，两个大数字并排会让人觉得结论不稳，
             而真正作为决策依据的是中位口径 -->
        <el-table-column label="可支配（中位）" width="160">
          <template #default="{ row }">
            <strong class="num-main" :class="row.median >= 0 ? 'pos' : 'neg'">{{ fmtMoney(row.median) }}</strong>
          </template>
        </el-table-column>
        <el-table-column label="区间（保守 ~ 乐观）" width="175">
          <template #default="{ row }">
            <span class="num-sub">{{ fmtMoney(row.conservative) }} ~ {{ fmtMoney(row.optimistic) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数据可信度" min-width="250">
          <template #default="{ row }">
            <!-- 两件事，两行说清：「来源真伪」和「证据强度」并排放两个标签会被读成互相矛盾 -->
            <div class="conf-cell">
              <span class="conf-line">
                <span class="conf-key">来源</span>
                <span :class="row.estimated.length ? 'conf-warn' : 'conf-ok'">
                  {{ row.estimated.length ? `含估值：${row.estimated.join('、')}` : '全部真实' }}
                </span>
              </span>
              <el-tooltip :content="row.confidenceTip" placement="top">
                <span class="conf-line conf-line-tip">
                  <span class="conf-key">证据</span>
                  <span :class="`conf-${row.confidenceType}`">{{ row.confidenceLabel }}</span>
                </span>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <el-collapse v-if="jobs.length" style="margin-top: 12px">
        <el-collapse-item :title="`岗位样本明细（共 ${jobs.length} 条）`">
          <el-table :data="jobs" size="small" max-height="320">
            <el-table-column prop="city" label="城市" width="90" />
            <el-table-column prop="company" label="公司" width="160" show-overflow-tooltip />
            <el-table-column prop="title" label="岗位" show-overflow-tooltip />
            <el-table-column label="薪资" width="140">
              <template #default="{ row }">{{ row.salary_min }} - {{ row.salary_max }}</template>
            </el-table-column>
            <el-table-column label="数据源" width="110">
              <template #default="{ row }">
                <el-tag v-if="row.is_estimated" size="small" type="warning" effect="plain">估值</el-tag>
                <el-tag v-else size="small" type="success" effect="plain">{{ sourceLabel(row.source) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="平台" width="100">
              <template #default="{ row }">{{ row.platform || '—' }}</template>
            </el-table-column>
            <el-table-column label="原文" width="70">
              <template #default="{ row }">
                <a v-if="row.url" :href="row.url" target="_blank" rel="noopener">链接</a>
                <span v-else>—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-collapse-item>
      </el-collapse>
    </el-card>

    <!-- 决策摘要：先给答案，再给表格与正文。数据全部来自后端 summary，前端只做格式化 -->
    <el-card v-if="summary" class="block decision-card zz-tone tone-blue">
      <div class="decision-grid">
        <div class="decision-main">
          <span class="zz-eyebrow">Decision</span>
          <h2 class="decision-title">{{ decisionTitle }}</h2>
          <p class="decision-range">{{ decisionRange }}</p>
          <p v-if="sampleLine" class="decision-sample">{{ sampleLine }}</p>
          <div class="decision-chips">
            <el-tag size="small" effect="plain" :type="probability != null ? 'primary' : 'info'">
              {{ probability != null ? `概率 ${Math.round(probability * 100)}%` : '样本不足，未给概率' }}
            </el-tag>
            <el-tag v-if="summary.comparability" size="small" effect="plain" type="info">
              可比性：{{ summary.comparability }}
            </el-tag>
            <!-- 区间跨零时，标题里的「高 5,000」只是中位口径，必须当场说明，
                 否则读者会把一个不稳定的结论当成确定答案 -->
            <el-tag v-if="diffCrossesZero" size="small" effect="plain" type="warning">
              区间跨零 · 结论对样本敏感
            </el-tag>
            <el-tag v-if="sampleShort" size="small" effect="plain" type="warning">
              样本偏少，结论只代表方向
            </el-tag>
            <!-- 城市级可信度不在这里重复：上面表格的「证据」列已逐城给出，悬浮还有算式。
                 决策卡只留与「做不做这个决定」直接相关的几条 -->

          </div>
          <div v-if="decisionRisk" class="decision-risk">{{ decisionRisk }}</div>
        </div>
        <div ref="chartEl" class="decision-chart"></div>
      </div>

      <div class="decision-basis">
        <!-- 口径标签放在第一屏：摘要卡上的每个薪资数字都只对这一种身份成立 -->
        <el-tag
          v-if="summary.identity"
          size="small"
          effect="plain"
          class="identity-tag"
        >{{ summary.identity }}口径</el-tag>
        <span>{{ summary.basis }}</span>
      </div>
    </el-card>

    <!-- 报告 -->
    <el-card v-if="report" class="block report-card zz-tone tone-blue">
      <template #header>
        <div class="card-head">
          <div class="report-title">
            <span>研究报告</span>
            <span v-if="reportMeta.length" class="report-meta">
              <span v-for="m in reportMeta" :key="m" class="meta-chip">{{ m }}</span>
            </span>
          </div>
          <div class="head-right">
            <el-button size="small" @click="copyReport">复制全文</el-button>
            <!-- 三种导出合成一个下拉：五个并列按钮把卡片头撑成一排按钮墙，
                 用户还得逐个读才知道区别。HTML 由前端生成，与页面共用同一份摘要与样式 -->
            <el-dropdown size="small" trigger="click" @command="handleExport">
              <el-button size="small" type="primary" plain>
                导出<el-icon class="el-icon--right"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="html">HTML（含样式，可直接分享）</el-dropdown-item>
                  <el-dropdown-item command="md" :disabled="!currentReportId">Markdown</el-dropdown-item>
                  <el-dropdown-item command="json" :disabled="!currentReportId">JSON</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button size="small" plain @click="printReport">打印 / 存 PDF</el-button>
          </div>
        </div>
      </template>

      <!-- 目录：报告固定 8 段，长报告没有目录要滚很久 -->
      <div v-if="reportSections.length > 2" class="report-toc">
        <span class="toc-label">目录</span>
        <a
          v-for="t in reportSections"
          :key="t.key"
          class="toc-item"
          href="#"
          @click.prevent="jumpToSection(t)"
        >
          <em class="zz-num">{{ t.index }}</em>{{ t.title }}
        </a>
      </div>

      <!-- 8 段按需展开：默认只展开要点与对比表，其余折叠，避免滚动十几屏找不到结论 -->
      <el-collapse v-model="openSections" class="report-sections">
        <el-collapse-item v-for="s in reportSections" :id="s.key" :key="s.key" :name="s.key">
          <template #title>
            <span class="sec-title"><em class="zz-num">{{ s.index }}</em>{{ s.title }}</span>
          </template>
          <div class="report" v-html="s.html"></div>
        </el-collapse-item>
      </el-collapse>
      <div v-if="citations.length" class="citations">
        <h4>关键引用（{{ citations.length }}）</h4>
        <div v-for="(c, i) in citations" :key="c.url + i" class="cite-row">
          <span class="cite-idx zz-num">[{{ i + 1 }}]</span>
          <a :href="c.url" target="_blank" rel="noopener">{{ c.title || c.url }}</a>
          <span v-if="citeDomain(c.url)" class="cite-domain zz-num">{{ citeDomain(c.url) }}</span>
        </div>
      </div>
    </el-card>

    <!-- 空态：给三个可点的场景，比一张插画有用。点击只填入不自动开跑 ——
         一次研究要花十几次搜索额度，误触的代价不该由一个引导卡承担 -->
    <el-card v-if="!running && !plan.length && !report" class="block empty-guide">
      <div class="guide-head">
        <span class="guide-title">还没有开始研究</span>
        <span class="guide-sub">输入「做什么工作 + 哪两个城市」，或者直接选一个常见场景</span>
      </div>
      <div class="guide-grid">
        <button v-for="g in guides" :key="g.title" class="guide-card" @click="fillQuestion(g.q)">
          <span class="g-title">{{ g.title }}</span>
          <span class="g-desc">{{ g.desc }}</span>
        </button>
      </div>
    </el-card>
    </template>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { ElMessage, ElMessageBox } from 'element-plus'
import { clearAuth, getToken } from '../utils/auth.js'
import { chartTheme, initChart } from '../utils/chart.js'
import { useTheme } from '../composables/useTheme.js'
import { useChartPalette } from '../composables/useChartPalette.js'

const question = ref('')
const running = ref(false)
const plan = ref([])
const currentStep = ref(-1)
const jobs = ref([])
const costs = ref([])
const incomes = ref([])
const citations = ref([])
const report = ref('')
const error = ref('')
const chatReply = ref('')
const health = ref(null)
// 运行中进度：已耗费秒数 + 最近一条后端日志（分步耗时在里面）
const elapsedSec = ref(0)
const logs = ref([])
const lastLog = computed(() => logs.value[logs.value.length - 1] || '')
let elapsedTimer = null

// 历史报告：整页切换的独立视图（原来用 440px 抽屉，四列信息挤成一段文字）
const historyMode = ref(false)
const loadingHistory = ref(false)
const historyError = ref('')
const history = ref({ total: 0, items: [] })
const historyKeyword = ref('')
// 写操作在途标记：在确认框/提示框弹出前占位，按钮 loading/禁用，避免连点叠框与重复请求
const renamingId = ref(null)
const removingId = ref(null)
const exportingId = ref(null)
const stopping = ref(false)
const historyBusy = computed(() => Boolean(renamingId.value || removingId.value || exportingId.value))

// 只在前端过滤：一次最多取 20 条，再为此加一个后端查询接口不划算
const filteredHistory = computed(() => {
  const kw = (historyKeyword.value || '').trim()
  if (!kw) return history.value.items
  return history.value.items.filter((h) =>
    `${h.title || ''}${h.question || ''}${h.city_a || ''}${h.city_b || ''}`.includes(kw)
  )
})

// 后台任务同步（v2.9）：研究跑在后端线程里，页面只是「观察窗口」。
// 切页面时主动断开，回来按 last_seq 续播；断流时回落到 status 轮询兜底。
const syncing = ref(false)
let statusTimer = null
let streamAbort = null      // 当前 SSE 订阅的 AbortController
let taskIdRef = null        // 当前任务 id：取消、续播都要用
// 组件是否已卸载。卸载后 abortStream() 会让 subscribeTask 返回 false，
// 于是 start() 里那句「没收到终态就回落到轮询」会在**已卸载的组件上**再建一个定时器 ——
// 这个定时器没人能停，会每 3 秒打一次 status（实测把 /api/advisor 的额度打满，
// 429 连成一片，用户再回来时页面接不回进度、点开始也没反应）。所有异步续命都要过这道闸。
let disposed = false
// 上一轮 status 是否被限流（429）：命中时要退避，否则越轮询越打不进去
let statusRateLimited = false

// 当前展示的报告 id：导出、删除都要用到，历史载入与实时生成两条路径都得设置
const currentReportId = ref(null)
// 历史报告载入序号：快速连点多行时只认最后一次，旧响应晚到不覆盖新报告
let reportSeq = 0

// 决策摘要：后端 summary 原样消费（结论/差额/区间/概率/可信度都在里面），前端只格式化
const summary = ref(null)
const chartEl = ref(null)
let summaryChart = null
const { theme } = useTheme()
const { palette } = useChartPalette()

// 报告元信息 + 章节拆分：目录与折叠正文共用同一份切分结果
const reportMetaInfo = ref({ cities: [], duration: 0 })
const openSections = ref([])

const reportMeta = computed(() => {
  const out = []
  const cities = reportMetaInfo.value.cities || []
  if (cities.length) out.push(cities.join(' vs '))
  if (reportMetaInfo.value.duration) out.push(`耗时 ${reportMetaInfo.value.duration}s`)
  return out
})

/** 从已采集的数据里反推报告涉及的城市，用于报告头部 */
function deriveCities() {
  const set = new Set()
  for (const item of [...jobs.value, ...incomes.value, ...costs.value]) {
    if (item && item.city) set.add(item.city)
  }
  return [...set]
}

function fillReportMeta({ cities = [], duration = 0 }) {
  reportMetaInfo.value = { cities: cities.filter(Boolean).slice(0, 2), duration }
}

/** 按 `## ` 拆 8 段。标题走折叠面板，段内内容单独渲染 —— 目录与正文不会各切一遍 */
const reportSections = computed(() => {
  const parts = []
  let cur = null
  for (const line of (report.value || '').split('\n')) {
    if (line.startsWith('## ')) {
      if (cur) parts.push(cur)
      // 标题里的「1 标题与元信息」编号由面板左侧的序号统一表达，避免「01 1 标题」
      cur = { title: line.slice(3).trim().replace(/^\d+\s*[.、]?\s*/, ''), lines: [] }
    } else if (cur) {
      cur.lines.push(line)
    }
  }
  if (cur) parts.push(cur)
  return parts.map((p, i) => ({
    key: `report-sec-${i}`,
    index: String(i + 1).padStart(2, '0'),
    title: p.title || '正文',
    html: renderMarkdown(p.lines.join('\n').trim()),
  }))
})

// 默认展开「核心要点」与「对比表」：读者最先想看的就这两段
// 只默认展开「核心要点」：正文里的对比表与页面上方的对比表是同一份数据，
// 默认展开等于把同一件事讲两遍，页面还会长一倍
const DEFAULT_OPEN = ['核心要点']
watch(reportSections, (list) => {
  if (!list.length) {
    openSections.value = []
    return
  }
  const keys = list
    .filter((s) => DEFAULT_OPEN.some((k) => s.title.includes(k)))
    .map((s) => s.key)
  openSections.value = keys.length ? keys : list.slice(0, 2).map((s) => s.key)
})

function jumpToSection(section) {
  if (!openSections.value.includes(section.key)) {
    openSections.value = [...openSections.value, section.key]
  }
  nextTick(() => {
    // 面板 id 由 el-collapse-item 透传；万一组件换实现就退回按标题找，目录不至于点了没反应
    const el = document.getElementById(section.key)
      || Array.from(document.querySelectorAll('.report-sections .el-collapse-item__header'))
        .find((node) => (node.textContent || '').includes(section.title))
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  })
}

/** 引用只显示域名，比一整条 URL 更好扫读 */
function citeDomain(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

// ---------- 测算面板 ----------
// 与研究互不依赖：纯算术反解（POST /api/advisor/estimate），不占搜索额度、不调模型，
// 所以它可以随手点，而研究要跑 2~3 分钟
const estPanels = ref([])
const est = ref({ rent: 3000, living: 2500, saving: 2000, payMonths: 12 })
const estCity = ref('')
const estJob = ref('')
const estLoading = ref(false)
const estError = ref('')
const estResult = ref(null)

// 城市候选直接取 health 下发的采集覆盖度：库里一条数据都没有的城市，
// 做对照只会得到「无样本」，不如不出现在下拉里
const estCities = computed(() => {
  const names = Object.keys((health.value && health.value.jobdb_coverage) || {})
  return names.length ? names : ['北京', '上海', '深圳', '杭州', '成都', '郑州']
})

/** 0~1 的比例转百分数（模板里不放算术表达式，避免 0 与 null 混在一起） */
function pct(v) {
  return Math.round((Number(v) || 0) * 100)
}

/** 差额文案：gap 是「你的要求 − 本地中位」，正数=要求高于市场 */
function marketGapText(market) {
  const gap = market.gap
  if (gap === null || gap === undefined) return '本地库样本不足，未给出差额'
  const abs = fmtMoney(Math.abs(gap))
  if (gap > 0) {
    const pct = Math.round((market.gap_ratio || 0) * 100)
    return `你的要求比该岗位本地中位高 ${abs} 元（+${pct}%），要达到这个生活水平得拿到中位以上`
  }
  if (gap < 0) return `该岗位本地中位比你的要求高 ${abs} 元，按中位水平每月还能多存 ${abs} 元`
  return '与本地中位薪资持平'
}

async function runEstimate() {
  if (estLoading.value) return
  estLoading.value = true
  estError.value = ''
  const city = (estCity.value || '').trim()
  const job = (estJob.value || '').trim()
  try {
    const resp = await fetch('/api/advisor/estimate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
      body: JSON.stringify({
        // 输入框被清空时 v-model 是 null，直接发会 422：按 0 处理
        rent: Number(est.value.rent) || 0,
        living: Number(est.value.living) || 0,
        target_saving: Number(est.value.saving) || 0,
        pay_months: Number(est.value.payMonths) || 12,
        // 只填城市不填岗位时后端不查库（没有岗位关键词就没有可比对象）
        city: city && job ? city : undefined,
        job: city && job ? job : undefined,
      }),
    })
    await assertOk(resp, '测算')
    estResult.value = await resp.json()
  } catch (e) {
    estError.value = failText(e, '测算')
    estResult.value = null
  } finally {
    estLoading.value = false
  }
}

const examples = [
  '做后端开发，去杭州还是郑州',
  '做算法工程师，去北京还是成都',
  '做产品经理，去上海还是深圳',
]

// 空态引导：三个典型场景，说明「这个工具能回答什么」，比一张空插画有用
const guides = [
  { title: '大模型应用开发', desc: '杭州 → 北京：一线之间，薪资差能不能覆盖租金差', q: '做大模型应用开发，去杭州还是北京？' },
  { title: '后端开发', desc: '杭州 → 郑州：一线与新一线，可支配收入未必更低', q: '做后端开发，去杭州还是郑州？' },
  { title: '产品经理', desc: '上海 → 深圳：同层城市，比的是细分行业密度', q: '做产品经理，去上海还是深圳？' },
]

const SOURCE_LABEL = { jobdb: '本地岗位库', web: '搜索抽取', estimate: '估值' }
const sourceLabel = (s) => SOURCE_LABEL[s] || s || '未知'

/**
 * 本地库覆盖度提示：哪些城市有可用的社招/校招岗位。
 * 数量为 0 的城市会退化成「岗位全靠搜索」，数据质量天然差一档，需要补跑采集。
 */
const coverageText = computed(() => {
  const c = health.value?.jobdb_coverage || {}
  const items = Object.entries(c).sort((a, b) => b[1] - a[1])
  if (!items.length) return '本地库暂无可用岗位数据，岗位将全部依赖网络搜索'
  const detail = items.map(([city, n]) => `${city} ${n}`).join(' / ')
  return `本地库可用岗位数：${detail}。未列出的城市（如杭州）只有实习岗，会优先走网络搜索`
})

// 后端下发的可信度（强/中/弱/无数据 + 总分 + 短板），与报告正文出自同一函数
const confidence = ref([])

/** 与报告正文的 _money() 对齐：千分位、无小数。表格里裸写 3000 会和正文 3,000 打架 */
function fmtMoney(v) {
  if (v === null || v === undefined || v === '') return '—'
  return Number(v).toLocaleString('zh-CN')
}

const CONF_TAG_TYPE = { 强: 'success', 中: 'warning', 弱: 'danger', 无数据: 'info' }

// 与后端 services/advisor/value_add.py 的 MIN_PROB_SAMPLES 保持一致：
// 每城样本低于这个数，后端不给概率，前端同步标「偏少」
const PROB_SAMPLE_MIN = 8

const comparison = computed(() =>
  incomes.value.map((i) => {
    const cost = costs.value.find((c) => c.city === i.city) || {}
    const estimated = []
    if (i.salary_estimated) estimated.push('薪资')
    if (cost.rent_estimated) estimated.push('租金')
    if (cost.living_estimated) estimated.push('消费')

    const rent = cost.rent ?? i.rent
    const living = cost.living ?? i.living
    // 三态判定：完全没成本数据 ≠ 有数据但单一来源。
    // 曾经 cost 为空对象时落到「单一来源」，等于告诉用户「有 1 条真实来源」，是错的
    const hasCost = rent != null && living != null
    const minSamples = Math.min(cost.rent_samples ?? 0, cost.living_samples ?? 0)

    let fallback
    if (!hasCost) fallback = { label: '无成本数据', type: 'danger' }
    else if (cost.rent_estimated || cost.living_estimated) fallback = { label: '纯估值', type: 'info' }
    else if (minSamples >= 2) fallback = { label: `${minSamples} 源交叉`, type: 'success' }
    else if (minSamples === 1) fallback = { label: '单一来源', type: 'warning' }
    else fallback = { label: '来源未留痕', type: 'warning' }

    // 样本构成：新报告直接用后端统计（含平台/公司数），老报告按 jobs 快照数一遍
    const fromSummary = summary.value?.cities?.find((c) => c.city === i.city)
    const cityJobs = jobs.value.filter((j) => j.city === i.city)
    const sample = fromSummary
      // 老报告的 summary 可能把 job_n 写成 0，但明细里其实有数据 —— 以明细兜底，
      // 否则会出现「0 条样本」却列出 6 条岗位的自相矛盾
      ? { n: Math.max(fromSummary.job_n || 0, cityJobs.length), companies: fromSummary.company_n || 0 }
      : {
          n: cityJobs.length,
          companies: new Set(cityJobs.map((j) => j.company).filter((v) => v && !String(v).startsWith('（'))).size,
        }

    // 0 条样本却说「全部真实」是自相矛盾：一只手里没有样本，另一只手不该声称采集到了
    if (sample.n === 0 && !estimated.includes('薪资')) estimated.push('薪资')

    // 新报告用后端口径；历史报告没有 confidence 字段，降级到按成本来源粗判
    const conf = confidence.value.find((c) => c.city === i.city) || null
    return {
      city: i.city,
      sample,
      salaryMin: i.salary_min,
      salaryMax: i.salary_max,
      rent,
      living,
      conservative: i.conservative,
      optimistic: i.optimistic,
      // 中位是决策口径；老报告没有 median 字段时退回保守值，绝不拿区间中段假装中位
      median: i.median ?? i.conservative,
      estimated,
      hasCost,
      costSamples: minSamples,
      confidenceLabel: conf ? conf.level : fallback.label,
      confidenceType: conf ? (CONF_TAG_TYPE[conf.level] || 'info') : fallback.type,
      confidenceTip: conf
        ? `总分 ${conf.total} ＝ 薪资 ${conf.scores.salary}×0.50 + 租金 ${conf.scores.rent}×0.25`
          + ` + 消费 ${conf.scores.living}×0.25；`
          + (conf.weakest.score >= 0.9
            ? '无短板。'
            : `短板 ${conf.weakest.label} ${conf.weakest.score} 分。`)
          + conf.note
        : `按成本来源条数粗判（历史报告未存可信度评分）：${minSamples} 条来源`,
    }
  })
)

// ===== 决策摘要：数字全部来自后端 summary，前端只做符号与千分位格式化 =====
const probability = computed(() => {
  const p = summary.value?.probability
  return typeof p === 'number' ? p : null
})

const decisionTitle = computed(() => {
  const d = summary.value?.diff
  if (!d) return '两城数据不足，暂不输出可支配收入结论'
  const better = d.median >= 0 ? d.a : d.b
  return `${better} 每月可支配高 ${fmtMoney(Math.abs(d.median))} 元`
})

/**
 * 差额区间必须写明「谁减谁」。
 * 只写「−8,500 ~ +30,300」，读者既不知道负号的含义，又会觉得和标题里的
 * 「高 5,000」自相矛盾 —— 其实是中位口径与区间口径同时成立。
 */
const decisionRange = computed(() => {
  const d = summary.value?.diff
  if (!d) return '缺失项按「缺失」处理，未按 0 计入'
  const signed = (v) => `${v >= 0 ? '+' : '−'}${fmtMoney(Math.abs(v))}`
  return `差额区间（${d.a} − ${d.b}）${signed(d.low)} ~ ${signed(d.high)} 元/月`
})

/** 区间跨零：中位结论成立，但样本稍变就可能翻转 —— 这是必须主动说出来的信息 */
const diffCrossesZero = computed(() => {
  const d = summary.value?.diff
  return !!d && d.low < 0 && d.high > 0
})

/**
 * 样本构成：读者要在一屏内知道「这 6,000 元是几条数据算出来的」。
 * 平台分布一并列出 —— 实测郑州/杭州的库内岗位全部来自 BOSS直聘，
 * 只写「12 条」会让读者以为样本很分散。
 */
const sampleLine = computed(() => {
  const cities = summary.value?.cities || []
  if (!cities.length) return ''
  return '样本：' + cities
    .map((c) => {
      const platforms = Object.entries(c.platforms || {})
        .map(([name, count]) => `${name} ${count}`)
        .join('、')
      const base = `${c.city} ${c.job_n || 0} 条 / ${c.company_n || 0} 家`
      return platforms ? `${base}（${platforms}）` : base
    })
    .join('　')
})

const sampleShort = computed(() =>
  (summary.value?.cities || []).some((c) => (c.job_n || 0) < PROB_SAMPLE_MIN),
)

const decisionRisk = computed(() => {
  const line = (summary.value?.headline || [])[2] || ''
  return line.replace(/^风险：/, '')
})

/** 三档可支配收入分组柱状图：保守 / 中位 / 乐观，两城并列 */
function renderSummaryChart() {
  const el = chartEl.value
  const cities = summary.value?.cities || []
  if (!el || !cities.length) return
  summaryChart = summaryChart || initChart(el)
  const t = chartTheme()
  summaryChart.setOption({
    color: t.colors,
    grid: { left: 4, right: 10, top: 30, bottom: 4, containLabel: true },
    tooltip: {
      trigger: 'axis',
      ...t.tooltip,
      valueFormatter: (v) => `${Number(v).toLocaleString('zh-CN')} 元`,
    },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: t.text, fontSize: 11 },
    },
    xAxis: {
      type: 'category',
      data: ['保守', '中位', '乐观'],
      ...t.axis,
      splitLine: { show: false },
      axisLabel: { ...t.axis.axisLabel, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      ...t.axis,
      axisLabel: {
        ...t.axis.axisLabel,
        fontSize: 11,
        formatter: (v) => Number(v).toLocaleString('zh-CN'),
      },
    },
    series: cities.map((c, i) => ({
      name: c.city,
      type: 'bar',
      barMaxWidth: 24,
      itemStyle: {
        borderRadius: [3, 3, 0, 0],
        color: t.colors[i % t.colors.length],
      },
      data: [c.disposable.conservative, c.disposable.median, c.disposable.optimistic],
    })),
  }, true)
}

watch(summary, async () => {
  await nextTick()
  renderSummaryChart()
})

// canvas 不会跟着 CSS 变量走：切深色主题 / 换期刊调色板后重绘（与 Dashboard/Statistics 同口径）
watch(theme, async () => {
  await nextTick()
  renderSummaryChart()
})

watch(palette, async () => {
  await nextTick()
  renderSummaryChart()
})

function renderMarkdown(text) {
  if (!text) return ''
  return DOMPurify.sanitize(marked.parse(text), { ADD_ATTR: ['target'] })
}

function pickExample(q) {
  question.value = q
  start()
}

/** 空态引导卡只填不跑：一次研究要花十几次搜索额度，误触的代价不该由引导卡承担 */
function fillQuestion(q) {
  question.value = q
  nextTick(() => document.querySelector('.ask-row input')?.focus())
}

function reset() {
  plan.value = []
  currentStep.value = -1
  jobs.value = []
  costs.value = []
  incomes.value = []
  citations.value = []
  report.value = ''
  error.value = ''
  chatReply.value = ''
  logs.value = []
  confidence.value = []
  summary.value = null
  openSections.value = []
  stopElapsed()
  elapsedSec.value = 0
}

/** 进度快照落地。SSE 事件和 status 轮询共用，避免两处字段名写岔 */
function applyProgress(src) {
  plan.value = src.plan || []
  currentStep.value = src.current_step ?? -1
  jobs.value = src.jobs || []
  costs.value = src.costs || []
  incomes.value = src.incomes || []
  // 后端只推最后几条日志；其中含「[耗时] research[job] 78.3s」这类分步耗时
  if (src.logs) logs.value = src.logs
  if (src.confidence) confidence.value = src.confidence
  // 轮询拿到的 elapsed_ms 比本地计时准，只增不减避免显示倒退
  if (src.elapsed_ms) {
    elapsedSec.value = Math.max(elapsedSec.value, Math.round(src.elapsed_ms / 1000))
  }
}

/**
 * 运行秒数计时器。
 * 一次研究要跑 2~3 分钟，中间最长有 1 分多钟没有任何事件 ——
 * 没有这个数字，用户分不清「在跑」和「卡死」。
 */
function startElapsed(initSec = 0) {
  stopElapsed()
  elapsedSec.value = initSec
  elapsedTimer = setInterval(() => { elapsedSec.value += 1 }, 1000)
}

function stopElapsed() {
  if (elapsedTimer) {
    clearInterval(elapsedTimer)
    elapsedTimer = null
  }
}

function handleEvent(evt) {
  // 卸载后仍在路上的事件一律丢弃：否则「研究已完成」会弹到别的页面上，
  // 研究完成后载入报告也会去改一个已经不存在的视图
  if (disposed) return
  switch (evt.type) {
    case 'intent':
      chatReply.value = evt.reply || ''
      // 闲聊分流 = 这次没有研究任务：直接收尾，别让它停在「进行中」
      if (evt.intent === 'chat') {
        running.value = false
        syncing.value = false
        stopElapsed()
      }
      break
    case 'progress':
      applyProgress(evt)
      break
    case 'done':
      report.value = evt.report || ''
      citations.value = evt.citations || []
      plan.value = evt.plan || plan.value
      jobs.value = evt.jobs || jobs.value
      costs.value = evt.costs || costs.value
      incomes.value = evt.incomes || incomes.value
      confidence.value = evt.confidence || confidence.value
      // 决策摘要：与报告第 4 段决策卡同源，顶部摘要卡直接消费
      summary.value = evt.summary || null
      // 结束后「已运行」会消失，这里把总耗时固化下来
      if (evt.duration_ms) elapsedSec.value = Math.round(evt.duration_ms / 1000)
      fillReportMeta({ cities: deriveCities(), duration: elapsedSec.value })
      if (!report.value) error.value = '研究已完成，但未生成报告内容'
      // 后端存库失败时 report_id 为 null，此时不该谎报「已保存」
      else if (evt.report_id) {
        currentReportId.value = evt.report_id
        ElMessage.success('报告已保存，可在「历史报告」中回看')
      }
      break
    case 'error':
      error.value = evt.message || '研究流程执行失败'
      break
    case 'cancelling':
      // 已发出停止指令但当前节点还在跑：给个可见的「正在停」，
      // 否则用户会以为按钮没生效，接着点好几次
      syncing.value = true
      break
    case 'cancelled':
      error.value = evt.message || '已停止本次研究'
      break
    default:
      break
  }
}

async function start() {
  const q = question.value.trim()
  if (!q || running.value) return

  stopStatusPolling()
  abortStream()
  syncing.value = false
  reset()
  running.value = true
  startElapsed()

  try {
    const resp = await fetch('/api/advisor/research', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${getToken()}`,
      },
      body: JSON.stringify({ question: q }),
    })

    if (!resp.ok) {
      if (resp.status === 429) {
        // 429 不只有「本人已有任务在跑」：全局并发到上限（TooManyTasks）与限流中间件
        // 也是 429，这两种情况下没有可接回的任务。先带上服务端原文再去 recoverRunning，
        // 由调用方按返回值决定是「接回进度」还是「复位并报原因」
        let data = null
        try {
          data = await resp.json()
        } catch (e) {
          data = null
        }
        const busy = new Error(data?.message || '已有一个研究任务在进行中')
        const details = data?.details || {}
        if (details.window_seconds) {
          busy.message += `（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
        }
        busy.handoff = true
        throw busy
      }
      await assertOk(resp, '研究')
    }

    // v2.9：POST 只负责开任务（202 + task_id），进度另开一条订阅
    const data = await resp.json()
    taskIdRef = data.task_id
    const finished = await subscribeTask(taskIdRef, 0)
    // 订阅中途断了（网络抖动/服务重启）：回落到轮询，别让界面卡在「进行中」
    if (!finished && running.value) startStatusPolling()
  } catch (e) {
    if (e.handoff) {
      const attached = await recoverRunning(true)
      if (!attached) {
        // 没有可接回的任务（全局并发已满 / 触发限流 / 上一个任务刚好结束）：
        // 必须复位 running 与计时器，否则按钮永远停在「研究进行中…」且再点无反应
        running.value = false
        syncing.value = false
        stopElapsed()
        error.value = `研究未启动：${e.message}`
      }
      return
    }
    error.value = failText(e, '研究')
    running.value = false
    stopElapsed()
  }
}

function abortStream() {
  if (streamAbort) {
    streamAbort.abort()
    streamAbort = null
  }
}

/**
 * 订阅研究进度。
 *
 * @param {number} taskId 任务 id
 * @param {number} since  事件游标：重连时从断点续播，不重复也不丢帧
 * @returns {Promise<boolean>} 是否收到终态事件（done / error / cancelled）
 *
 * 关键点：任务跑在后端线程里，这条连接只是「观察窗口」——
 * 组件卸载时主动断开，后台照跑，回来再按 last_seq 接上即可。
 */
async function subscribeTask(taskId, since = 0) {
  abortStream()
  const controller = new AbortController()
  streamAbort = controller
  let terminal = false

  try {
    const resp = await fetch(
      `/api/advisor/research/stream?task_id=${taskId}&since=${since}`,
      { headers: { Authorization: `Bearer ${getToken()}` }, signal: controller.signal },
    )
    if (!resp.ok) {
      if (resp.status === 404) return false // 任务已过期被清理：交给 status 兜底
      await assertOk(resp, '读取进度')
    }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    const consumeFrame = (frame) => {
      const line = frame.trim()
      // 心跳是 `: ping` 注释帧，没有 data: 前缀，跳过即可
      if (!line.startsWith('data:')) return
      try {
        const evt = JSON.parse(line.slice(5).trim())
        handleEvent(evt)
        // 闲聊分流也是终态：没有报告可等，不该再回落到轮询
        const chatOver = evt.type === 'intent' && evt.intent === 'chat'
        if (chatOver || evt.type === 'done' || evt.type === 'error' || evt.type === 'cancelled') {
          terminal = true
        }
      } catch (parseErr) {
        console.warn('[city-research] 事件解析失败', parseErr, frame)
      }
    }

    // SSE 按空行分帧，跨 chunk 的半截数据留在 buffer 里等下一轮
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      const frames = buffer.split('\n\n')
      buffer = frames.pop() || ''
      for (const frame of frames) consumeFrame(frame)
    }
    // 流结束：flush 解码器里残留的多字节序列，并处理末尾没有空行分隔符的最后一帧
    // （否则 done/error/cancelled 终态帧会走不到 handleEvent，只能等回退轮询补救）
    buffer += decoder.decode()
    if (buffer.trim()) consumeFrame(buffer)
  } catch (e) {
    // 主动断开（切页面）不是故障，不该弹错
    if (e.name !== 'AbortError' && !terminal) {
      error.value = `进度连接中断：${e.message}`
    }
  } finally {
    if (streamAbort === controller) streamAbort = null
    if (terminal) {
      running.value = false
      syncing.value = false
      stopElapsed()
    }
  }

  return terminal
}

// 轮询代际号：停止/重启轮询都会自增，在途 tick 返回后校验代际，旧的一代不得改状态或续命
let statusPollSeq = 0

function stopStatusPolling() {
  statusPollSeq += 1
  if (statusTimer) {
    clearTimeout(statusTimer)
    statusTimer = null
  }
}

const STATUS_POLL_MS = 3000
const STATUS_POLL_MAX_MS = 30000

/**
 * 兜底轮询：SSE 订阅意外断开、或页面刚回来还没建立订阅时用。
 *
 * 两个必须守住的东西：
 *  1. 卸载后绝不再建定时器（disposed 闸），否则孤儿轮询会一直打 status；
 *  2. 429 时退避（3s → 6s → 12s → 最多 30s），限流期间越勤快越打不进去。
 */
function startStatusPolling() {
  stopStatusPolling()
  if (disposed) return
  const seq = statusPollSeq
  syncing.value = true
  let delay = STATUS_POLL_MS

  const tick = async () => {
    statusTimer = null
    if (disposed || seq !== statusPollSeq) return
    const cur = await fetchStatus()
    // 等待期间组件卸载或轮询被停止/重启：旧一代 tick 不能改状态、更不能续命定时器
    if (disposed || seq !== statusPollSeq) return
    if (!cur) {
      delay = statusRateLimited ? Math.min(delay * 2, STATUS_POLL_MAX_MS) : STATUS_POLL_MS
      statusTimer = setTimeout(tick, delay)
      return
    }
    delay = STATUS_POLL_MS
    if (!cur.running) {
      stopStatusPolling()
      syncing.value = false
      if (cur.status === 'cancelled') {
        running.value = false
        stopElapsed()
        return
      }
      running.value = false
      stopElapsed()
      ElMessage.success('研究已完成，正在载入最新报告')
      await loadLatestReport()
      return
    }
    applyProgress(cur)
    statusTimer = setTimeout(tick, delay)
  }

  statusTimer = setTimeout(tick, delay)
}

async function fetchStatus() {
  try {
    const resp = await fetch('/api/advisor/research/status', {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    // 429 单独记一笔：交给轮询做退避，而不是当普通失败原速重试
    statusRateLimited = resp.status === 429
    if (resp.status === 401) {
      // 轮询兜底路径也要处理会话过期，否则只静默重试 3 秒一次直到永远
      clearAuth()
      window.location.href = '/login'
      return null
    }
    return resp.ok ? await resp.json() : null
  } catch (e) {
    statusRateLimited = false
    return null
  }
}

/**
 * 把后台正在跑的研究接回来。
 *
 * v2.9 起这一步真正「接回来」：后端任务与连接无关，
 * 页面回来先问 status，再按 last_seq 订阅流，等于把之前错过的事件补播一遍。
 */
async function recoverRunning(silent = false) {
  const st = await fetchStatus()

  if (!st) {
    if (!silent) ElMessage.warning('读取研究状态失败，请稍后重试')
    return false
  }

  if (!st.running) {
    // 刚跑完（保留期内）：直接把报告载进来，别让用户以为「又得重跑」
    if (st.status === 'succeeded' && st.report_id) {
      await loadLatestReport()
      return false
    }
    if (st.status === 'interrupted') {
      ElMessage.warning('上一次研究因服务重启被中断，可重新发起')
    }
    if (!silent) return false
    ElMessage.warning('没有检测到后台研究任务，可能已经结束或被中断')
    return false
  }

  running.value = true
  syncing.value = true
  if (st.question) question.value = st.question
  taskIdRef = st.task_id
  applyProgress(st)
  // 接回来的任务已经跑了多久由后端说了算，别从 0 开始计时
  startElapsed(Math.round((st.elapsed_ms || 0) / 1000))
  error.value = ''
  if (!silent) ElMessage.info('检测到研究仍在后台进行，正在同步进度…')

  const finished = await subscribeTask(st.task_id, st.last_seq || 0)
  if (!finished && running.value) startStatusPolling()
  return true
}

/** 停止研究：置取消位，当前步骤跑完才真正停（不做硬杀） */
async function stopTask() {
  if (!taskIdRef || stopping.value) return
  stopping.value = true
  try {
    const resp = await fetch(`/api/advisor/research/${taskIdRef}/cancel`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    await assertOk(resp, '停止研究')
    syncing.value = true
    ElMessage.info('已发送停止指令，当前步骤跑完就停')
  } catch (e) {
    ElMessage.error(failText(e, '停止研究'))
  } finally {
    stopping.value = false
  }
}

/**
 * 把 HTTP 状态码翻译成「原因 + 下一步」。
 *
 * 直接把 `服务返回 500` 甩给用户，等于让他自己猜是网断了、服务挂了还是搜索源限流。
 * 429 在研究入口单独接管（接回进行中的进度），其余调用点必须读响应体里的
 * `details.limit / window_seconds`，否则用户只知道被拦、不知道要等多久。
 */
function httpErrorText(resp, action = '操作', data = null) {
  const s = resp.status
  const details = data?.details || {}
  if (s === 400) return `${action}失败：请求参数不被接受，请检查城市名与岗位名后重试`
  if (s === 401) return '登录已过期，请重新登录'
  if (s === 403) return `${action}失败：没有权限执行该操作`
  if (s === 404) return `${action}失败：记录不存在或已被删除`
  if (s === 429) {
    const message = data?.message || '请求过于频繁，请稍后再试'
    const hint = details.window_seconds
      ? `（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
      : ''
    return `${action}失败：${message}${hint}`
  }
  if (s >= 500) {
    return `${action}失败：服务暂时不可用，请稍后重试；连续失败多半是搜索源或模型不可用`
  }
  return `${action}失败：服务返回 ${s}`
}

/**
 * 统一响应校验：401 清登录态并回登录页（与 api.js 拦截器同口径），
 * 其余非 2xx 抛出 httpErrorText 翻译后的可读原因；429 读取响应体以带上等待窗宽。
 * 本页全走裸 fetch（导出要拿 blob / SSE 要读流），不经过 axios 拦截器，
 * 每个调用点都必须 `await` 这里，否则会话过期只在页面里飘一句文案、永远回不到登录页。
 */
async function assertOk(resp, action) {
  if (resp.ok) return
  if (resp.status === 401) {
    clearAuth()
    window.location.href = '/login'
    throw new Error('登录已过期，请重新登录')
  }
  let data = null
  if (resp.status === 429) {
    try {
      data = await resp.json()
    } catch (e) {
      data = null
    }
  }
  const err = new Error(httpErrorText(resp, action, data))
  err.translated = true
  throw err
}

/** 统一失败文案：响应类错误已翻译直接用；网络层失败给可行动提示，不把 `Failed to fetch` 甩给用户 */
function failText(e, action = '操作') {
  if (e?.translated) return e.message
  if (e?.name === 'AbortError') return `${action}失败：已取消`
  return `${action}失败：请检查网络后重试`
}

async function exportReport(id, format = 'md') {
  if (!id || exportingId.value) return
  exportingId.value = id
  try {
    const resp = await fetch(`/api/advisor/reports/${id}/export?format=${format}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    await assertOk(resp, '导出报告')

    // 必须走 blob：导出接口要 Authorization 头，window.open 带不上 token
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `择居报告_${id}.${format}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${format.toUpperCase()}`)
  } catch (e) {
    ElMessage.error(failText(e, '导出报告'))
  } finally {
    exportingId.value = null
  }
}

/**
 * 改名：只允许改标题。
 * 原始提问与报告正文属于研究记录，改了就失去对比意义 —— 后端 PATCH 也只收
 * title / note 两个字段，前后端口径必须一致。
 */
async function renameReport(item) {
  if (renamingId.value) return
  renamingId.value = item.id
  try {
    const result = await ElMessageBox.prompt('新的报告标题（最多 128 字）', '改名', {
      inputValue: item.title || item.question || '',
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValidator: (v) => {
        const text = (v || '').trim()
        if (!text) return '标题不能为空'
        return text.length <= 128 || '标题最多 128 字'
      },
    }).catch(() => null)
    if (!result) return // 取消

    const title = (result.value || '').trim()
    try {
      const resp = await fetch(`/api/advisor/reports/${item.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
        body: JSON.stringify({ title }),
      })
      await assertOk(resp, '改名')
      const updated = await resp.json()
      // 只改列表里的这一项：整表重拉会丢滚动位置
      item.title = updated.title || title
      ElMessage.success('已改名')
    } catch (e) {
      ElMessage.error(failText(e, '改名'))
    }
  } finally {
    renamingId.value = null
  }
}

async function removeReport(item) {
  if (removingId.value) return
  removingId.value = item.id
  try {
    try {
      await ElMessageBox.confirm(
        `确定删除「${item.title || item.question}」？删除后不可恢复`,
        '删除报告',
        { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
      )
    } catch (e) {
      return // 用户取消
    }

    try {
      const resp = await fetch(`/api/advisor/reports/${item.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${getToken()}` },
      })
      await assertOk(resp, '删除记录')

      history.value.items = history.value.items.filter((x) => x.id !== item.id)
      if (currentReportId.value === item.id) {
        currentReportId.value = null
        reset()
      }
      ElMessage.success('已删除')
    } catch (e) {
      ElMessage.error(failText(e, '删除记录'))
    }
  } finally {
    removingId.value = null
  }
}

async function loadLatestReport() {
  try {
    const resp = await fetch('/api/advisor/reports?page=1&page_size=1', {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    await assertOk(resp, '加载报告')
    const data = await resp.json()
    if (data.items && data.items.length) await loadReport(data.items[0].id, true)
  } catch (e) {
    // 静默：任务已结束，报告载入失败不该再叠一条错误提示
  }
}

async function copyReport() {
  try {
    await navigator.clipboard.writeText(report.value)
    ElMessage.success('已复制')
  } catch (e) {
    ElMessage.warning('复制失败，请手动选中复制')
  }
}

function escapeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
  ))
}

/**
 * 独立 HTML：摘要 + 两城数值表 + 8 段正文 + 引用，样式内联。
 * 走前端生成而不是后端模板：导出件与页面同一份摘要与渲染，也省得为 markdown 给后端加依赖。
 */
function buildStandaloneHtml() {
  const s = summary.value
  const cities = s?.cities || []
  const heading = `择居报告：${s?.job || question.value || '城市选择'}`
  const sub = [s?.city_a, s?.city_b].filter(Boolean).join(' vs ')
  const cityRows = cities.map((c) => `
      <tr>
        <td>${escapeHtml(c.city)}</td>
        <td>${fmtMoney(c.salary_p50)}</td>
        <td>${fmtMoney(c.rent)}</td>
        <td>${fmtMoney(c.living)}</td>
        <td><b>${fmtMoney(c.disposable.median)}</b></td>
        <td>${escapeHtml(c.confidence_level)}</td>
      </tr>`).join('')

  const decision = s
    ? `<section class="decision">
      <h2>${escapeHtml(decisionTitle.value)}</h2>
      <p>${escapeHtml(decisionRange.value)}${
        probability.value != null
          ? ` ｜ 概率 ${Math.round(probability.value * 100)}%`
          : ' ｜ 样本不足，未给概率'
      }</p>
      <p class="muted">${escapeHtml(s.flip || '')}</p>
    </section>
    <table>
      <thead><tr><th>城市</th><th>月薪中位</th><th>月租金</th><th>月消费</th><th>可支配（中位）</th><th>可信度</th></tr></thead>
      <tbody>${cityRows}</tbody>
    </table>
    <p class="muted">${escapeHtml(s.basis || '')}</p>`
    : ''

  const cites = (citations.value || []).length
    ? `<h2>关键引用</h2><ol>${citations.value
        .map((c) => `<li><a href="${escapeHtml(c.url)}">${escapeHtml(c.title || c.url)}</a></li>`)
        .join('')}</ol>`
    : ''

  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>${escapeHtml(heading)}</title>
<style>
  body { font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; max-width: 900px; margin: 32px auto; padding: 0 20px; color: #161616; line-height: 1.75; }
  h1 { font-size: 24px; border-bottom: 2px solid #0f62fe; padding-bottom: 10px; }
  h2 { font-size: 19px; margin-top: 28px; border-bottom: 1px solid #dde1e6; padding-bottom: 6px; }
  h3 { font-size: 16px; margin-top: 20px; }
  .meta { color: #525252; font-size: 13px; }
  .decision { border: 1px solid #dde1e6; border-left: 4px solid #0f62fe; background: #f7f9fc; padding: 14px 18px; margin: 20px 0; }
  .decision h2 { margin: 0 0 6px; border: none; padding: 0; }
  .decision p { margin: 4px 0; }
  .muted { color: #6f6f6f; font-size: 13px; }
  table { border-collapse: collapse; width: 100%; margin: 12px 0 18px; font-size: 14px; }
  th, td { border: 1px solid #dde1e6; padding: 8px 10px; text-align: left; }
  th { background: #f2f4f8; }
  blockquote { border-left: 3px solid #dde1e6; margin: 12px 0; padding: 4px 14px; color: #525252; }
  code { background: #f2f4f8; border-radius: 3px; padding: 1px 4px; }
  footer { margin-top: 36px; border-top: 1px solid #dde1e6; padding-top: 10px; font-size: 12px; color: #6f6f6f; }
  @media print { body { margin: 0; max-width: none; } .decision, table { break-inside: avoid; } h2 { break-after: avoid; } }
</style>
</head>
<body>
<h1>${escapeHtml(heading)}</h1>
<p class="meta">${escapeHtml(sub)}${s?.generated_at ? ` ｜ 生成于 ${escapeHtml(s.generated_at)}` : ''}</p>
${decision}
${renderMarkdown(report.value)}
${cites}
<footer>由智择 ZhiZe 城市择居研究生成。口径：税前，不折算五险一金与个税；标记为「估值」的字段为网络检索未覆盖时的城市先验值。</footer>
</body>
</html>`
}

function downloadFile(content, filename, type) {
  const blob = new Blob([content], { type })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

// 本地日期（不取 UTC：东八区 00:00–08:00 的 UTC 日期会早一天，与推荐页口径一致）
function localDateString(date = new Date()) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function exportHtml() {
  if (!report.value) return
  const s = summary.value
  const pair = [s?.city_a, s?.city_b].filter(Boolean).join('vs')
  const day = localDateString()
  downloadFile(
    buildStandaloneHtml(),
    `择居报告_${pair || '城市对比'}_${day}.html`,
    'text/html;charset=utf-8',
  )
  ElMessage.success('已导出 HTML（可直接打开，或另存为 PDF）')
}

function printReport() {
  if (!report.value) return
  const win = window.open('', '_blank')
  if (!win) {
    ElMessage.warning('浏览器拦截了新窗口，请允许弹窗后重试')
    return
  }
  win.document.write(buildStandaloneHtml())
  win.document.close()
  win.focus()
  // 等内容与样式落进新窗口再调起打印，避免打出空白页
  setTimeout(() => win.print(), 400)
}

/** 返回研究视图：不重新拉数据，历史列表留在内存里，再点开是即时的 */
function backToResearch() {
  historyMode.value = false
}

/** 当前载入的那份报告在列表里高亮 —— 返回研究后再进来，能一眼找到刚才看的是哪条 */
function historyRowClass({ row }) {
  return currentReportId.value === row.id ? 'is-current' : ''
}

/** 报告头部的导出下拉：HTML 走前端生成，MD / JSON 走后端导出接口 */
function handleExport(command) {
  if (command === 'html') return exportHtml()
  if (command === 'md') return exportReport(currentReportId.value, 'md')
  if (command === 'json') return exportReport(currentReportId.value, 'json')
}

async function openHistory() {
  if (loadingHistory.value) return
  historyMode.value = true
  loadingHistory.value = true
  historyError.value = ''
  try {
    const resp = await fetch('/api/advisor/reports?page=1&page_size=20', {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    await assertOk(resp, '加载历史记录')
    history.value = await resp.json()
  } catch (e) {
    // 只弹 toast 不够：列表区会退回「还没有历史报告」，用户会以为本来就没数据。
    // 429 时最容易被误判成「从没跑过研究」，所以必须把错误状态画在列表里
    historyError.value = failText(e, '加载历史记录')
  } finally {
    loadingHistory.value = false
  }
}

async function loadReport(id, silent = false) {
  const seq = ++reportSeq
  try {
    const resp = await fetch(`/api/advisor/reports/${id}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    await assertOk(resp, '加载报告')
    const d = await resp.json()
    // 等待期间又点了别的报告（或组件已卸载）：这次响应作废
    if (seq !== reportSeq || disposed) return

    reset()
    currentReportId.value = d.id
    question.value = d.question || ''
    report.value = d.report || ''
    citations.value = d.citations || []
    fillReportMeta({
      cities: [d.city_a, d.city_b].filter(Boolean),
      duration: d.duration_ms ? Math.round(d.duration_ms / 1000) : 0,
    })
    jobs.value = d.jobs || []
    costs.value = d.costs || []
    incomes.value = d.incomes || []
    // 老报告没有摘要（summary 列是后加的），此时不显示摘要卡，正文与表格照旧
    summary.value = d.summary || null
    // 历史报告不保存当时的计划进度，plan 保持为空（进度卡片自然不渲染）
    historyMode.value = false
    if (!silent) ElMessage.success('已载入历史报告')
  } catch (e) {
    if (seq !== reportSeq) return
    // 静默路径（任务结束后自动载入最新报告）：失败不再叠一条错误提示
    if (!silent) ElMessage.error(failText(e, '载入报告'))
  }
}

async function loadHealth() {
  try {
    const resp = await fetch('/api/advisor/health', {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    if (resp.status === 401) {
      clearAuth()
      window.location.href = '/login'
      return
    }
    if (resp.ok) health.value = await resp.json()
  } catch (e) {
    // 健康检查失败不阻塞使用
  }
}

const onWindowResize = () => {
  summaryChart?.resize()
}

onMounted(async () => {
  disposed = false // 组件可能被 keep-alive 复用：重新挂载要重新开闸
  window.addEventListener('resize', onWindowResize)
  loadHealth()
  // 进门先问一句：后台可能还有上一次没跑完的研究。
  // 不问的话用户只看到空页面，会以为系统没反应，再点一次又被 429 挡住
  await recoverRunning()
})

onUnmounted(() => {
  window.removeEventListener('resize', onWindowResize)
  if (summaryChart) {
    summaryChart.dispose()
    summaryChart = null
  }
  // 主动断开：后台任务照跑，回来按 last_seq 续播。
  // 不主动断的话，卸载后的组件还会收事件 —— 研究完成时会把提示弹到别的页面上。
  // disposed 必须先置位：abortStream() 会让 subscribeTask 返回 false，
  // 调用方随后会「回落到轮询」，那一步必须被这道闸拦住。
  disposed = true
  abortStream()
  stopStatusPolling()
  stopElapsed()
})
</script>

<style scoped>
/* 1100 是「阅读宽度」，放在整页上会让内容缩在中间一条 —— 卡片放宽到 1280，
   正文段落靠 .report 自身的行高控制可读性，不靠整页变窄 */
.city-research {
  max-width: 1280px;
  margin: 0 auto;
}

.block {
  margin-bottom: 16px;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.head-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}

.last-log {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--zz-line);
  font-size: 12px;
  color: var(--zz-txt-3);
}

.head-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ask-row {
  display: flex;
  gap: 12px;
}

.examples {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.examples-label {
  color: var(--zz-txt-3);
  font-size: 13px;
}

/* ---------- 测算面板 ---------- */
.est-collapse {
  margin-top: 12px;
  border-top: 1px dashed var(--zz-line);
}

.est-collapse :deep(.el-collapse-item__header) {
  height: auto;
  padding: 10px 0 4px;
  border-bottom: none;
  line-height: 1.6;
}

.est-collapse :deep(.el-collapse-item__wrap) {
  border-bottom: none;
}

.est-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--zz-txt);
}

.est-hint {
  margin-left: 10px;
  font-size: 11.5px;
  font-weight: 400;
  color: var(--zz-txt-4);
}

.est-form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 14px;
  padding-top: 6px;
}

.est-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.est-label {
  font-size: 12px;
  color: var(--zz-txt-3);
}

.est-field :deep(.el-input-number),
.est-field :deep(.el-select) {
  width: 100%;
}

.est-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 14px;
}

.est-tip {
  font-size: 11.5px;
  color: var(--zz-txt-4);
}

.est-error {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--el-color-danger);
}

.est-result {
  margin-top: 14px;
  padding: 14px 16px;
  border-radius: var(--zz-radius-sm);
  background: var(--zz-panel-2);
  border: 1px solid var(--zz-line-soft);
}

/* 结果数字是全页的视觉落点：左侧信号色短棒 + 大号等宽数字 */
.est-figure {
  padding-left: 12px;
  border-left: 3px solid var(--zz-signal);
}

.est-value {
  margin: 2px 0 4px;
  font-size: 30px;
  font-weight: 700;
  line-height: 1.15;
  color: var(--zz-txt);
}

.est-unit {
  margin-left: 4px;
  font-size: 13px;
  font-weight: 500;
  color: var(--zz-txt-3);
}

.est-sub {
  font-size: 11.5px;
  color: var(--zz-txt-3);
  line-height: 1.6;
}

.est-rows {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--zz-line);
}

.est-row {
  display: grid;
  grid-template-columns: 1fr auto 48px;
  align-items: center;
  gap: 10px;
  padding: 4px 0;
  font-size: 12.5px;
  color: var(--zz-txt-2);
}

.est-row-name {
  color: var(--zz-txt-3);
}

.est-share {
  text-align: right;
  font-size: 11.5px;
  color: var(--zz-txt-4);
}

.est-identity {
  margin-top: 6px;
  font-size: 11px;
  color: var(--zz-txt-4);
  font-family: var(--zz-font-mono);
}

.est-market {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--zz-line);
}

.est-market-head {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--zz-txt-2);
}

.est-market-n {
  margin-left: 8px;
  font-size: 11px;
  font-weight: 400;
  color: var(--zz-txt-4);
}

.est-market-nums {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin: 6px 0;
  font-size: 12.5px;
  color: var(--zz-txt-2);
  font-family: var(--zz-font-mono);
}

.est-market-gap,
.est-market-note {
  font-size: 12px;
  line-height: 1.65;
  color: var(--zz-txt-3);
}

.est-warn {
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: var(--zz-radius-sm);
  border-left: 3px solid var(--zz-amber);
  background: var(--zz-amber-soft);
  font-size: 12px;
  line-height: 1.6;
  color: var(--zz-txt-2);
}

.est-caliber {
  margin-top: 10px;
  font-size: 11px;
  color: var(--zz-txt-4);
  line-height: 1.6;
}

@media (max-width: 780px) {
  .est-form {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.plan-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--zz-line);
}

.plan-row:last-child {
  border-bottom: none;
}

.plan-row .ok {
  color: var(--el-color-success);
}

.plan-row .doing {
  color: var(--zz-signal);
}

.plan-row .wait {
  color: var(--zz-txt-4);
}

.plan-title {
  flex: 1;
  font-size: 14px;
  color: var(--zz-txt);
}

.formula {
  font-size: 12px;
  color: var(--zz-txt-3);
}

.pos {
  color: var(--el-color-success);
}

.neg {
  color: var(--el-color-danger);
}

/* ============ 决策摘要卡 ============ */
.decision-card :deep(.el-card__body) {
  padding: 18px 20px;
}

.decision-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 18px;
  align-items: stretch;
}

.decision-title {
  margin: 6px 0 8px;
  font-family: var(--zz-font-display);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.35;
  color: var(--zz-txt);
}

.decision-range {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--zz-txt-3);
  font-variant-numeric: tabular-nums;
}

.decision-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.decision-sample {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--zz-txt-3);
}

.sample-warn {
  margin-left: 6px;
}

.decision-risk {
  margin-top: 10px;
  padding: 9px 12px;
  border-radius: var(--zz-radius-sm);
  border-left: 3px solid var(--zz-amber);
  background: var(--zz-amber-soft);
  color: var(--zz-txt-2);
  font-size: 12.5px;
  line-height: 1.6;
}

.decision-chart {
  min-height: 190px;
}

.decision-basis {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--zz-line);
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--zz-txt-4);
}

.identity-tag {
  flex: none;
  font-size: 11px;
}

/* ---------- 8 段折叠正文 ---------- */
.report-sections {
  margin-top: 4px;
  border-top: none;
}

.sec-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--zz-txt);
}

.sec-title em {
  font-style: normal;
  font-size: 10px;
  color: var(--zz-signal);
}

@media (max-width: 780px) {
  .decision-grid {
    grid-template-columns: 1fr;
  }

  .decision-chart {
    min-height: 220px;
  }
}

/* ============ 报告排版（论文式：清晰层级 + 可扫读的表格） ============ */
.report {
  line-height: 1.78;
  font-size: 14px;
  color: var(--zz-txt-2);
}

.report :deep(p) {
  margin: 10px 0;
}

/* 一级标题就是报告题目，用衬线感的展示字体压住整页 */
.report :deep(h1) {
  margin: 4px 0 14px;
  font-family: var(--zz-font-display);
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.3;
  color: var(--zz-txt);
}

/* 二级标题对应报告固定 8 段：左侧信号色短棒 + 底部细线，也是目录锚点 */
.report :deep(h2) {
  margin: 26px 0 12px;
  padding: 0 0 8px 12px;
  border-left: 3px solid var(--zz-signal);
  border-bottom: 1px solid var(--zz-line);
  font-family: var(--zz-font-ui);
  font-size: 16.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  color: var(--zz-txt);
  scroll-margin-top: 16px;
}

.report :deep(h3) {
  margin: 18px 0 8px;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--zz-txt);
}

.report :deep(strong) {
  color: var(--zz-txt);
  font-weight: 600;
}

.report :deep(a) {
  color: var(--zz-signal);
  text-decoration: none;
  border-bottom: 1px solid var(--zz-signal-soft);
}

.report :deep(a:hover) {
  border-bottom-color: var(--zz-signal);
}

.report :deep(ul),
.report :deep(ol) {
  margin: 10px 0;
  padding-left: 22px;
}

.report :deep(li) {
  margin: 5px 0;
}

.report :deep(li::marker) {
  color: var(--zz-signal);
}

/* 表格：报告里最常被读的部分，表头淡底 + 斑马纹 + 数字等宽 */
.report :deep(table) {
  border-collapse: separate;
  border-spacing: 0;
  width: 100%;
  margin: 12px 0;
  font-size: 13px;
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-sm);
  overflow: hidden;
}

.report :deep(th),
.report :deep(td) {
  padding: 8px 12px;
  text-align: left;
  border-bottom: 1px solid var(--zz-line-soft);
  font-variant-numeric: tabular-nums;
}

.report :deep(th) {
  background: var(--zz-table-head-bg);
  color: var(--zz-txt-2);
  font-weight: 600;
  white-space: nowrap;
}

.report :deep(tbody tr:nth-child(even)) {
  background: var(--zz-stripe);
}

.report :deep(tbody tr:last-child td) {
  border-bottom: none;
}

.report :deep(blockquote) {
  margin: 12px 0;
  padding: 10px 14px;
  background: var(--zz-tint-blue);
  border-left: 3px solid var(--zz-signal);
  border-radius: 0 var(--zz-radius-sm) var(--zz-radius-sm) 0;
  color: var(--zz-txt-2);
  font-size: 13px;
}

.report :deep(hr) {
  margin: 20px 0;
  border: none;
  border-top: 1px dashed var(--zz-line);
}

.report :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--zz-hover-wash);
  font-family: var(--zz-font-mono);
  font-size: 12.5px;
  color: var(--zz-txt);
}

/* ---------- 报告头：标题 + 元信息 ---------- */
.report-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.report-meta {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.meta-chip {
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid var(--zz-line);
  background: var(--zz-tint-blue);
  font-family: var(--zz-font-mono);
  font-size: 10.5px;
  letter-spacing: 0.04em;
  color: var(--zz-txt-3);
}

/* ---------- 空态引导 ---------- */
.guide-head {
  margin-bottom: 14px;
}

.guide-title {
  display: block;
  font-size: 15px;
  font-weight: 600;
  color: var(--zz-txt);
}

.guide-sub {
  display: block;
  margin-top: 4px;
  font-size: 12.5px;
  color: var(--zz-txt-3);
}

.guide-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.guide-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 13px 14px;
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-sm);
  background: var(--zz-panel);
  font-family: var(--zz-font-ui);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.18s ease, background 0.18s ease;
}

.guide-card:hover {
  border-color: var(--zz-signal);
  background: var(--zz-signal-soft);
}

.g-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--zz-txt);
}

.g-desc {
  font-size: 12px;
  line-height: 1.55;
  color: var(--zz-txt-3);
}

@media (max-width: 1000px) {
  .guide-grid {
    grid-template-columns: 1fr;
  }
}

/* ---------- 历史列表（独立视图，不是抽屉） ---------- */
.history-search {
  width: 220px;
}

.history-view {
  min-height: 260px;
}

.history-table :deep(.el-table__row) {
  cursor: pointer;
}

/* 当前载入的那份：左侧蓝条 + 淡蓝底，与 hover 态区分开 */
.history-table :deep(.is-current) td.el-table__cell {
  background: var(--zz-signal-soft);
}

.history-table :deep(.is-current) td.el-table__cell:first-child {
  box-shadow: inset 3px 0 0 var(--zz-signal);
}

.h-title {
  font-weight: 600;
  color: var(--zz-txt);
}

.h-current {
  margin-left: 8px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--zz-signal);
  color: var(--zz-signal-ink);
  font-size: 10px;
  letter-spacing: 0.04em;
}

/* ---------- 对比表：主值 / 区间 / 可信度 ---------- */
.num-main {
  font-family: var(--zz-font-mono);
  font-size: 15px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.num-sub {
  font-family: var(--zz-font-mono);
  font-size: 12px;
  color: var(--zz-txt-3);
  font-variant-numeric: tabular-nums;
}

/* 来源与证据是两件事，两行说清；并排两个标签会被读成互相矛盾 */
.conf-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.conf-line {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  line-height: 1.4;
}

.conf-line-tip {
  cursor: help;
}

.conf-key {
  flex: none;
  padding: 0 5px;
  border-radius: 3px;
  background: var(--zz-panel-2);
  color: var(--zz-txt-3);
  font-size: 10.5px;
  letter-spacing: 0.02em;
}

.conf-ok,
.conf-success {
  color: var(--el-color-success);
}

.conf-warn,
.conf-warning {
  color: var(--zz-amber);
}

.conf-danger {
  color: var(--el-color-danger);
}

.conf-info {
  color: var(--zz-txt-3);
}

/* ---------- 目录 ---------- */
.report-toc {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 18px;
  padding: 10px 12px;
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-sm);
  background: var(--zz-panel-2);
}

.toc-label {
  font-family: var(--zz-font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--zz-txt-3);
}

.toc-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  background: var(--zz-panel);
  font-size: 11.5px;
  color: var(--zz-txt-2);
  text-decoration: none;
  transition: all 0.16s ease;
}

.toc-item em {
  font-style: normal;
  font-size: 9.5px;
  color: var(--zz-signal);
}

.toc-item:hover {
  border-color: var(--zz-signal);
  color: var(--zz-signal);
}

/* ---------- 引用列表 ---------- */
.citations {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--zz-line);
}

.citations h4 {
  margin: 0 0 10px;
  font-family: var(--zz-font-mono);
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--zz-txt-3);
}

.cite-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 0;
  font-size: 12.5px;
}

.cite-idx {
  color: var(--zz-signal);
  font-size: 11px;
}

.cite-row a {
  flex: 1;
  min-width: 0;
  color: var(--zz-txt-2);
  text-decoration: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-row a:hover {
  color: var(--zz-signal);
  text-decoration: underline;
}

.cite-domain {
  padding: 1px 7px;
  border-radius: 4px;
  border: 1px solid var(--zz-line);
  background: var(--zz-panel-2);
  font-size: 10px;
  color: var(--zz-txt-3);
}
</style>
