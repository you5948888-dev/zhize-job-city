<template>
  <div class="recommendation-container">
    <!-- 页面标题 -->
    <header class="zz-page-head">
      <div>
        <span class="zz-eyebrow">For You</span>
        <h1>个性化推荐</h1>
        <p>基于您的偏好和行为，为您推荐最合适的岗位</p>
      </div>
    </header>

    <!-- 用户画像卡片 -->
    <el-card class="profile-card" v-loading="profileLoading">
      <template #header>
        <div class="card-header">
          <span>我的画像</span>
          <el-button
            type="primary"
            size="small"
            @click="editProfile"
            :disabled="profileLoading || !profileLoaded"
          >编辑偏好</el-button>
        </div>
      </template>

      <!-- 加载失败必须可见并可重试：否则画像数字全是 0，看起来像「没数据」而非「没加载到」 -->
      <div v-if="profileError" class="load-error">
        <el-alert type="error" show-icon :closable="false" :title="profileError" />
        <el-button size="small" :loading="profileLoading" @click="loadProfile">重试</el-button>
      </div>
      
      <!-- 加载失败时错误条接管展示：不能把没拿到显示成 0 次浏览 / 暂无设置 -->
      <template v-if="!profileError">
      <el-row :gutter="20">
        <el-col :span="6">
          <div class="stat-item">
            <div class="stat-number">{{ userProfile.total_views || 0 }}</div>
            <div class="stat-label">浏览岗位</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-item">
            <div class="stat-number">{{ userProfile.total_applies || 0 }}</div>
            <div class="stat-label">投递简历</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-item stat-item--clickable" title="查看我的收藏" @click="scrollToCollections">
            <div class="stat-number">{{ collections.length }}</div>
            <div class="stat-label">收藏岗位</div>
          </div>
        </el-col>
        <el-col :span="6">
          <div class="stat-item">
            <div class="stat-number">{{ userProfile.preferred_skills?.length || 0 }}</div>
            <div class="stat-label">偏好技能</div>
          </div>
        </el-col>
      </el-row>
      
      <el-divider />
      
      <div class="preferences">
        <div class="pref-item">
          <strong>偏好城市:</strong>
          <el-tag v-for="city in (userProfile.preferred_cities || [])" :key="city" class="pref-tag">
            {{ city }}
          </el-tag>
          <span v-if="!userProfile.preferred_cities?.length" class="empty-text">暂无设置</span>
        </div>
        <div class="pref-item">
          <strong>偏好类型:</strong>
          <el-tag v-for="type in (userProfile.preferred_job_types || [])" :key="type" class="pref-tag" type="success">
            {{ type }}
          </el-tag>
          <span v-if="!userProfile.preferred_job_types?.length" class="empty-text">暂无设置</span>
        </div>
        <div class="pref-item">
          <strong>偏好技能:</strong>
          <el-tag v-for="skill in (userProfile.preferred_skills?.slice(0, 8) || [])" :key="skill" class="pref-tag" type="warning">
            {{ skill }}
          </el-tag>
          <span v-if="!userProfile.preferred_skills?.length" class="empty-text">暂无设置</span>
        </div>
      </div>
      </template>
    </el-card>

    <!-- 每日推荐 -->
    <el-card class="daily-recommendation" v-loading="loading">
      <template #header>
        <div class="card-header">
          <span>每日推荐 ({{ today }})</span>
          <el-button type="primary" size="small" @click="refreshRecommendations" :loading="loading">
            刷新推荐
          </el-button>
        </div>
      </template>
      
      <div v-if="recommendationsError" class="load-error">
        <el-alert type="error" show-icon :closable="false" :title="recommendationsError" />
        <el-button size="small" :loading="loading" @click="loadRecommendations">重试</el-button>
      </div>

      <div v-else-if="recommendations.length === 0 && !loading" class="empty-state">
        <el-empty
          v-if="recommendationsEnabled === false"
          description="已关闭个性化推荐，开启后才会生成每日推荐"
        >
          <el-button type="primary" @click="editProfile">编辑偏好并开启</el-button>
        </el-empty>
        <el-empty v-else description="暂无推荐，请先浏览一些岗位、设置偏好或放宽薪资/城市条件">
          <el-button type="primary" @click="editProfile">设置偏好</el-button>
          <el-button @click="router.push('/jobs')">去岗位库浏览</el-button>
        </el-empty>
      </div>
      
      <div v-else class="recommendation-list">
        <div v-for="rec in recommendations" :key="rec.job_id" class="recommendation-item">
          <div class="rec-header">
            <h3>{{ rec.job_title }}</h3>
            <el-tag :type="getScoreType(rec.recommendation_score)" size="large">
              {{ rec.recommendation_score }}分
            </el-tag>
          </div>
          
          <div class="rec-info">
            <span>{{ rec.company }}</span>
            <span>{{ rec.city }}</span>
            <span>{{ rec.salary }}</span>
            <span v-if="rec.job_type">{{ rec.job_type }}</span>
          </div>
          
          <div class="rec-skills" v-if="rec.skills">
            <el-tag v-for="skill in splitSkills(rec.skills).slice(0, 5)" :key="skill" size="small" class="skill-tag">
              {{ skill }}
            </el-tag>
          </div>
          
          <div class="rec-reason" v-if="rec.recommendation_reason">
            {{ rec.recommendation_reason }}
          </div>
          
          <div class="rec-actions">
            <el-button size="small" type="primary" @click="viewJob(rec.job_id)">查看详情</el-button>
            <el-button
              size="small"
              :type="isCollected(rec.job_id) ? 'success' : ''"
              :plain="isCollected(rec.job_id)"
              :disabled="isCollected(rec.job_id) || collectingId === rec.job_id"
              :loading="collectingId === rec.job_id"
              @click="collectJob(rec.job_id)"
            >
              {{ isCollected(rec.job_id) ? '已收藏' : '收藏' }}
            </el-button>
          </div>
        </div>
      </div>
    </el-card>

    <!-- 我的收藏：收藏只写进画像，以前没有任何入口能再看到 -->
    <el-card ref="collectionsCard" class="collections-card" v-loading="collectionsLoading">
      <template #header>
        <div class="card-header">
          <span>我的收藏 ({{ collections.length }})</span>
          <el-button type="primary" size="small" plain :loading="collectionsLoading" @click="loadCollections">
            刷新
          </el-button>
        </div>
      </template>

      <div v-if="collectionsError" class="load-error">
        <el-alert type="error" show-icon :closable="false" :title="collectionsError" />
        <el-button size="small" :loading="collectionsLoading" @click="loadCollections">重试</el-button>
      </div>

      <div v-else-if="!collections.length && !collectionsLoading" class="empty-state">
        <el-empty description="还没有收藏岗位，点上方推荐里的「收藏」就会出现在这里" />
      </div>

      <div v-else class="collection-list">
        <div v-for="item in collections" :key="item.job_id" class="collection-item">
          <div class="collection-info">
            <div class="rec-header">
              <h3>{{ item.job_title }}</h3>
              <span v-if="item.collected_at" class="collected-at">{{ item.collected_at }} 收藏</span>
            </div>
            <div class="rec-info">
              <span>{{ item.company }}</span>
              <span>{{ item.city }}</span>
              <span>{{ item.salary }}</span>
              <span v-if="item.job_type">{{ item.job_type }}</span>
              <span v-if="item.platform">{{ item.platform }}</span>
            </div>
            <div class="rec-skills" v-if="item.skills">
              <el-tag v-for="skill in splitSkills(item.skills).slice(0, 5)" :key="skill" size="small" class="skill-tag">
                {{ skill }}
              </el-tag>
            </div>
          </div>
          <div class="collection-actions">
            <el-button size="small" type="primary" @click="viewJob(item.job_id)">查看详情</el-button>
            <el-button
              size="small"
              :loading="removingId === item.job_id"
              :disabled="removingId === item.job_id"
              @click="removeCollection(item)"
            >取消收藏</el-button>
          </div>
        </div>
      </div>
    </el-card>

    <!-- 偏好分析 -->
    <el-card class="preference-analysis" v-if="preferences || preferencesError" v-loading="preferencesLoading">
      <template #header>
        <div class="card-header">
          <span>偏好分析</span>
          <el-tag
            v-if="preferences"
            :type="preferences.confidence === 'high' ? 'success' : preferences.confidence === 'medium' ? 'warning' : 'info'"
          >
            {{ preferences.confidence === 'high' ? '高置信度' : preferences.confidence === 'medium' ? '中置信度' : '低置信度' }}
          </el-tag>
        </div>
      </template>

      <div v-if="preferencesError" class="load-error">
        <el-alert type="error" show-icon :closable="false" :title="preferencesError" />
        <el-button size="small" :loading="preferencesLoading" @click="loadPreferences">重试</el-button>
      </div>

      <el-row v-else :gutter="20">
        <el-col :span="8">
          <h4>城市偏好</h4>
          <div v-for="city in preferences.preferred_cities" :key="city" class="analysis-item">
            <span>{{ city }}</span>
          </div>
          <div v-if="!preferences.preferred_cities?.length" class="empty-text">暂无数据</div>
        </el-col>
        <el-col :span="8">
          <h4>类型偏好</h4>
          <div v-for="type in preferences.preferred_job_types" :key="type" class="analysis-item">
            <span>{{ type }}</span>
          </div>
          <div v-if="!preferences.preferred_job_types?.length" class="empty-text">暂无数据</div>
        </el-col>
        <el-col :span="8">
          <h4>技能偏好</h4>
          <div v-for="skill in preferences.preferred_skills?.slice(0, 8)" :key="skill" class="analysis-item">
            <span>{{ skill }}</span>
          </div>
          <div v-if="!preferences.preferred_skills?.length" class="empty-text">暂无数据</div>
        </el-col>
      </el-row>
    </el-card>

    <!-- 编辑偏好对话框 -->
    <el-dialog v-model="showEditDialog" title="编辑偏好" width="600px">
      <el-form :model="editForm" label-width="100px">
        <el-form-item label="偏好城市">
          <el-select
            v-model="editForm.preferred_cities"
            multiple
            filterable
            allow-create
            default-first-option
            collapse-tags
            collapse-tags-tooltip
            placeholder="选择库内城市，或直接输入"
            style="width: 100%"
          >
            <el-option v-for="city in cityOptions" :key="city" :label="city" :value="city" />
          </el-select>
        </el-form-item>
        <el-form-item label="偏好类型">
          <el-select
            v-model="editForm.preferred_job_types"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="请选择类型"
            style="width: 100%"
          >
            <el-option v-for="type in jobTypeOptions" :key="type" :label="type" :value="type" />
          </el-select>
        </el-form-item>
        <el-form-item label="期望薪资">
          <el-col :span="11">
            <el-input-number v-model="editForm.salary_min" :min="0" :step="1000" placeholder="最低（元/月）" style="width: 100%" />
          </el-col>
          <el-col :span="2" style="text-align: center">-</el-col>
          <el-col :span="11">
            <el-input-number v-model="editForm.salary_max" :min="0" :step="1000" placeholder="最高（元/月）" style="width: 100%" />
          </el-col>
        </el-form-item>
        <div class="form-hint">
          按月等效（年发薪月数已折算，如 13 薪 20K 约为 21,667 元/月），与期望有重叠的岗位会被推荐；填 0 或不填表示不限，面议岗位不因薪资被排除
        </div>
        <el-form-item label="启用推荐">
          <el-switch v-model="editForm.enable_recommendation" />
          <span class="form-hint-inline">关闭后不再生成每日推荐</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button :disabled="saving" @click="showEditDialog = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="saveProfile">保存</el-button>
        </span>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import api from '@/utils/api'
