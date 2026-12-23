# -*- coding: utf-8 -*-
"""前端源码契约测试（无前端测试框架时的替代方案）。

前端只有 `vite build`，没有单元测试框架；但下面这些缺口都是「一旦改回去就静默复发」的类型
（界面看着正常、只是某些状态不更新），靠人眼回归成本极高。所以用源码断言钉住：

1. `App.vue` 的登录态必须依赖 `authVersion`：localStorage 不是响应式的，
   `computed(() => isLoggedIn())` 没有依赖 → 永不重算 → 登录后头部仍是「登录」、管理员菜单不出现。
2. `auth.js` 的 saveAuth / clearAuth 必须自增版本号（否则第 1 条的依赖永远不触发）。
3. `Chat.vue` 的 `done` 分支必须把 sources 挂到消息上，与 `stopStreaming()` 路径保持一致，
   否则正常完成的回答会丢参考岗位卡片。
"""
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _read(rel: str) -> str:
    return (FRONTEND / rel).read_text(encoding="utf-8")


def test_app_login_state_depends_on_auth_version():
    src = _read("App.vue")
    # 说明性注释里会引用「错误写法」，断言前先剔掉整行注释，避免把注释当代码
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))
    assert "authVersion.value" in code, "App.vue 未读取 authVersion，登录态 computed 会永不重算"
    # 反面断言：不允许退回无依赖的裸 computed
    assert not re.search(r"=\s*computed\(\s*\(\)\s*=>\s*checkIsLoggedIn\(\)\s*\)", code)


def test_auth_js_bumps_version_on_login_and_logout():
    src = _read("utils/auth.js")
    assert src.count("authVersion.value += 1") == 2, "登录/登出都必须自增 authVersion"


def test_city_research_translates_http_errors():
    """F1：错误文案要给人话+下一步，不能把裸状态码甩给用户（gap-list 细节级 #33）。

    第 60 轮（#94）起五处以上调用统一走 `assertOk(resp, action)`（内含 401 清理登录态 +
    `httpErrorText` 翻译），断言随之改为锁「统一校验入口」。
    """
    src = _read("views/CityResearch.vue")
    assert "function httpErrorText(resp, action = '操作', data = null)" in src, "缺少状态码翻译函数"
    assert "async function assertOk(resp, action)" in src, "缺少统一响应校验入口"
    assert "httpErrorText(resp, action, data)" in src, "assertOk 未走状态码翻译"
    assert "resp.status === 429" in src and "details.window_seconds" in src, "429 未带限流窗宽"
    assert src.count("await assertOk(resp") >= 5, "研究/导出/删除/历史/报告五处都应走统一校验"
    assert "throw new Error(`服务返回 ${resp.status}`)" not in src, (
        "仍有裸状态码文案：用户看到「服务返回 500」无从判断下一步"
    )


def test_city_research_polling_survives_unmount():
    """v2.9.1：卸载后不能再起轮询。

    事故形状：切页时 `abortStream()` 让 `subscribeTask` 返回 false，调用方随后
    「没收到终态就回落到轮询」，于是在**已卸载的组件**上又建了一个定时器 —— 没人能停，
    每 3 秒打一次 status，把 `/api/advisor` 的额度打满（app.log 里 429 连成一片），
    用户再回来时页面接不回进度、点开始也没反应。
    """
    src = _read("views/CityResearch.vue")
    assert "let disposed = false" in src, "缺少卸载闸"
    assert "disposed = true" in src, "onUnmounted 必须置位 disposed"

    poll = src.split("function startStatusPolling")[1][:2000]
    assert "if (disposed) return" in poll, "startStatusPolling 卸载后仍会起定时器"
    assert "setTimeout(tick" in poll, "轮询必须是 setTimeout 链，setInterval 无法对 429 退避"
    assert "statusRateLimited" in poll, "429 未退避：限流期间越勤快越打不进去"


def test_debug_panel_exposes_trace_and_alerts():
    """调试面板是日志的唯一入口：trace 检索与告警条缺一个，「按 id 定位」和「主动看见 ERROR」就断了。"""
    src = _read("views/Debug.vue")
    assert "trace_id" in src, "缺少 trace_id 检索"
    assert "alerts/summary" in src, "缺少告警概览接口调用"
    assert "showAlerts" in src and "'alert'" in src, "缺少「只看告警」入口"
    assert ".log-trace" in src, "日志行里没显示 trace_id"


