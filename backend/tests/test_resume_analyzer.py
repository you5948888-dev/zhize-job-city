# -*- coding: utf-8 -*-
"""
简历分析 / 按 JD 优化的守卫。

第 41 轮取证时发现的三个问题，全部在此锁定：

1) **LLM 全线死代码**：`resume_analyzer_service` 四处调用 `await provider.generate(prompt)`，
   而 Provider 抽象层只有 `chat(messages, ...)` / `chat_stream*` —— 没有 `generate`。
   调用当场 AttributeError，四处又都被 `except Exception` 兜成「降级」，
   于是「简历分析」的模型建议、「按 JD 优化」的结论**从未产出过一次**，
   接口还稳定返回 `success=True`。教训：except 里什么都不记，等于把断线藏起来。

2) **技能子串误判**：`s.lower() in content` 会把 `Go` 判进 `Django` / `Google`，
   技能数与简历评分一起虚高。

3) **降级输出 0 分**：JD 没解析出技能时，`0/1=0%` 被当成「完全不匹配」画成红色进度条。
   0 是一个结论，null 才是「没有依据」。

全部用例走 stub provider，不依赖真实模型。
"""
import asyncio
import json
from pathlib import Path

import pytest

import services.resume_analyzer_service as rss

# utf-8-sig：源码带 BOM，ast.parse 遇到 U+FEFF 会直接 SyntaxError
SRC = Path(rss.__file__).read_text(encoding="utf-8-sig")
FRONTEND_VUE = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "views" / "ResumeOptimizer.vue"
)


