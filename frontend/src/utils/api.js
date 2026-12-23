/**
 * API 工具类 - 封装 axios
 */
import axios from 'axios'
import { ElMessage } from 'element-plus'

import { clearAuth, getToken } from './auth.js'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
})

// 请求拦截器 - 自动添加 Token
api.interceptors.request.use((config) => {
  const token = getToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 限流提示节流：同一波请求被拦截时避免弹窗轰炸
let lastRateLimitAt = 0

// 响应拦截器 - 统一错误处理
api.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const status = error.response?.status
    const data = error.response?.data
    const message = data?.message || '请求失败'
    const silent = Boolean(error.config?.silent)

    if (status === 401) {
      // 登录 / 注册接口的 401 是「凭证错误」，不是「会话过期」。
      // 一律跳转会把后端的 message 吞掉：用户点登录 → 页面闪一下回到登录页，
      // 一个字都看不到，表现就是「登录不上去」。
      const url = error.config?.url || ''
      if (url.includes('/auth/login') || url.includes('/auth/register')) {
        if (!silent) ElMessage.error(message || '用户名或密码错误')
        return Promise.reject(error)
      }
      // 会话过期必须跳登录：silent 只用来关闭调用方就地展示时的重复 toast，
      // 不能连鉴权出口一起关掉（否则过期后页面只报「请稍后重试」，永远回不到登录页）
      clearAuth()
      window.location.href = '/login'
      return Promise.reject(error)
    }

    // 调用方自己会就地展示错误时（登录/注册表单），传 { silent: true } 跳过全局弹窗，
    // 否则同一句话会「弹一次 + 表单里再写一次」，用户看到两遍
    if (silent) {
      return Promise.reject(error)
    }

    if (status === 429) {
      // 告知"多久之后可以再试"，而不是只丢一句"请求过于频繁"
      const now = Date.now()
      if (now - lastRateLimitAt > 3000) {
        lastRateLimitAt = now
        const details = data?.details || {}
        const hint = details.window_seconds
          ? `（上限 ${details.limit} 次 / ${details.window_seconds} 秒，请稍后再试）`
          : '，请稍后再试'
        ElMessage.warning(`${message}${hint}`)
      }
    } else {
      ElMessage.error(message)
    }

    return Promise.reject(error)
  }
)

export default api
