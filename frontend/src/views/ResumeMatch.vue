<template>
  <div class="resume-match-container">
    <!-- 页面标题 -->
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Resume Match</span>
        <h1>简历智能匹配</h1>
        <p>上传简历，AI 自动解析并匹配最适合的岗位</p>
      </div>
    </header>

    <!-- 上传区域 -->
    <el-card class="upload-section" v-if="!currentResume">
      <template #header>
        <div class="card-header">
          <span>上传简历</span>
        </div>
      </template>
      
      <el-upload
        class="resume-uploader"
        drag
        :action="uploadUrl"
        :headers="uploadHeaders"
        :http-request="uploadResume"
        :disabled="uploading"
        :on-success="handleUploadSuccess"
        :on-error="handleUploadError"
        :before-upload="beforeUpload"
        :limit="1"
        :on-exceed="handleExceed"
      >
        <el-icon class="el-icon--upload"><upload-filled /></el-icon>
        <div class="el-upload__text">
          将文件拖到此处，或<em>点击上传</em>
        </div>
        <template #tip>
          <div class="el-upload__tip">
            支持 PDF、Word (docx)、TXT 格式，最大 10MB
          </div>
        </template>
      </el-upload>

      <!-- 解析与上传在同一个请求里完成：el-upload 进度条到 100% 后服务端还在调模型，
           没有这段提示，用户会以为卡死在「上传成功」态 -->
      <el-alert
        v-if="uploading"
        class="upload-status"
        type="info"
        show-icon
        :closable="false"
        title="正在上传并解析简历，AI 解析可能需要数十秒，请耐心等待…"
      />
    </el-card>

    <!-- 简历解析结果 -->
    <el-card class="resume-info" v-if="currentResume">
      <template #header>
        <div class="card-header">
          <span>简历信息</span>
          <div class="card-actions">
            <!-- 上传区在 currentResume 存在时隐藏；没有这个出口，想换一份简历只能
                 先把当前这份删掉（数据丢失）或者刷新页面 -->
            <el-button text size="small" @click="resetSelection">更换简历</el-button>
            <el-button type="primary" size="small" @click="startMatch" :loading="matching" :disabled="!!deletingId">
              开始匹配
            </el-button>
          </div>
        </div>
      </template>

      <!-- 降级提示要留在页面上：上传时只有一次性 toast，切回来就再也看不出
           这份简历的字段是模型读出来的还是正则猜出来的 -->
      <el-alert
        v-if="currentIsDegraded"
        class="degraded-alert"
        type="warning"
        show-icon
        :closable="false"
        title="这份简历是用规则提取的（AI 解析当时不可用），部分字段可能为空或不准"
      />

      <el-descriptions :column="2" border>
        <el-descriptions-item label="姓名">{{ currentResume.name || '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="学历">{{ currentResume.education || '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="院校">{{ currentResume.school || '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="专业">{{ currentResume.major || '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="工作年限">{{ currentResume.experience_years ? currentResume.experience_years + '年' : '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="当前职位">{{ currentResume.current_position || '未识别' }}</el-descriptions-item>
        <el-descriptions-item label="技能" :span="2">
          <el-tag v-for="skill in (currentResume.skills || [])" :key="skill" class="skill-tag">
            {{ skill }}
          </el-tag>
          <span v-if="!currentResume.skills || currentResume.skills.length === 0">未识别</span>
        </el-descriptions-item>
        <el-descriptions-item label="期望城市">
          {{ (currentResume.expected_cities || []).join('、') || '未设置' }}
        </el-descriptions-item>
        <el-descriptions-item label="期望薪资">
          {{ currentResume.expected_salary_min && currentResume.expected_salary_max 
             ? currentResume.expected_salary_min/1000 + 'K-' + currentResume.expected_salary_max/1000 + 'K'
             : '未设置' }}
        </el-descriptions-item>
      </el-descriptions>
    </el-card>

    <!-- 匹配结果 -->
    <el-card class="match-results" v-if="matchResults">
      <template #header>
        <div class="card-header">
          <span>匹配结果 (共{{ matchResults.total_matches }}个)</span>
        </div>
      </template>
      
      <!-- 匹配摘要 -->
      <div class="match-summary" v-if="matchResults.summary">
        <el-alert
          :title="'平均匹配分：' + fmtScore(matchResults.summary.average_score)"
          type="info"
          show-icon
          :closable="false"
        />
        <div class="recommendations" v-if="matchResults.summary.recommendations">
          <p v-for="(rec, index) in matchResults.summary.recommendations" :key="index">
            {{ rec }}
          </p>
        </div>
      </div>

      <!-- 匹配列表 -->
      <el-empty
        v-if="!matchResults.matches || matchResults.matches.length === 0"
        description="没有找到匹配的岗位，可能库里岗位较少或筛选条件较窄"
      >
        <el-button type="primary" size="small" @click="goJobs">去岗位库浏览</el-button>
      </el-empty>
      <div v-else class="match-list">
        <div v-for="match in matchResults.matches" :key="match.job_id" class="match-item">
          <div class="match-header">
            <h3>{{ match.job_title }}</h3>
            <el-tag :type="getScoreType(match.total_score)" size="large">
              匹配分 {{ fmtScore(match.total_score) }}
            </el-tag>
          </div>
          
          <div class="match-info">
            <span>{{ match.company }}</span>
            <span>{{ match.city }}</span>
            <span>{{ match.salary }}</span>
            <span v-if="match.job_type">{{ match.job_type }}</span>
          </div>
          
          <div class="match-scores">
            <el-progress :percentage="match.skill_score" :stroke-width="8" />
            <span class="score-label">技能匹配</span>
            
            <el-progress :percentage="match.experience_score" :stroke-width="8" />
            <span class="score-label">经验匹配</span>
            
            <el-progress :percentage="match.education_score" :stroke-width="8" />
            <span class="score-label">学历匹配</span>
          </div>
          
          <div class="match-skills">
            <p v-if="match.matched_skills && match.matched_skills.length">
              <span class="skill-flag">匹配技能</span>
              <el-tag v-for="s in match.matched_skills" :key="s" type="success" size="small">{{ s }}</el-tag>
            </p>
            <p v-if="match.missing_skills && match.missing_skills.length">
              <span class="skill-flag">缺失技能</span>
              <el-tag v-for="s in match.missing_skills" :key="s" type="danger" size="small">{{ s }}</el-tag>
            </p>
          </div>
          
          <div class="match-suggestions" v-if="match.optimization_suggestions && match.optimization_suggestions.length">
            <p><strong>优化建议:</strong></p>
            <ul>
              <li v-for="(sug, idx) in match.optimization_suggestions" :key="idx">{{ sug }}</li>
            </ul>
          </div>
        </div>
      </div>
    </el-card>

    <!-- 历史简历：加载失败时保留卡片并给出重试入口，不能只 console.error 让列表凭空消失 -->
    <el-card class="history-section" v-if="resumeList.length > 0 || resumeListError">
      <template #header>
        <div class="card-header">
          <span>历史简历</span>
        </div>
      </template>

      <div v-loading="loadingResumeList">
        <div v-if="resumeListError" class="load-error">
          <el-alert type="error" show-icon :closable="false" :title="resumeListError" />
          <el-button size="small" :loading="loadingResumeList" @click="loadResumeList">重试</el-button>
        </div>
        <el-table v-else :data="resumeList" style="width: 100%">
        <el-table-column prop="filename" label="文件名" />
        <el-table-column prop="name" label="姓名" width="100" />
        <el-table-column prop="education" label="学历" width="80" />
        <el-table-column prop="experience_years" label="经验" width="80">
          <template #default="scope">
            {{ scope.row.experience_years ? scope.row.experience_years + '年' : '-' }}
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110">
          <template #default="scope">
            <!-- 三态：parsed / parsed_degraded / failed。
                 降级既不是失败（字段是有的），也不等于 AI 解析（字段是正则猜的），
                 混成「已解析」会让用户误判这份简历的可信度 -->
            <el-tag :type="statusTagOf(scope.row).type">{{ statusTagOf(scope.row).text }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="scope">
            <el-button size="small" @click="selectResume(scope.row)">选择</el-button>
            <el-button
              size="small"
              type="danger"
              :loading="deletingId === scope.row.id"
              :disabled="!!deletingId"
              @click="deleteResume(scope.row)"
            >删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      </div>
    </el-card>

    <!-- 最近匹配：按「简历 × 岗位」去重后的最新快照 -->
    <el-card class="history-section" v-if="matchHistory.length > 0 || matchHistoryError">
      <template #header>
        <div class="card-header">
          <span>最近匹配</span>
          <el-button text size="small" :loading="loadingHistory" @click="loadHistory">刷新</el-button>
        </div>
      </template>

      <div v-loading="loadingHistory">
        <div v-if="matchHistoryError" class="load-error">
          <el-alert type="error" show-icon :closable="false" :title="matchHistoryError" />
          <el-button size="small" :loading="loadingHistory" @click="loadHistory">重试</el-button>
        </div>
        <el-table v-else :data="matchHistory" style="width: 100%">
        <el-table-column label="岗位" min-width="180">
          <template #default="scope">
            <span v-if="scope.row.job_title">{{ scope.row.job_title }}</span>
            <!-- 岗位可能已被批量清理：显示「已删除」而不是留空白行 -->
            <span v-else class="zz-muted">岗位已删除</span>
          </template>
        </el-table-column>
        <el-table-column prop="company" label="公司" min-width="140" />
        <el-table-column prop="city" label="城市" width="90" />
        <el-table-column prop="total_score" label="匹配分" width="100">
          <template #default="scope">
            <span class="zz-num">{{ fmtScore(scope.row.total_score) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="resume_name" label="简历" width="160" />
        <el-table-column prop="created_at" label="时间" width="170" />
      </el-table>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import api from '@/utils/api'
import { getToken } from '@/utils/auth'

const router = useRouter()
const currentResume = ref(null)
const matchResults = ref(null)
const resumeList = ref([])
// 最近匹配：match_results 以前只写不读，用户重新匹配后旧结果既看不到也删不掉
const matchHistory = ref([])
const matching = ref(false)
// 删除在途标记：确认框弹出前占位，避免连点弹多个确认框/并发 DELETE
const deletingId = ref(null)
// 匹配请求的在途控制器：切换/更换/删除简历时中止，旧响应不得回填到新简历下
let matchController = null
// 上传与解析在同一个请求里，上传后到返回前都处于 uploading
const uploading = ref(false)
const loadingResumeList = ref(false)
const loadingHistory = ref(false)
// 两个列表各自的加载错误：不能只 console.error（列表凭空消失）或静默清空
const resumeListError = ref('')
const matchHistoryError = ref('')
// 刷新序号：上传/匹配/删除后的必要刷新不能被在途请求的「防重入」吞掉，旧响应也不能覆盖新列表
let resumeListSeq = 0
let historySeq = 0

// 从 axios 错误里取人能看懂的原因：超时/429 窗宽/后端 message 或字符串 detail，取不到给可行动回退
function loadErrorText(error, fallback) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  if (typeof detail !== 'string' || !detail.trim()) return fallback
  const details = data?.details || {}
  if (error?.response?.status === 429 && details.window_seconds) {
    return `${detail}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
  }
  return detail
}

const isCanceled = (error) =>
  error?.code === 'ERR_CANCELED' ||
  error?.name === 'CanceledError' ||
  error?.name === 'AbortError'

const goJobs = () => router.push('/jobs')

// 匹配分统一保留一位小数：卡片、摘要、历史表三处必须是同一种写法
const fmtScore = (value) => Number(value || 0).toFixed(1)

async function loadHistory() {
  const seq = ++historySeq
  loadingHistory.value = true
  matchHistoryError.value = ''
  try {
    // 响应拦截器已解包为后端 body，这里拿到的就是 { items: [...] }
    const res = await api.get('/resume/match-history', { params: { limit: 20 }, silent: true })
    if (seq !== historySeq) return
    matchHistory.value = res?.items || []
  } catch (error) {
    if (seq !== historySeq) return
    matchHistoryError.value = '最近匹配加载失败：' + loadErrorText(error, '请检查网络后重试')
    console.error('加载最近匹配失败:', error)
  } finally {
    if (seq === historySeq) loadingHistory.value = false
  }
}

const uploadUrl = computed(() => '/api/resume/upload')
const uploadHeaders = computed(() => {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
})

// 上传走 api.js（而不是 el-upload 自带 XHR）：token 失效时 401 才会经拦截器
// clearAuth + 跳 /login；解析与上传同一个请求，慢时可能数十秒，超时给足
const uploadResume = async (options) => {
  const formData = new FormData()
  formData.append('file', options.file)
  return api.post('/resume/upload', formData, { silent: true, timeout: 130000 })
}

// 上传前检查
const beforeUpload = (file) => {
  const allowedTypes = ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'text/plain']
  const isAllowed = allowedTypes.includes(file.type) || file.name.endsWith('.docx') || file.name.endsWith('.txt')
  
  if (!isAllowed) {
    ElMessage.error('只支持 PDF、Word、TXT 格式!')
    return false
  }
  
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.error('文件大小不能超过 10MB!')
    return false
  }

  uploading.value = true
  return true
}

// 上传成功（后端在同一请求内完成解析，返回时已是解析结果）
const handleUploadSuccess = (response) => {
  uploading.value = false
  if (response && response.success === false) {
    ElMessage.error(response.error || '简历解析失败')
    return
  }
  if (response && response.degraded) {
    // 明确告知这轮不是 AI 解析的结果，避免用户误以为模型识别不全
    ElMessage.warning('AI 解析暂不可用，已改用规则提取，部分字段可能为空')
  } else {
    ElMessage.success('简历解析完成')
  }
  currentResume.value = response
  loadResumeList()
}

// 上传失败：el-upload 只给 "fail to post ..." 这类无意义文本，
// 真正的原因在响应体里（如"文件大小超过限制"），需要解析出来告诉用户
const handleUploadError = (error) => {
  uploading.value = false
  // axios 错误原因在 response.data；兼容 el-upload 原生 Error 的 JSON message
  let reason = ''
  const data = error?.response?.data
  if (data) {
    reason = data.message || (typeof data.detail === 'string' ? data.detail : '')
    const details = data.details || {}
    if (reason && error?.response?.status === 429 && details.window_seconds) {
      reason = `${reason}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
    }
  }
  // 超时没有响应体：axios 的 message 是英文 "timeout of 130000ms exceeded"，不能直接甩给用户
  if (!reason && error?.code === 'ECONNABORTED') {
    reason = '请求超时，请稍后重试'
  }
  if (!reason) {
    try {
      const body = JSON.parse(error?.message)
      reason = body?.message || (typeof body?.detail === 'string' ? body.detail : '')
    } catch {
      reason = ''
    }
  }
  ElMessage.error(reason ? `简历上传失败：${reason}` : '简历上传失败，请检查文件格式与大小后重试')
}

// 超出限制
const handleExceed = () => {
  ElMessage.warning('只能上传一个文件，请先删除已上传的文件')
}

// 开始匹配
const startMatch = async () => {
  if (matching.value) return
  if (!currentResume.value) {
    ElMessage.warning('请先上传简历')
    return
  }

  const target = currentResume.value
  matching.value = true
  const controller = new AbortController()
  matchController = controller

  try {
    const response = await api.post(
      `/resume/${target.id}/match?top_k=10`,
      undefined,
      { silent: true, signal: controller.signal }
    )
    // 请求期间简历已被切换/更换/删除：结果不属于当前页面，直接丢弃
    if (currentResume.value?.id !== target.id) return
    // api.js 的响应拦截器已 return response.data（即后端 body），
    // 这里再取 .data 会得到 undefined —— 曾导致匹配结果永远不显示
    matchResults.value = response
    ElMessage.success('匹配完成！')
    // 后端 save_match_results 已覆盖 (简历, 岗位) 快照，最近匹配表要同步刷新
    await loadHistory()
  } catch (error) {
    if (isCanceled(error)) return
    ElMessage.error('匹配失败：' + loadErrorText(error, '请检查网络后重试'))
  } finally {
    if (matchController === controller) {
      matchController = null
      matching.value = false
    }
  }
}

// 中止在途匹配：切到别的简历后旧结果回来会挂在新简历卡片下，属于串台
const cancelMatch = () => {
  matchController?.abort()
  matchController = null
  matching.value = false
  matchResults.value = null
}

// 加载简历列表
const loadResumeList = async () => {
  const seq = ++resumeListSeq
  loadingResumeList.value = true
  resumeListError.value = ''
  try {
    const response = await api.get('/resume/list', { silent: true })
    if (seq !== resumeListSeq) return
    resumeList.value = response.resumes || []
  } catch (error) {
    if (seq !== resumeListSeq) return
    resumeListError.value = '历史简历加载失败：' + loadErrorText(error, '请检查网络后重试')
    console.error('加载简历列表失败:', error)
  } finally {
    if (seq === resumeListSeq) loadingResumeList.value = false
  }
}

// 选择简历
const selectResume = (resume) => {
  cancelMatch()
  currentResume.value = resume
  matchResults.value = null
}

// 当前简历是否来自「规则兜底」解析：上传瞬间的 toast 是一次性的，
// 历史列表里重新选中时只能靠库里存的 status 判断
const currentIsDegraded = computed(() => {
  const r = currentResume.value
  return Boolean(r && (r.degraded === true || r.status === 'parsed_degraded'))
})

// 上传成功后的第三个态（parsed / parsed_degraded / 其他）。
// `parsed` 的文案刻意写「已解析」而不是「AI 解析」：本修复之前入库的降级简历
// 也被写成了 parsed，库里无法回溯区分，不能反过来断言它们是模型读出来的
const statusTagOf = (row) => {
  const status = String(row?.status || '')
  if (status === 'parsed_degraded') return { type: 'warning', text: '规则解析' }
  if (status.startsWith('parsed')) return { type: 'success', text: '已解析' }
  return { type: 'danger', text: '解析失败' }
}

// 换一份简历：只清当前选中，不动历史记录（文件与解析结果都还在库里）
const resetSelection = () => {
  cancelMatch()
  currentResume.value = null
  matchResults.value = null
}

// 删除简历
const deleteResume = async (row) => {
  if (deletingId.value) return
  deletingId.value = row?.id ?? null
  try {
    await ElMessageBox.confirm(
      `确定删除简历「${row?.filename || row?.name || '#' + row?.id}」？该简历的解析结果与匹配记录也会一并删除，且不可恢复。`,
      '确认删除',
      { type: 'warning', confirmButtonText: '确定删除', cancelButtonText: '取消' }
    )

    // 删除的就是正在匹配的简历：先中止在途请求，否则结果回来还会刷新已删记录
    if (currentResume.value?.id === row.id) {
      cancelMatch()
    }

    await api.delete(`/resume/${row.id}`, { silent: true })
    ElMessage.success('删除成功')
    
    if (currentResume.value?.id === row.id) {
      currentResume.value = null
      matchResults.value = null
    }
    
    await Promise.all([loadResumeList(), loadHistory()])
  } catch (error) {
    // 确认框点取消或右上角关闭（'cancel' / 'close'）都不是删除失败
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error('删除失败：' + loadErrorText(error, '请检查网络后重试'))
    }
  } finally {
    deletingId.value = null
  }
}

// 获取分数类型
const getScoreType = (score) => {
  if (score >= 80) return 'success'
  if (score >= 60) return 'warning'
  return 'danger'
}

// 初始化
onMounted(() => {
  loadResumeList()
  loadHistory()
})
</script>

<style scoped>
.resume-match-container {
  padding: 20px;
  max-width: 1200px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.degraded-alert {
  margin-bottom: 16px;
}

.upload-status {
  margin-top: 12px;
}

.load-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.skill-flag {
  display: inline-block;
  margin-right: 8px;
  font-family: var(--zz-font-ui);
  font-size: 11.5px;
  letter-spacing: 0.01em;
  color: var(--zz-txt-3);
}

.upload-section {
  margin-bottom: 20px;
}

.resume-uploader {
  width: 100%;
}

.resume-info {
  margin-bottom: 20px;
}

.skill-tag {
  margin-right: 8px;
  margin-bottom: 8px;
}

.match-results {
  margin-bottom: 20px;
}

.match-summary {
  margin-bottom: 20px;
  padding: 15px;
  background: var(--zz-panel-2);
  border-radius: 8px;
}

.recommendations {
  margin-top: 10px;
}

.recommendations p {
  color: var(--zz-txt-2);
  margin: 5px 0;
}

.match-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.match-item {
  padding: 20px;
  border: 1px solid var(--zz-line);
  border-radius: 8px;
  transition: box-shadow 0.3s;
}

.match-item:hover {
  box-shadow: 0 2px 12px 0 rgba(0,0,0,0.1);
}

.match-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 15px;
}

.match-header h3 {
  margin: 0;
  color: var(--zz-txt);
}

.match-info {
  display: flex;
  gap: 20px;
  color: var(--zz-txt-2);
  margin-bottom: 15px;
  flex-wrap: wrap;
}

.match-scores {
  display: flex;
  align-items: center;
  gap: 20px;
  margin-bottom: 15px;
  flex-wrap: wrap;
}

.match-scores .el-progress {
  width: 150px;
}

.score-label {
  color: var(--zz-txt-3);
  font-size: 12px;
}

.match-skills {
  margin-bottom: 15px;
}

.match-skills p {
  margin: 8px 0;
}

.match-skills .el-tag {
  margin-left: 5px;
}

.match-suggestions {
  background: var(--zz-amber-soft);
  padding: 15px;
  border-radius: 4px;
}

.match-suggestions ul {
  margin: 10px 0 0 0;
  padding-left: 20px;
}

.match-suggestions li {
  color: var(--zz-txt-2);
  margin: 5px 0;
}

.history-section {
  margin-bottom: 20px;
}
</style>
