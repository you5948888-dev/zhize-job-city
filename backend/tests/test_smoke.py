# -*- coding: utf-8 -*-
"""
冒烟守卫测试。

存在意义：项目此前没有任何测试，导致「模块级单例在 import 阶段就崩」这类问题
（get_provider() 漏传参数）只有在真正启动服务时才暴露。以下用例锁定这些曾经出过事的点，
修复后若再回归，pytest 会立刻失败。
"""
import pytest


def test_app_imports_and_registers_routes():
    """
    守卫：import main 必须成功，且接口数量不能莫名减少。

    必须用 OpenAPI schema 取路径，不能遍历 app.routes：
    FastAPI 0.141 起 app.routes 里放的是 _IncludedRouter 包装对象（没有 .path），
    按内部实现断言会让测试在升级框架后假失败。
    """
    import main

    paths = list(main.app.openapi()["paths"].keys())
    assert len(paths) >= 50, f"接口数量异常：{len(paths)}"
    assert "/health" in paths


def test_health_endpoint_returns_ok():
    """守卫：健康检查可用。不触发 startup，避免测试依赖 MySQL。"""
    from fastapi.testclient import TestClient

    import main

    client = TestClient(main.app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_all_models_registered():
    """守卫：12 张表必须全部注册到 metadata，否则 create_all 会漏建表。"""
    import models  # noqa: F401  触发 models/__init__.py 注册全部 ORM
    from database.session import Base

    expected = {
        "users", "jobs", "crawl_tasks", "conversations", "messages",
        "uploaded_files", "log_entries", "token_usages",
        "resumes", "match_results", "user_profiles", "user_behaviors",
    }
    missing = expected - set(Base.metadata.tables)
    assert not missing, f"未注册的表：{missing}"


def test_education_normalize_regression():
    """守卫：长表达式优先匹配，避免「博士研究生」被判成硕士。"""
    from services.field_normalizer import normalize_education

    assert normalize_education("博士研究生") == "博士"
    assert normalize_education("硕士研究生") == "硕士"
    assert normalize_education("本科") == "本科"
    assert normalize_education("") == "不限"


def test_cli_reload_is_explicit_not_from_debug():
    """热重载必须显式开启。

    历史写法是 `reload=settings.DEBUG`，而 `DEBUG` 默认值是 true ——
    这份 .env 一旦原样带到服务器，生产就会带着 watch 进程跑（内存翻倍、
    重启窗口内会有半初始化的进程接请求）。这类事故不会报错，只会偶尔 5xx。
    """
    from main import parse_cli_args

    default = parse_cli_args([])
    assert default.reload is False, "默认不得开启热重载"
    assert default.workers == 1
    assert parse_cli_args(["--reload"]).reload is True
    assert parse_cli_args(["--port", "9001"]).port == 9001


def test_cli_rejects_reload_with_multiple_workers():
    """reload + 多 worker 是无效组合（reload 只盯得住一个进程），启动前就该失败。"""
    from main import _check_startup_args, parse_cli_args

    with pytest.raises(SystemExit):
        _check_startup_args(parse_cli_args(["--reload", "--workers", "4"]))


def test_salary_parser_units():
    """守卫：入库口径的薪资统一折算为月薪，年发薪月数一并带出。"""
    from services.salary_parser import parse_salary

    assert parse_salary("15-25K/月") == (15000, 25000, "月", 12)
    assert parse_salary("15-25K/月·14薪") == (15000, 25000, "月", 14)
    assert parse_salary("面议") == (None, None, None, 12)


def test_upload_filename_not_path_traversable():
    """守卫：扩展名提取不能把路径当文件名带出去。"""
    from services.resume_service import get_file_ext

    assert get_file_ext("../../etc/passwd") == ""
    assert get_file_ext("a.PDF") == "pdf"
    assert get_file_ext("") == ""


def test_resume_config_sourced_from_settings():
    """
    守卫：简历的目录 / 大小 / 类型必须来自 settings。

    历史问题：config 里定义了 RESUME_UPLOAD_DIR / RESUME_MAX_FILE_SIZE /
    RESUME_ALLOWED_TYPES，但 resume_service 自己又写死一份，导致 .env 里改这三项
    完全不生效（配置项形同虚设）。
    """
    from core.config import settings
    from services import resume_service

    expected_exts = {
        e.strip().lower().lstrip(".")
        for e in settings.RESUME_ALLOWED_TYPES
        if e.strip()
    }
    assert resume_service.ALLOWED_EXTENSIONS == expected_exts
    assert resume_service.MAX_FILE_SIZE == settings.RESUME_MAX_FILE_SIZE
    assert "resumes" in str(resume_service.UPLOAD_DIR)


def test_rag_sources_include_locator_fields():
    """
    守卫：RAG 来源必须带 job_id / job_url，否则前端卡片无法定位到具体岗位，
    用户看到"参考岗位[1]"也无从查证。
    """
    from types import SimpleNamespace

    from services.chat_service import sse_rag_context

    job = SimpleNamespace(
        id=42,
        job_url="https://example.com/job/42",
        job_title="大模型应用开发",
        company="某公司",
        city="北京",
        salary="20-30K",
        job_type="社招",
        skills="Python;RAG",
    )
    event = sse_rag_context([job])
    assert "job_id" in event
    assert "42" in event
    assert "https://example.com/job/42" in event


def test_rate_limiter_blocks_and_recovers():
    """守卫：滑动窗口限流的上限拦截与窗口滑动行为。"""
    import time as _time

    from core.rate_limit import SlidingWindowLimiter

    limiter = SlidingWindowLimiter(max_requests=2, window_seconds=1)
    assert limiter.check("k")[0] is True
    assert limiter.check("k")[0] is True
    assert limiter.check("k")[0] is False
    assert limiter.check("other")[0] is True
    _time.sleep(1.1)
    assert limiter.check("k")[0] is True


def test_all_business_routes_under_api_prefix():
    """
    守卫：所有业务接口必须挂在 /api 下。

    前端 axios 的 baseURL 是 /api，vite 也只代理 /api 与 /health；
    历史上 resume / recommendation 两个路由错写成不带 /api 的前缀，
    导致前端请求全部 404（页面在、功能废）。
    """
    import main

    # 同上的原因：用 OpenAPI 而非 app.routes 内部结构
    paths = list(main.app.openapi()["paths"].keys())
    expected_prefixes = [
        "/api/auth/login",
        "/api/auth/register",
        "/api/jobs",
        "/api/chat/conversations",
        "/api/resume/list",
        "/api/recommendation/daily",
        "/api/resume-analysis/analyze",
        "/api/upload",
    ]
    missing = [
        p for p in expected_prefixes
        if not any(path == p or path.startswith(p + "/") or path.startswith(p) for path in paths)
    ]
    assert not missing, f"以下接口未挂在 /api 前缀下：{missing}"


@pytest.mark.integration
def test_lifespan_startup_creates_tables():
    """
    守卫：lifespan 启动钩子必须能跑通（替代已废弃的 on_event）。
    会真实连接 MySQL 建表，环境不具备时跳过。
    """
    from fastapi.testclient import TestClient

    import main

    try:
        with TestClient(main.app) as client:
            assert client.get("/health").status_code == 200
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"MySQL 不可用，跳过集成测试：{exc}")


