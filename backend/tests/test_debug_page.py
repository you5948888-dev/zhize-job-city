# -*- coding: utf-8 -*-
"""调试面板守卫（第 52 轮，gap-list #74）。

#74：`loadLogs` 失败把 `logs` 清空后界面显示「暂无日志」；`loadAlertSummary` 失败把
     `alertInfo.count` 置 0，告警条直接消失，等于把「加载失败」伪装成「没有告警」；
     清理日志后只刷新列表、不刷新告警概览，顶部条数量会停在旧值。
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _debug_src() -> str:
    return (FRONTEND / "views" / "Debug.vue").read_text(encoding="utf-8")


def test_debug_log_and_alert_failures_visible_and_refresh_together():
    """A3/B3/F2（gap-list #74）：日志/告警失败要有页面提示与重试，清理后两者一起刷新。"""
    src = _debug_src()
    tpl = src.split("<script setup>")[0]

    assert "const logsError = ref('')" in src and "const alertError = ref('')" in src
    assert "function errorText" in src and "ECONNABORTED" in src

    logs_fn = src.split("async function loadLogs()")[1].split("async function loadAlertSummary()")[0]
    assert "api.get('/logs', { params, silent: true })" in logs_fn
    assert "logsError.value = ''" in logs_fn
    assert "日志加载失败：" in logs_fn and "logsError.value =" in logs_fn

    alert_fn = src.split("async function loadAlertSummary()")[1].split("async function refreshLogs()")[0]
    assert "silent: true" in alert_fn
    assert "alertError.value = ''" in alert_fn
    assert "告警概览加载失败" in alert_fn, "告警概览失败不能伪装成 0 条告警"
    assert "alertInfo.value = { count: 0, hours: 24 }" in alert_fn

    refresh_fn = src.split("async function refreshLogs()")[1].split("/** 一键切到")[0]
    assert "Promise.all([loadLogs(), loadAlertSummary()])" in refresh_fn
    assert '@click="refreshLogs"' in tpl, "刷新按钮未同时刷新告警概览"
    clear_fn = src.split("async function clearLogs(days)")[1].split("function statusType")[0]
    assert "await refreshLogs()" in clear_fn, "清理日志后告警条仍显示旧数量"

    assert 'v-if="alertError"' in tpl and 'v-if="logsError"' in tpl
    assert '@click="loadLogs">重试' in tpl
    assert "{{ logsError ? '日志加载失败，请点上方重试' : '暂无日志' }}" in tpl


def test_debug_actions_guard_and_task_rag_failures_explicit():
    """A1/A3/B3/F2（gap-list #75）：写操作防重，任务/向量库失败不冒充空/0 条。"""
    src = _debug_src()
    tpl = src.split("<script setup>")[0]

    clear_fn = src.split("async function clearLogs(days)")[1].split("function statusType")[0]
    head = clear_fn.split("const tip")[0]
    assert "if (clearingLogs.value) return" in head, "清理日志确认前未防重入，可弹多个确认框"
    assert "silent: true" in clear_fn and "清理日志失败" in clear_fn, "清理失败未给出可读原因"

    load_tasks_fn = src.split("async function loadTasks()")[1].split("async function clearLogs")[0]
    assert "tasksLoading" in load_tasks_fn and "tasksError" in load_tasks_fn
    assert "api.get('/jobs/crawl/tasks', { silent: true })" in load_tasks_fn
    assert "tasksError.value = ''" in load_tasks_fn
    assert "采集任务加载失败：" in load_tasks_fn
    assert "tasks.value = []" in load_tasks_fn, "任务加载失败未清空旧列表"

    assert 'v-loading="tasksLoading"' in tpl
    assert '<template #empty>' in tpl and "tasksError" in tpl
    assert '@click="loadTasks">重试' in tpl
    assert "暂无采集任务" in tpl

    check_rag_fn = src.split("async function checkRag()")[1].split("async function syncRag()")[0]
    assert "ragError" in check_rag_fn
    assert "api.get('/chat/rag/stats', { silent: true })" in check_rag_fn
    assert "ragError.value = ''" in check_rag_fn
    assert "ragStatus.value = null" in check_rag_fn, "检测失败不能置 {count:0} 冒充空库"
    assert "向量库状态检测失败：" in check_rag_fn
    assert "ragStatus = ref(null)" in src

    assert 'v-if="ragError"' in tpl
    assert "检测失败" in tpl
    assert '@click="checkRag">重试' in tpl

    sync_rag_fn = src.split("async function syncRag()")[1].split("async function loadTasks()")[0]
    assert "silent: true" in sync_rag_fn and "向量库同步失败：" in sync_rag_fn


