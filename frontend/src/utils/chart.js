import echarts from './echarts.js'

/**
 * 图表调色板（学术/汇报场景的真实用色）。
 *
 * 为什么不自己调色：论文和商业汇报有经过印刷与投屏验证的既定配色，
 * 自己配的「好看」在投影、打印、灰度复印里经常糊成一团。
 *
 * 内置调色板（来自 ggsci / 各期刊与媒体的官方 figure 色）：
 * - npg       Nature Publishing Group（默认，蓝打头）
 * - lancet    柳叶刀（深蓝 + 红，正式汇报常用）
 * - nejm      新英格兰医学杂志
 * - aaas      Science 杂志
 * - ft        Financial Times（财经报告）
 * - economist 经济学人（印刷优化，灰度下也可分辨）
 * - tableau10 咨询/BI 报告最通用
 * - office    Office/Excel 默认分类色
 *
 * 使用约定：同一张图最多 4~5 个系列；柱状/条形用实色；
 * 上下限这类「同一指标的两个值」用同色系深浅两档，而不是两个不同色。
 */

export const CHART_FONT = "'HarmonyOS Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif"

const PALETTES = {
  npg: {
    label: 'Nature NPG',
    light: ['#3C5488', '#E64B35', '#4DBBD5', '#00A087', '#F39B7F', '#8491B4', '#91D1C2', '#DC0000', '#7E6148', '#B09C85'],
    dark: ['#8FA9D8', '#FF8A73', '#7FD4E8', '#3FC3AC', '#F6B79B', '#AAB5CE', '#A9E0D4', '#FF6B6B', '#A08467', '#C9B7A3'],
  },
  lancet: {
    label: 'Lancet',
    light: ['#00468B', '#ED0000', '#42B540', '#0099B4', '#925E9F', '#FDAF61', '#AD002A', '#ADB6B6', '#1B1919'],
    dark: ['#6E9BD6', '#FF6B6B', '#6FD07B', '#4FC8DE', '#C79AD1', '#FFC98A', '#E0566F', '#C6CCCC', '#8E9096'],
  },
  nejm: {
    label: 'NEJM',
    light: ['#BC3C29', '#0072B5', '#E18727', '#20854E', '#7876B1', '#6F99AD', '#FFDC91', '#EE4C97'],
    dark: ['#E8755F', '#4FA3DC', '#F2A85C', '#4FA96E', '#A8A6DC', '#9CC0D3', '#FFE9A8', '#F583B4'],
  },
  aaas: {
    label: 'Science (AAAS)',
    light: ['#3B4992', '#EE0000', '#008B45', '#631879', '#008280', '#BB0021', '#5F5590', '#A20056', '#808080'],
    dark: ['#7C88C4', '#FF6B6B', '#3FC68A', '#B067C0', '#3FC3BE', '#E5566F', '#9B8EC0', '#DB4C90', '#A8A8A8'],
  },
  ft: {
    label: 'Financial Times',
    light: ['#0F5499', '#990F3D', '#0D5C63', '#593380', '#FF7F41', '#8DA400', '#747676', '#B3A0C8'],
    dark: ['#5C9BD6', '#D96B8C', '#3F96A0', '#9B7AC4', '#FFA270', '#B8CC52', '#A5A8A8', '#C9BDDD'],
  },
  economist: {
    label: 'The Economist',
    light: ['#0C797D', '#D65108', '#7A0177', '#0072B5', '#006837', '#75726C', '#E68AC8', '#86BCB6'],
    dark: ['#3FB3B8', '#F08B4F', '#C259AF', '#4FA3DC', '#3FA36A', '#A8A69E', '#F0B4DD', '#A9D8D4'],
  },
  tableau10: {
    label: 'Tableau 10',
    light: ['#4E79A7', '#F28E2B', '#E15759', '#76B7B2', '#59A14F', '#EDC948', '#B07AA1', '#FF9DA7', '#9C755F', '#BAB0AC'],
    dark: ['#7FA8D1', '#F5AD63', '#EC8A8C', '#9BD1CC', '#84BF7C', '#F2DA7B', '#C79EB6', '#FFBCC3', '#C09C87', '#D4CFCB'],
  },
  office: {
    label: 'Office',
    light: ['#4472C4', '#ED7D31', '#A5A5A5', '#FFC000', '#5B9BD5', '#70AD47', '#264478', '#9E480E', '#636363', '#997300'],
    dark: ['#7BA0E0', '#F2A567', '#BEBEBE', '#FFD24D', '#87BCE3', '#98C479', '#5D74A8', '#C27B4B', '#909090', '#C79B33'],
  },
}