import { useJobOptions } from '@/composables/useJobOptions'

const router = useRouter()
const userProfile = ref({})
const recommendations = ref([])
const preferences = ref(null)
const loading = ref(false)
const showEditDialog = ref(false)

// 四处加载各自保留错误与进行中状态：失败不能只 console.error 或显示成「空数据」
const profileLoading = ref(false)
const profileError = ref('')
// 画像是否已成功拿到：加载失败/加载中时「编辑偏好」会用空表单覆盖掉已有偏好
const profileLoaded = ref(false)
const recommendationsError = ref('')
const preferencesLoading = ref(false)
const preferencesError = ref('')
const collectionsLoading = ref(false)
const collectionsError = ref('')
// 写操作防重：保存偏好 / 收藏 / 取消收藏各自只允许一个请求在途
const saving = ref(false)
const collectingId = ref(null)
const removingId = ref(null)
// 服务端返回的开关状态与本地日期：关闭时区分「已关闭」与「暂无推荐」，日期与后端同源
const recommendationsEnabled = ref(true)
const serverDate = ref('')

// 从 axios 错误里取人能看懂的原因，取不到给可行动的回退文案（与简历匹配页同一口径）
function apiErrorText(error, fallback = '请稍后重试') {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  return typeof detail === 'string' && detail.trim() ? detail : fallback
}

