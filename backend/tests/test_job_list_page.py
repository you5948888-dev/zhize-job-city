# -*- coding: utf-8 -*-
"""岗位浏览页守卫（第 59 轮，gap-list #90/#91/#92）。"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _src() -> str:
    return (FRONTEND / "views" / "JobList.vue").read_text(encoding="utf-8")


def test_joblist_export_401_and_error_reason_and_guard():
    """#90：导出不能裸 fetch 绕过会话失效/错误口径，且连点不重复下载。"""
    src = _src()
    tpl = src.split("</script>")[0]
    export_fn = src.split("async function exportData(format)")[1].split("function jobTypeTag")[0]

    assert "import { clearAuth, getToken, isAdmin as checkIsAdmin } from '../utils/auth.js'" in src, (
        "未从 utils/auth.js 引入 clearAuth"
    )
    assert "if (exporting.value) return" in export_fn, "导出无重入守卫"
    assert "exporting.value = format" in export_fn
    assert "exporting.value = ''" in export_fn, "导出完成后未复位 exporting"
    assert "resp.status === 401" in export_fn, "导出 401 未单独处理"
    assert "clearAuth()" in export_fn and "window.location.href = '/login'" in export_fn
    assert export_fn.index("resp.status === 401") < export_fn.index("ElMessage.error("), (
        "401 分支必须先于普通错误提示"
    )
    assert "typeof data?.detail === 'string'" in src, "错误文案未兼容 FastAPI 字符串 detail"
    assert "errorText({ response: { status: resp.status, data: errData } }, '导出失败')" in export_fn
    assert "ElMessage.error(`导出失败：${errorText(e)}`)" in export_fn, "catch 仍丢弃失败原因"
    assert "ElMessage.error('导出失败')" not in export_fn

    assert ":loading=\"exporting === 'csv'\"" in tpl
    assert ":loading=\"exporting === 'excel'\"" in tpl
    assert ':disabled="!!exporting"' in tpl


def test_joblist_search_failure_is_visible_and_retryable():
    """#91：搜索失败不能只 console.error 让旧结果冒充成功。"""
    src = _src()
    tpl = src.split("</script>")[0]
    search_fn = src.split("async function searchJobs()")[1].split("/** 筛选条件写回 URL")[0]

    assert "const searchError = ref('')" in src
    assert "api.post('/jobs/search', buildParams(), { silent: true })" in search_fn
    assert "searchError.value = `岗位搜索失败：${errorText(e)}`" in search_fn
    assert "console.error('搜索失败:'" not in search_fn, "搜索失败仍只记控制台"
    assert "function errorText(error, fallback" in src
    assert "details.window_seconds" in src, "429 未附等待窗宽"

    assert 'v-if="searchError"' in tpl
    assert 'class="search-error-bar"' in tpl
    assert ":description=\"searchError || '没有符合条件的岗位'\"" in tpl, (
        "空态仍把搜索失败显示成「没有符合条件的岗位」"
    )
    assert "重试搜索" in tpl
    assert "下方仍为上一次成功加载的结果" in tpl


def test_job_options_failure_is_visible_with_inline_retry():
    """#93：筛选选项失败不再双弹（请求 silent），页面给出原因与就地重试。"""
    src = _src()
    tpl = src.split("</script>")[0]
    composable = (FRONTEND / "composables" / "useJobOptions.js").read_text(encoding="utf-8")

    assert ".get('/jobs/filter-options', { silent: true })" in composable, (
        "useJobOptions 仍非 silent：失败时全局 toast 与页面提示双弹"
    )
    assert "function optionErrorText(error)" in composable
    assert "typeof data?.detail === 'string'" in composable, "未兼容 FastAPI 字符串 detail"
    assert "details.window_seconds" in composable, "429 未附等待窗宽"
    assert "ECONNABORTED" in composable, "超时未给专门文案"
    assert "e?.message || '筛选选项加载失败'" not in composable, (
        "仍把 axios 的英文 message（如 Network Error）直接当错误原因"
    )

    hint = tpl.split('class="filter-hint"')[1].split("</div>")[0]
    assert "筛选项同步失败：" in hint and "hint-error" in hint
    assert "重试同步筛选项" in hint, "筛选提示旁缺少就地重试入口"
    assert '@click="reloadOptions"' in hint
    assert ':loading="options.state.loading"' in hint