export const PALETTE_LIST = Object.entries(PALETTES).map(([key, value]) => ({ key, label: value.label }))

/** 当前生效的调色板：默认 npg，可在 localStorage.zz-palette 里换成别的 */
const STORAGE_KEY = 'zz-palette'

export function getPaletteKey() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    return saved && PALETTES[saved] ? saved : 'npg'
  } catch {
    return 'npg'
  }
}

function currentKey() {
  return getPaletteKey()
}

export function setPalette(key) {
  if (!PALETTES[key]) return
  try {
    localStorage.setItem(STORAGE_KEY, key)
  } catch {
    // 隐私模式下写不进去，仅本次生效
  }
}

const LIGHT = {
  colors: [],
  text: '#6f6f6f',
  textDim: '#8d8d8d',
  panel: '#ffffff',
  line: 'rgba(22, 22, 22, 0.16)',
  axis: {
    axisLine: { lineStyle: { color: 'rgba(22, 22, 22, 0.16)' } },
    axisTick: { show: false },
    axisLabel: { color: '#6f6f6f', fontSize: 11, fontFamily: CHART_FONT },
    splitLine: { lineStyle: { color: '#ebebeb', type: 'dashed' } },
  },
  tooltip: {
    backgroundColor: '#ffffff',
    borderColor: '#e0e0e0',
    borderWidth: 1,
    padding: [10, 14],
    textStyle: { color: '#161616', fontSize: 12, fontFamily: CHART_FONT },
    extraCssText: 'box-shadow: 0 16px 40px -20px rgba(22,22,22,.35); border-radius: 8px;',
  },
}

const DARK = {
  colors: [],
  text: '#a8a8a8',
  textDim: '#8d8d8d',
  panel: '#262626',
  line: 'rgba(255, 255, 255, 0.18)',
  axis: {
    axisLine: { lineStyle: { color: 'rgba(255, 255, 255, 0.18)' } },
    axisTick: { show: false },
    axisLabel: { color: '#a8a8a8', fontSize: 11, fontFamily: CHART_FONT },
    splitLine: { lineStyle: { color: '#393939', type: 'dashed' } },
  },
  tooltip: {
    backgroundColor: '#393939',
    borderColor: 'rgba(255, 255, 255, 0.16)',
    borderWidth: 1,
    padding: [10, 14],
    textStyle: { color: '#f4f4f4', fontSize: 12, fontFamily: CHART_FONT },
    extraCssText: 'box-shadow: 0 24px 60px -32px #000; border-radius: 8px;',
  },
}

export function isDarkTheme() {
  return typeof document !== 'undefined' && document.documentElement.classList.contains('dark')
}

export function chartTheme() {
  const key = currentKey()
  const set = PALETTES[key]
  const base = isDarkTheme() ? DARK : LIGHT
  return {
    ...base,
    paletteKey: key,
    paletteLabel: set.label,
    colors: isDarkTheme() ? set.dark : set.light,
  }
}

/** 报告式实色柱：渐变在截图/打印时会掉色 */
export function barGradient(color, vertical = false) {
  return color
}

export function hexToRgba(hex, alpha = 1) {
  const value = String(hex).replace('#', '')
  const full = value.length === 3 ? value.split('').map((c) => c + c).join('') : value
  const r = parseInt(full.slice(0, 2), 16)
  const g = parseInt(full.slice(2, 4), 16)
  const b = parseInt(full.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

export function initChart(el) {
  return echarts.init(el)
}

export default echarts
