export default [
  {
    path: '/',
    redirect: '/dashboard',
  },
  {
    path: '/dashboard',
    name: 'Dashboard',
    component: () => import('../views/Dashboard.vue'),
    meta: { title: '数据总览' },
  },
  {
    path: '/jobs',
    name: 'JobList',
    component: () => import('../views/JobList.vue'),
    meta: { title: '岗位浏览' },
  },
  {
    path: '/users',
    name: 'UserManage',
    component: () => import('../views/UserManage.vue'),
    // 用户管理只对管理员开放：菜单隐藏 + 路由拦截 + 接口鉴权，三层都要有
    meta: { title: '用户管理', requireAuth: true, requireAdmin: true },
  },
  {
    path: '/crawl',
    name: 'CrawlManager',
    component: () => import('../views/CrawlManager.vue'),
    meta: { title: '采集管理', requireAuth: true, requireAdmin: true },
  },
  {
    path: '/stats',
    name: 'Statistics',
    component: () => import('../views/Statistics.vue'),
    meta: { title: '统计分析' },
  },
    {
    path: '/chat',
    name: 'Chat',
    component: () => import('../views/Chat.vue'),
    meta: { title: '智能问答' },
  },
  {
    path: '/resume',
    name: 'ResumeMatch',
    component: () => import('../views/ResumeMatch.vue'),
    meta: { title: '简历匹配', requireAuth: true },
  },
  {
    path: '/recommendation',
    name: 'Recommendation',
    component: () => import('../views/Recommendation.vue'),
    meta: { title: '个性化推荐', requireAuth: true },
  },
  {
    path: '/city-research',
    name: 'CityResearch',
    component: () => import('../views/CityResearch.vue'),
    meta: { title: '城市择居决策研究', requireAuth: true },
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/Login.vue'),
    meta: { title: '登录' },
  },
  {
    path: '/debug',
    name: 'Debug',
    component: () => import('../views/Debug.vue'),
    // 调试面板会拉全站日志、用户列表、重建向量库 —— 与采集管理同级，必须管理员。
    // 之前只靠菜单入口隐藏，用户手输 /debug 就能打开（接口虽然后端有校验，
    // 但前端把操作入口摆给非管理员，等于把可用接口清单也一并泄露了）
    meta: { title: '调试面板', requireAuth: true, requireAdmin: true },
  },
  {
    path: '/resume-optimizer',
    name: 'ResumeOptimizer',
    component: () => import('../views/ResumeOptimizer.vue'),
    meta: { title: '简历优化', requireAuth: true },
  },
  // 兜底：访问不存在的路径时重定向到数据总览，避免空白页
  {
    path: '/:pathMatch(.*)*',
    redirect: '/dashboard',
  },
]