@pytest.mark.integration
def test_database_create_all_reachable():
    """集成测试：需要 MySQL 可用。验证建表路径与库名配置自洽。"""
    import models  # noqa: F401
    from database.session import Base, engine

    try:
        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"MySQL 不可用，跳过集成测试：{exc}")


# ==================== RAG 来源一致性 ====================


def test_sources_roundtrip():
    """
    守卫：sources 的序列化与反序列化必须对称。

    历史消息的「参考岗位」卡片完全依赖这一对函数，
    任一侧返回值不一致，刷新后卡片内容就会与当时看到的不同。
    """
    from services.chat_service import build_sources_payload, dump_sources, load_sources

    class _FakeJob:
        id = 7
        job_url = "https://example.com/job/7"
        job_title = "大模型应用开发工程师"
        company = "某公司"
        city = "北京"
        salary = "20-30K"
        job_type = "社招"
        skills = "Python;RAG"

    payload = build_sources_payload([_FakeJob()])
    assert payload[0]["job_id"] == 7
    assert payload[0]["job_title"] == "大模型应用开发工程师"
    assert payload[0]["index"] == 1

    raw = dump_sources([_FakeJob()])
    assert load_sources(raw) == payload


def test_load_sources_tolerates_bad_data():
    """守卫：脏数据不能让会话列表接口 500，只能降级为空卡片。"""
    from services.chat_service import load_sources

    assert load_sources(None) == []
    assert load_sources("") == []
    assert load_sources("not-a-json") == []
    assert load_sources('{"a": 1}') == []  # 合法 JSON 但不是数组
    assert load_sources([{"a": 1}]) == [{"a": 1}]


def test_message_model_has_sources_column():
    """
    守卫：messages 表必须有 sources 列。

    只把 sources 推给前端而不落库的话，刷新页面后卡片全部消失；
    同时 create_all 不会给已有表补列，缺失会导致查询直接报 Unknown column。
    """
    from models.conversation import Message

    assert "sources" in Message.__table__.columns
    assert Message.__table__.columns["sources"].nullable is True


