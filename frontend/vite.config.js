import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 源码里大量使用 "@/xxx" 引用 src 下模块，
    // 之前缺少这条别名，dev 能跑但 vite build 会报 Rollup failed to resolve import
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    // 此前两个 entry chunk 都超过 1MB（echarts / element-plus 全被塞进主包），
    // 首屏必须等整包下载完。按依赖性质拆成可长期缓存的 vendor 包。
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-vue': ['vue', 'vue-router'],
          'vendor-ui': ['element-plus', '@element-plus/icons-vue'],
          'vendor-chart': ['echarts', 'vue-echarts'],
          'vendor-markdown': ['marked', 'dompurify'],
        },
      },
    },
    chunkSizeWarningLimit: 600,
  },
  server: {
    // 显式绑定 IPv4：默认只监听 localhost 时，Windows 上会优先解析到 ::1，
    // 导致按 127.0.0.1 探测/访问的工具（含 e2e/ui_smoke.py）连不上
    host: '127.0.0.1',
    // 端口必须固定且不与本机其他前端项目共用：本机还有一个 Vue/React 项目
    // （E:\Phase Three\个人求职投递看板）跑默认 5173，绑的是 ::1；
    // 本项目绑 127.0.0.1，两个进程会「同时启动成功」—— 浏览器按 localhost 访问
    // 落到看板、按 127.0.0.1 落到本项目，登录态还因为 origin 不同而互相看不见。
    // strictPort：端口被占时直接报错，而不是静默换号（静默换号正是那次混淆的成因）。
    port: 5180,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
