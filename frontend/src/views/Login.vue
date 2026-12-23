<template>
  <div class="login-shell">
    <!-- 左侧品牌：浅色图纸 + 图形化能力指示，不依赖文字说明 -->
    <aside class="brand-panel">
      <!-- 图纸层：纯装饰，读屏跳过 -->
      <div class="blueprint" aria-hidden="true">
        <svg class="bp-figure" viewBox="0 0 620 460" preserveAspectRatio="xMaxYMax meet">
          <!-- 坐标轴 -->
          <g class="bp-axis">
            <line x1="38" y1="72" x2="38" y2="404" />
            <line x1="38" y1="404" x2="604" y2="404" />
            <line v-for="t in axisTicks" :key="t" x1="38" :y1="t" x2="31" :y2="t" />
          </g>

          <!-- 柱：岗位密度 -->
          <g class="bp-bars">
            <rect
              v-for="(b, i) in bars"
              :key="i"
              :x="b.x"
              :y="b.y"
              :width="barWidth"
              :height="b.h"
              rx="1.5"
              :class="{ hot: b.hot }"
              :style="{ '--i': i }"
            />
          </g>

          <!-- 折线：薪资分位走势 -->
          <path class="bp-line" :d="linePath" />

          <!-- 采样点：三座候选城市，用「楼群剪影」代替地名文字 -->
          <g class="bp-markers">
            <g v-for="(m, i) in markers" :key="i" :style="{ '--i': i }">
              <line class="bp-drop" :x1="m.x" :x2="m.x" :y1="m.y + 8" y2="404" />
              <circle class="bp-halo" :cx="m.x" :cy="m.y" r="10" />
              <circle class="bp-dot" :cx="m.x" :cy="m.y" r="3.2" />
              <!-- 城市剪影落在基线下方：压在柱体上会被读成「柱子上贴了个方块」 -->
              <g class="bp-skyline" :transform="`translate(${m.x - 8}, 414)`">
                <rect x="0" y="7" width="4" height="9" rx="0.8" />
                <rect x="5.5" y="2" width="4" height="14" rx="0.8" />
                <rect x="11" y="9" width="3.5" height="7" rx="0.8" />
              </g>
            </g>
          </g>
        </svg>

        <span class="bp-corner bp-corner--tl"></span>
        <span class="bp-corner bp-corner--br"></span>
      </div>

      <div class="brand-top">
        <span class="brand-seal">择</span>
        <div class="brand-name">
          <strong>智择</strong>
          <small>ZHIZE · DECISION</small>
        </div>
      </div>

      <div class="brand-main">
        <span class="brand-eyebrow">数据 · 洞察 · 决策</span>
        <h1>岗位有价<br />城市有账<br /><em>决定有据</em></h1>

        <!--
          四项能力：四块玻璃卡片相互叠压，每块各自成画（柱状 / 文稿 / 对话 / 城市）。
          版面上不写文字，名称走 title 与 aria-label；配色沿用品牌蓝 + 一处青绿。
        -->
        <div class="cap-cluster" role="list" aria-label="平台能力">
          <!-- 岗位洞察：柱体 + 走势线 -->
          <div class="cap-card cap-card--job" role="listitem" title="岗位洞察" aria-label="岗位洞察">
            <svg viewBox="0 0 48 48" aria-hidden="true">
              <defs>
                <linearGradient id="cap-grad-bar" x1="0" y1="1" x2="0" y2="0">
                  <stop offset="0" stop-color="#2f7bf6" stop-opacity="0.32" />
                  <stop offset="1" stop-color="#0f62fe" />
                </linearGradient>
              </defs>
              <rect x="8" y="26" width="6" height="13" rx="2.6" fill="url(#cap-grad-bar)" />
              <rect x="18" y="19" width="6" height="20" rx="2.6" fill="url(#cap-grad-bar)" />
              <rect x="28" y="23" width="6" height="16" rx="2.6" fill="url(#cap-grad-bar)" />
              <rect x="38" y="13" width="6" height="26" rx="2.6" fill="url(#cap-grad-bar)" />
              <path
                d="M9 21 L20 13.5 L29 17 L40 7"
                fill="none"
                stroke="#007d79"
                stroke-width="2"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
              <circle cx="9" cy="21" r="2.3" fill="#007d79" />
              <circle cx="40" cy="7" r="2.3" fill="#007d79" />
            </svg>
          </div>

          <!-- 简历匹配：文稿 + 通过徽标 -->
          <div
            class="cap-card cap-card--resume"
            role="listitem"
            title="简历匹配"
            aria-label="简历匹配"
          >
            <svg viewBox="0 0 48 48" aria-hidden="true">
              <rect x="11" y="7" width="25" height="31" rx="5" fill="#ffffff" stroke="#bcd3f5" />
              <rect x="16" y="14" width="15" height="2.6" rx="1.3" fill="#c9dbf7" />
              <rect x="16" y="20" width="11" height="2.6" rx="1.3" fill="#c9dbf7" />
              <rect x="16" y="26" width="13" height="2.6" rx="1.3" fill="#c9dbf7" />
              <circle cx="36" cy="35" r="8" fill="#0f62fe" />
              <path
                d="M32.5 35.2 L35 37.6 L39.6 32.6"
                fill="none"
                stroke="#ffffff"
                stroke-width="2.2"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </div>

          <!-- 智能问答：对话气泡（唯一的实心蓝卡，做视觉锚点） -->
          <div
            class="cap-card cap-card--chat cap-card--accent"
            role="listitem"
            title="智能问答"
            aria-label="智能问答"
          >
            <svg viewBox="0 0 48 48" aria-hidden="true">
              <path
                d="M9 17a7 7 0 0 1 7-7h14a7 7 0 0 1 7 7v7a7 7 0 0 1-7 7H21l-8 6v-6.3A7 7 0 0 1 9 24z"
                fill="rgba(255, 255, 255, 0.94)"
              />
              <circle cx="18" cy="20.5" r="2.1" fill="#0f62fe" />
              <circle cx="24" cy="20.5" r="2.1" fill="#0f62fe" opacity="0.72" />
              <circle cx="30" cy="20.5" r="2.1" fill="#0f62fe" opacity="0.46" />
              <path
                d="M37.5 6 l1.3 3.2 3.2 1.3 -3.2 1.3 -1.3 3.2 -1.3 -3.2 -3.2 -1.3 3.2 -1.3z"
                fill="#ffffff"
                opacity="0.92"
              />
            </svg>
          </div>

          <!-- 城市择居：楼群 + 定位针 -->
          <div
            class="cap-card cap-card--city"
            role="listitem"
            title="城市择居"
            aria-label="城市择居"
          >
            <svg viewBox="0 0 48 48" aria-hidden="true">
              <defs>
                <linearGradient id="cap-grad-city" x1="0" y1="1" x2="0" y2="0">
                  <stop offset="0" stop-color="#2f7bf6" stop-opacity="0.32" />
                  <stop offset="1" stop-color="#0f62fe" />
                </linearGradient>
              </defs>
              <path d="M7 39h34" stroke="#bcd3f5" stroke-width="2" stroke-linecap="round" />
              <rect x="9" y="26" width="8" height="13" rx="2.4" fill="url(#cap-grad-city)" />
              <rect x="19" y="19" width="9" height="20" rx="2.4" fill="url(#cap-grad-city)" />
              <rect x="30" y="29" width="7" height="10" rx="2.2" fill="url(#cap-grad-city)" />
              <path
                d="M24 5a7 7 0 0 1 7 7c0 5.2-7 12.4-7 12.4S17 17.2 17 12a7 7 0 0 1 7-7z"
                fill="#0f62fe"
                opacity="0.92"
              />
              <circle cx="24" cy="12" r="2.7" fill="#ffffff" />
            </svg>
          </div>
        </div>
      </div>

    </aside>

    <!-- 右侧表单 -->
    <main class="form-panel">
      <div class="form-inner">
        <span class="form-eyebrow">{{ mode === 'login' ? 'Sign in' : 'Create account' }}</span>
        <h2>{{ mode === 'login' ? '欢迎回来' : '创建账号' }}</h2>
        <p class="form-sub">会话、简历与研究报告随账号保存</p>

        <!-- 自定义分段控件：Element 的 tabs 下划线会横穿整张卡片，和这里的卡片边界打架 -->
        <div class="mode-switch" role="tablist" aria-label="登录或注册">
          <button
            v-for="t in modes"
            :key="t.value"
            type="button"
            role="tab"
            class="mode-btn"
            :class="{ active: mode === t.value }"
            :aria-selected="mode === t.value"
            :disabled="loading"
            @click="switchMode(t.value)"
          >
            {{ t.label }}
          </button>
        </div>

        <el-form :model="form" class="login-form" @submit.prevent="submit">
          <div class="field">
            <label class="field-label" for="login-username">用户名</label>
            <el-input
              id="login-username"
              ref="usernameRef"
              v-model="form.username"
              size="large"
              autocomplete="username"
              :prefix-icon="User"
              :disabled="loading"
              :placeholder="mode === 'login' ? '输入用户名' : '2-50 个字符'"
              @input="clearError"
              @keyup.enter="submit"
            />
          </div>

          <div class="field">
            <label class="field-label" for="login-password">
              密码
              <span v-if="mode === 'register'" class="field-hint">至少 6 位</span>
            </label>
            <el-input
              id="login-password"
              ref="passwordRef"
              v-model="form.password"
              type="password"
              size="large"
              show-password
              :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
              :prefix-icon="Lock"
              :disabled="loading"
              placeholder="输入密码"
              @input="clearError"
              @keyup="checkCapsLock"
              @keydown.enter="submit"
              @blur="capsLock = false"
            />
            <!-- CapsLock 开着时输密码基本必错，提前说明比让用户重试三次强 -->
            <p v-if="capsLock" class="caps-hint">大写锁定已开启</p>
          </div>

          <div class="field-row">
            <el-checkbox v-model="remember" :disabled="loading">记住用户名</el-checkbox>
            <span class="row-hint">{{ mode === 'login' ? '仅保存在本机浏览器' : '注册后自动登录' }}</span>
          </div>

          <!-- 错误就地显示：弹窗会飘走，用户回头找不到是哪一项错了 -->
          <p v-if="errorText" class="form-error" role="alert" aria-live="assertive">
            <el-icon :size="13"><WarningFilled /></el-icon>
            <span>{{ errorText }}</span>
          </p>

          <el-button
            type="primary"
            size="large"
            class="submit-btn"
            :loading="loading"
            @click="submit"
          >
            {{ loading ? (mode === 'login' ? '正在登录…' : '正在创建…') : mode === 'login' ? '登录' : '注册并进入' }}
          </el-button>
        </el-form>

        <div class="form-foot">
          <span class="foot-line"></span>
          <span>{{ mode === 'login' ? '首次使用？切换到「注册」即可' : '账号仅存于本机 MySQL' }}</span>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Lock, User, WarningFilled } from '@element-plus/icons-vue'
