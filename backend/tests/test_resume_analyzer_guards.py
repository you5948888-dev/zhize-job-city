# -*- coding: utf-8 -*-
"""简历分析与按 JD 优化的子链路守卫（第 91 轮，差距 #184/#185/#186）。

- #184：JD 解析成功但「优化建议 / 优化片段」生成失败时，接口仍返回
  `degraded=False`，空示例或通用建议被当正常模型结果展示；
- #185：`项目经验` 是常见简历标题，`_analyze_experience` 只认 `项目经历 / 项目描述`，
  导致项目数恒为 0、少加 10 分还提示「补充 2-3 个项目经历」；
- #186：`/upload-and-analyze` 在 async 路由里同步调用 PDF/Word 解析器，
  大文件解析期间整个事件循环被阻塞。
"""
import asyncio
import io
import json
import threading

from fastapi import UploadFile
from starlette.datastructures import Headers

import services.resume_analyzer_service as rss
from core.config import settings


class _SeqProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, messages, **kwargs):
        item = self.responses[self.calls]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return item


JD_JSON = json.dumps(
    {"required_skills": ["Python"], "preferred_skills": []},
    ensure_ascii=True,
)


def test_sub_call_failures_mark_degraded(monkeypatch):
    """#184：JD 成功但建议/片段生成失败，不能返回 degraded=False。"""
    monkeypatch.setattr(
        rss.resume_analyzer_service,
        "provider",
        _SeqProvider([
            JD_JSON,
            RuntimeError("suggest timeout"),
            RuntimeError("sections timeout"),
        ]),
    )
    result = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )
    data = result["data"]

    assert result["success"] is True
    assert data["degraded"] is True
    assert "suggest timeout" in data["degraded_reason"]
    assert "sections timeout" in data["degraded_reason"]
    assert data["optimization_suggestions"][0]["优化点"] == "补充Python技能"
    assert data["optimized_sections"] == {
        "skills_description": "", "project_description": "",
    }


def test_invalid_suggestion_payload_marks_degraded(monkeypatch):
    """#184：JD 与片段都正常，仅建议返回不可解析文本时也要标降级。"""
    sections = json.dumps(
        {"skills_description": "熟悉 Python", "project_description": "RAG 项目"},
        ensure_ascii=True,
    )
    monkeypatch.setattr(
        rss.resume_analyzer_service,
        "provider",
        _SeqProvider([JD_JSON, "not json", sections]),
    )
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )["data"]

    assert data["degraded"] is True
    assert "优化建议" in data["degraded_reason"]
    assert data["optimized_sections"]["skills_description"] == "熟悉 Python"
    assert data["optimization_suggestions"][0]["优化点"] == "补充Python技能"


def test_project_experience_heading_is_counted():
    """#185：简历写「项目经验」也要计入项目数，不能只认项目经历/项目描述。"""
    analysis = rss.resume_analyzer_service._analyze_experience(
        "3年工作经验\n项目经验：RAG 问答系统\n项目经历：Agent 平台\n项目描述：检索服务"
    )
    assert analysis["years_of_experience"] == 3
    assert analysis["project_count"] == 3


def test_upload_and_analyze_extracts_in_worker_thread(monkeypatch):
    """#186：上传分析的文件解析必须离开事件循环，丢进工作线程。"""
    from api.routes import resume_analysis

    seen = {}

    def fake_extract(content, file_ext):
        seen["thread"] = threading.current_thread()
        seen["file_ext"] = file_ext
        return "张三 本科 Python"

    async def fake_analyze(text):
        seen["text"] = text
        return {"success": True, "data": {"ok": True}}

    monkeypatch.setattr(resume_analysis, "extract_text_from_bytes", fake_extract)
    monkeypatch.setattr(resume_analysis.resume_analyzer_service, "analyze_resume", fake_analyze)
    monkeypatch.setattr(settings, "RESUME_MAX_FILE_SIZE", 1024 * 1024)

    upload = UploadFile(
        file=io.BytesIO(b"resume bytes"),
        filename="cv.txt",
        headers=Headers({"content-type": "text/plain"}),
    )
    result = asyncio.run(resume_analysis.upload_and_analyze_resume(upload, current_user=None))

    assert result["success"] is True
    assert seen["text"] == "张三 本科 Python"
    assert seen["file_ext"] == "txt"
    assert seen["thread"] is not threading.main_thread(), "解析仍在主线程（事件循环）里同步跑"


