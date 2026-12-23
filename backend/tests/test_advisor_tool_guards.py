# -*- coding: utf-8 -*-
"""城市择居 · 多源搜索与本地岗位库工具层守卫（第 96 轮整表走查）。

- 搜索并发度 env 写错不能让整轮研究抛 ValueError；
- 两城并行时 jobdb 首次连接必须串行，否则各建一条连接、一条泄漏；
- 空城市名不能退化成 `LIKE '%%'` 把全国岗位当成本城样本。
"""
from __future__ import annotations

import sys
import threading
import time
import types

from services.advisor.tools import jobdb, search


def test_multi_search_invalid_workers_falls_back(monkeypatch):
    def fake_env(k, d=None):
        if k == "SEARCH_PARALLEL_QUERIES":
            return "true"
        if k == "SEARCH_QUERY_WORKERS":
            return "abc"
        return d or ""

    monkeypatch.setattr(search, "get_env", fake_env)
    monkeypatch.setattr(search, "web_search", lambda q, n=5: [
        {"title": q, "url": f"https://a.com/{q}", "content": "x", "engine": "deepseek"},
    ])
    rows = search.multi_search(["后端", "前端"], 5)
    assert {r["url"] for r in rows} == {"https://a.com/后端", "https://a.com/前端"}


def test_jobdb_connect_serializes_concurrent_first_connect(monkeypatch):
    calls = []

    class FakeConn:
        def ping(self):
            return None

        def close(self):
            return None

    def fake_connect(**kwargs):
        calls.append(kwargs)
        time.sleep(0.08)
        return FakeConn()

    monkeypatch.setitem(sys.modules, "pymysql", types.SimpleNamespace(connect=fake_connect))
    monkeypatch.setattr(jobdb, "_conn", None)
    monkeypatch.setattr(jobdb, "_unavailable", False)
    monkeypatch.setattr(jobdb, "get_env",
                        lambda k, d=None: "true" if k == "JOB_DB_ENABLED" else (d or ""))
    barrier = threading.Barrier(2)
    got = []

    def worker():
        barrier.wait()
        got.append(jobdb._connect())

    ts = [threading.Thread(target=worker) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=5)

    assert len(calls) == 1, "并发首次连接只能建一条连接"
    assert len(got) == 2 and got[0] is got[1]


def test_jobdb_empty_city_does_not_query(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise AssertionError("空城市不应触发数据库连接/查询")

    monkeypatch.setattr(jobdb, "_connect", boom)
    assert jobdb.query_jobs("后端", "") == []
    out = jobdb.stats_jobs("后端", "   ")
    assert out["n"] == 0 and out["sufficient"] is False
    assert calls == [], f"空城市仍触发了查询 {len(calls)} 次"
