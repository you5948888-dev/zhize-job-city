# -*- coding: utf-8 -*-
"""采集管理页守卫（第 54 轮，gap-list #76/#77/#78）。

#76：`loadTasks` catch 为空且请求非 silent，5 秒轮询失败会每轮弹一次 toast，
     首次/手动加载失败后 `el-empty` 仍显示「暂无采集任务」；
#77：创建/预热登录/取消/删除无在途防重与按钮 loading，确认框可连弹多个，
     请求非 silent 又被本地 catch 二次弹窗；
#78：初次 `options.load()` 失败只记 `state.error`，页面此前只在手动同步后才提示。
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _crawl_src() -> str:
    return (FRONTEND / "views" / "CrawlManager.vue").read_text(encoding="utf-8")


def test_crawl_task_load_failure_and_polling_do_not_masquerade_or_spam():
    """A3/B2/B3/F2（gap-list #76）：任务加载失败可见可重试，轮询失败不每 5 秒弹窗。"""
    src = _crawl_src()
    tpl = src.split("<script setup>")[0]

    assert "const tasksError = ref('')" in src
    assert "function errorText" in src and "ECONNABORTED" in src

    fn = src.split("async function loadTasks(isPolling = false)")[1].split("async function cancelTask")[0]
    assert "api.get('/jobs/crawl/tasks', { silent: true })" in fn, "轮询失败仍会经拦截器每 5 秒弹 toast"
    assert "tasks.value = Array.isArray(res) ? res : []" in fn
    assert "tasksError.value = ''" in fn
    assert "采集任务加载失败：" in fn and "errorText(e)" in fn
    assert "if (!isPolling) loadingTasks.value = true" in fn
    assert "if (!isPolling) loadingTasks.value = false" in fn
    assert "if (!isPolling && loadingTasks.value) return" in fn

    assert "setInterval(() => loadTasks(true), 5000)" in src, "轮询必须标 isPolling，避免触发手动 loading"
    assert '@click="loadTasks()"' in tpl, "刷新/重试不能把 MouseEvent 传成 isPolling"
    assert 'v-if="tasksError"' in tpl
    assert '@click="loadTasks()">重试加载' in tpl
    assert "采集任务加载失败，请点击上方重试" in tpl, "空态未区分加载失败与暂无任务"
    assert "tasksError ? '采集任务加载失败，请点击上方重试' : '暂无采集任务'" in tpl


def test_crawl_write_actions_guard_and_errors_not_double_toasted():
    """A1/A2/A3/C1/F1（gap-list #77）：写操作防重入、按钮在途状态、错误只提示一次。"""
    src = _crawl_src()
    tpl = src.split("<script setup>")[0]

    assert "const cancellingId = ref(null)" in src and "const deletingId = ref(null)" in src

    create_fn = src.split("async function createTask()")[1].split("async function preheatLogin()")[0]
    assert "if (creating.value) return" in create_fn
    assert "api.post('/jobs/crawl', form.value, { silent: true })" in create_fn
    assert "创建任务失败：${errorText(e)}" in create_fn

    preheat_fn = src.split("async function preheatLogin()")[1].split("async function loadTasks")[0]
    assert "if (logining.value) return" in preheat_fn
    assert preheat_fn.index("logining.value = true") < preheat_fn.index("ElMessageBox.confirm"), (
        "确认框弹出前未占位，连点会弹多个确认框"
    )
    assert "timeout: 130000, silent: true" in preheat_fn
    assert "登录超时，请重试" in preheat_fn
    assert "登录失败：${errorText(e)}" in preheat_fn

    cancel_fn = src.split("async function cancelTask(taskId)")[1].split("async function deleteTask")[0]
    assert "if (cancellingId.value || deletingId.value) return" in cancel_fn
    assert "cancellingId.value = taskId" in cancel_fn
    assert "silent: true" in cancel_fn
    assert "取消失败：${errorText(e)}" in cancel_fn
    assert "cancellingId.value = null" in cancel_fn

    delete_fn = src.split("async function deleteTask(row)")[1].split("function progressOf")[0]
    assert "if (deletingId.value || cancellingId.value) return" in delete_fn
    assert "deletingId.value = row.id" in delete_fn
    assert "silent: true" in delete_fn
    assert "删除失败：${errorText(e)}" in delete_fn
    assert "deletingId.value = null" in delete_fn

    test_fn = src.split("async function testConnection()")[1].split("async function createTask")[0]
    assert "if (testing.value) return" in test_fn
    assert "api.get('/jobs/crawl/tasks', { silent: true })" in test_fn
    assert "errorText(e)" in test_fn

    assert ':loading="cancellingId === row.id"' in tpl
    assert ':loading="deletingId === row.id"' in tpl
    assert ':disabled="!!cancellingId || !!deletingId"' in tpl


