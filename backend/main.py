# -*- coding: utf-8 -*-
"""
智择（ZhiZe）· AI 求职与城市择居决策平台 - FastAPI 入口

定位演进：早期只是「岗位采集与分析」，现在覆盖完整求职决策链——
  找岗位（多平台采集）→ 配简历（解析/匹配/优化）→ 问问题（RAG 问答）→ 选城市（多智能体研究）
"""
# Windows 兼容：必须使用 ProactorEventLoop 才能启动子进程
# Playwright sync_api 在子线程中调用时，默认创建 SelectorEventLoop（不支持子进程），
# 会抛 NotImplementedError。这里在模块加载时强制设置策略，影响所有后续创建的 event loop。
import sys
import asyncio
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from core.config import settings
from core.exceptions import AppException, ExceptionFactory, BadRequestException
from core.trace import EMPTY_TRACE, current_trace_id


def _bind_request_trace(exc: AppException) -> AppException:
    """把异常对象自带的随机 trace 换成本次请求的 trace。

    异常可能是在很深的地方构造的（那里拿不到请求上下文），它会自己 `uuid4()[:12]` 造一个；
    如果就这么返回给用户，用户报上来的 id 在日志里根本搜不到 —— 因为日志用的是请求的 id。
    """
    tid = current_trace_id()
    if tid and tid != EMPTY_TRACE:
        exc.trace_id = tid
    return exc
from core.logger import get_logger
from api.middleware.logging import LoggingMiddleware
from api.middleware.rate_limit import RateLimitMiddleware

logger = get_logger("main")


def _tune_thread_pool() -> None:
    """
    调大 FastAPI 同步路由使用的 anyio 线程池。

    Starlette 用线程池执行 `def` 路由和同步生成器（SSE），默认上限只有 40。
    本项目的 SSE 长连接会**持续占用一个线程**——一个用户开着聊天页就锁住一个，
    40 个并发 SSE 就会把池子打满，连登录请求都得排队。

    这里放宽到 120：真正耗时的是 LLM 网络等待，加线程的代价（每线程约 8MB 栈）
    远小于「请求排队到超时」的代价。
    """
    try:
        import anyio.to_thread

        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = int(settings.THREAD_POOL_SIZE)
        logger.info(f"任何 IO 线程池上限已设为 {limiter.total_tokens}")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"线程池调整失败（不影响启动，沿用默认 40）: {e}")


def _ensure_schema(engine) -> None:
    """
    轻量迁移：`create_all` 只建缺失的**表**，不会给已存在的表补**列**。

    项目没有引入 alembic，所以模型新增字段后，老环境的库会一直缺这一列，
    启动时任何读写该列的查询都会报 Unknown column。
    这里只做幂等的补列检查，够用且不需要迁移框架。
    """
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "messages" in tables:
        columns = {c["name"] for c in inspector.get_columns("messages")}
        if "sources" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE messages ADD COLUMN sources TEXT NULL"))
            logger.info("已为 messages 表补充 sources 列（历史消息的参考岗位回放）")

    # v2.5.0：研究报告支持改名与备注（CRUD 里的 U）
    if "research_reports" in tables:
        columns = {c["name"] for c in inspector.get_columns("research_reports")}
        if "title" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE research_reports ADD COLUMN title VARCHAR(128) NULL"))
            logger.info("已为 research_reports 表补充 title 列")
        if "note" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE research_reports ADD COLUMN note VARCHAR(500) NULL"))
            logger.info("已为 research_reports 表补充 note 列")

    # v2.9.2：审计日志补 trace_id —— 没有它，「响应里那个 id」和「库里这条记录」对不上
    if "log_entries" in tables:
        columns = {c["name"] for c in inspector.get_columns("log_entries")}
        if "trace_id" not in columns:
            with engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE log_entries ADD COLUMN trace_id VARCHAR(32) NULL")
                )
            logger.info("已为 log_entries 表补充 trace_id 列")
        # 索引单独判断：列建好但索引创建失败（中断/权限）时，下次启动还能补上
        indexes = {i.get("name") for i in inspector.get_indexes("log_entries")}
        if "idx_log_trace" not in indexes:
            try:
                with engine.begin() as conn:
                    conn.execute(text("CREATE INDEX idx_log_trace ON log_entries (trace_id)"))
                logger.info("已为 log_entries.trace_id 建索引")
            except Exception as e:  # noqa: BLE001
                logger.warning(f"trace_id 索引创建失败（不影响功能，只是查询慢）: {e}")


