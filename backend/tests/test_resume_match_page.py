# -*- coding: utf-8 -*-
"""简历匹配页守卫（第 56 轮，gap-list #83/#84）。"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _src() -> str:
    return (FRONTEND / "views" / "ResumeMatch.vue").read_text(encoding="utf-8")


def test_resume_match_actions_guard_errors_and_refresh_history():
    src = _src()
    tpl = src.split("</script>")[0]
    assert "const deletingId = ref(null)" in src

    err_fn = src.split("function loadErrorText")[1].split("const goJobs")[0]
    assert "ECONNABORTED" in err_fn
    assert "details.window_seconds" in err_fn
    assert "typeof data?.detail === 'string'" in err_fn

    start_fn = src.split("const startMatch = async () =>")[1].split("const loadResumeList")[0]
    assert "if (matching.value) return" in start_fn
    assert "silent: true" in start_fn
    assert "await loadHistory()" in start_fn
    assert "loadErrorText(error" in start_fn

    list_fn = src.split("const loadResumeList = async () =>")[1].split("// 选择简历")[0]
    assert "silent: true" in list_fn
    assert "resumeListError.value = " in list_fn

    history_fn = src.split("async function loadHistory()")[1].split("const uploadUrl")[0]
    assert "silent: true" in history_fn
    assert "matchHistoryError.value = " in history_fn

    delete_fn = src.split("const deleteResume = async (row) =>")[1].split("// 获取分数类型")[0]
    assert "if (deletingId.value) return" in delete_fn
    assert "deletingId.value = row?.id ?? null" in delete_fn
    assert delete_fn.index("deletingId.value = row?.id ?? null") < delete_fn.index("ElMessageBox.confirm")
    assert "匹配记录也会一并删除" in delete_fn
    assert "silent: true" in delete_fn
    assert "await Promise.all([loadResumeList(), loadHistory()])" in delete_fn
    assert "deletingId.value = null" in delete_fn

    assert ':loading="deletingId === scope.row.id"' in tpl
    assert ':disabled="!!deletingId"' in tpl
    assert '@click="deleteResume(scope.row)"' in tpl


def test_resume_match_empty_results_has_action():
    src = _src()
    tpl = src.split("</script>")[0]
    assert "!matchResults.matches || matchResults.matches.length === 0" in tpl
    assert "<el-empty" in tpl
    assert '@click="goJobs"' in tpl
    assert "const goJobs" in src
    assert "router.push('/jobs')" in src
    assert "import { useRouter } from 'vue-router'" in src


def test_resume_match_upload_goes_through_api_for_401_handling():
    """A3/G2（gap-list #85）：上传改走 api.js，401 才会清登录态并跳登录。"""
    src = _src()
    tpl = src.split("</script>")[0]
    assert ':http-request="uploadResume"' in tpl, "上传仍走 el-upload 自带 XHR，401 绕过拦截器"

    fn = src.split("const uploadResume = async (options) =>")[1].split("// 上传前检查")[0]
    assert "formData.append('file', options.file)" in fn
    assert "api.post('/resume/upload', formData, { silent: true, timeout: 130000 })" in fn

    err_fn = src.split("const handleUploadError = (error) =>")[1].split("// 超出限制")[0]
    assert "uploading.value = false" in err_fn[:200]
    assert "error?.response?.data" in err_fn, "axios 错误未从 response.data 取原因"
    assert "data.message" in err_fn and "typeof data.detail === 'string'" in err_fn


