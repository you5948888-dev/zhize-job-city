# -*- coding: utf-8 -*-
"""数据总览页守卫（第 49 轮，gap-list #64/#65）。

#64：api.js 响应拦截器已把 response.data 解包成响应体，`const { data } = await api.get(...)`
     会得到 undefined → 页头「近 30 天模型调用」用量提示永远不显示。
#65：五个加载函数各自 catch 后只 console.error，`loadAll` 仍写入「更新于 HH:mm」；
     初始加载 / 失败时概览卡把「没拿到」显示成真实的 0 与 0%。
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _dashboard_src() -> str:
    return (FRONTEND / "views" / "Dashboard.vue").read_text(encoding="utf-8")


def test_dashboard_usage_reads_unwrapped_response():
    """D3/A1（gap-list #64）：用量接口必须直接赋给 usage，不能二次解构 data。"""
    src = _dashboard_src()
    assert "const { data } = await api.get('/chat/usage/summary'" not in src, (
        "响应拦截器已解包，再取 data 会永远是 undefined，用量提示不显示"
    )
    usage_fn = src.split("async function loadUsage")[1].split("function formatTokens")[0]
    assert "api.get('/chat/usage/summary'" in usage_fn
    assert "if (seq !== loadSeq) return" in usage_fn
    assert usage_fn.index("if (seq !== loadSeq) return") < usage_fn.index("usage.value = data")
    assert "usage.total.requests" in src and "usage.total.total_tokens" in src
    assert "近 {{ usage.days }} 天模型调用" in src


def test_dashboard_usage_reloads_on_refresh():
    """A1/D3（gap-list #121）：刷新数据/重试/切主题都要同步重拉页头用量。"""
    src = _dashboard_src()
    load_all = src.split("async function loadAll()")[1].split("async function loadOverview")[0]
    assert "loadUsage(seq)" in load_all, "刷新数据不重拉用量，页头会停在旧值"
    assert load_all.index("const seq = ++loadSeq") < load_all.index("loadUsage(seq)")
    mounted = src.split("onMounted(async () => {")[1].split("onUnmounted(")[0]
    assert "loadUsage()" not in mounted, "onMounted 单独拉一次会与 loadAll 重复且被序号丢弃"


def test_dashboard_reports_partial_load_failures_and_does_not_claim_fresh_timestamp():
    """A3/B3/F2（gap-list #65）：加载失败要说清哪块失败、保留重试，时间戳不能假装刚更新。"""
    src = _dashboard_src()
    tpl = src.split("</script>")[0]

    assert "await Promise.all([" not in src, "Promise.all 会让单点失败拖垮整页，且失败被各 loader 吞掉"
    assert "Promise.allSettled(tasks.map(" in src
    assert "const loadError = ref('')" in src
    assert "function loadErrorText" in src
    assert "部分数据加载失败（" in src

    loader_part = src.split("async function loadOverview")[1].split("</script>")[0]
    assert "throw e" in loader_part
    assert loader_part.count("silent: true") >= 5, "各 loader 应静默走页面错误条，避免 5 条全局 toast"
    assert src.count("throw e") >= 5, "五个 loader 都要把失败交给 loadAll 统计"

    # 只有全部成功才更新时间戳
    load_all = src.split("async function loadAll()")[1].split("async function loadOverview")[0]
    assert load_all.index("if (failed.length)") < load_all.index("updatedAt.value = new Date()"), (
        "失败时仍写入「更新于」，会让人以为刚刷新成功"
    )
    assert "loadError.value = ''" in load_all, "重试前要清掉旧错误条"

    assert 'v-if="loadError"' in tpl
    assert "@click=\"loadAll\">重试加载" in tpl
    assert "图表可能仍为上次结果或为空" in tpl