import api from '../utils/api.js'
import { saveAuth } from '../utils/auth.js'

const router = useRouter()

const modes = [
  { value: 'login', label: '登录' },
  { value: 'register', label: '注册' },
]

const mode = ref('login')
const loading = ref(false)
const remember = ref(true)
const errorText = ref('')
const capsLock = ref(false)
const form = reactive({ username: '', password: '' })
const usernameRef = ref()
const passwordRef = ref()

/** 记住的用户名：只存名字，绝不存密码 */
const REMEMBER_KEY = 'zz:login-name'

/* ---------- 图纸几何：所有坐标在构建时算好，模板里只渲染 ---------- */
const BAR_W = 15
const BAR_GAP = 9
const BAR_X0 = 44
const BASE_Y = 404
const barWidth = BAR_W

/** 高度用固定相位的正弦叠加生成：刷新、重载都一样，不会闪出不同图形 */
const bars = Array.from({ length: 22 }, (_, i) => {
  const wave = Math.sin(i * 1.31) * 0.55 + Math.sin(i * 0.47 + 1.2) * 0.45
  const h = Math.round(52 + 78 * ((wave + 1) / 2))
  return {
    x: BAR_X0 + i * (BAR_W + BAR_GAP),
    y: BASE_Y - h,
    h,
    // 三个高亮柱与采样点中心对齐（4 / 10 / 16），避免「柱子高亮和点各说各话」
    hot: i === 4 || i === 10 || i === 16,
  }
})

