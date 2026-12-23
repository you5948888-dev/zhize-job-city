<template>
  <!-- 登录页不套后台外壳：侧边栏对未登录用户没有可点的项，只会挡视线 -->
  <router-view v-if="isAuthPage" />
  <el-container v-else class="app-container">
    <!-- 侧边栏 -->
    <el-aside :class="['app-aside', { 'is-hidden': !asideOpen }]">
      <div class="brand">
        <span class="brand-seal">择</span>
        <div class="brand-text">
          <strong>智择</strong>
          <small>ZHIZE // DECISION</small>
        </div>
      </div>

      <el-menu :default-active="currentRoute" router class="app-menu">
        <el-menu-item-group v-for="group in menuGroups" :key="group.title">
          <template #title>
            <span class="group-title">
              <em>{{ group.code }}</em>{{ group.title }}
            </span>
          </template>
          <el-menu-item
            v-for="item in group.items"
            :key="item.path"
            :index="item.path"
            v-show="!item.adminOnly || isAdmin"
          >
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </el-menu-item-group>
      </el-menu>

      <div class="aside-foot">
        <span class="foot-dot"></span>
        <span class="foot-text">LOCAL DEPLOY · 数据不出内网</span>
      </div>
    </el-aside>

    <!-- 移动端遮罩 -->
    <div v-if="asideOpen" class="aside-mask" @click="asideOpen = false"></div>

    <!-- 主内容区 -->
    <el-container class="app-body">
      <el-header class="app-header">
        <div class="header-left">
          <button class="menu-toggle" type="button" @click="asideOpen = !asideOpen" aria-label="切换菜单">
            <span></span><span></span><span></span>
          </button>
          <div class="title-block">
            <span class="title-eyebrow">ZHI·ZE / WORKSPACE</span>
            <span class="page-title">{{ currentTitle }}</span>
          </div>
        </div>
        <div class="header-right">
          <button
            class="theme-toggle"
            type="button"
            :title="isDark ? '切换到浅色' : '切换到深色'"
            :aria-label="isDark ? '切换到浅色' : '切换到深色'"
            @click="toggleTheme"
          >
            <el-icon><component :is="isDark ? 'Sunny' : 'Moon'" /></el-icon>
            <span class="theme-text">{{ isDark ? '浅色' : '深色' }}</span>
          </button>
          <span class="today zz-num">{{ today }}</span>
          <template v-if="isLoggedIn">
            <el-tag v-if="isAdmin" type="danger" size="small" effect="plain">ADMIN</el-tag>
            <span class="user-name">{{ username }}</span>
            <el-button text size="small" class="logout-btn" @click="logout">退出</el-button>
          </template>
          <el-button v-else type="primary" size="small" @click="$router.push('/login')">登录</el-button>
        </div>
      </el-header>
      <el-main class="app-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  authVersion,
  clearAuth,
  getUsername,
  isAdmin as checkIsAdmin,
  isLoggedIn as checkIsLoggedIn,
} from './utils/auth.js'
import { useTheme } from './composables/useTheme.js'

const route = useRoute()
const router = useRouter()
const { isDark, toggleTheme } = useTheme()

// 窄屏默认收起侧边栏，否则一进页面就被遮罩挡住内容
const asideOpen = ref(typeof window === 'undefined' ? true : window.innerWidth > 960)

const isAuthPage = computed(() => route.path === '/login')
const currentRoute = computed(() => route.path)
const currentTitle = computed(() => route.meta?.title || '智择 · AI 求职与城市择居决策平台')

// 页头日期：Date 不是响应式的，裸 computed 读系统时钟只在首次求值后永久缓存，
// 长时间停留跨过零点仍显示昨天。改由定时刷新的时间源驱动，卸载时清理。
const now = ref(new Date())
let clockTimer = null
onMounted(() => {
  clockTimer = setInterval(() => {
    now.value = new Date()
  }, 30_000)
})
onUnmounted(() => {
  if (clockTimer) {
    clearInterval(clockTimer)
    clockTimer = null
  }
})

const today = computed(() =>
  now.value.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit', weekday: 'short' })
)