def test_chat_done_keeps_sources():
    src = _read("views/Chat.vue")
    assert "eventType === 'done'" in src
    done_branch = src.split("eventType === 'done'")[1][:900]
    assert "sources: ragSources.value.slice()" in done_branch, (
        "done 分支没挂 sources：回答完成后参考岗位卡片会凭空消失"
    )


def test_resume_match_has_switch_resume_exit():
    """
    守卫：上传区由 `v-if="!currentResume"` 控制，上传成功后永久消失。

    没有「更换简历」出口时，用户想换一份简历只能先把当前那份删掉（数据丢失）
    或者刷新页面 —— 一条没有返回路径的死路（细节清单 D2）。
    """
    src = _read("views/ResumeMatch.vue")
    assert 'v-if="!currentResume"' in src, "上传区不再按 currentResume 隐藏，本用例的前提已变"
    assert "更换简历" in src, "缺少「更换简历」入口"
    assert "const resetSelection" in src, "缺少 resetSelection 实现"
    reset_body = src.split("const resetSelection")[1][:300]
    assert "currentResume.value = null" in reset_body, "更换简历必须清掉当前选中"
    assert "matchResults.value = null" in reset_body, "更换简历必须同时清掉旧匹配结果"


def test_resume_status_tag_distinguishes_degraded():
    """
    守卫：`parsed` 与 `parsed_degraded` 不能显示成同一句话。

    两者都 startsWith('parsed')，退回单条件判断后降级简历会显示成「已解析」，
    用户无法知道字段是模型读的还是正则猜的（细节清单 F1/G1）。
    """
    src = _read("views/ResumeMatch.vue")
    assert "statusTagOf" in src, "状态列退回单条件判断了"
    tag_body = src.split("const statusTagOf")[1][:500]
    assert "parsed_degraded" in tag_body, "降级态没有单独文案"
    assert "规则解析" in tag_body, "降级态缺少人话文案"


def test_resume_match_load_errors_visible_and_retryable():
    """B3（gap-list #50）：历史简历 / 最近匹配加载失败要留在页面上，并给出重试入口。

    以前：loadResumeList 失败只 console.error、loadHistory 失败静默清空，
    用户看到的是卡片凭空消失或列表变空，没有任何可行动信息。
    """
    src = _read("views/ResumeMatch.vue")
    tpl = src.split("</script>")[0]

    list_body = src.split("const loadResumeList")[1][:600]
    assert "resumeListError.value = " in list_body, "loadResumeList 失败仍只 console.error"
    assert 'v-if="resumeList.length > 0 || resumeListError"' in tpl, "失败时历史简历卡片仍被隐藏"
    assert '@click="loadResumeList"' in tpl, "历史简历加载失败缺少重试按钮"
    assert "loadingResumeList" in tpl, "历史简历加载没有 loading 态"

    history_body = src.split("async function loadHistory")[1][:600]
    assert "matchHistoryError.value = " in history_body, "loadHistory 失败仍静默清空"
    assert "matchHistory.value = []" not in history_body, "失败路径不应把列表当空结果处理"
    assert 'v-if="matchHistory.length > 0 || matchHistoryError"' in tpl, "失败时最近匹配卡片仍被隐藏"
    assert '@click="loadHistory"' in tpl, "最近匹配加载失败缺少重试按钮"
    assert "loadingHistory" in tpl, "最近匹配加载没有 loading 态"


def test_resume_match_shows_parsing_progress_during_upload():
    """A2（gap-list #51）：上传与解析在同一个请求里，解析期间必须有可等待的提示。

    el-upload 进度条只反映 HTTP 上传，到 100% 后模型解析可能还要数十秒，
    没有提示用户会以为卡死在「上传成功」态。
    """
    src = _read("views/ResumeMatch.vue")
    tpl = src.split("</script>")[0]
    assert "const uploading = ref(false)" in src
    before = src.split("const beforeUpload")[1][:1200]
    assert "uploading.value = true" in before, "开始上传未置等待态"
    success = src.split("const handleUploadSuccess")[1][:200]
    assert "uploading.value = false" in success, "上传成功未复位 uploading"
    err = src.split("const handleUploadError")[1][:200]
    assert "uploading.value = false" in err, "上传失败未复位 uploading，会一直显示「正在解析」"
    assert 'v-if="uploading"' in tpl, "模板缺少解析中提示"
    alert = tpl.split('v-if="uploading"')[1][:300]
    assert "解析" in alert, "等待提示没说明是在解析简历"