def test_joblist_write_actions_have_inflight_guards():
    """#92：删除/批量删除/清理确认前占位、按钮 loading，连点不叠多个确认框。"""
    src = _src()
    tpl = src.split("</script>")[0]

    assert "const deletingJobId = ref(null)" in src
    assert "const batchDeleting = ref(false)" in src
    assert "const cleanupDeleting = ref(false)" in src

    delete_fn = src.split("async function deleteJob(row)")[1].split("async function batchDelete()")[0]
    assert "if (deletingJobId.value) return" in delete_fn
    assert delete_fn.index("deletingJobId.value = row.id") < delete_fn.index("ElMessageBox.confirm"), (
        "删除未在确认框弹出前占位"
    )
    assert "{ silent: true }" in delete_fn
    assert "删除失败：" in delete_fn and "errorText(e)" in delete_fn
    assert "deletingJobId.value = null" in delete_fn

    batch_fn = src.split("async function batchDelete()")[1].split("</script>")[0]
    assert "if (batchDeleting.value) return" in batch_fn
    assert batch_fn.index("batchDeleting.value = true") < batch_fn.index("ElMessageBox.confirm")
    assert "silent: true" in batch_fn
    assert "批量删除失败：" in batch_fn
    assert "batchDeleting.value = false" in batch_fn

    cleanup_fn = src.split("async function confirmCleanup()")[1].split("async function deleteJob")[0]
    assert "if (cleanupDeleting.value) return" in cleanup_fn
    assert cleanup_fn.index("cleanupDeleting.value = true") < cleanup_fn.index("ElMessageBox.confirm"), (
        "清理未在确认框弹出前占位"
    )
    assert "silent: true" in cleanup_fn
    assert "清理失败：" in cleanup_fn
    assert "cleanupDeleting.value = false" in cleanup_fn

    preview_fn = src.split("async function previewCleanup()")[1].split("async function confirmCleanup()")[0]
    assert "if (cleanup.loading) return" in preview_fn

    assert ':loading="deletingJobId === row.id"' in tpl
    assert ':disabled="!!deletingJobId"' in tpl
    assert ':loading="batchDeleting"' in tpl
    assert ':loading="cleanupDeleting"' in tpl


def test_job_list_highlight_is_silent_and_discards_stale():
    """A3/C1（gap-list #114）：「查看详情」跳转的高亮岗位加载失败不弹 toast，过期响应不覆盖当前定位。"""
    src = _src()

    assert "let highlightSeq = 0" in src
    hl = src.split("async function loadHighlight(id)")[1].split("function clearHighlight()")[0]
    assert "api.get(`/jobs/${id}`, { silent: true })" in hl, (
        "高亮岗位详情未 silent：岗位已删除时 catch 选择忽略，但全局拦截器仍会弹 toast"
    )
    assert "const seq = ++highlightSeq" in hl
    assert hl.count("if (seq !== highlightSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert hl.index("if (seq !== highlightSeq) return") < hl.index("highlightJob.value = job"), (
        "快速切换高亮岗位时旧响应会覆盖当前横幅"
    )

    clear_fn = src.split("function clearHighlight()")[1].split("async function reloadOptions")[0]
    assert "highlightSeq += 1" in clear_fn, "清空高亮未使在途请求失效"
    reset_fn = src.split("function resetFilters()")[1].split("function clearChip")[0]
    assert "highlightSeq += 1" in reset_fn, "重置筛选未使在途高亮请求失效"


def test_job_list_search_discards_stale_response():
    """C1/C2（gap-list #117）：连续改筛选/翻页时，旧搜索响应不得覆盖当前列表与加载态。"""
    src = _src()
    assert "let searchSeq = 0" in src
    fn = src.split("async function searchJobs()")[1].split("/** 筛选条件写回 URL")[0]
    assert "const seq = ++searchSeq" in fn
    assert fn.count("if (seq !== searchSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert fn.index("if (seq !== searchSeq) return") < fn.index("jobs.value = data.items"), (
        "旧搜索结果会覆盖当前筛选下的岗位列表"
    )
    assert fn.index("if (seq !== searchSeq) return") < fn.index("syncQuery()"), (
        "旧响应会在新筛选下触发 URL 回写"
    )
    assert "if (seq === searchSeq) loading.value = false" in fn, (
        "旧请求的 finally 会提前结束新搜索的加载态"
    )