const menuGroups = [
  {
    code: '01',
    title: '工作台',
    items: [
      { path: '/dashboard', label: '数据总览', icon: 'Odometer' },
      { path: '/jobs', label: '岗位浏览', icon: 'DataBoard' },
      { path: '/stats', label: '统计分析', icon: 'TrendCharts' },
    ],
  },
  {
    code: '02',
    title: '智能工具',
    items: [
      { path: '/chat', label: '智能问答', icon: 'ChatDotRound' },
      { path: '/resume', label: '简历匹配', icon: 'Document' },
      { path: '/resume-optimizer', label: '简历优化', icon: 'MagicStick' },
      { path: '/recommendation', label: '个性化推荐', icon: 'Star' },
    ],
  },
  {
    code: '03',
    title: '决策',
    items: [{ path: '/city-research', label: '城市择居', icon: 'Compass' }],
  },
  {
    code: '04',
    title: '管理',
    items: [
      { path: '/users', label: '用户管理', icon: 'User', adminOnly: true },
      { path: '/crawl', label: '采集管理', icon: 'Download', adminOnly: true },
      { path: '/debug', label: '调试面板', icon: 'Setting', adminOnly: true },
    ],
  },
]

// 三个 computed 都必须先读 authVersion：localStorage 不是响应式的，
// 只写 `computed(() => checkIsLoggedIn())` 会得到永不重算的缓存值。
const isLoggedIn = computed(() => {
  authVersion.value
  return checkIsLoggedIn()
})
const username = computed(() => {
  authVersion.value
  return getUsername()
})
const isAdmin = computed(() => {
  authVersion.value
  return checkIsAdmin()
})

// 窄屏下点菜单后自动收起，否则遮罩会挡住内容
watch(
  () => route.fullPath,
  () => {
    if (typeof window !== 'undefined' && window.innerWidth <= 960) asideOpen.value = false
  }
)

function logout() {
  clearAuth()
  router.push('/login')
}
</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

html,
body,
#app {
  height: 100%;
}

.app-container {
  height: 100vh;
  overflow: hidden;
}

/* ---------- 侧边栏 ---------- */
.app-aside {
  width: 232px !important;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--zz-nav-bg);
  border-right: 1px solid var(--zz-line);
  overflow: hidden;
  z-index: 30;
  position: relative;
}

/* 侧栏顶部的一束光，与画布光晕同源 */
.app-aside::before {
  content: '';
  position: absolute;
  top: -80px;
  left: -40px;
  width: 220px;
  height: 220px;
  background: radial-gradient(circle, var(--zz-nav-glow), transparent 65%);
  pointer-events: none;
}

.brand {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 20px 18px 18px;
  border-bottom: 1px solid var(--zz-line-soft);
  position: relative;
  z-index: 1;
}

.brand-seal {
  width: 34px;
  height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  background: var(--zz-signal);
  color: var(--zz-signal-ink);
  font-family: var(--zz-font-display);
  font-size: 19px;
  font-weight: 700;
  box-shadow: 0 0 0 3px var(--zz-signal-soft);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.brand-text strong {
  color: var(--zz-txt);
  font-family: var(--zz-font-display);
  font-size: 16px;
  letter-spacing: 0.14em;
}

.brand-text small {
  color: var(--zz-txt-3);
  font-family: var(--zz-font-mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
  margin-top: 2px;
}

.app-menu {
  flex: 1;
  border-right: none !important;
  padding: 6px 0 12px;
  overflow-y: auto;
  position: relative;
  z-index: 1;
  background: transparent;
}

.app-menu .group-title {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 18px 20px 7px;
  font-family: var(--zz-font-ui);
  font-size: 10.5px;
  letter-spacing: 0.06em;
  color: var(--zz-nav-label);
}

.app-menu .group-title em {
  font-style: normal;
  color: var(--zz-signal);
  opacity: 0.7;
}

.app-menu .el-menu-item {
  height: 38px;
  line-height: 38px;
  margin: 1px 10px;
  padding-left: 14px !important;
  border-radius: 7px;
  font-size: 13px;
  color: var(--zz-nav-text);
  position: relative;
  transition: background 0.18s ease, color 0.18s ease;
}

.app-menu .el-menu-item .el-icon {
  font-size: 15px;
  margin-right: 10px;
  color: var(--zz-nav-icon);
  transition: color 0.18s ease;
}

.app-menu .el-menu-item:hover {
  background: var(--zz-nav-hover) !important;
  color: var(--zz-txt) !important;
}

.app-menu .el-menu-item:hover .el-icon {
  color: var(--zz-txt-2);
}

.app-menu .el-menu-item.is-active {
  background: var(--zz-nav-active-bg) !important;
  color: var(--zz-nav-active-text) !important;
  font-weight: 600;
}

.app-menu .el-menu-item.is-active .el-icon {
  color: var(--zz-nav-active-text);
}

.app-menu .el-menu-item.is-active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 9px;
  bottom: 9px;
  width: 2px;
  border-radius: 2px;
  background: var(--zz-signal);
}

.aside-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 14px 18px 16px;
  border-top: 1px solid var(--zz-line-soft);
  position: relative;
  z-index: 1;
}

