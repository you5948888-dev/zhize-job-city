# -*- coding: utf-8 -*-
"""技能提取与归一化工具。

三层职责，缺一层就会在统计/筛选里露馅：

1. **词表**（`SKILL_PATTERNS`）：爬虫能从 JD 文本里认出来的技能。词表空一格，
   该技能就永远不进库；加了词条要顺手在 `SKILL_ALIASES` 里兼容它的写法。
2. **对齐**（`canonical_skill` / `normalize_skills`）：别名、大小写、分隔符三件事。
3. **抽取**（`extract_skills`）：文本 → 分号分隔字符串，落库格式只此一种。

为什么必须对齐（都是实际踩到的）：
- 拉勾、应届生的标签本身就是「、」分隔，下游按 `split(";")` 解析会把
  「Java、Spring Boot」当成**一个**技能，统计里出现整串、筛选框也点不中；
- 同一技术有多种写法（k8s / Kubernetes、springboot / Spring Boot、sklearn / Scikit-learn），
  不归一就在词频里各占一行，Top N 被拆票，热度排序失真。
"""
import re
from collections import OrderedDict


# ============================================================ 1. 词表
# 键 = 规范名（落库就用这个写法），值 = 能认出它的正则
SKILL_PATTERNS = OrderedDict([
    # ---- 编程语言 ----
    ("Python", (r"\bpython\b",)),
    ("Java", (r"\bjava\b",)),
    ("C++", (r"(?<!\w)c\+\+(?!\w)",)),
    ("Go", (r"\bgolang\b", r"\bgo\s*语言\b")),
    ("JavaScript", (r"\bjavascript\b", r"\bjs\b")),
    ("TypeScript", (r"\btypescript\b", r"\bts\b")),
    ("Rust", (r"\brust\b",)),
    ("SQL", (r"\bsql\b",)),
    ("Shell", (r"\bshell\b", r"shell\s*脚本")),

    # ---- 数据库 / 缓存 ----
    ("MySQL", (r"\bmysql\b",)),
    ("PostgreSQL", (r"\bpostgres(?:ql)?\b",)),
    ("MongoDB", (r"\bmongodb\b",)),
    ("Redis", (r"\bredis\b",)),
    ("Elasticsearch", (r"\belasticsearch\b", r"\bes\b")),
    ("Oracle", (r"\boracle\b",)),
    ("SQL Server", (r"\bsql\s*server\b",)),
    ("SQLite", (r"\bsqlite\b",)),
    ("TiDB", (r"\btidb\b",)),
    ("ClickHouse", (r"\bclickhouse\b",)),
    ("HBase", (r"\bhbase\b",)),

    # ---- Web 框架 / 中间件 ----
    ("FastAPI", (r"\bfastapi\b",)),
    ("Django", (r"\bdjango\b",)),
    ("Flask", (r"\bflask\b",)),
    ("Spring Boot", (r"\bspring[\s-]*boot\b",)),
    ("Spring Cloud", (r"\bspring[\s-]*cloud\b",)),
    ("MyBatis", (r"\bmybatis\b",)),
    ("Netty", (r"\bnetty\b",)),
    ("gRPC", (r"\bgrpc\b",)),
    ("WebSocket", (r"\bwebsocket\b",)),
    ("Nginx", (r"\bnginx\b",)),
    ("Celery", (r"\bcelery\b",)),
    ("Kafka", (r"\bkafka\b",)),
    ("RabbitMQ", (r"\brabbitmq\b",)),
    ("RocketMQ", (r"\brocketmq\b",)),
    ("Zookeeper", (r"\bzookeeper\b", r"\bzk\b")),

    # ---- DevOps / 云平台 ----
    ("Linux", (r"\blinux\b",)),
    ("Docker", (r"\bdocker\b",)),
    ("Kubernetes", (r"\bkubernetes\b", r"\bk8s\b")),
    ("Git", (r"\bgit\b",)),
    # GitHub / Postman：JD 里的高频工具链，不并进 Git（「Git 分支管理」与「用 GitHub 协作」不是一回事）。
    # 注意 `github copilot` 只会命中 GitHub —— 没有单独的 Copilot 词条，暂不拆
    ("GitHub", (r"\bgithub\b",)),
    ("Postman", (r"\bpostman\b",)),
    ("Jenkins", (r"\bjenkins\b",)),
    ("CI/CD", (r"\bci\s*/\s*cd\b", r"持续集成", r"持续交付")),
    ("Prometheus", (r"\bprometheus\b",)),
    ("Grafana", (r"\bgrafana\b",)),
    ("Ansible", (r"\bansible\b",)),
    ("AWS", (r"\baws\b", r"亚马逊云")),
    ("Azure", (r"\bazure\b",)),
    ("阿里云", (r"阿里云", r"\baliyun\b")),
    ("腾讯云", (r"腾讯云",)),
    ("华为云", (r"华为云",)),

    # ---- 大数据 / 数据工程 ----
    ("Spark", (r"\bspark\b",)),
    ("Flink", (r"\bflink\b",)),
    ("Hadoop", (r"\bhadoop\b",)),
    ("Hive", (r"\bhive\b",)),
    ("Airflow", (r"\bairflow\b",)),
    ("ETL", (r"\betl\b",)),
    ("数据仓库", (r"数据仓库", r"数仓")),
    ("Tableau", (r"\btableau\b",)),
    ("Power BI", (r"\bpower\s*bi\b",)),

    # ---- AI/ML 框架与工具 ----
    ("PyTorch", (r"\bpytorch\b",)),
    ("TensorFlow", (r"\btensorflow\b",)),
    ("Transformers", (r"\btransformers?\b",)),
    ("Hugging Face", (r"\bhugging\s*face\b", r"\bhuggingface\b")),
    ("Scikit-learn", (r"\bscikit-learn\b", r"\bsklearn\b")),
    ("Pandas", (r"\bpandas\b",)),
    ("NumPy", (r"\bnumpy\b",)),
    ("XGBoost", (r"\bxgboost\b",)),
    ("LightGBM", (r"\blightgbm\b",)),
    ("CUDA", (r"\bcuda\b",)),
    ("vLLM", (r"\bvllm\b",)),
    ("TensorRT", (r"\btensorrt\b",)),
    ("DeepSpeed", (r"\bdeepspeed\b",)),
    ("OpenCV", (r"\bopencv\b",)),
    ("OCR", (r"\bocr\b", r"光学字符识别")),
    ("YOLO", (r"\byolo",)),
    ("模型量化", (r"模型量化", r"量化压缩", r"\bquantization\b")),
    ("分布式训练", (r"分布式训练", r"\bdistributed\s+training\b")),

    # ---- AI/大模型 应用层 ----
    # 注意：LLM 只认英文、大模型只认中文 —— 早期两条正则都含 \bllm\b，
    # 同一段 JD 会同时产出「大模型」和「LLM」两个技能，词频凭空翻倍
    ("大模型", (r"大模型", r"大型语言模型")),
    ("LLM", (r"\bllms?\b",)),
    ("RAG", (r"\brag\b", r"检索增强生成")),
    ("Agent", (r"\bagents?\b", r"智能体")),
    ("LangChain", (r"\blangchain\b",)),
    ("LangGraph", (r"\blanggraph\b",)),
    ("LlamaIndex", (r"\bllama[\s-]*index\b",)),
    ("CrewAI", (r"\bcrewai\b",)),
    ("Dify", (r"\bdify\b",)),
    ("Coze", (r"\bcoze\b",)),
    # ---- AI 编程工具（2026 年 JD 高频）----
    # 三条独立而不是合成「AI 编程工具」：JD 直接写工具名，合并会丢掉「用 Cursor 还是 Codex」的区分度。
    # ⚠️ Cursor 与数据库游标 cursor 同形：中文 JD 一般写「游标」，英文 JD 可能误报一条技能标签，
    #    影响面仅限技能词频（不改岗位类型/薪资），暂不收窄；误报变多再改成 cursor\s*(ide|编辑器)
    ("Cursor", (r"\bcursor\b",)),
    ("Claude", (r"\bclaude\b",)),
    ("Codex", (r"\bcodex\b",)),
    ("MCP", (r"\bmcp\b", r"model\s*context\s*protocol")),
    ("向量数据库", (r"向量数据库", r"\bmilvus\b", r"\bfaiss\b", r"\bchromadb\b", r"\bweaviate\b", r"\bpgvector\b")),
    ("Embedding", (r"\bembeddings?\b", r"文本嵌入")),
    ("Prompt", (r"\bprompts?\b", r"提示词工程", r"提示工程")),
    ("微调", (r"模型微调", r"\bsft\b", r"\blora\b", r"\bqlora\b", r"\bfine[\s-]*tun")),
    ("RLHF", (r"\brlhf\b", r"\bdpo\b", r"人类反馈强化学习")),

    # ---- AI 应用领域 ----
    ("AIGC", (r"\baigc\b",)),
    # 自然语言处理只挂在 NLP 上（别名），单独再列一条会让同一段文本产出两个技能
    ("NLP", (r"\bnlp\b", r"自然语言处理")),
    ("多模态", (r"多模态", r"\bmultimodal\b")),
    # 扩散模型：`\bdiffusion\b` 一并覆盖 Stable Diffusion / latent diffusion，不单列工具名
    ("扩散模型", (r"扩散模型", r"\bdiffusion\b")),
    ("知识图谱", (r"知识图谱", r"\bknowledge\s*graph\b")),
    # 英文缩写归到中文规范名（不新增词条，否则「ML」与「机器学习」在词频榜各占一行、Top N 拆票）
    # `\bml\b` 不会命中 HTML（ml 前面是 T，非词边界），`\brl\b` 不会命中 RLHF（后面是 H）
    ("机器学习", (r"机器学习", r"\bmachine\s+learning\b", r"\bml\b")),
    ("深度学习", (r"深度学习", r"\bdeep\s+learning\b")),
    # 注意：不要加 \bcv\b —— 中文招聘语境里 "CV" 绝大多数指简历（"投递CV"），
    # 会把「计算机视觉」误判到大量无关岗位上，污染技能统计与匹配分
    ("计算机视觉", (r"计算机视觉", r"\bcomputer\s+vision\b")),
    ("推荐系统", (r"推荐系统", r"推荐算法")),
    ("强化学习", (r"强化学习", r"\breinforcement\s+learning\b", r"\brl\b")),
    ("语音识别", (r"语音识别", r"\basr\b")),

    # ---- 前端 ----
    ("Vue", (r"\bvue(?:\.js)?\b",)),
    ("React", (r"\breact\b",)),
    ("Node.js", (r"\bnode\.?js\b",)),
])