const barCenter = (i) => bars[i].x + BAR_W / 2

/** 折线穿过柱顶上方 12px，直段 + 圆角接点 = 制图里的数据折线，不是随意曲线 */
const linePath = bars
  .map((b, i) => `${i === 0 ? 'M' : 'L'}${barCenter(i)},${b.y - 12}`)
  .join(' ')

const markers = [4, 10, 16].map((i) => ({
  x: barCenter(i),
  y: bars[i].y - 12,
}))

const axisTicks = [136, 204, 272, 340]

onMounted(() => {
  let saved = ''
  try {
    saved = localStorage.getItem(REMEMBER_KEY) || ''
  } catch (e) {
    // 隐私模式下读不到，按「没记住」处理
  }
  if (saved) {
    form.username = saved
    passwordRef.value?.focus?.()
  } else {
    usernameRef.value?.focus?.()
  }
})

function switchMode(next) {
  if (mode.value === next) return
  mode.value = next
  errorText.value = ''
  capsLock.value = false
  // 切到注册时密码为空，光标停回密码框；切回登录则保留已填内容
  if (next === 'register') form.password = ''
  passwordRef.value?.focus?.()
}

function clearError() {
  if (errorText.value) errorText.value = ''
}

function checkCapsLock(event) {
  const on = typeof event.getModifierState === 'function' && event.getModifierState('CapsLock')
  if (on !== capsLock.value) capsLock.value = on
}