.foot-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--zz-cyan);
  box-shadow: 0 0 10px var(--zz-cyan-soft);
  animation: breath 3.2s ease-in-out infinite;
}

@keyframes breath {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

.foot-text {
  font-family: var(--zz-font-ui);
  font-size: 10px;
  letter-spacing: 0.02em;
  color: var(--zz-nav-foot);
}

/* ---------- 顶部 ---------- */
.app-body {
  min-width: 0;
}

.app-header {
  height: 66px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: var(--zz-header-bg);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--zz-line);
  position: relative;
  z-index: 10;
}

/* 顶栏底部一条品牌渐变线，和页面标题下的线呼应 */
.app-header::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 2px;
  background: var(--zz-tint-bar);
  opacity: 0.7;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.menu-toggle {
  display: none;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  width: 32px;
  height: 32px;
  border: 1px solid var(--zz-line);
  border-radius: 7px;
  background: transparent;
  cursor: pointer;
}

.menu-toggle span {
  display: block;
  height: 1.5px;
  width: 15px;
  margin: 0 auto;
  background: var(--zz-txt-2);
}

.title-block {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.title-eyebrow {
  font-family: var(--zz-font-mono);
  font-size: 9.5px;
  letter-spacing: 0.18em;
  color: var(--zz-txt-3);
}

.page-title {
  font-family: var(--zz-font-display);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--zz-txt);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--zz-txt-3);
  font-size: 12.5px;
}

.theme-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--zz-line);
  border-radius: 999px;
  background: transparent;
  color: var(--zz-txt-3);
  font-size: 11.5px;
  cursor: pointer;
  transition: all 0.18s ease;
}

.theme-toggle:hover {
  border-color: var(--zz-line-strong);
  color: var(--zz-txt);
  background: var(--zz-hover-wash);
}

.theme-toggle .el-icon {
  font-size: 13px;
}

.today {
  font-size: 11px;
  letter-spacing: 0.1em;
  color: var(--zz-txt-3);
  padding: 4px 8px;
  border: 1px solid var(--zz-line);
  border-radius: 4px;
}

.user-name {
  color: var(--zz-txt);
  font-weight: 500;
}

.logout-btn {
  color: var(--zz-txt-3) !important;
}

.app-main {
  padding: 24px 26px 32px;
  background: transparent;
  overflow-y: auto;
  min-width: 0;
}

.aside-mask {
  display: none;
}

@media (max-width: 960px) {
  .app-aside {
    position: fixed;
    inset: 0 auto 0 0;
    height: 100%;
  }

  .app-aside.is-hidden {
    display: none;
  }

  .aside-mask {
    display: block;
    position: fixed;
    inset: 0;
    background: var(--el-mask-color);
    backdrop-filter: blur(2px);
    z-index: 20;
  }

  .menu-toggle {
    display: flex;
  }

  .app-main {
    padding: 16px 14px 28px;
  }

  .today,
  .theme-text {
    display: none;
  }

  .app-header {
    padding: 0 14px;
  }
}
</style>