def test_resume_match_score_single_term_and_format():
    """G2/F3（gap-list #52）：同一匹配分在摘要 / 卡片 / 历史表里术语与小数位一致。"""
    src = _read("views/ResumeMatch.vue")
    tpl = src.split("</script>")[0]
    assert "匹配度" not in src, "页面又出现「匹配度 / 匹配分」两套说法"
    assert "平均匹配分" in tpl, "摘要仍用「平均匹配度」或缺失"
    assert "const fmtScore" in src
    assert "toFixed(1)" in src.split("const fmtScore")[1][:120], "fmtScore 未统一保留一位小数"
    assert tpl.count("fmtScore(") >= 3, "摘要 / 卡片 / 历史表应共用 fmtScore 格式化"
    assert "{{ match.total_score }}分" not in tpl, "卡片仍直接输出原始分值（85 与 85.0 不一致）"
    backend = (Path(__file__).resolve().parents[1] / "api" / "routes" / "resume.py").read_text(
        encoding="utf-8"
    )
    assert "整体匹配分较低" in backend and "整体匹配度较低" not in backend, (
        "后端推荐语仍称「匹配度」，与页面术语不一致"
    )


def test_recommendation_load_errors_visible_and_retryable():
    """B3/A1（gap-list #55）：推荐页四处加载失败必须可见、可重试，不能伪装成空数据。

    以前：画像 / 每日推荐 / 偏好分析 / 我的收藏 四个 load 都只 `console.error`，
    失败后页面显示 0 次浏览、「暂无推荐」、「还没有收藏岗位」——用户以为没数据，
    实际是没加载到，且没有任何重试入口。
    """
    src = _read("views/Recommendation.vue")
    tpl = src.split("</script>")[0]

    for fn, err_ref, click in (
        ("const loadProfile", "profileError.value = ", '@click="loadProfile"'),
        ("const loadRecommendations", "recommendationsError.value = ", '@click="loadRecommendations"'),
        ("const loadPreferences", "preferencesError.value = ", '@click="loadPreferences"'),
        ("const loadCollections", "collectionsError.value = ", '@click="loadCollections"'),
    ):
        body = src.split(fn)[1][:800]
        assert err_ref in body, f"{fn} 失败仍只 console.error"
        assert click in tpl, f"{fn} 失败缺少重试按钮"

    assert "function apiErrorText" in src, "缺少错误原因提取函数"
    assert 'v-if="profileError"' in tpl
    assert 'v-if="recommendationsError"' in tpl
    assert 'v-if="preferencesError"' in tpl
    assert 'v-if="collectionsError"' in tpl
    # 空态要在「不是错误」时才显示；错误态接管展示
    assert 'v-else-if="recommendations.length === 0 && !loading"' in tpl
    assert 'v-else-if="!collections.length && !collectionsLoading"' in tpl
    assert 'v-if="preferences || preferencesError"' in tpl
    # 空态要有行动入口（B2）
    empty_block = tpl.split('class="empty-state"')[1][:900]
    assert "设置偏好" in empty_block and "去岗位库浏览" in empty_block


