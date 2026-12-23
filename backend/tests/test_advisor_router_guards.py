# -*- coding: utf-8 -*-
"""Router / 测算面板入口守卫（第 97 轮整表走查）。

- LLM 返回字段类型不对（列表/数字）不能把 route 抛崩，应降级到规则或默认值；
- 三城问题在没 LLM 的规则兜底路径上同样要 reject，不能退化成闲聊问候或被截成两城；
- 测算入参的 inf（JSON 1e400）必须被 422 拦住，纯函数侧也不能 OverflowError。
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.routes.advisor import EstimateRequest
from services.advisor import decision
from services.advisor.agents import router
from services.advisor.requirement import required_gross


def test_router_tolerates_malformed_llm_field_types(monkeypatch):
    monkeypatch.setattr(router, "get_llm_by_type", lambda _kind: object())

    monkeypatch.setattr(router, "chat_json", lambda *a, **k: {
        "intent": "research", "job": ["后端开发"], "city_a": "杭州", "city_b": "郑州",
        "reply": "",
    })
    out = router.route("做后端，去杭州还是郑州")
    assert out["intent"] == "research"
    assert out["city_a"] == "杭州" and out["city_b"] == "郑州"

    monkeypatch.setattr(router, "chat_json", lambda *a, **k: {
        "intent": "chat", "job": "", "city_a": "", "city_b": "", "reply": 123,
    })
    out = router.route("你好")
    assert out["intent"] == "chat"
    assert out["chat_reply"], "非字符串 reply 应回落默认文案而不是抛 AttributeError"


@pytest.mark.parametrize("question", [
    "做后端开发，去杭州还是郑州还是南京",
    "做后端开发，去杭州、郑州还是南京",
    "做后端开发，去杭州还是南京、苏州",
])
def test_router_three_cities_rejected_without_llm(monkeypatch, question):
    monkeypatch.setattr(router, "get_llm_by_type", lambda _kind: None)
    monkeypatch.setattr(router, "chat_json", lambda *a, **k: None)

    out = router.route(question)
    assert out["intent"] == "reject"
    assert out["chat_reply"] == decision.MULTI_CITY_MSG

    # 两城正常放行；提老家城市作为背景的对比不能误判成三城
    two = router.route("做后端开发，去杭州还是郑州")
    assert two["intent"] == "research"
    context = router.route("老家在郑州，做后端开发，去杭州还是南京")
    assert context["intent"] == "research"
    assert (context["city_a"], context["city_b"]) == ("杭州", "南京")


def test_estimate_rejects_non_finite_inputs():
    with pytest.raises(ValidationError):
        EstimateRequest(rent=float("inf"), living=1000)

    out = required_gross(rent=float("inf"), living=1000)
    assert out["required_monthly_gross"] == 1000
    assert any("不是有限数字" in w for w in out["warnings"])