def test_malformed_suggestion_items_are_normalized(monkeypatch):
    """#187：建议数组混入 null/字符串/容器字段时，不能原样下发到前端模板。"""
    suggestions = json.dumps(
        [
            None,
            "补 Python",
            {"优化点": "补 Python", "当前问题": None, "优化建议": ["x"], "示例表述": 123},
            {"foo": "bar"},
            {"当前问题": "缺少项目", "优化建议": "补项目"},
        ],
        ensure_ascii=True,
    )
    sections = json.dumps(
        {"skills_description": "熟悉 Python", "project_description": "RAG 项目"},
        ensure_ascii=True,
    )
    monkeypatch.setattr(
        rss.resume_analyzer_service,
        "provider",
        _SeqProvider([JD_JSON, suggestions, sections]),
    )
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )["data"]

    assert data["optimization_suggestions"] == [
        {"优化点": "补 Python", "当前问题": "", "优化建议": "", "示例表述": "123"},
        {"优化点": "优化建议", "当前问题": "缺少项目", "优化建议": "补项目", "示例表述": ""},
    ]
    assert data["degraded"] is False
    for suggestion in data["optimization_suggestions"]:
        assert all(isinstance(v, str) for v in suggestion.values())


def test_invalid_suggestion_items_fall_back_and_mark_degraded(monkeypatch):
    """#187：建议全为 null/字符串时按不可解析降级，回退到缺失技能建议。"""
    sections = json.dumps(
        {"skills_description": "熟悉 Python", "project_description": "RAG 项目"},
        ensure_ascii=True,
    )
    monkeypatch.setattr(
        rss.resume_analyzer_service,
        "provider",
        _SeqProvider([JD_JSON, json.dumps([None, "补 Python"]), sections]),
    )
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )["data"]

    assert data["degraded"] is True
    assert "优化建议" in data["degraded_reason"]
    assert data["optimization_suggestions"][0]["优化点"] == "补充Python技能"
    assert data["optimized_sections"]["skills_description"] == "熟悉 Python"


def test_malformed_optimized_sections_are_normalized_or_degraded(monkeypatch):
    """#187：片段字段非字符串/多余键要归一，两字段全不可用要标降级。"""
    valid_suggestions = json.dumps(
        [{"优化点": "补 Python", "当前问题": "", "优化建议": "", "示例表述": ""}],
        ensure_ascii=True,
    )
    provider = _SeqProvider([
        JD_JSON,
        valid_suggestions,
        json.dumps(
            {"skills_description": {"x": 1}, "project_description": None, "extra": "bad"},
            ensure_ascii=True,
        ),
    ])
    monkeypatch.setattr(rss.resume_analyzer_service, "provider", provider)
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )["data"]

    assert data["optimized_sections"] == {
        "skills_description": "", "project_description": "",
    }
    assert data["degraded"] is True
    assert "优化片段" in data["degraded_reason"]

    provider.responses = [
        JD_JSON,
        valid_suggestions,
        json.dumps(
            {"skills_description": "熟悉 Python", "project_description": ["x"], "extra": "bad"},
            ensure_ascii=True,
        ),
    ]
    provider.calls = 0
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Go 后端", "岗位：熟悉 Python"
        )
    )["data"]

    assert data["optimized_sections"] == {
        "skills_description": "熟悉 Python", "project_description": "",
    }
    assert data["degraded"] is False


def test_match_rate_none_when_jd_missing_one_skill_dimension(monkeypatch):
    """#188：JD 未写必备技能时匹配率是 None 而非 0.0，与加分技能为空时对称。"""
    analysis = rss.resume_analyzer_service._match_resume_with_jd(
        "Python", {"required_skills": [], "preferred_skills": ["Python"]}
    )
    assert analysis["available"] is True
    assert analysis["required_match_rate"] is None
    assert analysis["preferred_match_rate"] == 100.0
    assert analysis["overall_match_score"] == 30.0

    empty = rss.resume_analyzer_service._match_resume_with_jd(
        "Python", {"required_skills": [], "preferred_skills": []}
    )
    assert empty["available"] is False
    assert empty["required_match_rate"] is None
    assert empty["preferred_match_rate"] is None
    assert empty["overall_match_score"] is None
    assert empty["note"]

    jd = json.dumps(
        {"required_skills": [], "preferred_skills": ["Python"]},
        ensure_ascii=True,
    )
    suggestions = json.dumps(
        [{"优化点": "补 Python", "当前问题": "", "优化建议": "", "示例表述": ""}],
        ensure_ascii=True,
    )
    sections = json.dumps(
        {"skills_description": "熟悉 Python", "project_description": "RAG 项目"},
        ensure_ascii=True,
    )
    monkeypatch.setattr(
        rss.resume_analyzer_service,
        "provider",
        _SeqProvider([jd, suggestions, sections]),
    )
    data = asyncio.run(
        rss.resume_analyzer_service.optimize_resume_for_job(
            "简历 Python", "岗位：了解 Python"
        )
    )["data"]

    assert data["match_analysis"]["required_match_rate"] is None
    assert data["match_analysis"]["preferred_match_rate"] == 100.0
    assert data["match_score"] == 30.0
    assert data["degraded"] is False
