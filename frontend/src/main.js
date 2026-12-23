import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
// 暗色变量必须先于自定义主题引入，否则表单/表格拿到的仍是浅色默认值
import 'element-plus/theme-chalk/dark/css-vars.css'
// 设计基底排在最后，用 token 覆盖 EP 的默认色板
import './styles/theme.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import { createRouter, createWebHistory } from 'vue-router'

import App from './App.vue'
import routes from './router/index.js'
import { getRole, isLoggedIn } from './utils/auth.js'

// 创建路由
const router = createRouter({
  history: createWebHistory(),
  routes,
})

// 全局前置守卫：受保护路由必须先登录，管理员路由还要求 admin 角色
// （requireAuth 元数据此前没有任何代码读取，未登录可直接渲染受保护页面，只靠首个接口 401 才跳转）
router.beforeEach((to, from, next) => {
  const needsAuth = Boolean(to.meta?.requireAuth || to.meta?.requireAdmin)
  if (needsAuth && !isLoggedIn()) {
    next('/login')
    return
  }
  if (to.meta?.requireAdmin) {
    const role = getRole()
    if (role !== 'admin') {
      next('/dashboard')
      return
    }
  }
  next()
})

// 创建应用
const app = createApp(App)

// 注册 Element Plus 图标
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.use(ElementPlus, { locale: zhCn })
app.use(router)
app.mount('#app')