def _warm_advisor_graph() -> bool:
    """预热城市研究的 LangGraph 图（启动时后台线程调用）。

    为什么需要：`services.advisor.task_manager._run()` 在后台线程里
    `from services.advisor.graph.builder import graph`，所以**首个研究任务**
    要承担整条 langchain/langgraph 冷导入 + 图编译。本机冷导入实测 17.05s
    （热缓存 4.09s）；历史日志里 2026-11-02 任务 #84 提交(17:43:09)→图编译完成
    (17:43:54)→首个 router 完成(17:43:59)，点下按钮后 50 秒没有任何阶段事件，
    而紧接着的 #85（图已在内存）提交→router 只用了 1 秒。

    这里只做「导入 + 装配图」，不创建模型实例、不发网络请求；失败只告警，
    首个任务仍会按原路径自行导入，不能因为预热失败影响启动。
    """
    try:
        import importlib

        importlib.import_module("services.advisor.graph.builder")
        logger.info("城市研究图已预热（首个研究任务不再承担冷导入耗时）")
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(
            f"城市研究图预热失败（不影响启动，首个任务会自行导入）: {type(e).__name__}: {e}"
        )
        return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期：启动时自动建表。

    用 lifespan 替代已废弃的 @app.on_event("startup")
    （FastAPI 0.109+ 起 on_event 会抛 DeprecationWarning，未来版本将移除）。
    """
    from database.session import engine, Base
    import models  # noqa: F401  导入即触发全部 ORM 注册，create_all 才不会漏表

    # 必须在事件循环内调用：anyio 的 limiter 只能从异步上下文取到
    _tune_thread_pool()

    Base.metadata.create_all(bind=engine)
    _ensure_schema(engine)

    # 回收「僵尸采集任务」：采集跑在后台线程里，线程随进程退出而消失，
    # 但 DB 状态不会跟着变 —— 重启/热重载后这些行永远停在 pending/running，
    # 界面一直显示「采集中」、按钮一直是「取消」，点下去也不生效。
    # 启动时统一标记为中断，失败只告警（不影响启动）。
    try:
        from database.session import SessionLocal
        from services import crawl_service

        _db = SessionLocal()
        try:
            crawl_service.recover_stale_tasks(_db)
        finally:
            _db.close()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"回收僵尸采集任务失败（不影响启动）: {type(e).__name__}: {e}")

    # 城市研究同理：v2.9 起研究跑在后台线程里，进程一退出线程就没了，
    # 但 research_tasks 里那一行还是 running —— 不清理的话「上次研究」永远进行中。
    try:
        from services.advisor import task_manager

        stale = task_manager.recover_stale()
        if stale:
            logger.warning(f"已把 {stale} 条中断的城市研究任务标记为 interrupted")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"回收城市研究任务失败（不影响启动）: {type(e).__name__}: {e}")

    # 日志保留：改造前 logs/ 只增不减（backupCount=0），log_entries 也从没清过。
    # 清理线程首次延迟 60 秒启动，之后每 LOG_RETENTION_INTERVAL_H 小时跑一次。
    try:
        from core import log_retention

        log_retention.start()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"日志清理线程启动失败（不影响启动）: {type(e).__name__}: {e}")

    # ERROR 告警聚合线程：把窗口内的同类错误合成一条 alert，界面上才看得见
    try:
        from core import alerting

        alerting.start()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"告警线程启动失败（不影响启动）: {type(e).__name__}: {e}")

    # 城市研究图预热：首个研究任务否则要在后台线程里冷导入 langchain/langgraph
    # （实测 4~17s，负载高时更久），界面在拿到第一个节点事件前像卡死。
    # 用 daemon 线程不阻塞端口就绪；这里只装配图、不加载模型。
    try:
        import threading

        threading.Thread(
            target=_warm_advisor_graph,
            name="advisor-graph-warmup",
            daemon=True,
        ).start()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"城市研究图预热线程启动失败（不影响启动）: {type(e).__name__}: {e}")

    logger.info(f"数据库表已就绪，共 {len(Base.metadata.tables)} 张表")
    logger.info(f"API 文档: http://{settings.HOST}:{settings.PORT}/docs")
    yield

    # 停机：通知清理线程退出（daemon 线程不会阻塞进程关闭，这里只是让它干净收尾）
    try:
        from core import log_retention

        log_retention.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"日志清理线程停止失败（忽略）: {type(e).__name__}: {e}")

    # 停机前把窗口里没落库的告警写出去，别让最后一批错误消失
    try:
        from core import alerting

        alerting.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"告警线程停止失败（忽略）: {type(e).__name__}: {e}")


# 创建应用
app = FastAPI(
    title="智择 · AI 求职与城市择居决策平台",
    description=(
        "从「找岗位」到「选城市」的一站式求职决策支持。\n\n"
        "- **岗位洞察**：多平台采集（BOSS直聘/牛客/实习僧/智联）+ 技能与薪资统计\n"
        "- **简历匹配**：PDF/Word 解析、岗位匹配打分、按 JD 优化\n"
        "- **智能问答**：RAG 混合检索（向量 + BM25），回答附带可追溯的参考岗位\n"
        "- **城市择居**：多智能体研究，采集两城岗位/租金/消费，算出可支配收入并出报告"
    ),

    version="2.13.61",
    lifespan=lifespan,
)

# ---- 中间件 ----

# CORS
# allow_origins=["*"] 与 allow_credentials=True 是浏览器规范明令禁止的组合
# （通配源 + 携带凭证 = 任意站点都能读你的登录态数据）。环境变量里一旦配了 "*"，
# 这里自动关掉 credentials，让服务可用且不敞开这个口子。
_cors_origins = list(settings.CORS_ORIGINS)
_cors_allow_all = "*" in _cors_origins
if _cors_allow_all:
    logger.warning("CORS_ORIGINS 含 *，已自动关闭 allow_credentials（规范不允许两者共存）")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=not _cors_allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
    # 自定义响应头默认对前端 JS 不可见：不暴露的话，导出接口的
    # X-Export-Truncated 在 axios 里永远是 undefined（看起来像"没截断"）
    expose_headers=["X-Export-Total", "X-Export-Rows", "X-Export-Truncated"],
)

# 限流：先于日志中间件注册，使日志中间件位于外层，
# 这样被限流拦截的 429 请求也会被记进日志，不会成为监控盲区
app.add_middleware(RateLimitMiddleware)

# 请求日志
app.add_middleware(LoggingMiddleware)


@app.middleware("http")
async def uploads_nosniff(request: Request, call_next):
    """给静态托管的 /uploads 加 nosniff。

    该目录与主站同源：浏览器一旦把 .txt/.pdf 嗅探成 HTML，同源脚本就能读到页面数据。
    白名单外的 .html/.svg 在入库时已拒收（`UPLOAD_ALLOWED_FILE_EXTS`），这里再补一层响应头。
    """
    response = await call_next(request)
    if request.url.path.startswith("/uploads/"):
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ---- 全局异常处理 ----

@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    """业务异常：返回标准错误响应（含 error_code/trace_id）"""
    _bind_request_trace(exc)
    logger.warning(
        f"业务异常: {exc.error_code} | {exc.message} | trace={exc.trace_id} | path={request.url.path}"
    )
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """请求参数校验异常（FastAPI/Pydantic 自动抛出）"""
    err = ExceptionFactory.validation_error(
        message="请求参数校验失败",
        details={"errors": exc.errors(), "path": request.url.path},
    )
    _bind_request_trace(err)
    logger.warning(f"参数校验失败: {err.trace_id} | {exc.errors()}")
    return JSONResponse(status_code=422, content=err.to_dict())


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    兜底异常处理：
      - 已知第三方异常（httpx/playwright/sqlalchemy/chromadb）通过工厂适配
      - 其他未知异常统一包装为 500
    """
    # 已经是 AppException 的（上面的 handler 会优先匹配，这里兜底以防万一）
    if isinstance(exc, AppException):
        logger.warning(f"业务异常（兜底）: {exc.error_code} | {exc.message}")
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    # 第三方异常适配。注意不要把 str(exc) 拼进响应体：
    # 里面可能带文件路径、SQL 片段甚至密钥，属于信息泄露，细节只写日志
    biz_exc = ExceptionFactory.from_exception(exc)
    biz_exc.status_code = biz_exc.status_code if biz_exc.status_code < 500 else 500
    biz_exc.code = biz_exc.status_code
    _bind_request_trace(biz_exc)
    logger.error(
        f"未捕获异常: {exc.__class__.__name__} | {str(exc)} | trace={biz_exc.trace_id} | path={request.url.path}",
        exc_info=True,
    )
    return JSONResponse(status_code=biz_exc.status_code, content=biz_exc.to_dict())


