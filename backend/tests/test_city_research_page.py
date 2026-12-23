# -*- coding: utf-8 -*-
"""城市择居页守卫（第 60 轮，gap-list #94）。"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _src() -> str:
    return (FRONTEND / "views" / "CityResearch.vue").read_text(encoding="utf-8")


def test_city_research_fetch_401_clears_auth_and_redirects():
    """A3/G2（#94）：本页全走裸 fetch，401 必须清登录态并回登录页，不能只飘一句文案。"""
    src = _src()
    assert "import { clearAuth, getToken } from '../utils/auth.js'" in src, "未引入 clearAuth"

    helper = src.split("async function assertOk(resp, action)")[1].split("function failText")[0]
    assert "if (resp.status === 401)" in helper
    assert "clearAuth()" in helper
    assert "window.location.href = '/login'" in helper
    assert "resp.status === 429" in helper and "await resp.json()" in helper
    assert "httpErrorText(resp, action, data)" in helper
    assert "err.translated = true" in helper

    # 所有业务调用点都走统一校验且必须 await（async 校验漏 await 会继续读错误响应体）
    assert src.count("assertOk(resp") - 1 == src.count("await assertOk(resp"), (
        "存在未 await 的 assertOk 调用点"
    )
    assert src.count("await assertOk(resp") >= 10, (
        "测算/研究/订阅/停止/导出/改名/删除/历史/报告/最新报告都应交统一校验"
    )

    sub_body = src.split("async function subscribeTask")[1][:900]
    assert "assertOk(resp, '读取进度')" in sub_body, "SSE 订阅绕过统一校验"

    for marker, label in (
        ("async function fetchStatus", "状态轮询"),
        ("async function loadHealth", "健康检查"),
    ):
        body = src.split(marker)[1][:900]
        assert "401" in body and "clearAuth()" in body and "window.location.href = '/login'" in body, (
            f"{label} 路径未处理 401"
        )

    latest = src.split("async function loadLatestReport")[1][:400]
    assert "assertOk(resp, '加载报告')" in latest, "载入最新报告绕过统一校验（401 不跳登录）"


def test_city_research_write_actions_have_inflight_guards():
    """A1/A2/C1（#95）：改名/导出/删除/停止在确认前占位，按钮 loading/禁用，连点不叠框。"""
    src = _src()
    tpl = src.split("</script>")[0]

    for line in (
        "const renamingId = ref(null)",
        "const removingId = ref(null)",
        "const exportingId = ref(null)",
        "const stopping = ref(false)",
        "const historyBusy = computed(() => Boolean(renamingId.value || removingId.value || exportingId.value))",
    ):
        assert line in src, f"缺少 {line}"

    export_fn = src.split("async function exportReport")[1].split("async function renameReport")[0]
    assert "if (!id || exportingId.value) return" in export_fn
    assert export_fn.index("exportingId.value = id") < export_fn.index("fetch(")
    assert "exportingId.value = null" in export_fn

    rename_fn = src.split("async function renameReport")[1].split("async function removeReport")[0]
    assert "if (renamingId.value) return" in rename_fn
    assert rename_fn.index("renamingId.value = item.id") < rename_fn.index("ElMessageBox.prompt"), (
        "改名未在提示框弹出前占位"
    )
    assert "renamingId.value = null" in rename_fn

    remove_fn = src.split("async function removeReport")[1].split("async function loadLatestReport")[0]
    assert "if (removingId.value) return" in remove_fn
    assert remove_fn.index("removingId.value = item.id") < remove_fn.index("ElMessageBox.confirm"), (
        "删除未在确认框弹出前占位"
    )
    assert "removingId.value = null" in remove_fn

    stop_fn = src.split("async function stopTask")[1].split("function assertOk")[0]
    assert "if (!taskIdRef || stopping.value) return" in stop_fn
    assert stop_fn.index("stopping.value = true") < stop_fn.index("fetch(")
    assert "stopping.value = false" in stop_fn

    open_fn = src.split("async function openHistory")[1].split("async function loadReport")[0]
    assert "if (loadingHistory.value) return" in open_fn

    assert ':loading="renamingId === row.id"' in tpl
    assert ':loading="exportingId === row.id"' in tpl
    assert ':loading="removingId === row.id"' in tpl
    assert ':disabled="historyBusy"' in tpl
    assert ':loading="stopping"' in tpl and ':disabled="stopping"' in tpl
    assert ':loading="loadingHistory" @click="openHistory"' in tpl