// 我的收藏
const collections = ref([])
const collectionsCard = ref(null)

// 本地日期（不取 UTC：东八区 00:00–08:00 的 UTC 日期会早一天）
function localDateString(date = new Date()) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

// 优先用后端返回的 date（与后端清理/推荐口径同一天）；接口未返回时才用本地日期
const today = computed(() => serverDate.value || localDateString())

const collectedIds = computed(() => new Set(collections.value.map((item) => item.job_id)))
const isCollected = (jobId) => collectedIds.value.has(jobId)

// 库里 skills 分号分隔：早先按逗号切，整串会被当成一个技能
const splitSkills = (skills) =>
  (skills || '')
    .split(/[;；,，、]/)
    .map((skill) => skill.trim())
    .filter(Boolean)

const editForm = reactive({
  preferred_cities: [],
  preferred_job_types: [],
  salary_min: null,
  salary_max: null,
  enable_recommendation: true,
})

// 偏好候选与岗位库同源：库里采到新城市后，这里立刻可选，不再写死一份数组
const jobOptions = useJobOptions()
const cityOptions = computed(() => jobOptions.cityOptions.value.map((c) => c.value))
// 类型候选与岗位库同源：后端 JOB_TYPES 是唯一真源。
// 这里曾经手工补 ['兼职','全职','远程','合同工']，与后端 9 值枚举互为子集，
// 结果偏好里能选「远程」，岗位库里「远程」早已是 work_mode 的取值。
const jobTypeOptions = computed(() => jobOptions.state.jobTypes || [])