# ============================================================ 2. 对齐
# 别名 → 规范名。键一律小写；能由 SKILL_PATTERNS 自动推出（小写同名）就不必重复写
SKILL_ALIASES = {
    "k8s": "Kubernetes",
    "springboot": "Spring Boot",
    "spring boot": "Spring Boot",
    "spring-boot": "Spring Boot",
    "springcloud": "Spring Cloud",
    "sklearn": "Scikit-learn",
    "scikit learn": "Scikit-learn",
    "postgres": "PostgreSQL",
    "mongo": "MongoDB",
    "es": "Elasticsearch",
    "golang": "Go",
    "go语言": "Go",
    "llama index": "LlamaIndex",
    "llama-index": "LlamaIndex",
    "llamaindex": "LlamaIndex",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "huggingface": "Hugging Face",
    "hugging face": "Hugging Face",
    "vllm": "vLLM",
    "tensorrt": "TensorRT",
    "opencv": "OpenCV",
    "xgboost": "XGBoost",
    "lightgbm": "LightGBM",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "js": "JavaScript",
    "ts": "TypeScript",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "vue.js": "Vue",
    "vuejs": "Vue",
    # 标签形态的缩写：爬虫给的 skills 里可能是「ML」「RL」，不归一就会绕过词表直接落库成生词
    "ml": "机器学习",
    "rl": "强化学习",
    # AI 编程工具 / 扩散模型的标签写法
    "claude code": "Claude",
    "diffusion": "扩散模型",
    "stable diffusion": "扩散模型",
    # 带空格的规范写法（字符串路径由 _SLASH_SKILL_RES 保护，列表输入走别名）
    "ci / cd": "CI/CD",
}