def test_city_research_sse_flushes_tail_frame_on_stream_end():
    """F4（#96）：SSE 结束时 flush 解码器并处理没有尾部分隔符的最后一帧。"""
    src = _src()
    sub = src.split("async function subscribeTask")[1].split("async function fetchStatus")[0]

    assert "const consumeFrame = (frame) => {" in sub, "帧解析未抽出，尾帧无法复用同一处理"
    assert "for (const frame of frames) consumeFrame(frame)" in sub
    assert "buffer += decoder.decode(value, { stream: true })" in sub
    assert "buffer = frames.pop() || ''" in sub
    assert "buffer += decoder.decode()" in sub, "流结束未 flush 解码器残留多字节"
    assert "if (buffer.trim()) consumeFrame(buffer)" in sub, "末尾无空行帧未处理"
    assert sub.index("for (;;)") < sub.index("buffer += decoder.decode()"), (
        "flush 必须发生在读取循环结束之后"
    )
    assert sub.index("buffer += decoder.decode()") < sub.index("consumeFrame(buffer)"), (
        "必须先 flush 再解析尾帧"
    )
    assert "console.warn('[city-research] 事件解析失败'" in sub


def test_city_research_429_handoff_resets_running_when_no_task():
    """C1/B3（#97）：POST /research 的 429 不都是「已有任务」，无可接任务时必须复位。"""
    src = _src()
    start_fn = src.split("async function start()")[1].split("function abortStream()")[0]

    assert "if (resp.status === 429)" in start_fn
    assert "data = await resp.json()" in start_fn
    assert "data?.message || '已有一个研究任务在进行中'" in start_fn
    assert "details.window_seconds" in start_fn
    assert "await assertOk(resp, '研究')" in start_fn

    handoff = start_fn.split("if (e.handoff)")[1].split("error.value = failText")[0]
    assert "const attached = await recoverRunning(true)" in handoff
    assert "if (!attached)" in handoff
    assert "running.value = false" in handoff
    assert "syncing.value = false" in handoff
    assert "stopElapsed()" in handoff
    assert "error.value = `研究未启动：${e.message}`" in handoff
    assert handoff.index("if (!attached)") < handoff.index("running.value = false"), (
        "无任务可接时必须复位 running，不能停在「研究进行中…」"
    )


def test_city_research_errors_readable_for_429_and_network():
    """A3/F1（#99）：裸 fetch 的 429 带限流窗宽，网络失败不甩英文，文案不叠两层动作前缀。"""
    src = _src()
    fn = src.split("function httpErrorText(resp, action = '操作', data = null)")[1].split("async function assertOk")[0]
    assert "s === 429" in fn
    assert "details.window_seconds" in fn
    assert "上限 ${details.limit} 次 / ${details.window_seconds} 秒" in fn

    assert "function failText(e, action = '操作')" in src
    fail = src.split("function failText(e, action = '操作')")[1].split("async function exportReport")[0]
    assert "if (e?.translated) return e.message" in fail
    assert "请检查网络后重试" in fail

    helper = src.split("async function assertOk(resp, action)")[1].split("function failText")[0]
    assert "await resp.json()" in helper and "err.translated = true" in helper

    for bad in ("导出失败：${e.message}", "改名失败：${e.message}", "删除失败：${e.message}", "载入失败：${e.message}"):
        assert bad not in src, f"仍会与 assertOk 前缀叠加：{bad}"
    for call in (
        "failText(e, '导出报告')",
        "failText(e, '改名')",
        "failText(e, '删除记录')",
        "failText(e, '载入报告')",
        "failText(e, '测算')",
    ):
        assert call in src, f"错误出口未统一走 failText：{call}"


