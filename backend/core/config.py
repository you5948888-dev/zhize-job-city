# -*- coding: utf-8 -*-
"""
应用配置 - 从 .env 文件读取
"""
import os
import re
import secrets
import logging
from pathlib import Path
from dotenv import load_dotenv

# 只依赖异常类本身，core.exceptions 不反向依赖 config，不会形成循环导入
from core.exceptions import ExceptionFactory

# 加载 .env
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _load_jwt_secret() -> str:
    """
    加载 JWT 签名密钥。

    安全要求：绝不内置公开默认值（否则任何人都能伪造任意用户的 token）。
    未配置时每次启动随机生成一个临时密钥，代价是重启后旧 token 失效，
    但安全性远高于写死的 "dev-secret-change-in-production"。
    """
    raw = (os.getenv("JWT_SECRET_KEY") or "").strip()
    if raw:
        return raw
    ephemeral = secrets.token_urlsafe(48)
    logging.getLogger(__name__).warning(
        "JWT_SECRET_KEY 未配置，已随机生成临时密钥（重启后已签发的 token 将失效）。"
        "生产环境请在 .env 中配置 JWT_SECRET_KEY。"
    )
    return ephemeral


class Settings:

    # ---- Qwen 通义千问模型 ----
    # 安全提示：API Key / 内网地址属于凭证，只允许通过 .env 注入，源码中不保留任何默认值
    # 文本大模型（内网 vLLM 部署，型号以服务端 /v1/models 为准，别在这里写死）
    QWEN_API_KEY: str = os.getenv("QWEN_API_KEY", "")
    QWEN_BASE_URL: str = os.getenv("QWEN_BASE_URL", "")
    # 名称必须与服务端 /v1/models 的 id 一致
    QWEN_MODEL: str = os.getenv("QWEN_MODEL", "Qwen3.8-27B-FP8")
    # Qwen3 默认 enable_thinking=True，思考过程也计入 max_tokens（慢且贵）。
    # 但字段位置随部署方式不同（DashScope 顶层 / vLLM chat_template_kwargs），
    # 写死任一种都可能在另一种上被忽略或 400，所以做成 JSON 环境变量：
    #   QWEN_EXTRA_BODY={"enable_thinking": false}
    #   QWEN_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}
    # 留空 = 完全跟随服务端默认（不改行为）
    QWEN_EXTRA_BODY: str = os.getenv("QWEN_EXTRA_BODY", "")
    
    # 多模态大模型 Qwen2.5-VL-32B-Instruct（支持图片+文本）
    QWEN_VL_BASE_URL: str = os.getenv("QWEN_VL_BASE_URL", "")
    # ⚠️ 必须与服务端 /v1/models 的 id **完全一致**：AVAILABLE_MODELS 里的视觉项
    # 直接取这个值，不再是代码里写死的小写名 —— 曾出现「get_model_config 发大写、
    # get_model_by_name 发小写」两个入口给服务端发不同模型名的问题。
    QWEN_VL_MODEL: str = os.getenv("QWEN_VL_MODEL", "Qwen2.5-VL-32B-Instruct")
    # VL 端点独立的额外请求字段（默认留空）。文本端的 QWEN_EXTRA_BODY 是思考开关，
    # 注入 Qwen2.5-VL 的 chat template 可能直接 400，所以两边分开配置
    QWEN_VL_EXTRA_BODY: str = os.getenv("QWEN_VL_EXTRA_BODY", "")
    # 视觉端点当前是否可用（默认 false）。
    # 50179 实测：带 QWEN_API_KEY / 不带鉴权头**都返回 401 Unauthorized** ——
    # 鉴权在网关层，尚未开通。此时若仍按 `bool(QWEN_API_KEY)` 标成可用，
    # 前端会让用户选中视觉模型，一点「简历截图分析」就炸。
    # 网关开通后把 .env 的 QWEN_VL_ENABLED 改成 true 即可，不用改代码。
    QWEN_VL_ENABLED: bool = os.getenv("QWEN_VL_ENABLED", "false").lower() == "true"
    
    # ---- BGE 向量模型 ----
    BGE_API_BASE_URL: str = os.getenv("BGE_API_BASE_URL", "")
    # 必须与服务端 /v1/models 一致：实际 id 是 BAAI/bgem3（无连字符）
    BGE_MODEL_NAME: str = os.getenv("BGE_MODEL_NAME", "BAAI/bgem3")
    BGE_API_KEY: str = os.getenv("BGE_API_KEY", "")

    # ---- 精排（rerank）----
    # 复用 BGE 服务的 /v1/rerank 端点，不引入 sentence-transformers + torch（约 2GB）。
    # 关闭或端点不可用时自动降级到召回顺序，不影响问答可用性
    RERANK_ENABLED: bool = os.getenv("RERANK_ENABLED", "true").lower() == "true"
    
    # BGE 稀疏索引向量模型（可选）
    
    # ---- 混合检索配置 (Hybrid Search) ----
    # 是否启用混合检索（稠密+稀疏）
    HYBRID_SEARCH_ENABLED: bool = os.getenv("HYBRID_SEARCH_ENABLED", "true").lower() == "true"
    # 融合方法: "rrf" (Reciprocal Rank Fusion) 或 "weighted" (加权求和)
    HYBRID_FUSION_METHOD: str = os.getenv("HYBRID_FUSION_METHOD", "rrf")
    # 稠密向量检索权重（0-1）
    HYBRID_DENSE_WEIGHT: float = float(os.getenv("HYBRID_DENSE_WEIGHT", "0.6"))
    # 稀疏检索（BM25）权重（0-1）
    HYBRID_SPARSE_WEIGHT: float = float(os.getenv("HYBRID_SPARSE_WEIGHT", "0.4"))
    # RRF 参数 k（控制排名靠后的文档权重衰减速度）
    HYBRID_RRF_K: int = int(os.getenv("HYBRID_RRF_K", "60"))
    # 每种检索的召回数量
    
    # ---- 岗位类型配置 ----
    # 支持的岗位类型
    JOB_TYPES: list = os.getenv("JOB_TYPES", "实习,校招,社招,兼职,全职,远程,合同工,外包,劳务派遣").split(",")
    # 默认岗位类型
    DEFAULT_JOB_TYPE: str = os.getenv("DEFAULT_JOB_TYPE", "社招")
    
    # ---- 爬虫平台配置 ----
    # 支持的平台列表
    CRAWL_PLATFORMS: list = os.getenv("CRAWL_PLATFORMS", "BOSS直聘,猎聘,牛客,实习僧,智联,前程无忧").split(",")
    # 每个平台最大采集数量
    CRAWL_MAX_PER_PLATFORM: int = int(os.getenv("CRAWL_MAX_PER_PLATFORM", "500"))
    # 是否启用新平台
            
    # ---- 城市配置 ----
    # 支持的城市列表
    CRAWL_CITIES: list = os.getenv("CRAWL_CITIES", "北京,上海,广州,深圳,杭州,成都,南京,武汉,西安,厦门,长沙,苏州,天津,重庆,郑州,青岛,合肥,济南,福州,昆明").split(",")
    
    # ---- 岗位类型检测配置 ----
    # 是否启用智能岗位类型检测
    JOB_TYPE_DETECTION_ENABLED: bool = os.getenv("JOB_TYPE_DETECTION_ENABLED", "true").lower() == "true"
    # 兼职关键词
    PARTTIME_KEYWORDS: list = os.getenv("PARTTIME_KEYWORDS", "兼职,part-time,临时工,日结,周结,小时工").split(",")
    # 远程关键词
    REMOTE_KEYWORDS: list = os.getenv("REMOTE_KEYWORDS", "远程,remote,居家办公,wfh").split(",")
    # 外包关键词
    OUTSOURCE_KEYWORDS: list = os.getenv("OUTSOURCE_KEYWORDS", "外包,外派,驻场,人力外包").split(",")
    
    # ---- 简历解析配置 ----
    RESUME_UPLOAD_DIR: str = os.getenv("RESUME_UPLOAD_DIR", "uploads/resumes")
    RESUME_MAX_FILE_SIZE: int = int(os.getenv("RESUME_MAX_FILE_SIZE", "10")) * 1024 * 1024  # MB 转字节
    RESUME_ALLOWED_TYPES: list = os.getenv("RESUME_ALLOWED_TYPES", "pdf,docx,doc,txt").split(",")
    RESUME_PARSE_MODEL: str = os.getenv("RESUME_PARSE_MODEL", "Qwen3.8-27B-FP8")
    
    # ---- 推荐配置 ----
    RECOMMENDATION_DAILY_COUNT: int = int(os.getenv("RECOMMENDATION_DAILY_COUNT", "10"))
    RECOMMENDATION_SIMILAR_COUNT: int = int(os.getenv("RECOMMENDATION_SIMILAR_COUNT", "5"))
    RECOMMENDATION_ENABLED: bool = os.getenv("RECOMMENDATION_ENABLED", "true").lower() == "true"
    HYBRID_RECALL_K: int = int(os.getenv("HYBRID_RECALL_K", "20"))
    BGE_SPARSE_API_URL: str = os.getenv("BGE_SPARSE_API_URL", "")
    """全局配置"""

    # ---- 数据库 ----
    DB_HOST: str = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT: int = int(os.getenv("DB_PORT", "3306"))
    DB_USER: str = os.getenv("DB_USER", "root")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "123456")
    # 库名一律用小写：Windows 的 MySQL 大小写不敏感，Linux 默认敏感，
    # 大小写不一致会导致「本机能跑、服务器连不上」
    DB_NAME: str = os.getenv("DB_NAME", "aijob_analysis")

    @property
    def DATABASE_URL(self) -> str:
        return (
            f"mysql+pymysql://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            f"?charset=utf8mb4"
        )

    # ---- JWT ----
    JWT_SECRET_KEY: str = _load_jwt_secret()
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_DAYS: int = int(os.getenv("JWT_EXPIRE_DAYS", "7"))

    # ---- MiMo AI 模型 ----
    MIMO_API_KEY: str = os.getenv("MIMO_API_KEY", "")
    MIMO_BASE_URL: str = os.getenv("MIMO_BASE_URL", "https://token-plan-cn.xiaomimimo.com/v1/chat/completions")
    MIMO_MODEL: str = os.getenv("MIMO_MODEL", "mimo-v2.5")
    MIMO_MODEL_PRO: str = os.getenv("MIMO_MODEL_PRO", "mimo-v2.5-pro")
    # 已弃用：多模态统一走 QWEN_VL_BASE_URL / QWEN_VL_MODEL，代码中已无引用。
    # 保留字段只为兼容旧 .env，新配置不要再写它。
    MIMO_MODEL_VISION: str = os.getenv("MIMO_MODEL_VISION", "mimo-v2.5-pro")

    # ---- DeepSeek 官方 API（OpenAI 兼容）----
    # 注意：这是**手工切换**的备用通道，代码里没有自动降级 ——
    # 内网 Qwen 挂掉时 get_provider 不会自动改用 DeepSeek，需要把
    # DEFAULT_MODEL（或前端会话里选的模型）手工指过来。
    # 要做自动切换的话，必须同时解决「主通道报错被静默掩盖成备用通道在跑」。
    # base_url 建议写到 /v1/chat/completions；只写域名也可，DeepSeekProvider 会自动补全路径。
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv(
        "DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1/chat/completions"
    )
    # 模型名以服务端实际 id 为准：官方 /v1/models 返回的是 deepseek-flash，
    # 传 deepseek-chat 也会被映射过去，但显式写实际名更不容易出错
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")

    # ---- 默认对话模型 ----
    # 必须按「凭证是否就绪」来选：MiMo 的 key 没配时若仍把 mimo 当默认，
    # 前端建会话默认选中它，用户一发消息就是 401 Invalid API Key
    DEFAULT_MODEL: str = (
        os.getenv("DEFAULT_MODEL", "")
        or (MIMO_MODEL if MIMO_API_KEY else QWEN_MODEL)
    )

    # ---- 可用模型列表（前端展示） ----
    # available 字段供前端判断：未配置 key 的模型应置灰/跳过，
    # 而不是让用户选了之后收到 401
    AVAILABLE_MODELS = [
        # MiMo 模型
        # 已配置凭证的模型排在前面（前端默认选第一个可用的）
        {
            "name": "Qwen3.8-27B-FP8",
            "label": "Qwen3.8 27B FP8（文本）",
            "description": "通义千问文本模型，FP8 量化；名称以服务端 /v1/models 为准",
            "supports_vision": False,
            "type": "qwen",
            "platform": "qwen",
            "available": bool(QWEN_API_KEY),
        },
        {
            "name": "deepseek-flash",
            "label": "DeepSeek Flash（官方）",
            "description": "DeepSeek 官方 API，OpenAI 兼容；内网模型不可用时的备份通道",
            "supports_vision": False,
            "type": "deepseek",
            "platform": "deepseek",
            "available": bool(DEEPSEEK_API_KEY),
        },
        {
            # 名字直接取 .env 的 QWEN_VL_MODEL：注册表就是发给服务端的那个字符串。
            # 这里若另写一个小写名，get_model_by_name 会把小写名发出去（vLLM 404），
            # 而 get_model_config("qwen_vl") 发的是大写名 —— 两个入口各说各话
            "name": QWEN_VL_MODEL,
            "label": "Qwen2.5 VL 32B（多模态）",
            "description": "通义千问视觉语言模型，支持图片+文本输入，适合简历截图分析",
            "supports_vision": True,
            "type": "qwen_vl",
            "platform": "qwen_vl",
            # 不能只看 QWEN_API_KEY：50179 用这把 key 也是 401（网关未开通）。
            # 只有显式打开 QWEN_VL_ENABLED 才对外宣称可用
            "available": QWEN_VL_ENABLED and bool(QWEN_API_KEY),
        },
        {
            "name": "mimo-v2.5",
            "label": "MiMo v2.5（标准）",
            "description": "小米标准对话模型，速度快，适合日常问答",
            "supports_vision": False,
            "type": "standard",
            "platform": "mimo",
            "available": bool(MIMO_API_KEY),
        },
        {
            "name": "mimo-v2.5-pro",
            "label": "MiMo v2.5 Pro（增强）",
            "description": "小米增强模型，支持视觉理解，适合复杂分析与图片问答",
            "supports_vision": True,
            "type": "pro",
            "platform": "mimo",
            "available": bool(MIMO_API_KEY),
        },
    ]

    # 有图片时强制使用的模型名；同样只能来自 .env，不能另写一份
    VISION_MODEL = QWEN_VL_MODEL

    def get_model_config(self, model_type: str = "standard") -> tuple:
        """返回 (平台名, base_url, api_key, model_name)"""
        # MiMo 模型
        if model_type == "pro" or model_type == "vision":
            return ("mimo", self.MIMO_BASE_URL, self.MIMO_API_KEY, self.MIMO_MODEL_PRO)
        if model_type == "standard":
            return ("mimo", self.MIMO_BASE_URL, self.MIMO_API_KEY, self.MIMO_MODEL)
        
        # Qwen 文本模型
        if model_type == "qwen":
            return ("qwen", self.QWEN_BASE_URL, self.QWEN_API_KEY, self.QWEN_MODEL)
        
        # Qwen 多模态模型
        if model_type == "qwen_vl":
            return ("qwen_vl", self.QWEN_VL_BASE_URL, self.QWEN_API_KEY, self.QWEN_VL_MODEL)

        # DeepSeek 官方模型
        if model_type == "deepseek":
            return ("deepseek", self.DEEPSEEK_BASE_URL, self.DEEPSEEK_API_KEY, self.DEEPSEEK_MODEL)
        
        # 未知类型：按默认模型解析，不要硬编码 MiMo（它的 key 可能没配）
        platform, base_url, api_key, mname = self.get_model_by_name(self.DEFAULT_MODEL)[:4]
        return (platform, base_url, api_key, mname)

    def get_model_by_name(self, model_name: str) -> tuple:
        """
        根据具体模型名返回 (平台名, base_url, api_key, model_name, supports_vision)。

        匹配不区分大小写（配置和前端习惯写小写），但**发给服务端的必须是
        注册表里的原始名称** —— vLLM 等推理服务对模型名大小写敏感，
        传小写会直接 HTTP 404「model does not exist」。
        """
        for m in self.AVAILABLE_MODELS:
            if m["name"].lower() == (model_name or "").lower():
                real_name = m["name"]
                platform = m.get("platform", "mimo")

                if platform == "mimo":
                    return (
                        "mimo", self.MIMO_BASE_URL, self.MIMO_API_KEY,
                        real_name, m.get("supports_vision", False),
                    )
                elif platform == "qwen":
                    return (
                        "qwen", self.QWEN_BASE_URL, self.QWEN_API_KEY,
                        real_name, False,
                    )
                elif platform == "qwen_vl":
                    return (
                        "qwen_vl", self.QWEN_VL_BASE_URL, self.QWEN_API_KEY,
                        real_name, True,
                    )
                elif platform == "deepseek":
                    return (
                        "deepseek", self.DEEPSEEK_BASE_URL, self.DEEPSEEK_API_KEY,
                        real_name, False,
                    )

        # 兜底一：按默认模型再解析一次（DEFAULT_MODEL 注册在 AVAILABLE_MODELS 中，
        # 所以通常在这一步就返回了）
        if (model_name or "").lower() != self.DEFAULT_MODEL.lower():
            return self.get_model_by_name(self.DEFAULT_MODEL)

        # 兜底二：走到这里说明连 DEFAULT_MODEL 都没注册（配置漂移）。
        # 不能硬编码 qwen —— 那会造成「.env 指着别的平台、实际在跑 Qwen」的静默错配，
        # 排查时以为是模型问题，其实是路由问题。改为挑第一个有凭证的模型。
        logging.getLogger(__name__).warning(
            f"[config] 模型 {model_name!r} 未在 AVAILABLE_MODELS 中注册，回退到第一个可用模型"
        )
        for model in self.AVAILABLE_MODELS:
            if not model.get("available"):
                continue
            if model["name"].lower() == (model_name or "").lower():
                continue  # 防止自己调自己（platform 未识别的项会在循环里落空）
            return self.get_model_by_name(model["name"])

        # 一个凭证都没配：返回一个注定 401 的通道只会让问题出现在更远的地方。
        # 用业务异常而不是 ValueError —— 后者会被全局处理器包成 500「服务器内部错误」，
        # 用户完全看不出是 .env 少了一行 key
        raise ExceptionFactory.config_missing(
            "没有任何可用的 LLM 凭证：请检查 .env 里的 QWEN_API_KEY / DEEPSEEK_API_KEY / MIMO_API_KEY",
            details={"requested_model": model_name},
        )

    # ---- 采集失败重试 ----
    # 总尝试次数（1 表示不重试）。爬虫失败多来自反爬拦截/页面结构变化/网络抖动，
    # 这类是瞬时问题，重试往往能过；但必须有上限，否则真被封禁时会无限消耗。
    CRAWL_MAX_RETRIES: int = int(os.getenv("CRAWL_MAX_RETRIES", "2"))
    # 退避基数（秒）：第 n 次重试前等待 backoff * n
    CRAWL_RETRY_BACKOFF: float = float(os.getenv("CRAWL_RETRY_BACKOFF", "5.0"))

    # ---- 采集并发闸门与同平台冷却（防高频高量触发风控）----
    # 进程级并发上限：同一时刻最多几个采集任务在跑。每个任务一个浏览器，
    # 多任务同时打同一平台 = 请求量翻倍，是触发风控的头号原因。
    # 0 = 不限（退回旧行为）。超限时新任务直接拒绝（HTTP 429），由用户稍后重试。
    CRAWL_MAX_CONCURRENT: int = max(
        0, int(os.getenv("CRAWL_MAX_CONCURRENT", "2"))
    )
    # 同平台冷却：某平台判定触发风控后，多少秒内拒绝该平台的新采集任务。
    # 0 = 关闭冷却。注意冷却是进程内的（重启清零），非跨实例共享。
    CRAWL_PLATFORM_COOLDOWN: int = max(
        0, int(os.getenv("CRAWL_PLATFORM_COOLDOWN", "300"))
    )
    # 风控信号关键词：任务异常消息/页面文本命中任一即判定为风控，
    # 触发后该平台进入冷却、且本次不重试（越重试越容易被封）。
    CRAWL_RISK_KEYWORDS: list = [
        k.strip() for k in os.getenv(
            "CRAWL_RISK_KEYWORDS",
            "安全验证,验证码,滑块,访问频繁,访问过于频繁,账号异常,登录失效,"
            "操作频繁,请稍后再试,Security Verification,captcha,forbidden,"
            "risk control,请求过于频繁,429",
        ).split(",") if k.strip()
    ]

    # 采集成功后自动增量同步向量库
    # 为什么需要：RAG 只查 ChromaDB、不查 MySQL。不同步意味着「采了但检索不到」，
    # 而且完全静默 —— 实测 739 条岗位只有 636 条在向量库里，差的 103 条正是新采的。
    # 走增量（只处理缺失/文本变化的），失败只告警，绝不影响采集结果。
    RAG_AUTO_SYNC_AFTER_CRAWL: bool = (
        os.getenv("RAG_AUTO_SYNC_AFTER_CRAWL", "true").lower() == "true"
    )

    # ---- 采集配置 ----
    CRAWL_DEFAULT_TARGET: int = int(os.getenv("CRAWL_DEFAULT_TARGET", "100"))
    CRAWL_MAX_TARGET: int = int(os.getenv("CRAWL_MAX_TARGET", "1000"))
    CRAWL_PAGE_INTERVAL: float = float(os.getenv("CRAWL_PAGE_INTERVAL", "2.0"))

    # 选一个岗位族时展开成几个搜索词（含族名本身）。
    # 为什么不能"全展开"：族内中文写法最多的有 33 种，全搜等于请求数 ×33，
    # 每多一个词就多一轮翻页 + 随机延迟，反爬风险与耗时同步放大
    # （反检测四层策略见 AGENTS.md 4.3）。
    # 为什么默认 6 而不是原来的 3：3 个词只覆盖最高频写法，长尾写法（「LLM应用工程师」
    # 「AIGC应用开发」）采不到，用户体感就是"关键词不全"。6 个是成本与覆盖的折中，
    # 剩下的写法在采集页可单独勾选（按原样搜，不展开）。
    CRAWL_KEYWORDS_PER_FAMILY: int = max(
        1, min(12, int(os.getenv("CRAWL_KEYWORDS_PER_FAMILY", "6")))
    )

    # ---- ChromaDB (RAG) ----
    CHROMA_PERSIST_DIR: str = os.getenv("CHROMA_PERSIST_DIR", str(BASE_DIR / "chroma_data"))
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "BAAI/bge-base-zh-v1.5")

    # ---- 文件上传 ----
    UPLOAD_DIR: str = str(BASE_DIR / "uploads")
    UPLOAD_IMAGE_MAX_SIZE: int = 10 * 1024 * 1024  # 10MB
    UPLOAD_ALLOWED_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp"}
    # 非图片附件的扩展名白名单。必须白名单而不是黑名单：`backend/uploads` 是同源静态托管
    # （main.py 挂 /uploads），一旦允许 .html/.svg/.js 落盘，就等于给自己开了一个存储型 XSS。
    UPLOAD_ALLOWED_FILE_EXTS = {
        e.strip().lower().lstrip(".")
        for e in os.getenv(
            "UPLOAD_ALLOWED_FILE_EXTS", "pdf,doc,docx,xls,xlsx,ppt,pptx,txt,md,csv,zip"
        ).split(",")
        if e.strip()
    }
    UPLOAD_BASE_URL: str = os.getenv("UPLOAD_BASE_URL", "")  # 留空则使用 /uploads

    # ---- 日志 ----
    LOG_DB_ENABLED: bool = True  # 是否把日志写入数据库
    LOG_OPERATIONS_EXCLUDE = {"/health", "/docs", "/openapi.json", "/redoc"}
    # 审计口径：`request` 类型（每请求一行）默认**不入库**，只留慢请求 / 4xx / 5xx / 采样。
    # 实测改造前 16294/20400（79.9%）都是 request 行，真正的操作审计被埋掉了。
    LOG_SLOW_REQUEST_MS: int = 1000      # 超过这个耗时的普通请求要留档（排障用）
    LOG_SAMPLE_RATE: float = 0.01        # 其余成功请求按 1% 采样留档
    # 保留期：审计类要留得久（等保对网络日志是 ≥6 个月），请求流水只值一个月
    LOG_RETENTION_ENABLED: bool = True
    LOG_RETENTION_REQUEST_DAYS: int = 30
    LOG_RETENTION_OTHER_DAYS: int = 180
    LOG_RETENTION_INTERVAL_H: int = 24   # 清理线程的巡检间隔
    # 文件日志不能只按天轮转、永不删除（实测 21 个文件 / 19.3MB 且一直在涨）
    LOG_FILE_KEEP_DAYS: int = 14
    LOG_FILE_MAX_MB: int = 500
    # 输出格式：text（人读，默认）| json（一行一个 JSON 对象，接 Loki/ELK 时切这个）
    LOG_FORMAT: str = "text"
    # ERROR 告警：同类消息在窗口内聚合成一条，落 log_entries（operation_type=alert）
    ALERT_ENABLED: bool = True
    ALERT_WINDOW_S: int = 300        # 聚合窗口：5 分钟内同一个错只算一类
    ALERT_SUMMARY_HOURS: int = 24    # 告警条默认统计最近 24 小时

    # ---- 服务 ----
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))
    DEBUG: bool = os.getenv("DEBUG", "true").lower() == "true"

    # ---- CORS ----
    # 前端 dev 端口 5180（见 vite.config.js：5173 让给本机另一个前端项目，避免 IPv4/IPv6 双占用）
    # 5173 保留在默认值里，方便临时用 --port 5173 起前端调试
    CORS_ORIGINS: list = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5180,http://127.0.0.1:5180,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")

    # ---- 限流 ----
    # 接口级滑动窗口限流：保护登录接口（防暴力破解）与 LLM 相关接口（防 token 被刷爆）
    RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"

    # ---- 并发 ----
    # 同步路由/SSE 生成器使用的 anyio 线程池上限（默认 40）。
    # SSE 长连接会持续占用一个线程，并发聊天多时 40 很容易打满。
    THREAD_POOL_SIZE: int = int(os.getenv("THREAD_POOL_SIZE", "120"))

    # LLM 并发闸门（services/llm/concurrency.py）：同时进行中的模型调用数上限。
    # 与上面的 IP 限流不是一回事 —— 限流管「每分钟多少次」，这里管「同一瞬间几个在跑」。
    # 内网 vLLM 并发槽位有限，超发只会让所有人一起变慢。0 = 关闭
    # 只管**异步**链路（网页 SSE / Agent）。
    LLM_MAX_CONCURRENCY: int = int(os.getenv("LLM_MAX_CONCURRENCY", "4"))
    # 同步（工作线程内）模型调用的并发上限：简历解析 parse_resume_with_llm、
    # 简历分析/按 JD 优化 _llm_text 都在线程里跑 provider.chat，拿不到 asyncio 信号量，
    # 由 llm_slot_sync() 单独限制。不设这条时，简历链路能同时打多少路模型只由
    # THREAD_POOL_SIZE（默认 120）决定 —— 与「模型调用数有上限」的说法自相矛盾。
    # 模型侧总并发上限 = LLM_MAX_CONCURRENCY + LLM_SYNC_MAX_CONCURRENCY。0 = 关闭
    LLM_SYNC_MAX_CONCURRENCY: int = int(os.getenv("LLM_SYNC_MAX_CONCURRENCY", "2"))
    # 排队等待上限（秒）。等不到就返回 429 让用户稍后重试，
    # 而不是无限期挂住 —— 挂着只会把超时从几秒拖成几十秒
    LLM_QUEUE_TIMEOUT: float = float(os.getenv("LLM_QUEUE_TIMEOUT", "15"))

    # ---- v2.0 RAG 增强 ----
    # HyDE 查询重写开关（True 时启用，会多调一次 LLM）
    RAG_HYDE_ENABLED: bool = os.getenv("RAG_HYDE_ENABLED", "false").lower() == "true"
    # 多轮上下文检索：拼接最近 N 轮历史消息到 query
    RAG_MULTI_TURN_HISTORY: int = int(os.getenv("RAG_MULTI_TURN_HISTORY", "3"))
    # Agent 模式开关（Function Calling 调岗位接口）
    AGENT_ENABLED: bool = os.getenv("AGENT_ENABLED", "true").lower() == "true"
    # Agent 最大工具调用迭代次数（防止死循环）
    AGENT_MAX_ITERATIONS: int = int(os.getenv("AGENT_MAX_ITERATIONS", "5"))

    # ---- v2.0 Prompt 模板配置 ----
    # 把 system prompt 从 chat_service.py 硬编码抽出来，方便调优和切换风格
    PROMPT_TEMPLATES: dict = {
        # 图片多模态场景
        "vision": (
            "你是一个 AI 岗位分析助手，具备图片理解能力。\n\n"
            "用户可能会上传简历截图、岗位 JD 截图、数据图表等与求职相关的图片。\n\n"
            "## 核心规则\n"
            "1. 准确描述图片中的文字与结构。\n"
            "2. 结合岗位分析知识库回答用户的问题。\n"
            "3. 不编造图片中不存在的信息。\n"
            "4. 如果图片不清晰或内容与岗位无关，请如实说明。"
        ),
        # 有 RAG 上下文的常规问答
        "rag": (
            "你是一个 AI 岗位分析助手。你的任务是根据数据库中采集的真实岗位数据，"
            "回答用户关于实习/校招/社招岗位的问题。\n\n"
            "以下是与用户问题最相关的岗位数据：\n\n"
            "{rag_context}\n\n"
            "## 核心规则（必须严格遵守）\n"
            "1. **只基于上面的数据回答**。禁止编造、推测、杜撰任何岗位信息。"
            "如果数据不足以回答，直接说「当前数据库中没有足够数据回答这个问题，建议先采集更多岗位数据。」\n"
            "2. **拒绝非岗位相关问题**。如果用户的问题与求职、实习、校招、社招、岗位分析无关，"
            "回复：「我只能回答与岗位招聘相关的问题。」\n"
            "3. **引用数据来源**。回答时必须引用具体岗位编号，如「根据[岗位3]的数据...」\n"
            "4. **不编造统计数字**。如果说『XX%的岗位要求...』，必须是从数据中实际统计的，"
            "不能凭印象编造。如果没统计过，就说「根据检索到的N条数据分析...」\n"
            "5. **明确区分事实和推测**。基于数据得出的结论用「数据显示」，"
            "通用知识用「一般来说」，不要混淆两者。\n"
            "6. **数据不足时主动说明**。如果检索到的数据只有几条，"
            "要说明「样本量较少（仅N条），结论可能不够全面」。"
        ),
        # 无 RAG 上下文
        "no_rag": (
            "你是一个 AI 岗位分析助手。\n\n"
            "## 核心规则\n"
            "1. **目前数据库中没有与问题相关的岗位数据**。"
            "你必须如实告知用户：「当前数据库中没有找到相关岗位数据，无法基于真实数据回答。」\n"
            "2. **禁止编造岗位信息**。不能虚构公司名、薪资、岗位要求等。\n"
            "3. **可以提供通用建议**。如果是通用求职问题（如『简历怎么写』），"
            "可以基于通用知识回答，但要说明「这是通用建议，非基于数据库分析」。\n"
            "4. **引导用户采集数据**。建议用户先通过采集管理功能获取相关岗位数据后再提问。"
        ),
        # HyDE 查询重写：让 LLM 生成假设性答案文档用于 embedding
        "hyde": (
            "请根据用户问题，假设你已基于岗位数据库检索到了理想答案，"
            "直接写出一段 150-300 字的『假设性回答』（包含可能的公司、城市、薪资、技能等关键词）。"
            "只输出回答正文，不要解释，不要重复问题。\n\n"
            "用户问题：{question}"
        ),
        # Agent Function Calling 系统提示
        "agent": (
            "你是一个 AI 岗位分析 Agent。你可以调用以下工具获取岗位数据：\n\n"
            "{tools_description}\n\n"
            "## 工作流程\n"
            "1. 分析用户问题，判断需要调用哪个工具、用什么参数\n"
            "2. 输出工具调用（严格 JSON 格式）：\n"
            '   {{"tool": "工具名", "arguments": {{"参数名": "参数值"}}}}\n'
            "3. 系统会执行工具并把结果返回给你\n"
            "4. 基于工具返回的数据回答用户，必须引用具体岗位编号\n\n"
            "## 规则\n"
            "- 一次只调用一个工具\n"
            "- 如果用户问题不明确，先反问澄清\n"
            "- **不需要工具就能回答时（闲聊、澄清、已有数据足够），直接输出自然语言答案，不要输出 JSON**\n"
            "- 最终回答里不得出现 {{\"tool\": ...}} 这类调用片段，也不要用 markdown 代码块包装回答\n"
            "- 工具返回数据不足时，如实说明\n"
            "- 禁止编造工具没返回的数据"
        ),
        # 推荐问题生成
        "recommend": (
            "你是一个 AI 岗位分析助手。根据用户最近的对话，生成 3 个相关的追问。\n"
            "规则：\n"
            "1. 只能生成与岗位招聘、求职、实习、技能、薪资相关的问题\n"
            "2. 只输出问题列表，每行一个，不要编号\n"
            "3. 不要生成与岗位无关的问题\n"
            "4. 最多 3 个问题"
        ),
    }

    def get_prompt(self, template_name: str, **kwargs) -> str:
        """
        获取指定模板的 prompt，支持变量填充。
        用法：settings.get_prompt("rag", rag_context="...")

        降级策略：
          - 过滤值为 None 的 kwargs（避免出现 "None" 字面量）
          - 变量填充失败的占位符会被清空（避免 {xxx} 泄漏给 LLM）
        """
        template = self.PROMPT_TEMPLATES.get(template_name, "")
        if not template:
            return ""
        # 过滤 None 值
        clean_kwargs = {k: v for k, v in kwargs.items() if v is not None}
        try:
            if clean_kwargs:
                return template.format(**clean_kwargs)
            # 无可填充变量时，清理掉未填充的 {xxx} 占位符（避免泄漏给 LLM）
            return re.sub(r"\{[a-zA-Z_]\w*\}", "", template)
        except (KeyError, IndexError) as e:
            # 变量缺失：填充能填的，剩下的占位符清空
            try:
                partial = template.format(**clean_kwargs)
            except Exception:
                partial = template
            return re.sub(r"\{[a-zA-Z_]\w*\}", "", partial)


settings = Settings()







