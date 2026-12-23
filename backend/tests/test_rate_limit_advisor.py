# -*- coding: utf-8 -*-
"""择居接口的限流口径（v2.9.1）。

事故形状（app.log 实测，17:43:37 起）：页面切走时残留的轮询每 3 秒打一次
`/api/advisor/research/status`（20 次/分钟），而 `/api/advisor` 全前缀只有 10 次/分钟，
于是 429 连成一片 —— 连 `/health`、`/reports`、甚至 `POST /research` 一起被锁死，
表现为「研究还在后台正常跑，但页面接不回进度、点开始也没反应」。

根因不是「额度太小」而是「口径混在一起」：status 是只读探针，不调 LLM、不花搜索额度，
和「发起一次研究」不是一个成本。这组用例钉住拆分结果，防止后面又被合并回一条规则。
"""
from api.middleware.rate_limit import _match_rule


def test_status_probe_has_its_own_wide_quota():
    prefix, limit = _match_rule("/api/advisor/research/status")
    assert prefix == "/api/advisor/research/status", "status 被更宽的 /api/advisor 规则吃掉了"
    # 3 秒一次轮询 = 20 次/分钟，额度必须明显高于它
    assert limit >= 120


def test_stream_and_health_are_not_on_the_research_quota():
    assert _match_rule("/api/advisor/research/stream")[0] == "/api/advisor/research/stream"
    assert _match_rule("/api/advisor/health")[0] == "/api/advisor/health"
    assert _match_rule("/api/advisor/reports/2501")[0] == "/api/advisor/reports"


def test_launching_research_keeps_the_strict_quota():
    """发起研究最贵（20 多次搜索 + 十几次 LLM），不能被放宽。"""
    assert _match_rule("/api/advisor/research") == ("/api/advisor", 10)
    assert _match_rule("/api/advisor/estimate") == ("/api/advisor", 10)


def test_stream_does_not_widen_post_research():
    """回归点：规则若写成 "/api/advisor/research"，POST 发起研究会被一起放宽到 30。"""
    _, limit = _match_rule("/api/advisor/research/stream")
    assert limit < 120
    assert _match_rule("/api/advisor/research")[1] == 10
