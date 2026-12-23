/**
 * 招聘平台品牌色。
 *
 * 为什么不用统一的 Element 色板：用户在六个平台之间做对比，颜色是第一眼识别
 * 通道 —— 看到绿色就知道是 BOSS，橙色是猎聘。品牌色只用在「一个小圆点」上，
 * 文字仍是正文色，既能区分平台，又不会让表格变成调色盘。
 *
 * 色值取各平台 App / Logo 的主色（近似值，够识别即可，不用于品牌宣传）。
 */
export const PLATFORM_COLORS = {
  BOSS直聘: '#00a6a0',
  猎聘: '#ff6a00',
  牛客: '#2f7df6',
  实习僧: '#f0a80a',
  智联: '#1f5fd0',
  前程无忧: '#e24a3b',
}

const FALLBACK = '#7c8794'

export function platformColor(name) {
  return PLATFORM_COLORS[name] || FALLBACK
}

export function hexToRgba(hex, alpha = 1) {
  const value = String(hex).replace('#', '')
  const full = value.length === 3 ? value.split('').map((c) => c + c).join('') : value
  const r = parseInt(full.slice(0, 2), 16)
  const g = parseInt(full.slice(2, 4), 16)
  const b = parseInt(full.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

/** 给平台小标签用的内联样式：色点 + 极淡的同色底 */
export function platformChipStyle(name) {
  const color = platformColor(name)
  return {
    '--p-color': color,
    '--p-bg': hexToRgba(color, 0.1),
    '--p-ring': hexToRgba(color, 0.28),
  }
}