def test_debug_health_failure_is_readable_and_retryable():
    """A3/B3/F1（#105）：健康检查失败要显示中文状态、原因与就地重试，不显示裸英文 error。"""
    src = _debug_src()
    tpl = src.split("<script setup>")[0]

    assert "const healthError = ref('')" in src
    assert "const healthLabel = computed" in src
    assert "const healthTagType = computed" in src
    fn = src.split("async function checkHealth()")[1].split("async function checkRag()")[0]
    assert "if (!resp.ok) throw new Error(`服务返回 ${resp.status}`)" in fn
    assert "e?.name === 'TypeError'" in fn
    assert "请检查网络连接后重试" in fn
    assert "健康检查失败：" in fn
    assert "healthError.value = ''" in fn
    assert "health.value = { status: 'error' }" not in src, "失败仍只写英文 error 状态"

    assert "{{ healthLabel }}" in tpl and ':type="healthTagType"' in tpl
    assert 'v-if="healthError"' in tpl
    assert '@click="checkHealth">重试' in tpl


def test_debug_log_and_alert_loads_discard_stale_responses():
    """C1/C2（gap-list #119）：分页/筛选/刷新并发时，旧日志与旧告警概览响应不得覆盖新结果。"""
    src = _debug_src()
    assert "let logsSeq = 0" in src and "let alertSeq = 0" in src

    logs_fn = src.split("async function loadLogs()")[1].split("async function loadAlertSummary()")[0]
    assert "const seq = ++logsSeq" in logs_fn
    assert logs_fn.index("const seq = ++logsSeq") < logs_fn.index("await api.get('/logs'")
    assert logs_fn.count("if (seq !== logsSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert logs_fn.index("if (seq !== logsSeq) return") < logs_fn.index("logs.value = data.items")
    assert logs_fn.index("if (seq !== logsSeq) return", logs_fn.index("} catch")) < logs_fn.index(
        "logs.value = []"
    ), "过期失败不得清空新查询的列表"
    assert "if (seq === logsSeq) loadingLogs.value = false" in logs_fn, (
        "旧请求的 finally 会提前结束新请求的加载态"
    )

    alert_fn = src.split("async function loadAlertSummary()")[1].split("async function refreshLogs()")[0]
    assert "const seq = ++alertSeq" in alert_fn
    assert alert_fn.count("if (seq !== alertSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert alert_fn.index("if (seq !== alertSeq) return") < alert_fn.index(
        "alertInfo.value = { count: data.count"
    )
    assert alert_fn.index("if (seq !== alertSeq) return", alert_fn.index("} catch")) < alert_fn.index(
        "alertInfo.value = { count: 0"
    ), "过期失败不得把新告警概览清零"


def test_debug_sync_failure_keeps_rag_status_and_single_feedback():
    """F1/A3（gap-list #122）：同步失败不得把向量库状态标签误标为「检测失败」，也不在三处重复提示。"""
    src = _debug_src()
    tpl = src.split("<script setup>")[0]

    assert "const syncError = ref('')" in src
    sync_fn = src.split("async function syncRag()")[1].split("async function loadTasks()")[0]
    assert sync_fn.index("if (syncingRag.value) return") < sync_fn.index("syncingRag.value = true")
    assert "syncError.value = ''" in sync_fn
    assert "syncError.value = `向量库同步失败：${errorText(e)}`" in sync_fn
    assert "ragError.value =" not in sync_fn, "同步失败改 ragError 会把向量库状态标签误标成检测失败"
    assert "ElMessage.error" not in sync_fn, "同一失败同时弹 toast 与行内错误"
    assert "ElMessage.success(data.message)" in sync_fn and "await checkRag()" in sync_fn

    assert 'v-if="syncError"' in tpl
    sync_block = tpl.split('v-if="syncError"')[1][:300]
    assert "{{ syncError }}" in sync_block
    assert '@click="syncRag">重试同步' in sync_block


def test_debug_operation_type_filter_matches_actual_logged_types():
    """gap-list #153：筛选下拉必须列出后端真实落库的 operation_type，不能留永不命中的 crawl。"""
    import re

    from services.log_service import _module_of

    src = _debug_src()
    block = src.split("const operationTypes = [")[1].split("]")[0]
    options = set(re.findall(r"'([a-z_]+)'", block))
    expected = {
        "login", "logout", "register",
        "user_role", "user_reset_password", "user_delete",
        "chat", "create_conv", "delete_conv", "rag_sync",
        "upload_file", "upload_image",
        "job_list", "crawl_start", "crawl_cancel",
        "system_other", "log_query", "alert",
    }
    assert options == expected
    assert "crawl" not in options, "库内没有名为 crawl 的 operation_type，选了永远 0 条"
    assert _module_of("log_query") == "log"