/** 本地先挡一道：空值/长度这些没必要走一趟网络再报错 */
function validate() {
  const name = form.username.trim()
  if (!name) return '请输入用户名'
  if (name.length < 2 || name.length > 50) return '用户名需 2-50 个字符'
  if (!form.password) return '请输入密码'
  if (mode.value === 'register' && form.password.length < 6) return '密码至少 6 位'
  // 后端 RegisterRequest.password 为 max_length=100：超长在这里拒绝，避免 422 只回通用「请求参数校验失败」
  if (mode.value === 'register' && form.password.length > 100) return '密码最多 100 位'
  return ''
}

// 后端错误原因：优先 message / 字符串 detail，429 补窗口上限，超时与网络失败给可行动文案
// （silent: true 会跳过 api.js 的 429 窗宽提示，这里必须自己补上，否则用户不知道要等多久）
function loginErrorText(error) {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  const data = error?.response?.data
  const detail = data?.message || (typeof data?.detail === 'string' ? data.detail : '')
  if (typeof detail !== 'string' || !detail.trim()) {
    return mode.value === 'login' ? '登录失败，请检查网络后重试' : '注册失败，请稍后重试'
  }
  const details = data?.details || {}
  if (error?.response?.status === 429 && details.window_seconds) {
    return `${detail}（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
  }
  return detail
}

async function submit() {
  if (loading.value) return

  errorText.value = validate()
  if (errorText.value) {
    if (!form.username.trim()) usernameRef.value?.focus?.()
    else passwordRef.value?.focus?.()
    return
  }

  loading.value = true
  capsLock.value = false
  try {
    const url = mode.value === 'login' ? '/auth/login' : '/auth/register'
    // silent: 错误就地展示，不再让拦截器额外弹一次同样的提示
    const data = await api.post(
      url,
      { username: form.username.trim(), password: form.password },
      { silent: true }
    )
    saveAuth(data)

    try {
      if (remember.value) localStorage.setItem(REMEMBER_KEY, form.username.trim())
      else localStorage.removeItem(REMEMBER_KEY)
    } catch (e) {
      // 存不进去不影响本次登录
    }

    ElMessage.success(mode.value === 'login' ? '登录成功' : '注册成功')
    router.push('/jobs')
  } catch (e) {
    // 后端 message 比前端臆测更准（如「用户名或密码错误」「用户名已存在」）
    errorText.value = loginErrorText(e)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
/*
 * 登录页固定浅色：登录页不需要深色主题（首屏是品牌展示，黑底会显闷）。
 * 这里就地覆盖主题变量，用户系统是深色时这里也不会变成黑底。
 */
.login-shell {
  --zz-bg: #f2f6fd;
  --zz-panel: #ffffff;
  --zz-panel-2: #f3f5f9;
  --zz-panel-hover: #fafbfd;
  --zz-line: #e2e7f0;
  --zz-line-strong: #c8d1e0;
  --zz-line-soft: #eaeef6;
  --zz-txt: #12161c;
  --zz-txt-2: #3d4653;
  --zz-txt-3: #6a7381;
  --zz-txt-4: #97a1b0;
  --zz-signal: #0f62fe;
  --zz-signal-hover: #0043ce;
  --zz-signal-soft: #edf5ff;
  --zz-signal-ink: #ffffff;
  --zz-coral: #da1e28;
  --zz-coral-soft: rgba(218, 30, 40, 0.07);
  /* 输入框底色由这个变量决定（theme.css 里 .el-input__wrapper 用它），漏了它深色主题下输入框会是黑的 */
  --zz-input-bg: #ffffff;
  --zz-popover-bg: #ffffff;
  --zz-shadow: 0 1px 2px rgba(22, 22, 22, 0.05), 0 18px 44px -30px rgba(22, 22, 22, 0.45);
  --zz-shadow-sm: 0 1px 2px rgba(22, 22, 22, 0.05), 0 3px 8px -4px rgba(22, 22, 22, 0.1);
  --el-border-color: #e2e7f0;
  --el-border-color-light: #e8edf5;
  --el-border-color-lighter: #eef1f7;
  --el-fill-color-blank: #ffffff;
  --el-fill-color-light: #f3f5f9;
  --el-bg-color: #ffffff;
  --el-text-color-primary: #12161c;
  --el-text-color-regular: #3d4653;
  color-scheme: light;

  position: relative;
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  grid-template-columns: 1.08fr 0.92fr;
  /* 背景做三层：两处极淡光晕定氛围 + 画布底色，不用大块渐变糊满屏 */
  background:
    radial-gradient(880px 600px at 86% -8%, var(--zz-signal-soft), transparent 62%),
    radial-gradient(720px 520px at 4% 106%, var(--zz-cyan-soft), transparent 64%),
    var(--zz-bg);
  isolation: isolate;
}

/* 全页图纸网格：只给画布一点「纸感」，透明度压到几乎看不见但摸得着 */
.login-shell::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  background-image:
    linear-gradient(to right, rgba(15, 98, 254, 0.06) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(15, 98, 254, 0.06) 1px, transparent 1px);
  background-size: 72px 72px;
  mask-image: radial-gradient(130% 100% at 58% 42%, #000 30%, transparent 84%);
  -webkit-mask-image: radial-gradient(130% 100% at 58% 42%, #000 30%, transparent 84%);
}

/* 极淡噪点：消除大面积纯色的「塑料感」，同时不影响文字对比 */
.login-shell::after {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  opacity: 0.5;
  background-image: url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)' opacity='0.055'/%3E%3C/svg%3E");
}

/* ---------- 左：品牌（固定深色，两种主题下都作为品牌面） ---------- */
/*
 * 品牌面固定浅色：登录页不做黑底。
 * 这里直接写死浅色值，不引用会随主题翻转的 --zz-*，保证深色主题下登录页也是白的。
 */
.brand-panel {
  --bp-txt: #0e1520;
  --bp-txt-2: #414d5c;
  --bp-txt-3: #6b7686;
  --bp-accent: #0f62fe;
  --bp-cyan: #007d79;
  --bp-line: rgba(14, 21, 32, 0.1);
  --bp-grid: rgba(15, 98, 254, 0.075);

  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 26px;
  padding: 44px 52px 0;
  color: var(--bp-txt);
  background:
    radial-gradient(640px 420px at 4% -4%, rgba(15, 98, 254, 0.07), transparent 66%),
    radial-gradient(560px 420px at 104% 96%, rgba(0, 125, 121, 0.06), transparent 68%),
    #f7faff;
  border-right: 1px solid #e4e9f2;
  overflow: hidden;
  z-index: 1;
  color-scheme: light;
}

/* ---------- 图纸层 ---------- */
.blueprint {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
}

/* 图内的 64px 细网格：只在右下角成形，压到文字下面自然淡出 */
.blueprint::before {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(to right, var(--bp-grid) 1px, transparent 1px),
    linear-gradient(to bottom, var(--bp-grid) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: radial-gradient(112% 92% at 74% 88%, #000 18%, transparent 80%);
  -webkit-mask-image: radial-gradient(112% 92% at 74% 88%, #000 18%, transparent 80%);
}

.bp-figure {
  position: absolute;
  right: -2%;
  bottom: 0;
  width: min(84%, 640px);
  height: auto;
  /* 顶部渐隐：图形只在下半区成形，标题区保持干净 */
  mask-image: linear-gradient(to top, #000 40%, transparent 94%);
  -webkit-mask-image: linear-gradient(to top, #000 40%, transparent 94%);
}

.bp-axis line {
  stroke: rgba(14, 21, 32, 0.18);
  stroke-width: 1;
}

.bp-bars rect {
  fill: rgba(15, 98, 254, 0.1);
  stroke: rgba(15, 98, 254, 0.3);
  stroke-width: 1;
  transform-box: fill-box;
  transform-origin: 50% 100%;
  animation: bp-grow 0.85s cubic-bezier(0.2, 0, 0.2, 1) both;
  animation-delay: calc(var(--i) * 26ms + 120ms);
}

.bp-bars rect.hot {
  fill: rgba(15, 98, 254, 0.22);
  stroke: rgba(15, 98, 254, 0.6);
}

.bp-line {
  fill: none;
  stroke: var(--bp-accent);
  stroke-width: 1.6;
  stroke-linejoin: round;
  stroke-linecap: round;
  opacity: 0.9;
  stroke-dasharray: 1400;
  stroke-dashoffset: 1400;
  animation: bp-draw 1.7s cubic-bezier(0.2, 0, 0.2, 1) 0.35s forwards;
}

.bp-drop {
  stroke: rgba(14, 21, 32, 0.26);
  stroke-width: 1;
  stroke-dasharray: 2 5;
}

.bp-halo {
  fill: rgba(15, 98, 254, 0.14);
}

.bp-dot {
  fill: var(--bp-accent);
  stroke: #f7faff;
  stroke-width: 1.5;
}

/* 城市用楼群剪影表示：三个高低不同的方块，一眼是「城市」而不是装饰点 */
.bp-skyline rect {
  fill: rgba(15, 98, 254, 0.16);
  stroke: rgba(15, 98, 254, 0.62);
  stroke-width: 1;
}

.bp-markers g {
  opacity: 0;
  animation: bp-fade 0.5s ease forwards;
  animation-delay: calc(1.5s + var(--i) * 120ms);
}

/* 图纸角标：四角十字准星 + 图号，像一张真的出图 */
.bp-corner {
  position: absolute;
  width: 16px;
  height: 16px;
  border: 1px solid rgba(14, 21, 32, 0.22);
}

.bp-corner--tl {
  top: 22px;
  left: 22px;
  border-right: none;
  border-bottom: none;
}

.bp-corner--br {
  right: 22px;
  bottom: 22px;
  border-left: none;
  border-top: none;
}

/* 面板左缘的刻度线：图纸的「尺」，用来给左侧的留白一点结构感，不抢标题 */
.brand-panel::after {
  content: '';
  position: absolute;
  left: 22px;
  top: 96px;
  bottom: 96px;
  width: 1px;
  z-index: 0;
  background: repeating-linear-gradient(
    to bottom,
    rgba(14, 21, 32, 0.22) 0 1px,
    transparent 1px 7px
  );
  mask-image: linear-gradient(to bottom, transparent, #000 16%, #000 84%, transparent);
  -webkit-mask-image: linear-gradient(to bottom, transparent, #000 16%, #000 84%, transparent);
}

@keyframes bp-grow {
  from {
    transform: scaleY(0);
    opacity: 0;
  }
  to {
    transform: scaleY(1);
    opacity: 1;
  }
}

@keyframes bp-draw {
  to {
    stroke-dashoffset: 0;
  }
}

@keyframes bp-fade {
  to {
    opacity: 1;
  }
}

/* ---------- 品牌文字 ---------- */
.brand-top {
  display: flex;
  align-items: center;
  gap: 12px;
  position: relative;
  z-index: 1;
}

.brand-seal {
  width: 40px;
  height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--bp-accent);
  color: #ffffff;
  font-family: var(--zz-font-display);
  font-size: 21px;
  font-weight: 700;
  box-shadow: 0 6px 18px -10px rgba(15, 98, 254, 0.75), 0 0 0 1px rgba(15, 98, 254, 0.35);
}

.brand-name {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.brand-name strong {
  font-family: var(--zz-font-display);
  font-size: 20px;
  letter-spacing: 0.14em;
  color: var(--bp-txt);
}

.brand-name small {
  font-family: var(--zz-font-mono);
  font-size: 8.5px;
  letter-spacing: 0.18em;
  color: #97a1b0;
}

.brand-main {
  position: relative;
  z-index: 1;
  max-width: 470px;
  /* 页脚去掉后靠这段上边距把主文案压在视觉中上部，图纸留在右下 */
  margin-top: clamp(28px, 9vh, 104px);
}

.brand-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 18px;
  /* 中文不用等宽字体：mono + 中文会落到宋体，10px 糊成一片（见设计规范 6.11） */
  font-size: 10.5px;
  letter-spacing: 0.2em;
  color: var(--bp-accent);
}

.brand-eyebrow::before {
  content: '';
  width: 6px;
  height: 6px;
  background: var(--bp-accent);
  box-shadow: 0 0 10px rgba(15, 98, 254, 0.35);
}

.brand-main h1 {
  /* 每行四个字，字号可以比长句更大：让这句成为整屏唯一的主视觉 */
  font-family: var(--zz-font-display);
  font-size: clamp(34px, 4.2vw, 62px);
  line-height: 1.1;
  font-weight: 700;
  /* 中文大标题收紧会挤成一团，四字一行反而要松一点 */
  letter-spacing: 0.01em;
  color: var(--bp-txt);
  text-wrap: balance;
}

.brand-main h1 em {
  font-style: normal;
  color: var(--bp-accent);
  position: relative;
  z-index: 0;
}

/* 高亮是一条真正的下划线（落在字下而不是穿字），比盖半透明色块干净 */
.brand-main h1 em::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0.02em;
  height: 3px;
  background: var(--bp-accent);
  opacity: 0.9;
  z-index: -1;
}

/* ---------- 四项能力：四块叠压的玻璃卡片 ---------- */
/*
 * 尺寸写死 336×172，四张卡用绝对定位摆成一组错落叠压的构图
 * （右下角的城市卡压住对话卡的左缘，对话卡又压住文稿卡，形成「插在一起」）。
 * 悬停只抬起当前卡并置顶，不动其余三张，避免整组一起抖。
 */
.cap-cluster {
  position: relative;
  z-index: 1;
  width: 376px;
  max-width: 100%;
  height: 172px;
  margin-top: clamp(26px, 5vh, 46px);
}

/* 卡组下方一层极淡的蓝色光晕：把四张卡从浅色底上「托」起来 */
.cap-cluster::before {
  content: '';
  position: absolute;
  inset: -14px -12px -20px -16px;
  z-index: -1;
  background: radial-gradient(62% 58% at 52% 56%, rgba(15, 98, 254, 0.12), transparent 72%);
  filter: blur(4px);
  pointer-events: none;
}

.cap-card {
  position: absolute;
  width: 104px;
  height: 104px;
  display: grid;
  place-items: center;
  border-radius: 26px;
  border: 1px solid rgba(255, 255, 255, 0.95);
  /* 玻璃质感：左上角一层高光 + 冷白到淡蓝的底 */
  background:
    radial-gradient(120% 90% at 18% 6%, rgba(255, 255, 255, 0.99), transparent 62%),
    linear-gradient(155deg, rgba(255, 255, 255, 0.99), rgba(204, 226, 255, 0.97));
  box-shadow:
    0 26px 44px -24px rgba(14, 62, 150, 0.62),
    0 1px 0 rgba(255, 255, 255, 0.95) inset,
    0 0 0 1px rgba(15, 98, 254, 0.09);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
  cursor: default;
  transition: transform 0.26s cubic-bezier(0.2, 0, 0.2, 1), box-shadow 0.26s ease;
}

/* 卡面斜向柔光：让卡片看起来「有厚度」，而不是一块纯色圆角 */
.cap-card::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: linear-gradient(150deg, rgba(255, 255, 255, 0.9), transparent 44%);
  opacity: 0.7;
  pointer-events: none;
}

.cap-card svg {
  width: 66px;
  height: 66px;
  display: block;
  position: relative;
}

/* 错落：左上→右下沿对角线铺开，每块只压住邻卡的一角，图案都留得出来 */
.cap-card--job {
  left: 0;
  top: 8px;
  transform: rotate(-7deg);
  z-index: 2;
}

.cap-card--resume {
  left: 78px;
  top: 48px;
  transform: rotate(-2deg);
  z-index: 3;
}

.cap-card--chat {
  left: 172px;
  top: 0;
  width: 112px;
  height: 112px;
  transform: rotate(5deg);
  z-index: 4;
}

.cap-card--city {
  left: 268px;
  top: 56px;
  transform: rotate(-4deg);
  z-index: 3;
}

/* 唯一实心蓝卡：整组视觉锚点，对应参考图里那块高饱和的卡片 */
.cap-card--accent {
  background: linear-gradient(158deg, #5b95ff 0%, #0f62fe 52%, #0043ce 100%);
  border-color: rgba(255, 255, 255, 0.55);
  box-shadow:
    0 28px 46px -22px rgba(15, 74, 190, 0.72),
    0 1px 0 rgba(255, 255, 255, 0.45) inset;
}

.cap-card--accent::before {
  background: linear-gradient(150deg, rgba(255, 255, 255, 0.42), transparent 46%);
}

/* 悬停抬起并置顶（放在错位规则之后，同权重后来者生效） */
.cap-card:hover {
  transform: translateY(-9px) rotate(0deg) scale(1.05);
  z-index: 9;
  box-shadow: 0 32px 50px -22px rgba(14, 62, 150, 0.58);
}

/* ---------- 右：表单 ---------- */
.form-panel {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 32px;
  z-index: 1;
}

.form-inner {
  width: 100%;
  max-width: 396px;
  padding: 40px 36px 30px;
  background: var(--zz-panel);
  border: 1px solid var(--zz-line);
  border-radius: var(--zz-radius-lg);
  box-shadow: var(--zz-shadow);
  position: relative;
}

/* 顶部一道内高光：卡片在白底上才「立」得起来，比加深阴影干净 */
.form-inner::after {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  border-radius: var(--zz-radius-lg) var(--zz-radius-lg) 0 0;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.75), transparent);
  pointer-events: none;
}

/* 卡片左上角的信号短线，和统计卡片同一种语言 */
.form-inner::before {
  content: '';
  position: absolute;
  top: -1px;
  left: 26px;
  width: 54px;
  height: 1px;
  background: var(--zz-signal);
  box-shadow: 0 0 14px var(--zz-signal-soft);
}

.form-eyebrow {
  font-family: var(--zz-font-mono);
  font-size: 9.5px;
  letter-spacing: 0.28em;
  text-transform: uppercase;
  color: var(--zz-signal);
  font-weight: 600;
}

.form-inner h2 {
  margin-top: 10px;
  font-family: var(--zz-font-display);
  font-size: 30px;
  letter-spacing: -0.01em;
  color: var(--zz-txt);
}

.form-sub {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--zz-txt-3);
}

/* ---------- 登录/注册分段控件 ---------- */
.mode-switch {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  margin-top: 22px;
  padding: 4px;
  border-radius: 10px;
  background: var(--zz-panel-2);
  border: 1px solid var(--zz-line);
}

.mode-btn {
  height: 34px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--zz-txt-3);
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: color 0.18s ease, background 0.18s ease, border-color 0.18s ease;
}

.mode-btn:hover:not(:disabled):not(.active) {
  color: var(--zz-txt);
  background: var(--zz-panel-hover);
}

.mode-btn.active {
  background: var(--zz-panel);
  border-color: var(--zz-line);
  color: var(--zz-signal);
  font-weight: 600;
  box-shadow: var(--zz-shadow-sm);
}

.mode-btn:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.mode-btn:focus-visible {
  outline: none;
  box-shadow: 0 0 0 3px var(--zz-signal-soft);
}

/* ---------- 表单字段 ---------- */
.login-form {
  margin-top: 20px;
}

.field + .field {
  margin-top: 16px;
}

.field-label {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 7px;
  font-size: 11.5px;
  font-weight: 500;
  letter-spacing: 0.04em;
  color: var(--zz-txt-3);
}

.field-hint {
  font-size: 10.5px;
  color: var(--zz-txt-4);
  letter-spacing: 0;
}

.caps-hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--zz-amber, #b28600);
}

.field-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 14px;
}

.field-row :deep(.el-checkbox__label) {
  font-size: 12px;
  color: var(--zz-txt-2);
}

.row-hint {
  font-size: 11px;
  color: var(--zz-txt-3);
}

/* 错误条：留出左侧色条，比整块红底克制 */
.form-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 14px;
  padding: 9px 11px;
  border-left: 2px solid var(--zz-coral, #da1e28);
  border-radius: 6px;
  background: var(--zz-coral-soft, rgba(218, 30, 40, 0.08));
  color: var(--zz-coral, #da1e28);
  font-size: 12px;
  line-height: 1.55;
}

.form-error .el-icon {
  margin-top: 2px;
  flex: none;
}

.submit-btn {
  width: 100%;
  height: 44px;
  margin-top: 20px;
  letter-spacing: 0.1em;
}

.form-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 22px;
  font-size: 11px;
  letter-spacing: 0.02em;
  color: var(--zz-txt-3);
}

.foot-line {
  flex: 1;
  height: 1px;
  background: var(--zz-line);
}

/* ---------- 响应式 ---------- */

/* 矮屏（1366×768 / 笔记本）优先保住表单，品牌区只留标题 + 指标 */
@media (max-height: 820px) and (min-width: 901px) {
  .brand-panel {
    padding: 32px 40px 22px;
    gap: 16px;
  }

  .brand-main h1 {
    font-size: clamp(28px, 2.6vw, 38px);
  }

  .brand-main p {
    margin-top: 14px;
    font-size: 12.5px;
    line-height: 1.8;
  }

  /* 矮屏整组等比收一档，位置关系不变（叠压构图不能只缩单张卡） */
  .cap-cluster {
    margin-top: 16px;
    height: 150px;
    transform: scale(0.86);
    transform-origin: left top;
  }

  /* 矮屏上图纸再收一档，避免柱体爬到图标行底下 */
  .bp-figure {
    width: min(68%, 480px);
  }

  .form-inner {
    padding: 30px 32px 24px;
  }
}

/* 窄屏：品牌区收成一条抬头，别让手机上先滚一屏才看到输入框 */
@media (max-width: 900px) {
  .login-shell {
    grid-template-columns: 1fr;
  }

  .brand-panel {
    gap: 10px;
    padding: 20px 22px 18px;
    border-right: none;
    border-bottom: 1px solid #e4e9f2;
  }

  /* 手机上品牌条要压到 260px 以内，否则首屏只剩输入框的一半 */
  .brand-main {
    margin-top: 2px;
  }

  .brand-main h1 {
    font-size: 24px;
  }

  /* 手机上整组再小一档，别把品牌条撑过 260px */
  .cap-cluster {
    margin-top: 10px;
    height: 118px;
    transform: scale(0.66);
    transform-origin: left top;
  }

  .brand-eyebrow {
    margin-bottom: 10px;
    font-size: 9.5px;
  }

  /* 手机上品牌条只有 260px 高，塞下整张图会把标题压住：
     这里只保留网格与刻度（质感还在），图形直接收起 */
  .bp-figure,
  .bp-corner {
    display: none;
  }

  .blueprint::before {
    background-size: 44px 44px;
    mask-image: radial-gradient(120% 120% at 92% 10%, #000 12%, transparent 78%);
    -webkit-mask-image: radial-gradient(120% 120% at 92% 10%, #000 12%, transparent 78%);
  }

  .form-panel {
    align-items: flex-start;
    padding: 26px 20px 40px;
  }

  .form-inner {
    max-width: 440px;
    padding: 26px 22px 22px;
  }

  .form-inner h2 {
    font-size: 24px;
  }
}

/* 无障碍：用户要求减少动效时，图纸保持静态但完整可见 */
@media (prefers-reduced-motion: reduce) {
  .bp-bars rect,
  .bp-line,
  .bp-markers g {
    animation: none !important;
    opacity: 1;
    transform: none;
    stroke-dashoffset: 0;
  }
}
</style>
