# -*- coding: utf-8 -*-
"""简历优化页请求生命周期与错误暴露守卫（第 48 轮，差距 #60/#61/#62）。

背景：页面用裸 `fetch` 直连 `/api/resume-analysis/*`，绕过 `api.js` 拦截器：
- 429 只显示「分析失败」，看不到「请求过于频繁」与等待秒数；400 丢掉 `detail`；
- 网络失败显示 “Failed to fetch” 这类技术文案，且失败只闪一条 toast；
- 两个操作共用一个 `loading`，切换 tab 只清结果不中止请求，旧响应回来写到新 tab 下方；
- 后端最外层 `except` 把 `str(e)` 直接放进 `error` 返回，可能带内部路径/密钥。
"""
import asyncio
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
BACKEND = Path(__file__).resolve().parents[1]


def _optimizer_src() -> str:
    return (FRONTEND / "views" / "ResumeOptimizer.vue").read_text(encoding="utf-8")


def test_resume_optimizer_uses_api_client_and_exposes_errors():
    """A3/F1/G1（gap-list #60）：错误原因不能丢、不能是技术文案、失败要在页面上留得住。"""
    src = _optimizer_src()
    tpl = src.split("</script>")[0]

    assert "fetch('/api/resume-analysis" not in src, "仍在用裸 fetch，绕过 api.js 的 401/429 处理"
    assert "import api from '@/utils/api'" in src
    assert "api.post(\n      '/resume-analysis/analyze'" in src
    assert "api.post(\n      '/resume-analysis/optimize'" in src
    assert "{ silent: true, signal: controller.signal }" in src, (
        "未静默：全局拦截器与页面错误提示会重复弹窗；同时未传 abort signal"
    )

    assert "function apiErrorText" in src
    helper = src.split("function apiErrorText")[1][:700]
    assert "data?.message" in helper and "typeof data?.detail === 'string'" in helper
    assert "window_seconds" in helper and "请稍后再试" in helper, "429 丢失等待秒数提示"
    assert "ECONNABORTED" in helper and "请求超时" in helper
    assert "请检查网络后重试" in src, "网络失败仍会把 Failed to fetch 这类技术文案甩给用户"
    assert "请求失败: " not in src

    assert "const analysisError = ref('')" in src and "const optimizeError = ref('')" in src
    assert 'v-if="analysisError"' in tpl and 'v-if="optimizeError"' in tpl, "请求失败只闪 toast，没有留在页面上的错误态"
    assert '@click="analyzeResume">重试分析' in tpl
    assert '@click="optimizeResume">重试生成' in tpl


def test_resume_optimizer_cancels_and_isolates_inflight_tabs():
    """A2/C1/G1（gap-list #61）：长请求可停止等待；切换 tab 中止旧请求，不能串台。"""
    src = _optimizer_src()
    tpl = src.split("</script>")[0]

    assert "const loading = ref(false)" not in src, "仍是共享 loading：两个 tab 共用同一个转圈状态"
    assert "const analyzing = ref(false)" in src and "const optimizing = ref(false)" in src
    assert "new AbortController()" in src
    assert "analyzeController?.abort()" in src and "optimizeController?.abort()" in src
    assert "function isCanceled" in src or "const isCanceled" in src
    assert "if (isCanceled(error)) return" in src, "用户停止等待后被当成失败弹错误"
    assert "if (analyzing.value) return" in src and "if (optimizing.value) return" in src, "缺少防重入"

    tab_body = src.split("const handleTabChange")[1][:400]
    assert "cancelAnalyze()" in tab_body and "cancelOptimize()" in tab_body, (
        "切换 tab 不中止旧请求，旧响应返回后会写到当前 tab 下方"
    )
    assert "analysisError.value = ''" in tab_body and "optimizeError.value = ''" in tab_body

    assert 'v-if="analyzing"' in tpl and 'v-if="optimizing"' in tpl, "缺少进行中提示"
    for text in ("通常需要数十秒", "@click=\"cancelAnalyze\"", "@click=\"cancelOptimize\""):
        assert text in tpl, f"缺少等待说明/取消入口：{text}"
    assert ":loading=\"analyzing\"" in tpl and ":loading=\"optimizing\"" in tpl


def test_resume_analyzer_does_not_expose_internal_exception(monkeypatch):
    """安全 + A3（gap-list #62）：最外层异常只记日志，不把 str(e) 返回给用户。"""
    import services.resume_analyzer_service as rss

    def boom(*args, **kwargs):
        raise RuntimeError("internal /secret/path token=sk-live-123")

    monkeypatch.setattr(rss.resume_analyzer_service, "_extract_basic_info", boom)
    result = asyncio.run(rss.resume_analyzer_service.analyze_resume("张三 本科"))

    assert result["success"] is False
    assert result["error"] == "简历分析失败，请稍后重试"
    assert "secret" not in result["error"] and "sk-live" not in result["error"]

    monkeypatch.setattr(rss.resume_analyzer_service, "_analyze_jd_requirements", boom)
    result = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job("简历 Python", "JD Python")
    )
    assert result["success"] is False
    assert result["error"] == "简历优化失败，请稍后重试"
    assert "secret" not in result["error"] and "sk-live" not in result["error"]