def test_recommendation_actions_have_inflight_and_error_reason():
    """A1/A2/F1（gap-list #56）：写操作防重、错误原因不丢、不重复弹全局 toast。"""
    src = _read("views/Recommendation.vue")
    tpl = src.split("</script>")[0]

    assert "const saving = ref(false)" in src
    assert "const collectingId = ref(null)" in src
    assert "const removingId = ref(null)" in src
    assert ':loading="saving"' in tpl
    assert ':loading="collectingId === rec.job_id"' in tpl
    assert ':loading="removingId === item.job_id"' in tpl

    save_body = src.split("const saveProfile")[1][:900]
    assert "if (saving.value) return" in save_body, "保存偏好没有防重"
    assert "{ silent: true }" in save_body, "保存失败会同时触发全局拦截器和本地提示（重复弹窗）"
    assert "apiErrorText(error)" in save_body, "保存失败没有读取后端 message/detail"

    collect_body = src.split("const collectJob")[1][:800]
    assert "if (collectingId.value === jobId) return" in collect_body
    assert "apiErrorText(error)" in collect_body, "收藏失败仍是笼统文案"
    assert "ElMessage.error('收藏失败')" not in collect_body

    remove_body = src.split("const removeCollection")[1][:800]
    assert "if (removingId.value === item.job_id) return" in remove_body
    assert "apiErrorText(error)" in remove_body
    assert "error.response?.data?.message" not in remove_body, "自己取 .message 会漏掉 FastAPI 的 detail"

    view_body = src.split("const viewJob")[1][:500]
    assert ".catch(" in view_body, "记录浏览行为失败会产生未处理的 Promise 拒绝"


def test_recommendation_salary_range_validation():
    """C3（gap-list #57）：期望薪资下限不得高于上限，负数拒绝（前端 + 后端）。"""
    src = _read("views/Recommendation.vue")
    save_body = src.split("const saveProfile")[1][:700]
    assert "min > max" in save_body and "期望薪资下限不能高于上限" in save_body, "前端未拦下限 > 上限"
    assert "ElMessage.warning('期望薪资下限不能高于上限')" in save_body

    backend = (
        Path(__file__).resolve().parents[1] / "api" / "routes" / "recommendation.py"
    ).read_text(encoding="utf-8")
    body = backend.split("def update_user_profile")[1][:1200]
    assert "期望薪资下限不能高于上限" in body, "后端未校验下限 > 上限（直接调接口可写入非法区间）"
    assert "期望薪资不能为负数" in body, "后端未拦截负数期望薪资"
    assert "new_min > new_max" in body, "后端校验必须合并 partial update 的旧值再比较"


def test_recommendation_preferences_affect_results_ui():
    """D3（gap-list #58）：偏好里的期望薪资/启用推荐必须反映在页面状态上。"""
    src = _read("views/Recommendation.vue")
    tpl = src.split("</script>")[0]

    assert "const recommendationsEnabled = ref(true)" in src
    assert "response.enabled !== false" in src, "未读取后端 enabled，关闭开关后无法区分「已关闭」与「暂无推荐」"
    assert "已关闭个性化推荐" in tpl, "关闭「启用推荐」后空态仍提示去浏览岗位"
    assert "编辑偏好并开启" in tpl, "关闭态缺少重新开启的入口"
    assert "元/月" in tpl and "月等效" in tpl, "期望薪资没有单位/口径说明"

    backend = (
        Path(__file__).resolve().parents[1] / "services" / "recommendation_service.py"
    ).read_text(encoding="utf-8")
    assert "_month_equiv(func.coalesce(Job.salary_max, Job.salary_min))" in backend, (
        "薪资过滤未走月等效，13 薪岗位会按基薪错杀"
    )
    assert "profile.enable_recommendation is False" in backend, "电视关闭后推荐服务仍返回结果"
    assert "enabled: bool = True" in (
        Path(__file__).resolve().parents[1] / "schemas" / "recommendation.py"
    ).read_text(encoding="utf-8")


def test_recommendation_header_date_uses_server_date_or_local():
    """F3/G1（gap-list #59）：页头日期不能取 UTC 日期（东八区 00:00–08:00 会早一天）。"""
    src = _read("views/Recommendation.vue")
    assert "toISOString" not in src, "仍用 toISOString 取日期（UTC）"
    assert "serverDate.value = response.date || ''" in src, "未消费后端返回的 date"
    assert "serverDate.value || localDateString()" in src
    local = src.split("function localDateString")[1][:400]
    assert "getFullYear" in local and "getMonth" in local and "getDate" in local, (
        "本地日期未按本地时区格式化"
    )