def test_dashboard_charts_show_empty_state_with_crawl_entry():
    """B2（gap-list #66）：6 张图表在无数据时给空态文案与采集入口，且不卸载图表容器。"""
    src = _dashboard_src()
    tpl = src.split("<script setup>")[0]

    assert src.count('class="chart-shell"') == 6
    assert src.count('class="chart-empty"') == 6
    for desc in (
        "暂无岗位类型数据",
        "暂无薪资分布数据",
        "暂无公司招聘数据",
        "暂无技能组合数据",
        "暂无平台对比数据",
        "暂无城市分布数据",
    ):
        assert desc in tpl, f"缺少图表空态文案：{desc}"
    for key in ("type", "salary", "company", "skill", "platform", "city"):
        assert f'v-if="chartEmpty.{key}"' in tpl
    assert tpl.count("@click=\"$router.push('/crawl')\">去采集岗位") == 6, "空态缺少行动入口"

    for flag_line in (
        "chartEmpty.value.type = Object.keys(stats.type_stats || {}).length === 0",
        "chartEmpty.value.salary = (stats.salary_distribution || []).length === 0",
        "chartEmpty.value.company = rows.length === 0",
        "chartEmpty.value.skill = rows.length === 0",
        "chartEmpty.value.platform = !data || !data.length",
        "chartEmpty.value.city = !data || !data.length",
    ):
        assert flag_line in src, f"空态标记未随数据更新：{flag_line}"
    style = src.split("<style scoped>")[1]
    empty_css = style.split(".chart-empty {")[1].split("}")[0]
    assert "position: absolute" in empty_css and "inset: 0" in empty_css, "空态未覆盖图区"


def test_dashboard_cards_show_placeholder_not_zero_until_loaded():
    """B1/B3（gap-list #65）：未拿到概览时显示「—」，不能把等待/失败显示成 0 与 0%。"""
    src = _dashboard_src()

    assert "const hasOverview = computed(() => overview.value.total != null)" in src
    assert "const ready = hasOverview.value" in src
    assert "ready ? overview.value.total : '—'" in src
    assert "ready ? (overview.value.today_count ?? 0) : '—'" in src
    assert "ready ? (overview.value.platform_count ?? 0) : '—'" in src
    assert "ready ? `${internshipPercent.value}%` : '—'" in src
    assert "{{ card.value }}" in src


def test_dashboard_load_all_discards_stale_responses():
    """C1/C2（gap-list #118）：首屏/刷新/重试/切主题/换色板并发触发时，旧响应不得回写数据与状态。"""
    src = _dashboard_src()

    assert "let loadSeq = 0" in src
    load_all = src.split("async function loadAll()")[1].split("async function loadOverview")[0]
    assert "const seq = ++loadSeq" in load_all
    assert "Promise.allSettled(tasks.map(([, fn]) => fn(seq)))" in load_all
    assert load_all.index("if (seq !== loadSeq) return") < load_all.index("if (failed.length)"), (
        "过期 loadAll 仍会写错误与更新时间"
    )
    assert "if (seq === loadSeq) loading.value = false" in load_all, (
        "旧请求的 finally 会提前结束新请求的加载态"
    )

    for fn_name in (
        "loadOverview(seq)",
        "loadCompanies(seq)",
        "loadSkillCombinations(seq)",
        "loadPlatformComparison(seq)",
        "loadCities(seq)",
    ):
        assert f"async function {fn_name}" in src, f"{fn_name} 未接序号"

    for fn_name, next_marker in (
        ("loadOverview", "function renderTypeChart"),
        ("loadCompanies", "async function loadSkillCombinations"),
        ("loadSkillCombinations", "async function loadPlatformComparison"),
        ("loadPlatformComparison", "async function loadCities"),
        ("loadCities", "</script>"),
    ):
        block = src.split(f"async function {fn_name}")[1].split(next_marker)[0]
        assert "if (seq !== loadSeq) return" in block, f"{fn_name} 的过期响应仍会写图表/空态"
        assert block.index("await api.get") < block.index("if (seq !== loadSeq) return"), (
            f"{fn_name} 的序号校验必须在请求返回后"
        )
        if fn_name == "loadOverview":
            assert block.count("if (seq !== loadSeq) return") >= 2, "nextTick 后渲染前还需要再校验一次"
            assert block.index("if (seq !== loadSeq) return") < block.index("overview.value = data")