def test_resume_match_cancels_inflight_on_resume_switch():
    """C1/C2（gap-list #106）：在途匹配在切换/更换/删除简历时要中止，旧结果不能串台。

    原实现匹配请求没有中止出口：点「开始匹配」后切到另一份简历（或删除当前简历），
    响应回来仍把上一份简历的匹配结果挂到当前页面下，与顶部的「简历信息」不是同一份。
    """
    src = _src()

    assert "let matchController = null" in src
    assert "const isCanceled = (error) =>" in src

    start_fn = src.split("const startMatch = async () =>")[1].split("// 中止在途匹配")[0]
    assert "const target = currentResume.value" in start_fn
    assert "new AbortController()" in start_fn
    assert "signal: controller.signal" in start_fn, "匹配请求未挂 abort signal"
    assert "if (isCanceled(error)) return" in start_fn, "主动中止会被当成失败弹错误"
    assert "if (currentResume.value?.id !== target.id) return" in start_fn, "缺少过期响应丢弃"
    assert start_fn.index("if (currentResume.value?.id !== target.id) return") < start_fn.index(
        "matchResults.value = response"
    ), "过期响应会覆盖当前匹配结果"
    assert "if (matchController === controller)" in start_fn
    assert "matching.value = false" in start_fn.split("finally")[1]

    cancel_fn = src.split("const cancelMatch = () =>")[1].split("// 加载简历列表")[0]
    assert "matchController?.abort()" in cancel_fn
    assert "matchController = null" in cancel_fn
    assert "matching.value = false" in cancel_fn

    select_fn = src.split("const selectResume = (resume) =>")[1].split("// 当前简历是否来自")[0]
    assert "cancelMatch()" in select_fn, "选择另一份简历未中止在途匹配"

    reset_fn = src.split("const resetSelection = () =>")[1].split("// 删除简历")[0]
    assert "cancelMatch()" in reset_fn, "更换简历未中止在途匹配"

    delete_fn = src.split("const deleteResume = async (row) =>")[1].split("// 获取分数类型")[0]
    assert "cancelMatch()" in delete_fn, "删除当前简历未中止在途匹配"
    assert delete_fn.index("cancelMatch()") < delete_fn.index("api.delete("), (
        "删除请求发出后才中止，竞态窗口仍在"
    )


def test_resume_match_upload_error_is_readable():
    """A3/F1（gap-list #107）：上传失败不能把 axios 英文原始 message 甩给用户，429 要带窗宽。"""
    src = _src()
    err_fn = src.split("const handleUploadError = (error) =>")[1].split("// 超出限制")[0]

    assert "ECONNABORTED" in err_fn, "超时未给专门中文文案"
    assert "请求超时，请稍后重试" in err_fn
    assert "details.window_seconds" in err_fn, "429 丢失等待窗宽"
    assert "error?.message" in err_fn  # 仅用于 JSON.parse 兜底
    assert "reason = error.message" not in err_fn, (
        "仍把 axios 的英文 message（如 Network Error / timeout of ...ms）当原因展示"
    )
    assert "简历上传失败，请检查文件格式与大小后重试" in err_fn, "无具体原因时缺少中文兜底"


def test_resume_match_reloads_not_dropped_and_discard_stale():
    """C1/C2（gap-list #124）：上传/匹配/删除后的必要刷新不能被在途加载的防重入吞掉，旧响应不得覆盖新列表。"""
    src = _src()
    assert "let resumeListSeq = 0" in src and "let historySeq = 0" in src

    list_fn = src.split("const loadResumeList = async () =>")[1].split("// 选择简历")[0]
    assert "if (loadingResumeList.value) return" not in list_fn, (
        "在途加载会吞掉上传/删除后的刷新，新简历/已删记录停在旧列表"
    )
    assert "const seq = ++resumeListSeq" in list_fn
    assert list_fn.index("const seq = ++resumeListSeq") < list_fn.index("await api.get('/resume/list'")
    assert list_fn.count("if (seq !== resumeListSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert list_fn.index("if (seq !== resumeListSeq) return") < list_fn.index("resumeList.value = ")
    assert "if (seq === resumeListSeq) loadingResumeList.value = false" in list_fn

    history_fn = src.split("async function loadHistory()")[1].split("const uploadUrl")[0]
    assert "if (loadingHistory.value) return" not in history_fn, (
        "在途加载会吞掉匹配完成后的最近匹配刷新"
    )
    assert "const seq = ++historySeq" in history_fn
    assert history_fn.count("if (seq !== historySeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert history_fn.index("if (seq !== historySeq) return") < history_fn.index("matchHistory.value = ")
    assert "if (seq === historySeq) loadingHistory.value = false" in history_fn


def test_resume_match_delete_ignores_dialog_close():
    """A3/F1（gap-list #125）：确认框右上角关闭/ESC（'close'）不是删除失败，不能报红。"""
    src = _src()
    delete_fn = src.split("const deleteResume = async (row) =>")[1].split("// 获取分数类型")[0]
    assert "error !== 'cancel' && error !== 'close'" in delete_fn