class RecordingProvider:
    """最小的 Provider 替身：只实现 `chat(messages, ...)`，与真实抽象层一致。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def chat(self, messages, temperature=0.7, max_tokens=2048):
        self.calls.append(
            {"messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        )
        return self.handler(messages[-1]["content"])

    @property
    def last_user_prompt(self):
        return self.calls[-1]["messages"][-1]["content"]


def _install(monkeypatch, handler):
    provider = RecordingProvider(handler)
    monkeypatch.setattr(rss.resume_analyzer_service, "provider", provider)
    return provider


def _flat_skills(analysis):
    out = []
    for skills in analysis["found_skills"].values():
        out.extend(skills)
    return out


# ---------------------------------------------------------------- 1. LLM 调用约定


def test_no_call_site_uses_nonexistent_generate():
    """
    守卫：Provider 没有 `generate`，再写回去就是又一次静默全空。

    用 AST 找真实的属性调用，而不是字符串 grep —— 模块 docstring 里就复述了这个
    历史缺陷（"provider.generate(prompt)"），grep 会把说明文字当成代码。
    """
    import ast

    # `self.provider.chat` 是作为参数传给 asyncio.to_thread 的，不是直接 Call，
    # 所以统计全部属性访问，而不是只统计 Call.func
    attrs = {
        node.attr
        for node in ast.walk(ast.parse(SRC))
        if isinstance(node, ast.Attribute)
    }

    assert "generate" not in attrs, f"Provider 只有 chat/chat_stream，源码里却访问了：{sorted(attrs)}"
    assert "chat" in attrs, "LLM 调用应当走 provider.chat"


def test_llm_call_runs_in_worker_thread():
    """
    守卫：`provider.chat` 是同步 httpx，直接在 async 函数里 await 会把事件循环
    堵满整个模型响应时间（推理模型可达数十秒）。必须经 asyncio.to_thread。
    """
    assert "asyncio.to_thread(" in SRC
    assert "self.provider.chat" in SRC
    assert "await self.provider.chat(" not in SRC


def test_analyze_surfaces_llm_tips_and_passes_messages(monkeypatch):
    """模型建议必须真的出现在返回里，且入参是 messages 列表（不是裸 prompt 串）。"""
    provider = _install(monkeypatch, lambda prompt: "1. 把量化成果写进项目\n2. 技能按熟练度分层")

    result = asyncio.run(rss.resume_analyzer_service.analyze_resume("张三 本科 Python 3年经验"))
    data = result["data"]

    assert result["success"] is True
    assert data["tips_source"] == "llm"
    assert data["degraded"] is False
    assert any("量化成果写进项目" in tip for tip in data["optimization_tips"]), (
        "模型建议没有并入 optimization_tips，说明 LLM 分支又走了空"
    )

    messages = provider.calls[0]["messages"]
    assert isinstance(messages, list) and messages[0]["role"] == "system"
    assert messages[-1]["role"] == "user"


def test_analyze_degrades_visibly_when_model_fails(monkeypatch):
    """模型挂了要明说「以下仅为规则检查结果」，不能让用户以为简历只值两条建议。"""

    def boom(prompt):
        raise RuntimeError("内网模型不可用")

    _install(monkeypatch, boom)

    data = asyncio.run(rss.resume_analyzer_service.analyze_resume("张三 本科 Python"))["data"]

    assert data["degraded"] is True
    assert data["tips_source"] == "rules"
    assert "内网模型不可用" in data["degraded_reason"]
    assert data["optimization_tips"], "降级仍应保留规则建议"


def test_optimize_full_chain_with_stub_model(monkeypatch):
    """按 JD 优化：JD 解析 → 匹配 → 建议 → 示例，四段都要有内容。"""

    jd_json = json.dumps(
        {
            "required_skills": ["Python", "Go"],
            "preferred_skills": ["RAG"],
            "experience_requirements": "3 年以上",
            "education_requirements": "本科及以上",
            "key_responsibilities": ["后端开发"],
            "job_highlights": ["AI 方向"],
        },
        ensure_ascii=False,
    )
    suggestions = json.dumps(
        [{"优化点": "补充 RAG 实践", "当前问题": "无", "优化建议": "加一个检索项目", "示例表述": "负责 RAG 全链路"}],
        ensure_ascii=False,
    )
    sections = json.dumps(
        {"skills_description": "精通 Python 后端开发", "project_description": "主导 RAG 检索优化"},
        ensure_ascii=False,
    )

    def handler(prompt):
        if "岗位JD" in prompt:
            return jd_json
        if "针对性的优化建议" in prompt:
            return suggestions
        if "优化后的技能描述" in prompt:
            return sections
        return "1"

    _install(monkeypatch, handler)

    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "李四 Python 后端，用 Django 写接口", "岗位：熟悉 Python、Go，了解 RAG"
        )
    )["data"]

    assert data["jd_requirements"]["required_skills"] == ["Python", "Go"]
    assert data["optimization_suggestions"][0]["优化点"] == "补充 RAG 实践"
    assert data["optimized_sections"]["skills_description"] == "精通 Python 后端开发"
    assert data["degraded"] is False


# ---------------------------------------------------------------- 2. 技能词边界


@pytest.mark.parametrize(
    "text,skill,expected",
    [
        ("我用 Django 写后端", "Go", False),
        ("负责 Google Ads 投放", "Go", False),
        ("主力语言 Go，也写 Django", "Go", True),
        ("只写 JavaScript", "Java", False),
        ("熟悉 JavaScript 与 Java", "Java", True),
        ("C++ 与 C# 都写过", "C++", True),
        ("做过 TensorFlow 模型", "TensorFlow", True),
    ],
)
def test_skill_boundary_match(text, skill, expected):
    found = _flat_skills(rss.resume_analyzer_service._analyze_skills(text))
    assert (skill in found) is expected, f"{text!r} 中 {skill} 的判定错误：{found}"


def test_django_does_not_inflate_skill_count():
    """简历只写 Django 时技能数不该凭空多一个 Go（评分也跟着虚高）。"""
    analysis = rss.resume_analyzer_service._analyze_skills("张三 本科 技能：Python Java Django MySQL")
    assert analysis["total_skills_count"] == 4
    assert "Go" not in _flat_skills(analysis)


def test_match_uses_boundary_not_substring():
    """JD 要求 Go、简历只写了 Django —— 不能算命中。"""
    requirements = {"required_skills": ["Python", "Go"], "preferred_skills": []}
    analysis = rss.resume_analyzer_service._match_resume_with_jd(
        "Python 后端，用 Django 写接口", requirements
    )
    assert analysis["matched_required_skills"] == ["Python"]
    assert analysis["missing_required_skills"] == ["Go"]


# ---------------------------------------------------------------- 3. 降级不撒谎


def test_degraded_jd_reports_unavailable_instead_of_zero(monkeypatch):
    """JD 解析不出来时：match_score 为 None、比率全 None，绝不返回 0。"""

    def boom(prompt):
        raise RuntimeError("模型不可用")

    _install(monkeypatch, boom)

    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job("简历 Python", "岗位：熟悉 FastAPI")
    )["data"]

    assert data["degraded"] is True
    assert "模型不可用" in data["degraded_reason"]
    assert data["match_score"] is None, "0 会被前端画成「完全不匹配」的红色进度条"
    assert data["match_analysis"]["available"] is False
    assert data["match_analysis"]["required_match_rate"] is None
    assert data["match_analysis"]["preferred_match_rate"] is None
    assert data["match_analysis"]["note"], "要说明为什么不可用"


def test_missing_preferred_skills_does_not_drag_score_down(monkeypatch):
    """JD 只写必备技能时，不能把「没有加分技能」当成「加分技能一个都不会」。"""
    _install(
        monkeypatch,
        lambda prompt: json.dumps(
            {"required_skills": ["Python"], "preferred_skills": []}, ensure_ascii=False
        ),
    )

    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job("简历 Python", "岗位：Python")
    )["data"]

    assert data["match_analysis"]["available"] is True
    assert data["match_analysis"]["required_match_rate"] == 100.0
    assert data["match_analysis"]["preferred_match_rate"] is None
    assert data["match_score"] == 70.0, "无加分技能时权重应只落在必备技能上"


def test_optimized_sections_use_empty_string_not_sentinel(monkeypatch):
    """「待生成」这种哨兵值会漏进复制/导出的文本里，改用空串。"""

    def boom(prompt):
        raise RuntimeError("模型不可用")

    _install(monkeypatch, boom)

    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job("简历 Python", "岗位：Python")
    )["data"]

    assert data["optimized_sections"] == {"skills_description": "", "project_description": ""}


# ---------------------------------------------------------------- 4. 前端契约


def test_frontend_does_not_paint_unavailable_score_as_zero():
    """
    守卫：匹配度不可用时不能渲染 0% 进度条。
    `:percentage="optimizeResult.match_score"` 直接绑 null 会被 Element 画成 0。
    """
    src = FRONTEND_VUE.read_text(encoding="utf-8")
    assert "hasMatchScore" in src
    assert 'v-if="hasMatchScore"' in src
    assert ":percentage=\"optimizeResult.match_score\"" in src, "进度条仍应在有分数时渲染"
    assert "fmtRate" in src, "比率为 null 时不能显示 null%"
    assert "!== '待生成'" not in src, "后端不再返回该哨兵，前端判断也要改成真值"


def test_optimize_normalizes_malformed_skill_fields(monkeypatch):
    """A1/F3（gap-list #140）：技能字段是字符串或对象数组时要归一，不能逐字符展示或整次崩掉。"""
    jd_json = json.dumps(
        {
            "required_skills": "Python, Go",
            "preferred_skills": [{"name": "RAG"}, "Docker", None, 123, "RAG"],
        },
        ensure_ascii=False,
    )
    suggestions = json.dumps(
        [{"优化点": "补充 Go", "当前问题": "无", "优化建议": "补项目", "示例表述": "用 Go"}],
        ensure_ascii=False,
    )
    sections = json.dumps(
        {"skills_description": "熟悉 Python", "project_description": "RAG 项目"},
        ensure_ascii=False,
    )

    def handler(prompt):
        if "岗位JD" in prompt:
            return jd_json
        if "针对性的优化建议" in prompt:
            return suggestions
        if "优化后的技能描述" in prompt:
            return sections
        return ""

    _install(monkeypatch, handler)

    result = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "李四 Python 后端，了解 RAG", "岗位：熟悉 Python、Go，了解 RAG"
        )
    )
    assert result["success"] is True, result.get("error")
    data = result["data"]
    jd = data["jd_requirements"]
    assert jd["required_skills"] == ["Python", "Go"], "字符串技能会被逐字符拆成标签"
    assert jd["preferred_skills"] == ["RAG", "Docker"], "对象/非法项未归一或未去重"
    assert data["match_analysis"]["available"] is True
    assert data["match_analysis"]["required_match_rate"] == 50.0
    assert data["match_analysis"]["matched_required_skills"] == ["Python"]
    assert data["match_analysis"]["missing_required_skills"] == ["Go"]


def test_optimize_marks_missing_skill_fields_with_actionable_degraded_reason(monkeypatch):
    """A3/F1（gap-list #141）：JD 无技能字段时 degraded 必须带原因，不能留给前端误报模型不可用。"""
    jd_json = json.dumps(
        {"experience_requirements": "3 年", "key_responsibilities": ["后端开发"]},
        ensure_ascii=False,
    )

    def handler(prompt):
        if "岗位JD" in prompt:
            return jd_json
        if "针对性的优化建议" in prompt:
            return "[]"
        if "优化后的技能描述" in prompt:
            return "{}"
        return ""

    _install(monkeypatch, handler)

    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Python", "岗位：后端开发，3 年经验"
        )
    )["data"]

    assert data["degraded"] is True
    assert data["degraded_reason"], "degraded 为真但原因为空，前端会误报「模型服务不可用」"
    assert "技能要求" in data["degraded_reason"]
    assert data["match_score"] is None
    assert data["jd_requirements"]["degraded"] is True