// 加载用户画像
const loadProfile = async () => {
  profileLoading.value = true
  profileError.value = ''
  try {
    // silent：失败原因已就地展示在画像卡片上，再弹全局拦截器会重复且丢具体原因
    const response = await api.get('/recommendation/profile', { silent: true })
    // 拦截器已解包，response 就是后端 body；再取 .data 会拿到 undefined
    userProfile.value = response
    profileLoaded.value = true
  } catch (error) {
    profileLoaded.value = false
    profileError.value = '我的画像加载失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('加载用户画像失败:', error)
  } finally {
    profileLoading.value = false
  }
}

// 加载每日推荐
const loadRecommendations = async () => {
  loading.value = true
  recommendationsError.value = ''
  try {
    const response = await api.get('/recommendation/daily?top_k=10', { silent: true })
    recommendations.value = response.recommendations || []
    recommendationsEnabled.value = response.enabled !== false
    serverDate.value = response.date || ''
  } catch (error) {
    // 失败时保留旧列表（若有），由错误提示接管展示，不把「没加载到」显示成「暂无推荐」
    recommendationsError.value = '每日推荐加载失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('加载推荐失败:', error)
  } finally {
    loading.value = false
  }
}

// 加载偏好分析
const loadPreferences = async () => {
  preferencesLoading.value = true
  preferencesError.value = ''
  try {
    const response = await api.get('/recommendation/preferences', { silent: true })
    preferences.value = response
  } catch (error) {
    preferencesError.value = '偏好分析加载失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('加载偏好分析失败:', error)
  } finally {
    preferencesLoading.value = false
  }
}

