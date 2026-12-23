/**
 * 深浅主题切换。
 *
 * 约定：
 * - 主题存在 localStorage.zz-theme（'light' | 'dark'），index.html 里的内联脚本
 *   在首屏前先套用，避免闪烁；
 * - 首次访问跟随系统，没有系统偏好时用浅色（办公场景白天占多数）；
 * - 只切 <html> 的 class，所有颜色由 CSS 变量决定，组件不需要感知主题。
 */
import { computed, ref } from 'vue'

const STORAGE_KEY = 'zz-theme'

function readInitial() {
  if (typeof document === 'undefined') return 'light'
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light'
}

const theme = ref(readInitial())

function apply(value) {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.classList.toggle('dark', value === 'dark')
  root.setAttribute('data-theme', value)

  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', value === 'dark' ? '#08090c' : '#ffffff')
}

export function setTheme(value) {
  const next = value === 'dark' ? 'dark' : 'light'
  theme.value = next
  apply(next)
  try {
    localStorage.setItem(STORAGE_KEY, next)
  } catch (e) {
    // 隐私模式下写不进去不影响本次使用
  }
}

export function toggleTheme() {
  setTheme(theme.value === 'dark' ? 'light' : 'dark')
}

export function useTheme() {
  return {
    theme,
    isDark: computed(() => theme.value === 'dark'),
    setTheme,
    toggleTheme,
  }
}
