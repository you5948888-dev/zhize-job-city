/**
 * 登录态统一存取。
 *
 * 背景：'token' / 'username' / 'role' 三个 key 原先在 8 个文件里各写了一遍，
 * 任意一处拼错都会「静默失效」——读不到 token 就变成 401，读不到 role
 * 就变成普通用户，界面上完全看不出是哪一层写错了。
 *
 * 所有读写登录态的地方都必须走这里，不要再直接操作 localStorage。
 */
import { ref } from 'vue'

// 统一加 `zz:` 前缀：本机同时跑着另一个前端项目（个人求职投递看板），
// localStorage 按 origin（协议+域名+端口）隔离，只要两边端口撞上，
// `token` 这种通用名就会互相覆盖 —— 表现为「莫名掉登录 / 登录后还是未登录」。
// 与主题键 `zz-theme` 保持同一命名空间。
const TOKEN_KEY = 'zz:token'
const USERNAME_KEY = 'zz:username'
const ROLE_KEY = 'zz:role'

/**
 * 登录态版本号。
 *
 * localStorage 本身不是响应式的：`computed(() => isLoggedIn())` 没有任何依赖，
 * 登录成功后不会重算，头部一直显示「登录」、管理员的「采集管理」菜单也不出现，
 * 必须 F5 才好。登录/登出时自增此 ref，组件里读一下它即可建立依赖。
 */
export const authVersion = ref(0)

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function getRole() {
  return localStorage.getItem(ROLE_KEY) || 'user'
}

export function getUsername() {
  return localStorage.getItem(USERNAME_KEY) || '用户'
}

export function isAdmin() {
  return getRole() === 'admin'
}

export function isLoggedIn() {
  return !!getToken()
}

/** 登录成功后写入（登录页调用） */
export function saveAuth({ token, username, role }) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(USERNAME_KEY, username)
  localStorage.setItem(ROLE_KEY, role || 'user')
  authVersion.value += 1
}

/** 退出登录 / token 失效时清空 */
export function clearAuth() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USERNAME_KEY)
  localStorage.removeItem(ROLE_KEY)
  authVersion.value += 1
}