def test_resume_analyzer_error_sites_log_but_do_not_return_str_e():
    src = (BACKEND / "services" / "resume_analyzer_service.py").read_text(encoding="utf-8")
    assert 'return {"success": False, "error": str(e)}' not in src
    failures = [line for line in src.splitlines() if "return {\"success\": False" in line]
    assert len(failures) == 2, "分析/优化两处失败返回都应保留确认业务失败"
    for line in failures:
        assert "请稍后重试" in line
    assert src.count("exc_info=True") >= 2


def test_resume_optimizer_preserves_multiline_and_breaks_long_tokens():
    """B4（gap-list #63）：LLM 多行文本的换行不能被折叠，长英文 token 不能撑破卡片。"""
    src = _optimizer_src()
    style = src.split("<style scoped>")[1]

    for selector in (".suggestion-content p {", ".example-text {"):
        assert selector in style, f"缺少样式块：{selector}"
        block = style.split(selector)[1].split("}")[0]
        assert "white-space: pre-wrap" in block, f"{selector} 折叠多行文本换行"
        assert (
            "overflow-wrap: anywhere" in block or "word-break: break-all" in block
        ), f"{selector} 长 token 无断词会溢出容器"

    tpl = src.split("<script setup>")[0]
    for field in ("suggestion.当前问题", "suggestion.优化建议", "suggestion.示例表述"):
        assert "{{ " + field + " }}" in tpl
    assert 'class="example-text">{{ optimizeResult.optimized_sections.skills_description }}' in tpl
    assert 'class="example-text">{{ optimizeResult.optimized_sections.project_description }}' in tpl


def test_api_silent_option_does_not_bypass_401_redirect():
    """G1/A3（gap-list #60）：silent 只关重复 toast，不能让过期会话不再跳登录。

    原实现先判 `error.config?.silent` 再判 401：页面为了就地展示错误而传 silent 时，
    会话过期也只剩「请稍后重试」或技术文案，用户永远回不到登录页。
    """
    src = (FRONTEND / "utils" / "api.js").read_text(encoding="utf-8")
    handler = src.split("api.interceptors.response.use")[1]
    assert handler.index("status === 401") < handler.index("if (silent)"), (
        "silent 提前 return 会吞掉 401 的重定向"
    )
    body_401 = handler.split("if (status === 401)")[1].split("if (silent)")[0]
    assert "window.location.href = '/login'" in body_401
    assert "if (url.includes('/auth/login')" in body_401
    assert "if (!silent) ElMessage.error" in body_401, "登录页 silent 仍应避免重复弹窗"


def test_resume_optimizer_unknown_experience_has_no_trailing_unit():
    """F1/G2（gap-list #108）：工龄未识别时显示「未识别」，不能拼成「未识别 年」。"""
    src = _optimizer_src()
    tpl = src.split("</script>")[0]

    years_block = tpl.split('label="工作年限"')[1].split("</el-descriptions-item>")[0]
    assert "{{ analysisResult.experience_analysis.years_of_experience || '未识别' }} 年" not in years_block
    assert "' 年'" in years_block or "+ ' 年'" in years_block
    assert ": '未识别'" in years_block or ": \"未识别\"" in years_block


def test_resume_optimizer_tab_switch_not_triggered_by_active_tab_click():
    """C1/A1（gap-list #126）：点当前已激活 tab 不应中止在途分析或清空结果。

    Element Plus 的 tab-click 在点击已激活 tab 时也会 emit，而 tab-change 只在值变化时 emit。
    """
    src = _optimizer_src()
    tpl = src.split("</script>")[0]
    assert '@tab-change="handleTabChange"' in tpl
    assert '@tab-click="handleTabChange"' not in tpl, (
        "Element Plus tab-click 点当前 tab 也触发，会中止在途请求并清空已有结果"
    )


def test_resume_optimizer_unmount_aborts_inflight_requests():
    """C1/A1（gap-list #139）：离页必须中止在途分析/优化，否则成功提示会弹到别的页面。"""
    src = _optimizer_src()
    assert "import { computed, ref, onUnmounted } from 'vue'" in src
    hook = src.split("onUnmounted(() => {")[1].split("})")[0]
    assert "cancelAnalyze()" in hook and "cancelOptimize()" in hook
    assert src.index("const cancelAnalyze") < src.index("onUnmounted(")
    assert src.index("const cancelOptimize") < src.index("onUnmounted(")
