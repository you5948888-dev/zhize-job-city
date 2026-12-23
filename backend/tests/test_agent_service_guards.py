# -*- coding: utf-8 -*-
"""Agent 主链路守卫（第 86 轮，gap-list #169/#170/#171）。

- #169 岗位类型分组未归一：`_tool_count_jobs` / `_tool_salary_stats` 的 job_type
  分支按库内原始值分组，与仪表盘/筛选的 canonical_job_type 口径不一致；
- #170 `_execute_tool` 把异常原文（可能含 SQL/表名）回填进 LLM 上下文；
- #171 `_parse_tool_call` 代码块分支不校验 `"tool"` 字段，普通 JSON 回答被误判为工具调用。
"""
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from database.session import Base
from models.job import Job
from services import agent_service


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _job(title, job_type, lo=10000, hi=20000, months=12, i=0):
    return Job(
        platform="BOSS直聘",
        job_title=title,
        company=f"C{i}",
        city="北京",
        job_type=job_type,
        salary_min=lo,
        salary_max=hi,
        salary_months=months,
        created_at=datetime(2026, 12, 1, 10, 0, 0),
    )


# ==================== 1. 岗位类型分组归并（#169） ====================

def test_count_jobs_job_type_merges_legacy_aliases_and_drops_blank(db):
    """「全职/远程→社招」「合同工→外包」必须合并，空串不能成为分组。"""
    db.add_all([
        _job("A", "全职", i=1),
        _job("B", "社招", i=2),
        _job("C", "远程", i=3),
        _job("D", "合同工", i=4),
        _job("E", "外包", i=5),
        _job("F", "", i=6),
    ])
    db.commit()

    out = agent_service._tool_count_jobs(db, group_by="job_type")

    assert out["groups"] == [
        {"name": "社招", "count": 3},
        {"name": "外包", "count": 2},
    ]
    assert out["total_groups"] == 2


def test_salary_stats_job_type_merges_legacy_aliases(db):
    """薪资统计同样按规范类型合并后再算均值，空类型不输出。"""
    db.add_all([
        _job("A", "全职", 10000, 20000, i=1),
        _job("B", "社招", 10000, 20000, i=2),
        _job("C", "合同工", 20000, 30000, i=3),
        _job("D", "外包", 20000, 30000, i=4),
        _job("E", "", 30000, 40000, i=5),
    ])
    db.commit()

    out = agent_service._tool_salary_stats(db, group_by="job_type")
    by_name = {s["name"]: s for s in out["stats"]}

    assert set(by_name) == {"社招", "外包"}
    assert by_name["社招"]["count"] == 2
    assert by_name["社招"]["avg_min"] == 10000
    assert by_name["社招"]["avg_max"] == 20000
    assert by_name["外包"]["count"] == 2
    assert by_name["外包"]["avg_min"] == 20000
    assert by_name["外包"]["avg_max"] == 30000


# ==================== 2. 工具异常不向 LLM 泄露原文（#170） ====================

def test_execute_tool_error_hides_internal_exception(monkeypatch):
    """内部异常只写日志；返回给 LLM 的错误只能是通用文案。"""
    warnings = []

    def boom(db, **kwargs):
        raise RuntimeError("no such column: jobs.secret_token; SQL=SELECT * FROM jobs")

    monkeypatch.setitem(agent_service.TOOLS["search_jobs"], "func", boom)
    monkeypatch.setattr(
        agent_service.logger, "warning",
        lambda *args, **kwargs: warnings.append(args[0]),
    )

    out = agent_service._execute_tool({"tool": "search_jobs", "arguments": {}}, None)

    assert out["tool"] == "search_jobs"
    assert "工具执行失败" in out["error"]
    for leaked in ("secret_token", "SQL", "no such column"):
        assert leaked not in out["error"]
    assert any("secret_token" in str(w) for w in warnings), "原文必须保留在服务端日志"


# ==================== 3. 非工具 JSON 不能误判为工具调用（#171） ====================

def test_parse_tool_call_ignores_plain_json_code_block():
    """只有带 tool 字段的对象才是工具调用；普通 JSON 代码块应返回 None。"""
    plain = '```json\n{"name": "张三", "skills": ["Python"]}\n```'
    assert agent_service._parse_tool_call(plain) is None
    assert agent_service._parse_tool_call('{"answer": 42}') is None

    real = '```json\n{"tool": "count_jobs", "arguments": {"group_by": "city"}}\n```'
    assert agent_service._parse_tool_call(real) == {
        "tool": "count_jobs",
        "arguments": {"group_by": "city"},
    }


# ==================== 4. Agent 收尾流式阶段（#172） ====================

class _FakeProvider:
    """只实现 chat / chat_stream，记录每次实际发送的 messages。"""

    def __init__(self, chat_response, stream_tokens=None, stream_error=None):
        self.chat_response = chat_response
        self.stream_tokens = stream_tokens or []
        self.stream_error = stream_error
        self.chat_calls = []
        self.stream_calls = []

    def chat(self, messages, **kwargs):
        self.chat_calls.append(list(messages))
        return self.chat_response

    def chat_stream(self, messages, **kwargs):
        self.stream_calls.append(list(messages))
        if self.stream_error:
            raise self.stream_error
        yield from self.stream_tokens


def test_agent_final_stream_error_yields_agent_error_text(monkeypatch):
    """收尾流式模型失败必须给 AGENT_ERROR_TEXT，不能把 ModelCallException 冒出去。"""
    from core.config import settings
    from core.exceptions import ModelCallException

    fake = _FakeProvider(
        '{"tool": "nope", "arguments": {}}',
        stream_error=ModelCallException("gateway timeout"),
    )
    errors = []
    monkeypatch.setattr(settings, "AGENT_MAX_ITERATIONS", 1)
    monkeypatch.setattr(agent_service, "get_provider", lambda name: fake)
    monkeypatch.setattr(agent_service.logger, "error", lambda *a, **k: errors.append(a[0]))

    tokens = list(agent_service.agent_chat_stream(None, "q", [], model_name="test"))

    assert tokens == [agent_service.AGENT_ERROR_TEXT]
    assert any("收尾流式" in str(e) for e in errors)


def test_agent_final_stream_prompt_counted_in_usage(monkeypatch):
    """收尾流式调用的完整上下文 prompt 必须进入 usage，否则 Agent 成本被低估。"""
    from core.config import settings

    chat_response = '{"tool": "nope", "arguments": {}}'
    fake = _FakeProvider(chat_response, stream_tokens=["答", "案"])
    monkeypatch.setattr(settings, "AGENT_MAX_ITERATIONS", 1)
    monkeypatch.setattr(agent_service, "get_provider", lambda name: fake)

    usage = {}
    tokens = list(
        agent_service.agent_chat_stream(None, "q", [], model_name="test", usage=usage)
    )

    assert "".join(tokens) == "答案"
    assert len(fake.chat_calls) == 1 and len(fake.stream_calls) == 1
    expected_prompt = sum(
        len(m.get("content") or "")
        for call in (fake.chat_calls[0], fake.stream_calls[0])
        for m in call
    )
    assert usage["llm_calls"] == 2
    assert usage["prompt_chars"] == expected_prompt
    assert usage["completion_chars"] == len(chat_response)
