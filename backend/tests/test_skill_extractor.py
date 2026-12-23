# -*- coding: utf-8 -*-
"""技能词表与归一化的守卫测试。

背景：技能字段是「爬虫写 → 统计读 → advisor 用」三段共享的数据契约，
但三段历史上各用各的分隔符（「、」「,」「;」），也只认自己那套写法：
- 拉勾 / 应届生的标签用「、」拼接，下游 `split(";")` 会把「Java、Spring Boot」
  当成**一个**技能，词频榜上永远排第一，筛选框也点不中；
- 「k8s / Kubernetes」「springboot / Spring Boot」不归一，同一技术各占一行、Top N 拆票。

所以这里钉住三件事：能抽到什么词、怎么写才算同一个词、任意分隔符都要能拆。
"""
from services.skill_extractor import (
    canonical_skill,
    extract_skills,
    normalize_skills,
    split_skills,
)


def test_extract_covers_backend_and_ai_fields():
    """后端/Python 与 AI 应用两条线的技能都要抽得到（这批词曾经整片缺失）。"""
    jd = (
        "熟悉 Python/Django/FastAPI，使用 Celery 做异步任务，Redis 缓存与 MySQL 优化，"
        "Kafka 消息队列、Docker 与 Kubernetes 部署；"
        "了解 LlamaIndex、LangChain 与 vLLM，有 RAG/Agent 落地经验，熟悉 CUDA 与 LoRA 微调"
    )
    skills = set(split_skills(extract_skills(jd)))

    expected = {
        "Python", "Django", "FastAPI", "Celery", "Redis", "MySQL",
        "Kafka", "Docker", "Kubernetes",
        "LlamaIndex", "LangChain", "vLLM", "RAG", "Agent", "CUDA", "微调",
    }
    missing = expected - skills
    assert not missing, f"这些技能没被抽出来：{sorted(missing)}"


def test_llm_and_大模型_not_double_counted():
    """「LLM」只出 LLM，不再连带出一个「大模型」—— 两条正则都含 \\bllm\\b 时词频会凭空翻倍。"""
    skills = split_skills(extract_skills("熟悉 LLM 应用开发"))
    assert "LLM" in skills
    assert "大模型" not in skills


def test_nlp_alias_not_double_counted():
    """「自然语言处理」归到 NLP 一个词，不再同时产出「自然语言处理」。"""
    skills = split_skills(extract_skills("从事自然语言处理相关研发"))
    assert "NLP" in skills
    assert "自然语言处理" not in skills


def test_split_accepts_any_separator():
    """各平台分隔符、全半角逗号、顿号、斜杠、竖线、换行都得能拆。"""
    raw = "Java、Spring Boot；MySQL,redis|Kafka\nDocker"
    assert split_skills(raw) == [
        "Java", "Spring Boot", "MySQL", "Redis", "Kafka", "Docker",
    ]


def test_split_dedupes_case_insensitively():
    """LLM / llm 是同一个技能，只留第一次出现的写法。"""
    assert split_skills("LLM;llm;Llm") == ["LLM"]


def test_normalize_aligns_aliases():
    """别名要落到规范名，否则统计里同一技术各占一行。"""
    assert canonical_skill("k8s") == "Kubernetes"
    assert canonical_skill("springboot") == "Spring Boot"
    assert canonical_skill("llamaindex") == "LlamaIndex"
    assert canonical_skill("Postgres") == "PostgreSQL"
    # 不认识的词只做清理，不硬猜
    assert canonical_skill("  沟通能力 ") == "沟通能力"


def test_normalize_output_is_semicolon_joined():
    """落库格式只此一种：分号分隔、无空项、无重复。"""
    assert normalize_skills(["Java", "Spring Boot", "java", ""]) == "Java;Spring Boot"
    assert normalize_skills("") == ""
    assert normalize_skills(None) == ""


def test_ai_tooling_and_abbr_covered():
    """2026 JD 高频但词表漏过的词：AI 编程工具 / 英文缩写 / 工具链 / 扩散模型。"""
    jd = (
        "熟练使用 Cursor、Claude Code 与 Codex 辅助编码，GitHub 协作，Postman 调试接口；"
        "了解 ML 与 RL，做过 Stable Diffusion 扩散模型"
    )
    skills = set(split_skills(extract_skills(jd)))
    expected = {"Cursor", "Claude", "Codex", "GitHub", "Postman",
                "机器学习", "强化学习", "扩散模型"}
    missing = expected - skills
    assert not missing, f"这些技能没被抽出来：{sorted(missing)}"


def test_ml_rl_word_boundary():
    """`\\bml\\b` 不能吃 HTML、`\\brl\\b` 不能吃 RLHF —— 否则前端岗会被标成「机器学习」。"""
    skills = set(split_skills(extract_skills("熟悉 HTML 页面与 RLHF 对齐流程")))
    assert "机器学习" not in skills
    assert "强化学习" not in skills
    assert "RLHF" in skills


def test_new_aliases_normalized():
    """标签形态的缩写/工具写法要落到规范名，否则绕过词表直接落库成生词。"""
    assert canonical_skill("ML") == "机器学习"
    assert canonical_skill("RL") == "强化学习"
    assert canonical_skill("claude code") == "Claude"
    assert canonical_skill("Stable Diffusion") == "扩散模型"
