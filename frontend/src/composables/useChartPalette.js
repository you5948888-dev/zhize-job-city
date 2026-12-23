/**
 * 图表调色板切换。
 *
 * 场景不同，图表要用的颜色体系不同：Nature 系论文、柳叶刀/NEJM 医学图、
 * FT/经济学人的财经报告、咨询 BI 的 Tableau。默认 NPG，选择写入 localStorage。
 *
 * 切调色板等于换 canvas 里的取色，所以图表页要监听它重绘一次。
 */
import { ref } from 'vue'
import { PALETTE_LIST, setPalette as persist, getPaletteKey } from '../utils/chart.js'

const palette = ref(getPaletteKey())

export function useChartPalette() {
  const list = PALETTE_LIST

  function set(key) {
    persist(key)
    palette.value = key
  }

  return { palette, list, set }
}