// 刷新推荐
const refreshRecommendations = () => {
  loadRecommendations()
}

// 编辑偏好
const editProfile = () => {
  // 画像尚未加载成功就打开编辑并保存，会用空表单的默认值覆盖掉服务端已有偏好
  if (profileLoading.value || !profileLoaded.value) {
    ElMessage.warning('画像尚未加载成功，请先重试加载后再编辑偏好')
    return
  }
  editForm.preferred_cities = userProfile.value.preferred_cities || []
  editForm.preferred_job_types = userProfile.value.preferred_job_types || []
  editForm.salary_min = userProfile.value.salary_min
  editForm.salary_max = userProfile.value.salary_max
  editForm.enable_recommendation = userProfile.value.enable_recommendation !== false
  showEditDialog.value = true
}

// 保存偏好
const saveProfile = async () => {
  if (saving.value) return
  const min = editForm.salary_min
  const max = editForm.salary_max
  if (min != null && max != null && min > max) {
    ElMessage.warning('期望薪资下限不能高于上限')
    return
  }

  saving.value = true
  try {
    // silent：失败原因在弹窗上下文中就地展示，不再让全局拦截器额外弹一遍技术文案
    await api.put('/recommendation/profile', editForm, { silent: true })
    ElMessage.success('偏好设置已保存')
    showEditDialog.value = false
    await Promise.all([loadProfile(), loadRecommendations(), loadPreferences()])
  } catch (error) {
    ElMessage.error('保存失败：' + apiErrorText(error))
    console.error('保存偏好失败:', error)
  } finally {
    saving.value = false
  }
}

// 查看岗位详情
const viewJob = (jobId) => {
  // 记录浏览行为：失败只记日志，不阻挡跳转，也不能产生未处理的 Promise 拒绝
  api.post('/recommendation/behavior', {
    job_id: jobId,
    behavior_type: 'view',
  }, { silent: true }).catch((error) => {
    console.error('记录浏览行为失败:', error)
  })
  
  router.push(`/jobs?highlight=${jobId}`)
}

// 加载我的收藏
const loadCollections = async () => {
  collectionsLoading.value = true
  collectionsError.value = ''
  try {
    const response = await api.get('/recommendation/collections', { silent: true })
    collections.value = response.items || []
  } catch (error) {
    collectionsError.value = '我的收藏加载失败：' + apiErrorText(error, '请检查网络后重试')
    console.error('加载收藏失败:', error)
  } finally {
    collectionsLoading.value = false
  }
}

// 收藏岗位
const collectJob = async (jobId) => {
  if (collectingId.value === jobId) return
  collectingId.value = jobId
  try {
    await api.post('/recommendation/behavior', {
      job_id: jobId,
      behavior_type: 'collect',
    }, { silent: true })
    ElMessage.success('收藏成功，可在下方「我的收藏」查看')
    await Promise.all([loadCollections(), loadProfile()])
  } catch (error) {
    ElMessage.error('收藏失败：' + apiErrorText(error))
    console.error('收藏岗位失败:', error)
  } finally {
    if (collectingId.value === jobId) collectingId.value = null
  }
}