# 规范名小写 → 规范名：让 mysql / MySQL / MYSQL 都落到同一个词
_CANONICAL = {name.lower(): name for name in SKILL_PATTERNS}
_CANONICAL.update(SKILL_ALIASES)

# 兼容半角/全角逗号、顿号、斜杠、竖线、换行 —— 各平台标签分隔符从来没统一过
_SPLIT_RE = re.compile(r"[;；、,，/|\n\r\t]+")

# 规范名里本身带斜杠的技能（目前是 CI/CD）：分隔符正则不能把它切开，
# 否则 extract_skills 能抽出「CI/CD」，落库归一后却变成两个生词「CI」「CD」。
_SLASH_SKILL_RES = tuple(
    (
        name,
        re.compile(
            r"(?<![A-Za-z0-9])"
            + r"\s*/\s*".join(re.escape(part) for part in name.split("/"))
            + r"(?![A-Za-z0-9])",
            re.IGNORECASE,
        ),
    )
    for name in SKILL_PATTERNS
    if "/" in name
)


def _protect_slash_skills(text: str) -> str:
    for idx, (name, pattern) in enumerate(_SLASH_SKILL_RES):
        text = pattern.sub(f"\x00{idx}\x00", text)
    return text


def _restore_slash_skills(item: str) -> str:
    for idx, (name, _pattern) in enumerate(_SLASH_SKILL_RES):
        item = item.replace(f"\x00{idx}\x00", name)
    return item


