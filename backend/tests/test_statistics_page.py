# -*- coding: utf-8 -*-
"""统计分析页守卫（第 50 轮，gap-list #67/#68）。

#67：5 个加载函数各自 catch 后只 console.error，失败既无页面错误态也没有重试入口，
     选中筛选后薪资加载失败更只留一张空图。
#68：4 张图的空态只有描述文案没有行动入口；薪资空态在筛选条件下也没有「清空筛选」出口。
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _stats_src() -> str:
    return (FRONTEND / "views" / "Statistics.vue").read_text(encoding="utf-8")


def test_statistics_load_failures_visible_and_retryable():
    """A3/B3/F2（gap-list #67）：加载失败要留在页面上、可重试，不能只进控制台。"""
    src = _stats_src()
    tpl = src.split("<script setup>")[0]

    assert "await Promise.all([" not in src, "单点失败会被 Promise.all 吞掉或拖垮其他图表"
    assert "Promise.allSettled(tasks.map(" in src
    assert "const loadError = ref('')" in src
    assert "function loadErrorText" in src
    assert "部分数据加载失败（" in src
    assert "window_seconds" not in src.split("function loadErrorText")[1][:500]  # 非限流接口不编造等待
    assert "ECONNABORTED" in src and "请求超时" in src and "请检查网络后重试" in src

    assert src.count("silent: true") >= 5, "五个 loader 应静默走页面错误条，避免一条失败弹一次全局 toast"
    assert src.count("throw e") >= 5, "五个 loader 都要把失败交给 loadAll / watcher 统计"

    watch_block = src.split("watch([salaryFamily, salaryJobType]")[1].split("function onPaletteChange")[0]
    assert "薪资筛选选项加载失败" in watch_block
    assert "薪资分布加载失败" in watch_block

    assert 'v-if="loadError"' in tpl
    assert "@click=\"loadAll\">重试加载" in tpl
    assert "图表可能仍为上次结果或为空" in tpl


def test_statistics_empty_states_have_actions():
    """B2（gap-list #68）：空态要能往下走——无数据去采集，筛选空了可清空筛选。"""
    src = _stats_src()
    tpl = src.split("<script setup>")[0]

    assert tpl.count("<el-empty ") == 4
    assert tpl.count("@click=\"$router.push('/crawl')\">去采集岗位") == 4
    assert 'v-if="salaryFamily || salaryJobType"' in tpl
    assert '@click="clearSalaryFilters">清空筛选' in tpl

    assert "function clearSalaryFilters" in src
    clear_fn = src.split("function clearSalaryFilters")[1].split("function loadErrorText")[0]
    assert "salaryFamily.value = ''" in clear_fn and "salaryJobType.value = ''" in clear_fn
    assert "const salaryEmptyText = computed" in src
    assert "当前筛选下暂无薪资数据，可清空筛选查看全部" in src
    assert ":description=\"salaryEmptyText\"" in tpl


def test_statistics_salary_loaders_discard_stale_responses():
    """C1/C2（gap-list #115）：快速切换薪资筛选或并发重载时，旧族清单/旧薪资图不得写回。"""
    src = _stats_src()
    assert "let salarySeq = 0" in src

    watch_fn = src.split("watch([salaryFamily, salaryJobType]")[1].split("function onPaletteChange")[0]
    assert "const seq = ++salarySeq" in watch_fn
    assert "await loadSalaryFamilies(jobType, seq)" in watch_fn
    assert "await loadSalaryStats(seq)" in watch_fn
    assert watch_fn.count("if (seq !== salarySeq) return") >= 3, (
        "watch 的失败分支、族清单返回后与薪资图前都要校验序号"
    )
    assert watch_fn.index("if (seq !== salarySeq) return") < watch_fn.index("薪资筛选选项加载失败"), (
        "过期族清单请求失败会写到当前页面"
    )

    fam_fn = src.split("async function loadSalaryFamilies")[1].split("async function loadSalaryStats")[0]
    assert "seq = salarySeq" in fam_fn
    assert "if (seq !== salarySeq) return" in fam_fn
    assert fam_fn.index("if (seq !== salarySeq) return") < fam_fn.index("salaryFamilies.value = "), (
        "过期族清单会覆盖新筛选下的选项"
    )

    stats_fn = src.split("async function loadSalaryStats")[1].split("</script>")[0]
    assert "seq = salarySeq" in stats_fn
    assert "if (seq !== salarySeq) return" in stats_fn
    assert stats_fn.index("if (seq !== salarySeq) return") < stats_fn.index("salaryBaselineCities = new Set"), (
        "过期薪资响应会覆盖图表与披露数字"
    )

    load_all = src.split("async function loadAll()")[1].split("function mount")[0]
    assert "const salaryToken = ++salarySeq" in load_all
    assert "() => loadSalaryFamilies(undefined, salaryToken)" in load_all
    assert "if (salaryToken === salarySeq)" in load_all, "重载期间筛选已变仍会请求/写入旧薪资图"
    assert "await loadSalaryStats(salaryToken)" in load_all


def test_statistics_load_all_discards_stale_non_salary_responses():
    """C1/C2（gap-list #123）：切主题/换色板/刷新/重试并发触发 loadAll 时，旧平台/技能/城市响应不得回写。"""
    src = _stats_src()
    assert "let loadSeq = 0" in src

    load_all = src.split("async function loadAll()")[1].split("function mount")[0]
    assert "const seq = ++loadSeq" in load_all
    assert "Promise.allSettled(tasks.map(([, fn]) => fn(seq)))" in load_all
    assert load_all.index("if (seq !== loadSeq) return") < load_all.index("if (failed.length)"), (
        "过期 loadAll 仍会写错误条"
    )
    assert load_all.index("if (seq !== loadSeq) return", load_all.index("await loadSalaryStats")) < load_all.index(
        "if (failed.length)"
    ), "薪资图等待结束后还需再校验一次再写错误条"
    assert "if (seq === loadSeq) loading.value = false" in load_all, (
        "旧请求的 finally 会提前结束新请求的加载态"
    )

    for fn_name, next_marker in (
        ("loadPlatformStats", "async function loadSkillStats"),
        ("loadSkillStats", "async function loadCityStats"),
        ("loadCityStats", "async function loadSalaryFamilies"),
    ):
        assert f"async function {fn_name}(seq)" in src, f"{fn_name} 未接序号"
        block = src.split(f"async function {fn_name}")[1].split(next_marker)[0]
        assert block.count("if (seq !== loadSeq) return") >= 2, f"{fn_name} 在请求返回与 nextTick 后都要校验"
        assert block.index("await api.get") < block.index("if (seq !== loadSeq) return"), (
            f"{fn_name} 的序号校验必须在请求返回后"
        )
        assert block.index("if (seq !== loadSeq) return") < block.index("empty."), (
            f"{fn_name} 的过期响应仍会改空态并重绘"
        )
        assert block.index("if (seq !== loadSeq) return", block.index("await nextTick()")) < block.index(
            "mount("
        ), f"{fn_name} 在 nextTick 后挂载前还要再校验一次"

    stats_fn = src.split("async function loadSalaryStats")[1].split("</script>")[0]
    assert stats_fn.index("if (seq !== salarySeq) return", stats_fn.index("await nextTick()")) < stats_fn.index(
        "const bandColor"
    ), "nextTick 期间切了筛选，旧薪资图仍会覆盖新图"