// 取消收藏
const removeCollection = async (item) => {
  if (removingId.value === item.job_id) return
  removingId.value = item.job_id
  try {
    await api.delete(`/recommendation/collections/${item.job_id}`, { silent: true })
    ElMessage.success('已取消收藏')
    collections.value = collections.value.filter((rec) => rec.job_id !== item.job_id)
    await loadProfile()
  } catch (error) {
    ElMessage.error('取消收藏失败：' + apiErrorText(error))
    console.error('取消收藏失败:', error)
  } finally {
    if (removingId.value === item.job_id) removingId.value = null
  }
}

// 顶部「收藏岗位」数字点一下滚到收藏区
const scrollToCollections = () => {
  collectionsCard.value?.$el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// 获取分数类型
const getScoreType = (score) => {
  if (score >= 80) return 'success'
  if (score >= 60) return 'warning'
  return 'danger'
}

// 初始化
onMounted(() => {
  jobOptions.load()
  loadProfile()
  loadRecommendations()
  loadPreferences()
  loadCollections()
})
</script>

<style scoped>
.recommendation-container {
  padding: 20px;
  max-width: 1200px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.profile-card {
  margin-bottom: 20px;
}

.stat-item {
  text-align: center;
  padding: 20px;
}

.stat-item--clickable {
  cursor: pointer;
}

.stat-item--clickable:hover .stat-number {
  opacity: 0.75;
}

.stat-number {
  font-size: 36px;
  font-weight: bold;
  color: var(--zz-signal);
}

.stat-label {
  color: var(--zz-txt-3);
  margin-top: 10px;
}

.preferences {
  margin-top: 20px;
}

.pref-item {
  margin: 15px 0;
}

.pref-tag {
  margin-left: 8px;
  margin-bottom: 8px;
}

.empty-text {
  color: var(--zz-txt-4);
  font-size: 14px;
}

.load-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 12px;
}

.form-hint {
  margin: -6px 0 16px 100px;
  color: var(--zz-txt-4);
  font-size: 12px;
  line-height: 1.6;
}

.form-hint-inline {
  margin-left: 10px;
  color: var(--zz-txt-4);
  font-size: 12px;
}

.daily-recommendation {
  margin-bottom: 20px;
}

.empty-state {
  padding: 40px;
}

.recommendation-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.recommendation-item {
  padding: 20px;
  border: 1px solid var(--zz-line);
  border-radius: 8px;
  transition: box-shadow 0.3s;
}

.recommendation-item:hover {
  box-shadow: 0 2px 12px 0 rgba(0,0,0,0.1);
}

.rec-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 15px;
}

.rec-header h3 {
  margin: 0;
  color: var(--zz-txt);
}

.rec-info {
  display: flex;
  gap: 20px;
  color: var(--zz-txt-2);
  margin-bottom: 15px;
  flex-wrap: wrap;
}

.rec-skills {
  margin-bottom: 15px;
}

.skill-tag {
  margin-right: 8px;
  margin-bottom: 8px;
}

.rec-reason {
  color: var(--el-color-warning);
  font-size: 14px;
  margin-bottom: 15px;
  padding: 10px;
  background: var(--zz-amber-soft);
  border-radius: 4px;
}

.rec-actions {
  display: flex;
  gap: 10px;
}

.collections-card {
  margin-bottom: 20px;
}

.collection-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.collection-item {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 20px;
  padding: 16px 20px;
  border: 1px solid var(--zz-line);
  border-radius: 8px;
  transition: box-shadow 0.3s;
}

.collection-item:hover {
  box-shadow: 0 2px 12px 0 rgba(0, 0, 0, 0.1);
}

.collection-info {
  flex: 1;
  min-width: 0;
}

.collection-actions {
  display: flex;
  gap: 10px;
  flex-shrink: 0;
}

.collected-at {
  color: var(--zz-txt-4);
  font-size: 12px;
}

.preference-analysis {
  margin-bottom: 20px;
}

.preference-analysis h4 {
  margin-bottom: 15px;
  color: var(--zz-txt);
}

.analysis-item {
  padding: 8px 0;
  border-bottom: 1px dashed var(--zz-line);
}

.analysis-item:last-child {
  border-bottom: none;
}
</style>