def canonical_skill(name) -> str:
    """把单个技能写法对齐到规范名；不认识的词只做空白/标点清理，不猜。"""
    s = re.sub(r"\s+", " ", str(name or "")).strip().strip("、，,;；/|")
    if not s:
        return ""
    return _CANONICAL.get(s.lower(), s)


def split_skills(raw) -> list[str]:
    """把任意分隔形式的技能字段拆成列表（已对齐规范名、已去重）。

    兼容两种入参：分号/顿号/逗号分隔的字符串，或爬虫直接给的列表。
    """
    if not raw:
        return []
    if isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw]
    else:
        items = _SPLIT_RE.split(_protect_slash_skills(str(raw)))
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        c = canonical_skill(_restore_slash_skills(item))
        if not c or c.lower() in seen:
            continue
        seen.add(c.lower())
        out.append(c)
    return out


def normalize_skills(raw) -> str:
    """任意形式 → 分号分隔的规范字符串（落库唯一格式）。"""
    return ";".join(split_skills(raw))


# ============================================================ 3. 抽取
def extract_skills(text: str) -> str:
    """从文本中提取技能，返回分号分隔的字符串。

    如: "Python;PyTorch;大模型;RAG"
    """
    if not text:
        return ""

    content = str(text)

    # 让中文和英文之间有空格，方便正则匹配
    content = re.sub(r"([A-Za-z0-9+#.\-])([\u4e00-\u9fff])", r"\1 \2", content)
    content = re.sub(r"([\u4e00-\u9fff])([A-Za-z0-9+#.\-])", r"\1 \2", content)

    found = []
    for name, patterns in SKILL_PATTERNS.items():
        if any(re.search(p, content, flags=re.IGNORECASE) for p in patterns):
            found.append(name)

    return ";".join(OrderedDict.fromkeys(found))
