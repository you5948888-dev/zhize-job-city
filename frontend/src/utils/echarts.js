/**
 * echarts 按需注册。
 *
 * 背景：Dashboard / Statistics 原来各自 `import * as echarts from 'echarts'`，
 * 会把整个 echarts（3D、地图、关系图、日历等全部图表与组件）打进产物，
 * 单个 chunk 达 1MB+。
 *
 * 本项目实际只用到三种图表与三类组件，这里精确注册。
 *
 * ⚠️ 新增图表类型（如 radar / scatter）或组件（如 title / dataZoom）时，
 *    必须在此处补注册，否则 setOption 会静默失败 —— 表现为图表空白、控制台告警。
 */
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  // 图表
  BarChart,
  LineChart,
  PieChart,
  // 组件
  GridComponent,      // 直角坐标系的 xAxis / yAxis
  LegendComponent,
  TooltipComponent,
  // 渲染器
  CanvasRenderer,
])

export default echarts
