<template>
  <div class="resume-optimizer zz-rise">
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">Resume Optimize</span>
        <h1>简历优化</h1>
        <p>按目标岗位重写项目描述与技能表述，指出与 JD 的差距</p>
      </div>
    </header>

    <el-card class="optimizer-card">
      <template #header>
        <div class="card-header">
          <span>工作区</span>
        </div>
      </template>
      
      <!-- 模式切换 -->
      <el-tabs v-model="activeTab" @tab-change="handleTabChange">
        <el-tab-pane label="简历分析" name="analyze">
          <div class="tab-content">
            <el-input
              v-model="resumeContent"
              type="textarea"
              :rows="10"
              placeholder="请粘贴您的简历内容..."
            />
            <el-button 
              type="primary" 
              @click="analyzeResume" 
              :loading="analyzing"
              style="margin-top: 16px"
            >
              开始分析
            </el-button>
            <div v-if="analyzing" class="wait-hint">
              <span>AI 正在分析简历，通常需要数十秒，请稍候…</span>
              <el-button size="small" @click="cancelAnalyze">停止等待</el-button>
            </div>
          </div>
        </el-tab-pane>
        
        <el-tab-pane label="基于JD优化" name="optimize">
          <div class="tab-content">
            <div class="input-group">
              <label>简历内容：</label>
              <el-input
                v-model="resumeContent"
                type="textarea"
                :rows="6"
                placeholder="请粘贴您的简历内容..."
              />
            </div>
            <div class="input-group">
              <label>岗位描述(JD)：</label>
              <el-input
                v-model="jobDescription"
                type="textarea"
                :rows="6"
                placeholder="请粘贴目标岗位的JD..."
              />
            </div>
            <el-button 
              type="primary" 
              @click="optimizeResume" 
              :loading="optimizing"
              style="margin-top: 16px"
            >
              生成优化建议
            </el-button>
            <div v-if="optimizing" class="wait-hint">
              <span>AI 正在生成优化建议，通常需要数十秒，请稍候…</span>
              <el-button size="small" @click="cancelOptimize">停止等待</el-button>
            </div>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <!-- 请求失败：保留在页面上并给出原因 + 重试，而不是只闪一条 toast -->
    <el-card v-if="analysisError" class="result-card error-card">
      <el-alert type="error" show-icon :closable="false" :title="analysisError" />
      <el-button size="small" style="margin-top: 12px" @click="analyzeResume">重试分析</el-button>
    </el-card>

    <el-card v-if="optimizeError" class="result-card error-card">
      <el-alert type="error" show-icon :closable="false" :title="optimizeError" />
      <el-button size="small" style="margin-top: 12px" @click="optimizeResume">重试生成</el-button>
    </el-card>
    
    <!-- 分析结果 -->
    <el-card v-if="analysisResult" class="result-card">
      <template #header>
        <div class="card-header">
          <span>分析结果</span>
        </div>
      </template>
      
      <!-- 评分展示 -->
      <div class="score-section" v-if="analysisResult.overall_score">
        <el-progress 
          :percentage="analysisResult.overall_score" 
          :color="getScoreColor(analysisResult.overall_score)"
          :stroke-width="20"
          text-inside
        />
        <p class="score-label">简历评分</p>
      </div>
      
      <!-- 基本信息 -->
      <div class="info-section" v-if="analysisResult.basic_info">
        <h4>基本信息检测</h4>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="邮箱">
            <el-tag :type="analysisResult.basic_info.has_contact_info ? 'success' : 'danger'">
              {{ analysisResult.basic_info.has_contact_info ? '已包含' : '未包含' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="手机号">
            <el-tag :type="analysisResult.basic_info.has_phone ? 'success' : 'danger'">
              {{ analysisResult.basic_info.has_phone ? '已包含' : '未包含' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="教育背景">
            <el-tag :type="analysisResult.basic_info.has_education ? 'success' : 'danger'">
              {{ analysisResult.basic_info.has_education ? '已包含' : '未包含' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="工作经验">
            <el-tag :type="analysisResult.basic_info.has_experience ? 'success' : 'danger'">
              {{ analysisResult.basic_info.has_experience ? '已包含' : '未包含' }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>
      </div>
      
      <!-- 技能分析 -->
      <div class="skills-section" v-if="analysisResult.skills_analysis">
        <h4>技能分析</h4>
        <p>共发现 <strong>{{ analysisResult.skills_analysis.total_skills_count }}</strong> 项技能，
           覆盖 <strong>{{ analysisResult.skills_analysis.skill_categories_covered }}</strong> 个类别</p>
        
        <div class="skill-tags" v-for="(skills, category) in analysisResult.skills_analysis.found_skills" :key="category">
          <span class="category-label">{{ category }}：</span>
          <el-tag v-for="skill in skills" :key="skill" class="skill-tag">{{ skill }}</el-tag>
        </div>
      </div>
      
      <!-- 经验分析 -->
      <div class="experience-section" v-if="analysisResult.experience_analysis">
        <h4>经验分析</h4>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="工作年限">
            {{ analysisResult.experience_analysis.years_of_experience ? analysisResult.experience_analysis.years_of_experience + ' 年' : '未识别' }}
          </el-descriptions-item>
          <el-descriptions-item label="经验等级">
            {{ analysisResult.experience_analysis.experience_level }}
          </el-descriptions-item>
          <el-descriptions-item label="项目经历数">
            {{ analysisResult.experience_analysis.project_count }} 个
          </el-descriptions-item>
          <el-descriptions-item label="量化成果">
            <el-tag :type="analysisResult.experience_analysis.has_quantified_results ? 'success' : 'warning'">
              {{ analysisResult.experience_analysis.has_quantified_results ? '已体现' : '建议补充' }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>
      </div>
      
      <!-- 优化建议 -->
      <div class="tips-section" v-if="analysisResult.optimization_tips?.length">
        <h4>优化建议</h4>
        <!-- 只有规则检查时要说清楚：模型建议的粒度远高于规则，不标注会被当成「就这点建议」 -->
        <p class="degraded-hint" v-if="analysisResult.tips_source === 'rules'">
          模型未参与，以下仅为规则检查结果{{ analysisResult.degraded_reason ? '：' + analysisResult.degraded_reason : '' }}
        </p>
        <ul class="tips-list">
          <li v-for="(tip, index) in analysisResult.optimization_tips" :key="index">
            {{ tip }}
          </li>
        </ul>
      </div>
    </el-card>
    
    <!-- JD优化结果 -->
    <el-card v-if="optimizeResult" class="result-card">
      <template #header>
        <div class="card-header">
          <span>基于JD的优化建议</span>
        </div>
      </template>
      
      <!-- 匹配度：拿不到 JD 技能基准时不画 0% 进度条，
           0% 是「一项都不匹配」的结论，而真实情况是「没解析出来」 -->
      <div class="match-section">
        <h4>匹配度分析</h4>
        <template v-if="hasMatchScore">
          <el-progress 
            :percentage="optimizeResult.match_score" 
            :color="getScoreColor(optimizeResult.match_score)"
            :stroke-width="20"
            text-inside
          />
          <p class="match-label">岗位匹配度</p>
        </template>
        <el-alert
          v-else
          type="warning"
          :closable="false"
          show-icon
          title="匹配度暂不可用"
          :description="optimizeResult.match_analysis?.note || '未能从岗位描述中解析出技能要求，请补充更完整的 JD 后重试'"
        />
      </div>

      <el-alert
        v-if="optimizeResult.degraded"
        class="degraded-note"
        type="warning"
        :closable="false"
        show-icon
        title="本次为降级结果"
        :description="optimizeResult.degraded_reason || '模型服务不可用，仅给出规则层面的结论'"
      />
      
      <!-- JD要求分析 -->
      <div class="jd-analysis" v-if="optimizeResult.jd_requirements">
        <h4>岗位要求分析</h4>
        <div class="requirement-group">
          <p><strong>必备技能：</strong></p>
          <span v-if="!optimizeResult.jd_requirements.required_skills?.length" class="empty-hint">
            未解析出必备技能
          </span>
          <el-tag 
            v-for="skill in optimizeResult.jd_requirements.required_skills" 
            :key="skill" 
            type="danger"
            class="req-tag"
          >
            {{ skill }}
          </el-tag>
        </div>
        <div class="requirement-group" v-if="optimizeResult.jd_requirements.preferred_skills?.length">
          <p><strong>加分技能：</strong></p>
          <el-tag 
            v-for="skill in optimizeResult.jd_requirements.preferred_skills" 
            :key="skill" 
            type="warning"
            class="req-tag"
          >
            {{ skill }}
          </el-tag>
        </div>
      </div>
      
      <!-- 匹配详情 -->
      <div class="match-details" v-if="optimizeResult.match_analysis">
        <h4>匹配详情</h4>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="必备技能匹配率">
            {{ fmtRate(optimizeResult.match_analysis.required_match_rate) }}
          </el-descriptions-item>
          <el-descriptions-item label="加分技能匹配率">
            {{ fmtRate(optimizeResult.match_analysis.preferred_match_rate) }}
          </el-descriptions-item>
        </el-descriptions>
        
        <div class="skill-match" v-if="optimizeResult.match_analysis.missing_required_skills?.length">
          <p><strong>⚠️ 缺失的关键技能：</strong></p>
          <el-tag 
            v-for="skill in optimizeResult.match_analysis.missing_required_skills" 
            :key="skill" 
            type="danger"
            effect="dark"
          >
            {{ skill }}
          </el-tag>
        </div>
      </div>
      
      <!-- 优化建议 -->
      <div class="optimization-suggestions" v-if="optimizeResult.optimization_suggestions?.length">
        <h4>✨ 优化建议</h4>
        <el-collapse>
          <el-collapse-item 
            v-for="(suggestion, index) in optimizeResult.optimization_suggestions" 
            :key="index"
            :title="suggestion.优化点"
          >
            <div class="suggestion-content">
              <p><strong>当前问题：</strong>{{ suggestion.当前问题 }}</p>
              <p><strong>优化建议：</strong>{{ suggestion.优化建议 }}</p>
              <p><strong>示例表述：</strong><em>{{ suggestion.示例表述 }}</em></p>
            </div>
          </el-collapse-item>
        </el-collapse>
      </div>
      
      <!-- 优化后示例：按真值判断，后端不再返回「待生成」哨兵 -->
      <div class="optimized-examples" v-if="optimizeResult.optimized_sections">
        <h4>优化后示例</h4>
        <div class="example-block" v-if="optimizeResult.optimized_sections.skills_description">
          <h5>技能特长描述示例：</h5>
          <p class="example-text">{{ optimizeResult.optimized_sections.skills_description }}</p>
        </div>
        <div class="example-block" v-if="optimizeResult.optimized_sections.project_description">
          <h5>项目经历描述示例：</h5>
          <p class="example-text">{{ optimizeResult.optimized_sections.project_description }}</p>
        </div>
        <p class="empty-hint"
           v-if="!optimizeResult.optimized_sections.skills_description && !optimizeResult.optimized_sections.project_description">
          示例文本未生成，请稍后重试
        </p>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { computed, ref, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import api from '@/utils/api'

const activeTab = ref('analyze')
const resumeContent = ref('')
const jobDescription = ref('')
// 两个操作各自维护在途状态与可中止控制器：共享 loading 会让切换 tab 后的按钮都转圈、结果串台
const analyzing = ref(false)
const optimizing = ref(false)
const analysisResult = ref(null)
const optimizeResult = ref(null)
const analysisError = ref('')
const optimizeError = ref('')
let analyzeController = null
let optimizeController = null

const isCanceled = (error) =>
  error?.code === 'ERR_CANCELED' ||
  error?.name === 'CanceledError' ||
  error?.name === 'AbortError'

// 后端错误原因：优先 message / 字符串 detail，429 补等待提示，网络失败给下一步
function apiErrorText(error, fallback) {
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

const handleTabChange = () => {
  // 切换 tab 必须中止另一页的在途请求，否则旧响应回来后写到当前 tab 下方
  cancelAnalyze()
  cancelOptimize()
  analysisResult.value = null
  optimizeResult.value = null
  analysisError.value = ''
  optimizeError.value = ''
}

const cancelAnalyze = () => {
  analyzeController?.abort()
  analyzeController = null
  analyzing.value = false
}

const cancelOptimize = () => {
  optimizeController?.abort()
  optimizeController = null
  optimizing.value = false
}

// 离页必须中止在途请求：模型响应要等数十秒，不中止的话回来还会写组件状态，
// 成功提示会弹到用户已经切到的别的页面上
onUnmounted(() => {
  cancelAnalyze()
  cancelOptimize()
})

// 后端在「JD 里读不出技能要求」时把 match_score 置 null。
// 0 和 null 必须分开处理：0 是一个结论，null 是「没有依据」。
const hasMatchScore = computed(() => {
  const score = optimizeResult.value?.match_score
  return typeof score === 'number' && Number.isFinite(score)
})

// 比率为 null（JD 没写加分技能 / 匹配不可用）时显示破折号，不显示 "null%"
const fmtRate = (rate) => (typeof rate === 'number' ? `${rate}%` : '—')

const getScoreColor = (score) => {
  if (score >= 80) return 'var(--el-color-success)'
  if (score >= 60) return 'var(--el-color-warning)'
  return 'var(--el-color-danger)'
}

const analyzeResume = async () => {
  if (analyzing.value) return
  if (!resumeContent.value.trim()) {
    ElMessage.warning('请先输入简历内容')
    return
  }

  // 请求失败就地展示原因与重试，走 api.js 而不是裸 fetch：前缀 / 401 跳转 / 429 等待提示才一致
  analysisError.value = ''
  analysisResult.value = null
  analyzing.value = true
  const controller = new AbortController()
  analyzeController = controller
  try {
    const data = await api.post(
      '/resume-analysis/analyze',
      { resume_content: resumeContent.value },
      { silent: true, signal: controller.signal }
    )
    if (data.success) {
      analysisResult.value = data.data
      optimizeResult.value = null
      optimizeError.value = ''
      ElMessage.success('分析完成')
    } else {
      analysisError.value = data.error || '分析失败，请稍后重试'
    }
  } catch (error) {
    if (isCanceled(error)) return
    analysisError.value = '分析失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('简历分析失败:', error)
  } finally {
    if (analyzeController === controller) {
      analyzeController = null
      analyzing.value = false
    }
  }
}

const optimizeResume = async () => {
  if (optimizing.value) return
  if (!resumeContent.value.trim()) {
    ElMessage.warning('请先输入简历内容')
    return
  }
  if (!jobDescription.value.trim()) {
    ElMessage.warning('请输入岗位描述(JD)')
    return
  }

  optimizeError.value = ''
  optimizeResult.value = null
  optimizing.value = true
  const controller = new AbortController()
  optimizeController = controller
  try {
    const data = await api.post(
      '/resume-analysis/optimize',
      {
        resume_content: resumeContent.value,
        job_description: jobDescription.value
      },
      { silent: true, signal: controller.signal }
    )
    if (data.success) {
      optimizeResult.value = data.data
      analysisResult.value = null
      analysisError.value = ''
      ElMessage.success('优化建议生成完成')
    } else {
      optimizeError.value = data.error || '优化失败，请稍后重试'
    }
  } catch (error) {
    if (isCanceled(error)) return
    optimizeError.value = '优化失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('简历优化失败:', error)
  } finally {
    if (optimizeController === controller) {
      optimizeController = null
      optimizing.value = false
    }
  }
}
</script>

<style scoped>
.resume-optimizer {
  max-width: 1200px;
  margin: 0 auto;
  padding: 20px;
}

.optimizer-card, .result-card {
  margin-bottom: 20px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 18px;
  font-weight: bold;
}

.tab-content {
  padding: 20px 0;
}

.wait-hint {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
  color: var(--zz-txt-3);
  font-size: 13px;
}

.input-group {
  margin-bottom: 20px;
}

.input-group label {
  display: block;
  margin-bottom: 8px;
  font-weight: 500;
}

.score-section, .match-section {
  text-align: center;
  margin-bottom: 30px;
}

.score-label, .match-label {
  margin-top: 10px;
  color: var(--zz-txt-2);
}

.info-section, .skills-section, .experience-section, 
.tips-section, .jd-analysis, .match-details,
.optimization-suggestions, .optimized-examples {
  margin-bottom: 30px;
}

.info-section h4, .skills-section h4, .experience-section h4,
.tips-section h4, .jd-analysis h4, .match-details h4,
.optimization-suggestions h4, .optimized-examples h4 {
  margin-bottom: 15px;
  color: var(--zz-txt);
  border-bottom: 2px solid var(--zz-signal);
  padding-bottom: 8px;
}

.skill-tags {
  margin-bottom: 10px;
}

.category-label {
  font-weight: 500;
  margin-right: 10px;
}

.skill-tag {
  margin-right: 8px;
  margin-bottom: 8px;
}

.tips-list {
  padding-left: 20px;
}

.degraded-note {
  margin-bottom: 20px;
}

.degraded-hint,
.empty-hint {
  color: var(--el-color-warning);
  font-size: 13px;
  margin-bottom: 8px;
}

.tips-list li {
  margin-bottom: 10px;
  line-height: 1.6;
}

.requirement-group {
  margin-bottom: 15px;
}

.req-tag {
  margin-right: 8px;
  margin-bottom: 8px;
}

.skill-match {
  margin-top: 15px;
}

.suggestion-content p {
  margin-bottom: 10px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.example-block {
  background: var(--zz-panel-2);
  padding: 15px;
  border-radius: 4px;
  margin-bottom: 15px;
}

.example-block h5 {
  margin-bottom: 10px;
  color: var(--zz-signal);
}

.example-text {
  line-height: 1.8;
  color: var(--zz-txt-2);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
</style>
