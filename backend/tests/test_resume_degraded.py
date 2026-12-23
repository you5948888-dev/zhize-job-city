# -*- coding: utf-8 -*-
"""
简历解析的离线降级守卫。

要求：LLM 不可用（断网 / 内网模型挂了）时，
简历解析不能整条链路失败，而要降级为规则解析，并**明确标注这是降级结果**。

测试通过 monkeypatch 把 LLM 调用替换成固定抛错的 stub，
等价于"断网"场景，不依赖任何真实模型。
"""
import pytest

import services.resume_service as rs

SAMPLE = """张三
电话：13800138000
邮箱：zhangsan@example.com
学历：本科
3年 Python 后端开发经验
期望城市：北京/上海
技能：Python、Django、MySQL、Redis
"""


@pytest.fixture
def resume_file(tmp_path):
    p = tmp_path / "resume.txt"
    # 重复三次确保正文长度 > 50，满足解析下限
    p.write_text(SAMPLE * 3, encoding="utf-8")
    return str(p)


def test_llm_failure_falls_back_to_rules(monkeypatch, resume_file):
    """模型不可用 → 走规则解析，仍产出可用信息并标注降级。"""

    def boom(*args, **kwargs):
        raise RuntimeError("内网模型不可用")

    monkeypatch.setattr(rs, "parse_resume_with_llm", boom)

    result = rs.parse_resume(resume_file, "txt")

    assert result["degraded"] is True, "降级必须被标记出来，否则前端会把规则结果当 AI 结果"
    assert "内网模型不可用" in result["degraded_reason"]
    assert result["status"] == "parsed_degraded"

    # 规则解析仍应拿到能确定的信息
    assert result["phone"] == "13800138000"
    assert result["email"] == "zhangsan@example.com"
    assert result["education"] == "本科"
    assert result["experience_years"] == 3.0
    assert result["expected_cities"] == ["北京", "上海"]
    assert "Python" in (result["skills"] or [])


def test_normal_path_is_not_marked_degraded(monkeypatch, resume_file):
    """模型正常时不打降级标记，避免误伤正常链路。"""
    monkeypatch.setattr(
        rs, "parse_resume_with_llm",
        lambda text: {"name": "张三", "skills": ["Python"]},
    )
    result = rs.parse_resume(resume_file, "txt")

    assert result["degraded"] is False
    assert result["degraded_reason"] is None
    assert result["status"] == "parsed"
    assert result["name"] == "张三"


def test_resume_prompt_builds_without_format_error():
    """
    守卫：简历 Prompt 含 JSON 示例花括号 `{ "name": ... }`，
    绝不能对整段做 str.format()，否则抛 KeyError: '\\n  "name"'。
    该 bug 曾让简历的 LLM 解析从未成功过。
    """
    from services import resume_service as rs

    prompt = rs.RESUME_PARSE_PROMPT.replace("{resume_text}", "张三的简历正文")
    assert "张三的简历正文" in prompt
    assert '"name"' in prompt, "JSON 示例应保留，不能被占位符清理误删"


def test_resume_parse_model_registered():
    """
    守卫：配置里的解析模型必须存在于 AVAILABLE_MODELS。
    模型名与服务端不一致时会 HTTP 404「model does not exist」，
    表现为「简历永远走降级」。
    """
    from core.config import settings

    names = {m["name"].lower() for m in settings.AVAILABLE_MODELS}
    assert settings.RESUME_PARSE_MODEL.lower() in names, (
        f"RESUME_PARSE_MODEL={settings.RESUME_PARSE_MODEL} 未在 AVAILABLE_MODELS 注册"
    )


def test_rules_parser_does_not_guess_name():
    """规则解析不猜姓名：猜错比空着更误导人。"""
    parsed = rs.parse_resume_by_rules("电话 13800138000 邮箱 a@b.com 本科")
    assert "name" not in parsed


def test_llm_error_payload_falls_back_to_rules(monkeypatch, resume_file):
    """LLM 返回 {"error": ...}（无 JSON / JSON 解析失败）时必须按降级处理。"""
    monkeypatch.setattr(
        rs, "parse_resume_with_llm",
        lambda text: {"error": "解析失败", "raw_response": "not json"},
    )
    result = rs.parse_resume(resume_file, "txt")

    assert result["degraded"] is True
    assert result["status"] == "parsed_degraded"
    assert result["degraded_reason"] and "解析失败" in result["degraded_reason"]
    assert result["phone"] == "13800138000"
    assert "Python" in result["skills"]


def test_llm_non_dict_payload_falls_back_to_rules(monkeypatch, resume_file):
    """LLM 返回非 dict 时不能让后续 .get 抛 AttributeError 变成 500。"""
    monkeypatch.setattr(rs, "parse_resume_with_llm", lambda text: ["not", "dict"])
    result = rs.parse_resume(resume_file, "txt")

    assert result["degraded"] is True
    assert result["status"] == "parsed_degraded"
    assert result["degraded_reason"]
    assert result["email"] == "zhangsan@example.com"