# ---- 注册路由 ----

from api.routes.auth import router as auth_router
from api.routes.jobs import router as jobs_router
from api.routes.chat import router as chat_router
from api.routes.upload import router as upload_router
from api.routes.log import router as log_router
from api.routes.resume import router as resume_router
from api.routes.recommendation import router as recommendation_router
from api.routes.resume_analysis import router as resume_analysis_router
from api.routes.advisor import router as advisor_router

# tags 由各 router 自己声明（见 APIRouter(tags=[...])），这里不要再传：
# include_router(tags=...) 是**追加**而不是覆盖，传了会让「城市研究」和
# 「城市择居」这类同义分组同时出现在 /docs 里，比不分组更难找。
app.include_router(auth_router)
app.include_router(jobs_router)
app.include_router(chat_router)
app.include_router(upload_router)
app.include_router(log_router)
app.include_router(resume_router)
app.include_router(recommendation_router)
app.include_router(resume_analysis_router)
app.include_router(advisor_router)


# ---- 静态文件：上传目录 + 前端 ----

UPLOADS_DIR = Path(__file__).parent / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True, parents=True)
(UPLOADS_DIR / "images").mkdir(exist_ok=True)
(UPLOADS_DIR / "files").mkdir(exist_ok=True)
(UPLOADS_DIR / "resumes").mkdir(exist_ok=True)