def test_crawl_options_initial_load_failure_visible():
    """A3/B3（gap-list #78）：初次候选加载失败要有页面提示与重试入口。"""
    src = _crawl_src()
    tpl = src.split("<script setup>")[0]

    assert 'v-if="options.state.error"' in tpl
    assert "采集候选加载失败：${options.state.error}" in tpl
    assert '@click="reloadOptions">重试同步候选' in tpl
    assert ".load-error" in src


def test_crawl_target_count_rejects_non_integer_before_request():
    """C3（gap-list #79）：非整数目标数量在入口拒绝，不落到后端 422。"""
    src = _crawl_src()
    fn = src.split("async function createTask()")[1].split("async function preheatLogin()")[0]
    assert "Number.isInteger(target)" in fn
    assert "目标数量需为整数" in fn
    assert "Number.isFinite(target)" in fn, "空输入/NaN 不能走成「需为整数」的误报文案"
    assert fn.index("Number.isInteger(target)") < fn.index("creating.value = true"), (
        "整数校验必须在发请求前"
    )
    assert "api.post('/jobs/crawl'" in fn


def test_crawl_polling_skips_overlap_and_discards_stale():
    """C1（gap-list #116）：5 秒轮询不能与在途请求重叠，旧快照不得覆盖任务状态。"""
    src = _crawl_src()
    assert "let tasksSeq = 0" in src and "let tasksInFlight = false" in src

    fn = src.split("async function loadTasks(isPolling = false)")[1].split("async function cancelTask")[0]
    assert "if (isPolling && tasksInFlight) return" in fn, "上一次请求未返回时轮询仍会并发发出"
    assert "tasksInFlight = true" in fn
    assert "const seq = ++tasksSeq" in fn
    assert fn.count("if (seq !== tasksSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert fn.index("if (seq !== tasksSeq) return") < fn.index("tasks.value = Array.isArray(res)"), (
        "旧轮询快照会写回更早的任务状态并重复触发完成提示"
    )
    assert "if (seq === tasksSeq) tasksInFlight = false" in fn, "过期请求的 finally 会清掉新请求的在途标记"
    assert fn.index("tasksInFlight = true") < fn.index("const seq = ++tasksSeq")


def test_crawl_polling_stops_writing_after_unmount():
    """C1/A1（#132）：离开采集页后，在途轮询返回不得写死组件状态或把完成提示弹到别的页面。"""
    src = _crawl_src()
    assert "let disposed = false" in src
    mounted = src.split("onMounted(() => {")[1].split("onUnmounted")[0]
    assert "disposed = false" in mounted, "重新挂载未开闸"
    unmounted = src.split("onUnmounted(() => {")[1].split("async function testConnection")[0]
    assert "disposed = true" in unmounted
    assert "clearInterval(refreshTimer)" in unmounted

    fn = src.split("async function loadTasks(isPolling = false)")[1].split("async function cancelTask")[0]
    assert fn.count("if (disposed) return") >= 2, "成功与失败分支都要在卸载后停止写状态"
    assert fn.index("if (disposed) return") < fn.index("tasks.value = Array.isArray(res)"), (
        "卸载后旧轮询仍会写任务列表并触发「采集完成」全局提示"
    )