def test_job_list_cleanup_preview_discards_stale_and_resets():
    """C1/A1（#131）：清理预览只认当前条件，切条件/重开弹窗后旧响应不得写回。"""
    src = _src()
    assert "let cleanupPreviewSeq = 0" in src

    open_fn = src.split("function openCleanup()")[1].split("function resetPreview()")[0]
    assert "cleanupPreviewSeq += 1" in open_fn, "重开弹窗未作废上一次在途预览"

    reset_fn = src.split("function resetPreview()")[1].split("/** 组装删除条件")[0]
    assert "cleanupPreviewSeq += 1" in reset_fn, "改清理条件未作废在途预览"
    assert "cleanup.preview = null" in reset_fn
    assert "cleanup.loading = false" in reset_fn, "作废旧预览后加载态必须复位，否则按钮卡在加载中"

    fn = src.split("async function previewCleanup()")[1].split("async function confirmCleanup()")[0]
    assert "const seq = ++cleanupPreviewSeq" in fn
    assert fn.count("if (seq !== cleanupPreviewSeq) return") >= 2, "成功与失败分支都要丢弃过期预览"
    assert fn.index("if (seq !== cleanupPreviewSeq) return") < fn.index("cleanup.preview = data"), (
        "旧条件的预览会写回，确认框文案与实际删除条件不一致"
    )
    assert "if (seq === cleanupPreviewSeq) cleanup.loading = false" in fn, (
        "过期预览的 finally 会提前复位新预览的加载态"
    )


def test_job_list_query_navigation_clears_absent_filters_and_highlight():
    """C1/C2（gap-list #136）：回到无参 /jobs 时，URL 中已不存在的筛选与高亮必须清空。"""
    src = _src()
    fn = src.split("function readQuery()")[1].split("async function loadHighlight")[0]
    assert "const next = typeof raw === 'string' ? raw : ''" in fn
    assert "filters[key] = next" in fn
    assert "typeof raw === 'string' && raw &&" not in fn, (
        "只写非空值会让旧筛选在 URL 无参后残留，地址栏与列表对不上"
    )
    assert "else if (highlightId.value != null)" in fn, "URL 无 highlight 时未清除高亮"
    hl_clear = fn.split("else if (highlightId.value != null)")[1]
    assert "highlightSeq += 1" in hl_clear, "清除高亮未作废在途详情请求"
    assert "highlightId.value = null" in hl_clear and "highlightJob.value = null" in hl_clear


def test_job_options_force_refresh_not_swallowed_by_inflight():
    """C1/A1（gap-list #138）：强制刷新必须发新请求，旧在途响应不得覆盖新候选。"""
    comp = (FRONTEND / "composables" / "useJobOptions.js").read_text(encoding="utf-8")
    assert "let requestSeq = 0" in comp
    fn = comp.split("async function load(force = false)")[1].split("function cityChoices")[0]
    assert "if (inflight) return inflight" not in fn, "强制刷新仍被在途旧请求吞掉"
    assert "if (!force && inflight) return inflight" in fn
    assert "const seq = ++requestSeq" in fn
    assert fn.count("if (seq !== requestSeq) return state") == 2, "成功与失败分支都要丢弃过期响应"
    assert fn.index("if (seq !== requestSeq) return state") < fn.index("state.platforms = data.platforms")
    assert fn.index("if (seq !== requestSeq) return state") < fn.index("state.updatedAt = Date.now()"), (
        "旧响应会盖上新的 updatedAt，60 秒内不再重拉"
    )
    assert "if (seq !== requestSeq) return" in fn.split(".finally")[1], "过期请求 finally 会清掉新请求的加载态"
    assert "inflight = request" in fn