def test_city_research_export_html_uses_local_date():
    """F3/G1（#98）：导出文件名日期取本地时区，东八区 00:00–08:00 不能取成前一天。"""
    src = _src()
    assert "toISOString" not in src, "仍取 UTC 日期"
    helper = src.split("function localDateString(date = new Date())")[1].split("function exportHtml()")[0]
    assert "getFullYear()" in helper and "getMonth() + 1" in helper and "getDate()" in helper
    export = src.split("function exportHtml()")[1].split("function printReport()")[0]
    assert "const day = localDateString()" in export
    assert "择居报告_${pair || '城市对比'}_${day}.html" in export


def test_city_research_summary_chart_follows_theme_and_palette():
    """F3/G1（#101）：摘要图用 chartTheme 取色/文字/tooltip，并在切主题/色板后重绘。"""
    src = _src()
    assert "import { chartTheme, initChart } from '../utils/chart.js'" in src
    assert "import { useTheme } from '../composables/useTheme.js'" in src
    assert "import { useChartPalette } from '../composables/useChartPalette.js'" in src
    assert "const { theme } = useTheme()" in src
    assert "const { palette } = useChartPalette()" in src
    assert "themeColor" not in src, "仍在渲染时读一次 CSS 变量，切主题不会重绘"

    fn = src.split("function renderSummaryChart()")[1].split("watch(summary")[0]
    assert "const t = chartTheme()" in fn
    assert "summaryChart = summaryChart || initChart(el)" in fn
    assert "color: t.colors" in fn
    assert "...t.tooltip" in fn
    assert "textStyle: { color: t.text, fontSize: 11 }" in fn
    assert "...t.axis" in fn
    assert "t.colors[i % t.colors.length]" in fn

    for marker in ("watch(theme", "watch(palette"):
        idx = src.index(marker)
        body = src[idx:idx + 180]
        assert "await nextTick()" in body and "renderSummaryChart()" in body, (
            f"{marker} 后未重绘摘要图"
        )


def test_city_research_report_load_sequence_and_silent_error():
    """A1/B3（#129）：连点历史行旧响应不覆盖新报告；静默载入失败不再叠错误提示。"""
    src = _src()
    assert "let reportSeq = 0" in src
    fn = src.split("async function loadReport(id, silent = false)")[1].split("async function loadHealth")[0]
    assert "const seq = ++reportSeq" in fn
    assert fn.index("const seq = ++reportSeq") < fn.index("await fetch("), "序号未在请求前领取"
    guard = "if (seq !== reportSeq || disposed) return"
    assert guard in fn, "过期响应仍会写入状态"
    assert fn.index(guard) < fn.index("reset()"), "过期响应在校验前就写入状态"
    catch = fn.split("} catch (e) {")[1]
    assert "if (seq !== reportSeq) return" in catch, "失败分支未丢弃过期请求"
    assert "if (!silent) ElMessage.error(failText(e, '载入报告'))" in catch, "静默路径仍弹错误提示"


def test_city_research_polling_discards_stale_generation():
    """C1/A1（#130）：停止/重启轮询后，在途旧 tick 不得改状态、续命定时器或弹完成提示。"""
    src = _src()
    assert "let statusPollSeq = 0" in src
    stop = src.split("function stopStatusPolling")[1].split("const STATUS_POLL_MS")[0]
    assert "statusPollSeq += 1" in stop, "停止轮询未作废在途 tick"
    assert "clearTimeout(statusTimer)" in stop
    poll = src.split("function startStatusPolling")[1].split("async function fetchStatus")[0]
    assert "const seq = statusPollSeq" in poll
    tick = poll.split("const tick = async () => {")[1].split("if (!cur)")[0]
    assert tick.count("if (disposed || seq !== statusPollSeq) return") >= 2, (
        "fetchStatus 前后都必须校验轮询代际"
    )
    # 续命与状态改写必须在 fetchStatus 返回后的代际校验之后
    assert poll.index("const cur = await fetchStatus()") < poll.index("if (!cur)") < poll.index("applyProgress(cur)")
    assert poll.index("statusTimer = setTimeout(tick, delay)", poll.index("if (!cur)")) > poll.index("if (!cur)")
