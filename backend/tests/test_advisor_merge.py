# -*- coding: utf-8 -*-
"""多智能体（城市择居研究）的合并与并发守卫测试。

这里锁的是「多 agent 往同一份状态写数据」的正确性：
LangGraph 中若字段没有 reducer，后写的节点会**整体覆盖**前一个节点的成果，
而这类 bug 在串行执行时往往看不出来（每个节点都返回全量），一旦并行就丢数据。
"""
import time

import pytest

from services.advisor.graph.state import (
    CityCost,
    IncomeResult,
    JobPosting,
    State,
    merge_citations,
    merge_costs,
    merge_incomes,
    merge_jobs,
)
from services.advisor.tools.concurrency import map_cities


# ==================== 状态合并器 ====================

def test_merge_jobs_replaces_refreshed_city_only():
    """重做只替换「本次重新采集到的城市」，另一个城市的数据必须原样保留。"""
    old = [
        JobPosting(city="杭州", company="A", url="u1"),
        JobPosting(city="郑州", company="B", url="u2"),
    ]
    new = [JobPosting(city="杭州", company="C", url="u3")]

    merged = merge_jobs(old, new)

    assert [j.company for j in merged if j.city == "杭州"] == ["C"]
    assert [j.company for j in merged if j.city == "郑州"] == ["B"]


def test_merge_jobs_edge_cases():
    a = [JobPosting(city="杭州", company="A")]
    assert merge_jobs(a, []) == a
    assert merge_jobs([], a) == a
    assert merge_jobs([], []) == []


def test_merge_costs_is_field_level():
    """
    核心守卫：rent 与 living 由两个不同步骤采集，合并必须是**字段级**的。

    若退化成整体覆盖，living 步骤会把 rent 步骤刚采到的租金清零，
    最终报告中可支配收入会凭空多出一笔租金。
    """
    rent_step = [
        CityCost(city="杭州", rent=3500, rent_estimated=False),
        CityCost(city="郑州", rent=1200, rent_estimated=False),
    ]
    living_step = [
        CityCost(city="杭州", living=2500, living_estimated=True),
        CityCost(city="郑州", living=1800, living_estimated=False),
    ]

    merged = merge_costs(rent_step, living_step)
    hz = next(c for c in merged if c.city == "杭州")
    zz = next(c for c in merged if c.city == "郑州")

    assert (hz.rent, hz.living) == (3500, 2500)
    assert (zz.rent, zz.living) == (1200, 1800)

    # 顺序无关：先 living 后 rent 也要得到同样结果
    reversed_merged = merge_costs(living_step, rent_step)
    hz2 = next(c for c in reversed_merged if c.city == "杭州")
    assert (hz2.rent, hz2.living) == (3500, 2500)


def test_merge_costs_does_not_overwrite_with_zero():
    """无效值（0）不能覆盖已有值，否则重做失败会抹掉上一次的成果。"""
    existing = [CityCost(city="杭州", rent=3500, living=2500)]
    failed_retry = [CityCost(city="杭州", rent=0, living=0)]

    merged = merge_costs(existing, failed_retry)
    hz = merged[0]
    assert (hz.rent, hz.living) == (3500, 2500)


def test_merge_incomes_keeps_latest_per_city():
    merged = merge_incomes(
        [IncomeResult(city="杭州", conservative=1000), IncomeResult(city="郑州", conservative=500)],
        [IncomeResult(city="杭州", conservative=2000)],
    )
    assert next(i for i in merged if i.city == "杭州").conservative == 2000
    assert next(i for i in merged if i.city == "郑州").conservative == 500


def test_merge_citations_dedupes_by_url():
    """重做会让同一批引用反复进入状态，必须按 url 去重。"""
    batch = [{"title": "a", "url": "http://1"}, {"title": "b", "url": "http://2"}]
    assert len(merge_citations(batch, batch)) == 2

    more = merge_citations(batch, [{"title": "a2", "url": "http://1"}, {"title": "c", "url": "http://3"}])
    assert len(more) == 3


def test_merge_citations_drops_empty_url():
    """无链接的引用在报告里本来就被过滤掉，不该占用状态。"""
    assert merge_citations([{"title": "x", "url": ""}], []) == []


def test_state_declares_reducers_for_shared_lists():
    """
    契约守卫：跨节点共享的列表字段必须声明 reducer。

    漏掉任何一个，都会退化成「后写覆盖」，而串行执行时看不出来。
    """
    import typing

    shared = {"jobs", "costs", "incomes", "citations", "logs"}
    for name in shared:
        hint = State.__annotations__[name]
        assert typing.get_origin(hint) is typing.Annotated or hasattr(hint, "__metadata__"), (
            f"状态字段 {name} 缺少 reducer，多节点写入会互相覆盖"
        )
        assert typing.get_args(hint)[1:], f"状态字段 {name} 的 Annotated 未挂合并函数"


# ==================== 两城并发 ====================

def test_map_cities_runs_in_parallel():
    """两个 0.3s 的任务并行执行总耗时应在 0.45s 以内（串行会是 0.6s）。"""
    def slow(x):
        time.sleep(0.3)
        return x * 2

    start = time.monotonic()
    result = map_cities(slow, [1, 2], label="test/")
    elapsed = time.monotonic() - start

    assert result == [2, 4]
    assert elapsed < 0.45, f"未实际并行，耗时 {elapsed:.2f}s"


def test_map_cities_isolates_failures():
    """一个城市抛异常时，另一个城市的数据必须照常返回。"""
    def boom(x):
        if x == 2:
            raise RuntimeError("boom")
        return x

    assert map_cities(boom, [1, 2], label="test/") == [1, None]


def test_map_cities_preserves_order():
    """并行返回顺序必须与输入一致，否则城市与数据的对应关系会错位。"""
    def slow(x):
        time.sleep(0.05 * (3 - x))
        return x

    assert map_cities(slow, [1, 2, 3], label="test/") == [1, 2, 3]


def test_map_cities_empty_and_single():
    assert map_cities(lambda x: x, [], label="t/") == []
    assert map_cities(lambda x: x * 2, [5], label="t/") == [10]