# ★ 只挂载「前端要直接引用」的两个子目录，不要整体挂 uploads。
# 整体挂载会把 uploads/resumes/（简历原件，含手机号/邮箱/工作经历）一起暴露成
# 匿名可下载的静态文件：UUID 文件名只是让人猜不到，不是访问控制 ——
# URL 一旦经浏览器缓存、Referer、转发或日志泄露，任何人无需登录即可拿到整份简历。
# 简历原文只经 /api/resume/* 返回结构化字段，原件不出接口。
# （与 upload_service 的 file_url 前缀对应：/uploads/images/xxx、/uploads/files/xxx）
app.mount(
    "/uploads/images",
    StaticFiles(directory=str(UPLOADS_DIR / "images")),
    name="uploads-images",
)
app.mount(
    "/uploads/files",
    StaticFiles(directory=str(UPLOADS_DIR / "files")),
    name="uploads-files",
)

STATIC_DIR = Path(__file__).parent / "static"


# ---- 健康检查 ----

@app.get("/health")
def health_check():
    """
    存活探针（liveness）：只证明进程还能响应，**不碰任何外部依赖**。

    故意不查数据库：DB 抖动时如果 liveness 也失败，编排器会不停重启容器，
    而重启并不能修好数据库，只会把故障放大成雪崩。依赖检查放 /health/ready。
    """
    return {
        "status": "ok",
        "service": "job-analysis-system",
        "version": app.version,
    }