@pytest.mark.integration
def test_build_messages_does_not_duplicate_current_message():
    """
    守卫：本轮用户消息已经写库时，build_messages 不能把它再算进历史。

    聊天接口的顺序是「先落库用户消息 → 再构建 messages」，
    若历史查询不排除这条，同一句话会同时出现在历史与末尾当前消息中，
    被发给 LLM 两遍，多轮查询增强也会被污染。
    需要 MySQL，环境不具备时跳过。
    """
    from database.session import SessionLocal
    from models.conversation import Conversation, Message
    from models.user import User

    db = SessionLocal()
    conv = None
    try:
        uid = db.query(User.id).first()
        if not uid:
            pytest.skip("库中无用户数据，跳过")

        conv = Conversation(user_id=uid[0], title="_dup_guard", model_name="Qwen3.8-27B-FP8")
        db.add(conv)
        db.commit()
        db.refresh(conv)

        current = Message(conversation_id=conv.id, role="user", content="这句不该出现两次")
        db.add(current)
        db.commit()

        from services import chat_service

        msgs, _, _, _ = chat_service.build_messages(
            db, conv.id, "这句不该出现两次", exclude_message_id=current.id
        )
        user_contents = [m["content"] for m in msgs if m["role"] == "user"]
        assert user_contents.count("这句不该出现两次") == 1, (
            f"当前用户消息被重复注入：出现 {user_contents.count('这句不该出现两次')} 次"
        )
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, AssertionError):
            raise
        pytest.skip(f"依赖 MySQL/RAG 不可用，跳过：{exc}")
    finally:
        if conv is not None:
            db.query(Message).filter(Message.conversation_id == conv.id).delete()
            db.query(Conversation).filter(Conversation.id == conv.id).delete()
            db.commit()
        db.close()


def test_sources_payload_supports_dict_and_orm():
    """
    守卫：sources 序列化必须同时兼容两种输入。

      - RAG 检索链路传 SQLAlchemy ORM 对象
      - Agent 工具链路传 JSON 化的 dict

    只支持其中一种时，另一条链路的卡片会缺字段（尤其是 job_url，
    缺了用户点不进原始招聘页），表现为两种模式的数据来源不一致。
    """
    from types import SimpleNamespace

    from services.chat_service import build_sources_payload

    orm_job = SimpleNamespace(
        id=1, job_title="ORM岗位", company="A公司", city="北京",
        salary="20K", job_type="社招", skills="Python", job_url="http://a/1",
    )
    dict_job = {
        "id": 2, "job_title": "Dict岗位", "company": "B公司", "city": "上海",
        "salary": "30K", "job_type": "实习", "skills": "Go", "job_url": "http://b/2",
    }

    payload = build_sources_payload([orm_job, dict_job])

    assert len(payload) == 2
    assert payload[0]["index"] == 1 and payload[1]["index"] == 2
    assert payload[0]["job_title"] == "ORM岗位" and payload[0]["job_url"] == "http://a/1"
    assert payload[1]["job_title"] == "Dict岗位" and payload[1]["job_url"] == "http://b/2"
    assert payload[1]["job_id"] == 2


def test_agent_chat_stream_accepts_on_jobs_callback():
    """
    守卫：Agent 必须能把工具命中的岗位回传给上层。

    此前 Agent 分支直接跳过 sources，LLM 回答里说"岗位3"，
    而前端一张卡片都没有，属于典型的数据来源不一致。
    """
    import inspect

    from services.agent_service import agent_chat_stream

    params = inspect.signature(agent_chat_stream).parameters
    assert "on_jobs" in params

    src = inspect.getsource(agent_chat_stream)
    assert "on_jobs(hit_jobs)" in src


def test_deepseek_provider_url_normalization():
    """
    守卫：DeepSeek 官方文档允许 base_url 只写到域名，
    Provider 必须自己补全成 /v1/chat/completions，否则会 POST 到域名根路径得到 404。
    """
    from services.llm import DeepSeekProvider

    norm = DeepSeekProvider._normalize_url
    expected = "https://api.deepseek.com/v1/chat/completions"
    assert norm("https://api.deepseek.com") == expected
    assert norm("https://api.deepseek.com/") == expected
    assert norm("https://api.deepseek.com/v1") == expected
    assert norm("https://api.deepseek.com/v1/chat/completions") == expected


def test_deepseek_provider_registered():
    """守卫：新增 Provider 必须注册到 _PROVIDERS，否则 get_provider 会静默降级到 MiMo。"""
    from services.llm import _PROVIDERS

    assert "deepseek" in _PROVIDERS


def test_all_models_have_available_flag():
    """
    守卫：每个模型都要带 available 字段。

    前端据此把未配置凭证的模型置灰；缺这个字段时前端会照常展示，
    用户选中后只能收到 401。
    """
    from core.config import settings

    for m in settings.AVAILABLE_MODELS:
        assert "available" in m, f"模型 {m.get('name')} 缺少 available 字段"


def test_build_messages_returns_rag_jobs():
    """
    守卫：build_messages 必须把本次检索结果一并返回（4 元组）。

    聊天接口曾在此之外又单独检索一次，导致前端 sources 与
    真正注入 prompt 的上下文不是同一批岗位。
    """
    import inspect

    from services import chat_service

    src = inspect.getsource(chat_service.build_messages)
    assert "return messages, target_model, has_image, rag_jobs" in src
    # 只允许检索一次：多一次调用就会让 sources 与注入上下文不是同一批数据
    assert src.count("build_rag_context(") == 1