def test_recommendation_api_error_text_handles_timeout():
    """A3/F1（#100）：超时必须给「请求超时」专门文案，不能落回通用网络回退。"""
    src = _read("views/Recommendation.vue")
    fn = src.split("function apiErrorText")[1][:600]
    assert "error?.code === 'ECONNABORTED'" in fn and "请求超时，请稍后重试" in fn
    assert "data?.message" in fn and "detail" in fn


def test_recommendation_loaders_are_silent_and_block_edit_until_profile_loaded():
    """A3/F1/G1（gap-list #112/#113）：四处加载失败不再叠加全局 toast；画像未加载成功不得编辑覆盖。"""
    src = _read("views/Recommendation.vue")
    tpl = src.split("</script>")[0]

    for call in (
        "api.get('/recommendation/profile', { silent: true })",
        "api.get('/recommendation/daily?top_k=10', { silent: true })",
        "api.get('/recommendation/preferences', { silent: true })",
        "api.get('/recommendation/collections', { silent: true })",
    ):
        assert call in src, f"加载未 silent（失败会同时触发全局拦截器与页面提示）：{call}"
    for bare in (
        "api.get('/recommendation/profile')",
        "api.get('/recommendation/daily?top_k=10')",
        "api.get('/recommendation/preferences')",
        "api.get('/recommendation/collections')",
    ):
        assert bare not in src, f"仍存在非 silent 的加载请求：{bare}"

    assert "const profileLoaded = ref(false)" in src
    profile_fn = src.split("const loadProfile = async () =>")[1].split("// 加载每日推荐")[0]
    assert "profileLoaded.value = true" in profile_fn
    assert "profileLoaded.value = false" in profile_fn

    edit_fn = src.split("const editProfile = () =>")[1].split("// 保存偏好")[0]
    guard = "if (profileLoading.value || !profileLoaded.value)"
    assert guard in edit_fn, "画像未加载成功时仍可打开编辑并用空表单覆盖已有偏好"
    assert edit_fn.index(guard) < edit_fn.index("editForm.preferred_cities ="), (
        "守卫必须在回填编辑表单之前"
    )
    assert ':disabled="profileLoading || !profileLoaded"' in tpl, "编辑偏好按钮加载中/失败时未禁用"


def test_recommendation_profile_error_takes_over_body():
    """A3/F1（gap-list #137）：画像加载失败时不能继续显示 0 次浏览 / 暂无设置。"""
    src = _read("views/Recommendation.vue")
    tpl = src.split("</script>")[0]
    assert 'v-if="profileError"' in tpl
    after_err = tpl.split('v-if="profileError"')[1]
    assert '<template v-if="!profileError">' in after_err, "错误条下方仍无条件渲染画像数字与偏好"
    assert after_err.index('<template v-if="!profileError">') < after_err.index("userProfile.total_views")
    body = after_err.split('<template v-if="!profileError">')[1].split("</template>")[0]
    assert "userProfile.total_views" in body and "暂无设置" in body
    assert 'profileError' not in body


def test_app_header_date_refreshes_across_midnight():
    """F3/C2（gap-list #127）：页头日期必须由定时刷新的响应式时间源驱动，跨零点自动更新。"""
    src = _read("App.vue")
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))
    assert "const now = ref(new Date())" in code, "页头日期仍读系统时钟，computed 首次求值后永久缓存"
    assert "now.value = new Date()" in code and "setInterval(" in code, "缺少定时刷新时间源"
    assert "clearInterval(clockTimer)" in code, "卸载未清理时钟定时器"
    assert "new Date().toLocaleDateString" not in code, "仍直接读 new Date()，无响应式依赖"
    today = code.split("const today = computed")[1][:200]
    assert "now.value.toLocaleDateString" in today, "today 未依赖 now"


def test_router_fallback_is_last():
    """G2/D1（gap-list #128）：404 兜底必须是路由表最后一条，新增路由放它前面。"""
    src = _read("router/index.js")
    fallback = src.index("/:pathMatch(.*)*")
    assert "path:" not in src[fallback + len("/:pathMatch(.*)*"):], "404 兜底之后还有路由定义"
    for path in ("/resume-optimizer", "/resume", "/recommendation", "/city-research", "/debug"):
        assert src.index(f"path: '{path}'") < fallback, f"{path} 定义在 404 兜底之后"