@app.get("/health/ready")
def readiness_check():
    """
    就绪探针（readiness）：依赖不可用时返回 503，让负载均衡把这台摘掉。

    只把「整个服务不可用」的依赖判为不健康（数据库）。
    ChromaDB / BGE 精排都是增强项：挂了会降级，但岗位浏览、问答主链路仍可用，
    把它们算进 readiness 只会导致无谓摘流。
    """
    checks = {}
    healthy = True

    try:
        from sqlalchemy import text

        from database.session import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        # 只暴露异常类型名：连接串里可能有密码，不能进响应体
        checks["database"] = f"error: {type(e).__name__}"
        healthy = False
        logger.error(f"就绪检查失败（database）: {e}", exc_info=True)

    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "unavailable", "checks": checks},
    )


# ---- 首页 ----

@app.get("/")
def serve_index():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return {"message": "API 服务运行中，请访问 /docs 查看接口文档"}


def parse_cli_args(argv=None):
    """解析 `python main.py` 的启动参数。

    **热重载必须是显式开关，不能由 DEBUG 隐式决定**：`.env` 里 DEBUG 默认 true，
    这份 .env 一旦原样带到服务器，生产就会带着 `--reload` 跑 —— reload 会额外起一个
    watch 进程（内存翻倍），重启窗口期内还会出现过半初始化就接请求的进程。
    「改代码自动重启」是开发期的选择，不该是默认值。

    所以：`python main.py` = 生产形态（单进程、无 reload）；
    `python main.py --reload` = 开发形态。
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="main.py",
        description="启动智择后端（默认生产形态：单进程、不热重载）",
    )
    parser.add_argument("--reload", action="store_true",
                        help="开发用：改代码自动重启（生产不要开）")
    parser.add_argument("--host", default=settings.HOST, help=f"监听地址，默认 {settings.HOST}")
    parser.add_argument("--port", type=int, default=settings.PORT, help=f"端口，默认 {settings.PORT}")
    parser.add_argument("--workers", type=int, default=1,
                        help="进程数，默认 1（多 worker 的限制见启动日志）")
    return parser.parse_args(argv)


def _check_startup_args(args) -> None:
    """参数自检：不合理的组合**启动前就退出**，别等运行到一半才发现。"""
    if args.reload and args.workers > 1:
        # uvicorn 本身也不允许：reload 只盯得住一个进程
        sys.exit("启动失败：--reload 与 --workers > 1 不能同时使用")

    if args.workers > 1 and sys.platform == "win32":
        sys.exit(
            "启动失败：Windows 不支持多 worker（uvicorn 的 reload/workers 依赖 fork）。"
            "本机请用单进程，多进程请部署到 Linux"
        )

    if args.workers > 1:
        # 如实说明，而不是让人以为「加 worker 就能扛更多」
        logger.warning(
            "多 worker 提醒：jobdb 全局连接、BM25 单例、IP 限流滑动窗口、爬虫任务状态"
            "都在**进程内**，N 个 worker = N 份内存 + N 倍限流额度 + 取消请求可能投错进程。"
            "要安全多实例，先把限流换成 Redis 版（见 AGENTS.md 4.10）"
        )

    if settings.DEBUG and not args.reload:
        logger.info(
            "DEBUG=true 但未启用热重载：开发时请加 --reload；生产请把 .env 的 DEBUG 设为 false"
        )


if __name__ == "__main__":
    import uvicorn

    args = parse_cli_args()
    _check_startup_args(args)
    logger.info(
        f"启动参数：host={args.host} port={args.port} workers={args.workers} "
        f"reload={args.reload}（DEBUG={settings.DEBUG}）"
    )
    uvicorn.run(
        "main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        workers=args.workers if not args.reload else None,
    )


