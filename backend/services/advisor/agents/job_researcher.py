"""JobResearcher（步骤 1）：采集两城目标岗位的在招信息与薪资。

设计要点：
1. **搜索由代码做，抽取由 LLM 做** —— LLM 只需回引 `[n]` 编号，URL 由代码回填，
   从机制上杜绝编造链接（约束 4）。
2. 每城至少 2 条；不足则走 `_estimate_jobs()` 降级，并打 is_estimated=True（约束 5）。
3. 任何异常都被 `chat_json / web_search` 吞掉，本文件不再向上抛（约束 1）。
"""
import logging
import re
import time

from services.advisor.config import env_int
from services.advisor.graph.state import JobPosting
from services.advisor.llm import chat_json, get_llm_by_type
from services.advisor.budget import current as current_budget
from services.advisor.provenance import Whitelist, assign_level, domain_of, pair_in_source
from services.advisor.tools import jobdb
from services.advisor.tools.concurrency import map_cities
from services.advisor.tools.linkcheck import check_urls
from services.advisor.tools.search import format_search_results, multi_search, url_by_index, web_search
from services.skill_extractor import canonical_skill

logger = logging.getLogger(__name__)

MIN_JOBS_PER_CITY = 2
# 每城保留的样本上限：3 条时单城中位数标准误约 22%、两城差额 95% 区间约 ±60%，
# 连 30% 的差距都分不清；12 条可把差额区间压到 ±30%，而本地库查询不吃搜索预算。
KEEP_PER_CITY = env_int("ADVISOR_JOBS_PER_CITY", 12)
# 搜索抽取单城上限：LLM 单轮最多给 6 条，不随上面的数字放大（否则表格与模型上下文一起膨胀）
KEEP_WEB_PER_CITY = 6
# 技能补全的搜索次数上限：两城 12 条逐条搜会吃掉 32 次预算的一大半
MAX_SKILL_BACKFILL = env_int("ADVISOR_SKILL_BACKFILL_MAX", 6)
_SALARY_LIMIT = 200        # K/月 的合理上限
_SALARY_FLOOR = 3          # K/月 的合理下限：低于 3000 的多是实习/兼职或解析错误

# AI 方向词表只写一处：query 扩展与提示词举例都引用它，避免两份词表各自漂移。
# 中文走子串匹配；纯英文必须走词边界，否则「AIX 运维」「Email 营销」会被判成 AI 岗
AI_JOB_HINTS_CN = (
    "算法", "机器学习", "深度学习", "自然语言", "计算机视觉", "视觉", "图像", "语音",
    "推荐", "搜广推", "大模型", "智能体", "多模态", "数据挖掘", "人工智能",
)
AI_JOB_HINTS_EN = ("aigc", "agent", "machine learning", "deep learning", "llm", "nlp", "rag", "cv", "ai")
_AI_JOB_EN_RE = re.compile(r"(?<![a-z])(" + "|".join(AI_JOB_HINTS_EN) + r")(?![a-z])")
# AI 产品/运营这类非技术岗的 JD 里没有框架名，给它们挂技术栈 query 只会跑偏
AI_NON_TECH_HINTS = ("产品", "运营", "销售", "市场", "商务", "设计", "人力", "hr")


def _is_ai_job(job: str) -> bool:
    """是否 AI 方向岗位（算法/大模型/NLP/CV/推荐/AIGC/多模态/Agent 等）。"""
    text = (job or "").strip().lower()
    if any(h in text for h in AI_JOB_HINTS_CN):
        return True
    return bool(_AI_JOB_EN_RE.search(text))


def _ai_tech_query_ok(job: str) -> bool:
    """AI 且非产品/运营类，才值得补技术栈导向的检索词。"""
    text = (job or "").strip().lower()
    return _is_ai_job(job) and not any(h in text for h in AI_NON_TECH_HINTS)


PRODUCT_HINTS = ("产品", "运营")
# Python 开发才走 Django/FastAPI 那套词；Python 数据分析/爬虫/测试被这套词一带就跑偏
PYTHON_NEGATIVE_HINTS = ("数据", "爬虫", "测试", "运维", "算法")


def _is_python_dev(job: str) -> bool:
    """是不是「Python 后端/开发」类岗位（不是所有带 Python 的岗位）。"""
    text = (job or "").strip().lower()
    if "python" not in text:
        return False
    if any(h in text for h in PYTHON_NEGATIVE_HINTS):
        return False
    return any(w in text for w in ("开发", "后端", "服务端", "工程师", "研发"))


def _direction(job: str) -> str:
    """岗位方向：ai / python / product / tech —— 决定第 3 条 query 与技能补全的用词。"""
    text = (job or "").strip().lower()
    if _ai_tech_query_ok(job):
        return "ai"
    if _is_python_dev(job):
        return "python"
    if any(h in text for h in PRODUCT_HINTS):
        return "product"
    return "tech"


# 方向不同，JD 里写的词就不同：搜错词只能捞回福利与学历，技能字段永远是空的
_DIRECTION_QUERY = {
    "ai": "技术栈 框架 PyTorch Transformer 微调",
    "python": "技术栈 Django FastAPI Celery Redis",
    "product": "岗位职责 需求分析 产品设计",
    "tech": "熟悉 掌握 岗位职责 任职要求",
}
_DIRECTION_SKILL_TAIL = {
    "ai": "技术栈 框架 PyTorch Transformer 岗位职责",
    "python": "技术栈 Django FastAPI Celery Redis 岗位职责",
    "product": "需求分析 产品设计 岗位职责",
    "tech": "熟悉 掌握 岗位职责",
}


EXTRACT_SYSTEM = """你是招聘信息抽取助手。给定一组编号的搜索结果，抽取其中真实的招聘岗位信息。

严格输出 JSON 数组（不要代码块、不要解释），每个元素：
{
  "company": "公司名",
  "title": "岗位名称",
  "salary_min_k": 20,          // 薪资下限，单位 K/月
  "salary_max_k": 35,          // 薪资上限，单位 K/月
  "skills": ["FastAPI", "Celery", "Redis"], // 核心技能关键词，最多 5 个，没有就填 []
  "source_index": 1            // **必填**：该岗位信息来源的搜索结果编号
}

规则：
- **company 必须尽力填**：中文招聘页标题几乎总是带公司名，如「后端开发工程师招聘_杭州云之重器科技招聘」「菜鸟网络后端开发工程师招聘」
  → company 分别填「杭州云之重器科技」「菜鸟网络」。只有在真的完全找不到时才填「（未披露）」。
- **岗位名保留原文，不要合并改写**：算法工程师 / 大模型应用开发 / AIGC 算法 / NLP / 计算机视觉 / 推荐算法 /
  机器学习 / 多模态 / AI Agent / AI 产品经理 / 后端开发 / Python 开发都是独立岗位，title 照抄原文
  （如「大模型应用开发工程师」），**不要一律改写成「算法工程师」** —— 改写会让标题与目标岗位的
  字面重合度失真，排序和去重都会跟着错。
- **技能必须写具体名词，不写类别词**：「数据库」要落到 MySQL / PostgreSQL / Redis / MongoDB，
  「消息队列」要落到 Kafka / RabbitMQ / Celery，「Web 框架」要落到 Django / FastAPI / Flask / Spring Boot，
  「检索框架」要落到 LangChain / LlamaIndex，「推理加速」要落到 vLLM / TensorRT-LLM / CUDA。
- **三类岗位的技能样例完全不同，别只照一种猜**：
  · 后端 / Python 开发（后端开发工程师、Python 开发、服务端研发）→ ["Python", "FastAPI", "Celery", "Redis", "MySQL"]
  · AI 应用 / 算法（大模型应用开发、算法、AIGC、NLP、CV、推荐、多模态）→ ["PyTorch", "Transformers", "LlamaIndex", "RAG", "向量数据库"]
  · AI 产品经理（AI 产品、大模型产品经理）→ ["PRD", "需求分析", "Agent 产品设计", "模型评测指标"]，产品岗**不要**填框架名
- **尽可能多地抽取，最多 6 条**。同一个编号的结果里如果有多个岗位，就拆成多条（source_index 相同）。
- salary_min_k / salary_max_k 必须是数字：
  "25-50k·14薪" → min=25, max=50；"20-35K" → min=20, max=35；
  "年薪30万" → 30万/12/1000 ≈ 25；只写了单一数字如"月薪15000" → min=15, max=15。
- company 从标题或摘要里推断，如「菜鸟网络招聘」「阿里某某科技」；推断不出就填"（未披露）"，**不要因此丢弃该条**。
- source_index 必须取自给定的搜索结果编号，**严禁自己编 URL 或编号**。
- 摘要里完全没有薪资数字的条目才丢弃。
- 一条都抽不到时返回空数组 []。
"""

RELAX_SYSTEM = """你是招聘信息抽取助手（宽召回模式）。上一步抽取条数不足，现在请放宽口径再抽一遍。

严格输出 JSON 数组（不要代码块、不要解释），元素格式同上：
{ "company": "", "title": "", "salary_min_k": 0, "salary_max_k": 0, "skills": [], "source_index": 1 }

放宽点：
- 薪资区间可以取自"XX%的岗位拿 A-B K"这类统计表述（此时 company 填"（统计样本）"）。
- 可以用职位标题自带的城市/年限信息辅助推断。
- AI 岗位的 skills 可取自摘要里出现的框架/技术名词（PyTorch、TensorFlow、vLLM、LangChain、LlamaIndex、
  向量数据库、大模型 等）；后端/Python 岗取 Celery、Redis、MySQL、FastAPI 这类具体名词，
  但**仍然只从给定文本抽**，不要凭常识补。
仍然严守：
- source_index 必须取自给定的搜索结果编号，严禁编造 URL 或编号。
- salary_min_k / salary_max_k 必须是合理数字（1~200），没有数字依据的条目必须丢弃。
- 宽口径抽出的条目会被标注来源，所以宁可少抽也不要瞎编。
"""

SKILLS_SYSTEM = """你是岗位技能抽取助手。给定若干岗位及其职责/要求文本，抽取每个岗位的核心技能关键词。

严格输出 JSON 数组（不要代码块、不要解释）：
[ {"index": 1, "skills": ["Java", "Spring Boot", "MySQL"]}, {"index": 2, "skills": []} ]

规则：
- **只从给定文本里出现的词抽取**，文本没提就用常识补是不允许的 —— 宁可返回空数组 []。
- 技能粒度：语言/框架/中间件/数据库/云平台/领域能力，最多 5 个，去重。
- **写具体产品名，不写类别词**：文本写「MySQL、Redis」就抽 MySQL、Redis，不要合并成「数据库」；
  写 Celery / Kafka / RabbitMQ 就保留原名，不要统一成「消息队列」—— 类别词在统计里没法区分技术栈。
- 后端 / Python 开发岗最常被漏掉的一批，文本出现就要抽：
  Django、FastAPI、Flask、Celery、Redis、MySQL、PostgreSQL、MongoDB、Kafka、RabbitMQ、
  Docker、Kubernetes、Nginx、gRPC、WebSocket、Elasticsearch。
- AI 岗位同样归到这五类里，别因为「不像传统技术栈」就跳过：
  语言 Python / C++；框架 PyTorch、TensorFlow、Transformers、vLLM、LangChain、LlamaIndex；
  存储 向量数据库（Milvus / Faiss / Chroma / pgvector）、Redis、MySQL；
  加速 CUDA、分布式训练、模型量化；
  领域能力 LLM 微调、LoRA、RAG、Agent、多模态、Prompt Engineering、模型评测、推荐系统。
- AI 产品经理这类非技术岗：技能是 PRD、需求分析、竞品分析、Agent 产品设计、模型评测指标；
  **文本没提框架，就不要给产品岗补框架名**。
- 反过来，**笼统词不要硬拆**：文本只写「算法」「人工智能」「机器学习」时，原样保留，
  不要自己扩成 PyTorch/CUDA —— 扩写就是从常识补。
- index 必须与给定编号对应，不要新增或遗漏。
"""

ESTIMATE_SYSTEM = """你是招聘市场分析助手。现有检索材料不足以得到真实岗位数据，请你给出**估值**。

严格输出 JSON 数组（不要代码块、不要解释），长度恰好 2，每个元素：
{ "company": "（市场均值）", "title": "岗位名称", "salary_min_k": 12, "salary_max_k": 20, "skills": [], "source_index": 1 }

规则：
- salary_min_k / salary_max_k 是该城市该岗位的市场常见区间，单位 K/月，必须是数字。
- source_index 取你参考的那条材料编号；没有任何材料时填 0。
- 这是估算值，会被标注为估值，请勿夸大。
"""


def _build_queries(job: str, city: str) -> list[str]:
    # 每条 query 各有分工，刻意避开「纯薪资统计页」一家独大：
    #   1) 带薪资的具体职位  2) JD 型（经验/学历）  3) 技能型（熟悉/掌握）  4) 站内限定，补公司名
    ai_tech = _ai_tech_query_ok(job)
    # 第 3 条按方向换词而不是另加一条：AI 岗的 JD 写框架名、Python 岗写 Django/Celery、
    # 产品岗写需求分析，一律搜「熟悉/掌握」只会捞回福利与学历，技能字段永远是空的
    tech_query = f"{city} {job} {_DIRECTION_QUERY[_direction(job)]}"
    queries = [
        f"{city} {job} 招聘 薪资",
        f"{city} {job} 招聘 岗位要求 经验 本科 薪资",
        tech_query,
        # 站点定向各给一条：只押 BOSS 一家，站内改版或反爬一收紧就整条断供
        f"{city} {job} 招聘 site:zhipin.com",
        f"{city} {job} 招聘 site:zhaopin.com",
    ]
    if ai_tech:
        # 只补一条：同方向岗位换着叫法（大模型 / RAG / Agent / 多模态），近义词 query 才拉得回全。
        # 不无脑多加 —— 搜索预算 32 次/次研究，两城并行时每加一条就是加两次
        queries.append(f"{city} {job} 岗位职责 大模型 RAG Agent 向量数据库")
    return queries


def _to_posting(row: dict, city: str, results: list[dict], estimated: bool, source: str = "web") -> "JobPosting | None":
    """把 LLM 抽取的一行转成 JobPosting，做字段校验 + URL 回填。"""
    if not isinstance(row, dict):
        return None
    try:
        lo = float(row.get("salary_min_k"))
        hi = float(row.get("salary_max_k"))
    except (TypeError, ValueError):
        return None
    if lo < _SALARY_FLOOR or hi > _SALARY_LIMIT:
        return None
    if lo > hi:
        lo, hi = hi, lo

    title = (row.get("title") or "").strip()
    url = url_by_index(results, row.get("source_index"))
    if estimated and not url and results:
        url = results[0]["url"]  # 估值也挂一条真实可见的来源

    return JobPosting(
        city=city,
        company=(row.get("company") or "").strip() or "（未披露）",
        title=title or "相关岗位",
        salary_min=int(lo * 1000),
        salary_max=int(hi * 1000),
        # 估值条目不经过 _clean_skills，直接卡 5 个；真实条目多留几个名额，
        # 让 _clean_skills 先过滤脏数据再截 5 —— 提前截会被「后端开发」这类词占掉空位
        skills=[str(s).strip() for s in (row.get("skills") or []) if str(s).strip()][:5 if estimated else 10],
        url=url,
        is_estimated=estimated,
        source=source,
    )


def _from_db(job: str, city: str, identity: str | None = None) -> list[JobPosting]:
    """第 0 层：查本地岗位库。这些是爬虫落库的结构化真实数据，含公司/薪资/技能/链接。

    `identity` 透传到 SQL：统计与展示样本必须用**同一个身份口径**，
    否则会出现「表格里是社招岗、分位是社招+校招」，两边都对不上。
    """
    out: list[JobPosting] = []
    for row in jobdb.query_jobs(job, city, limit=KEEP_PER_CITY + 2, job_type=identity):
        out.append(JobPosting(
            city=city,
            company=row["company"] or "（未披露）",
            title=row["title"] or job,
            salary_min=row["salary_min"],
            salary_max=row["salary_max"],
            # 月基薪 + 月数一起带出去：分位口径要折算，「·13薪」不折就等于按 12 薪统计
            pay_months=row.get("salary_months") or 12,
            skills=_clean_skills(row["skills"], job, row["title"]),
            url=row["url"],
            is_estimated=False,
            source="jobdb",
            # 平台用于披露「样本是否只来自一家渠道」，也用于 jobdb 内部的分层抽样
            platform=row.get("platform") or "",
        ))
    return out[:KEEP_PER_CITY]


def _estimate_jobs(job: str, city: str, results: list[dict]) -> list["JobPosting"]:
    """降级：搜索失败或抽取不足时用估值补齐，全部打 is_estimated 标记。"""
    context = format_search_results(results) if results else "（完全无检索材料，请依据你对国内就业市场的了解估算）"
    rows = chat_json(
        get_llm_by_type("basic"),
        ESTIMATE_SYSTEM,
        f"城市：{city}\n岗位：{job}\n\n检索材料：\n{context}",
        default=[],
        tag=f"estimate-jobs[{city}]",
    )
    rows = rows if isinstance(rows, list) else []
    out = [p for p in (_to_posting(r, city, results, True, source="estimate") for r in rows) if p]
    if out:
        logger.warning(f"[job] {city} 未取到足够真实岗位，降级产出 {len(out)} 条估值")
    return out


def _extract_pass(llm, job: str, city: str, results: list[dict], raw: str, system: str, strict: bool) -> list[JobPosting]:
    """一轮「LLM 抽取 + 代码校验回填 URL」。strict=False 时允许来自薪资统计页的条目。"""
    rows = chat_json(
        llm,
        system,
        f"目标岗位：{job}\n目标城市：{city}\n\n搜索结果：\n{raw}",
        default=[],
        tag=f"jobs[{city}]{'/strict' if strict else '/relax'}",
    )
    rows = rows if isinstance(rows, list) else []

    seen: set[tuple] = set()
    out: list[JobPosting] = []
    for r in rows:
        p = _to_posting(r, city, results, estimated=False)
        if not p or not p.url:
            continue
        # 同一页面 + 同公司 + 同薪资 = 同一条岗位（标题写法不同则忽略差异）
        key = (p.url, p.company, p.salary_min, p.salary_max)
        if key in seen:
            continue
        seen.add(key)
        p.skills = _clean_skills(p.skills, job, p.title)
        # 没有可识别雇主的条目 = 来自薪资统计页之类的聚合数据，按估值处理
        if is_placeholder(p.company):
            p.is_estimated = True
        out.append(p)

    # 与岗位越相关、且有明确雇主的排前面，再截断到单城搜索上限
    # （不跟 KEEP_PER_CITY 走：一次搜索最多抽 6 条，放大上限只会让表格变长）
    out.sort(key=lambda p: (relevance(p.title, job), not is_placeholder(p.company)), reverse=True)
    return out[:KEEP_WEB_PER_CITY]


GENERIC_SKILLS = {"后端", "开发", "后端开发", "工程师", "研发", "技术", "其他", "等"}


def is_placeholder(company: str) -> bool:
    """公司名是「（未披露）/（统计样本）/（参考样本）」这类占位符 → 不是可识别雇主。"""
    return not company or company.startswith("（")


# 技能里带这些词的基本是「岗位名被当成技能」（skill=「后端开发」「Java 工程师」）
_ROLE_WORDS = ("开发", "工程师", "经理", "专员", "架构师", "实习生", "岗位", "岗")


def _clean_skills(skills: list[str], job: str, title: str) -> list[str]:
    """过滤把岗位名当成技能的脏数据（如技能=「后端开发」）。

    早先是无条件子串（`s in job or s in title`），job=「Python 开发」时真正的技能
    「Python」也被判成脏数据丢掉，后端/Python 岗的技能字段长期是空的。
    现在只丢「本身带岗位角色词、且与岗位名/标题有重合」的词，技术名词不再误伤。
    """
    job_l = (job or "").strip().lower()
    title_l = (title or "").strip().lower()
    out: list[str] = []
    for s in skills or []:
        # 与爬虫/本地库共用一套规范名：k8s → Kubernetes、springboot → Spring Boot，
        # 不归一的话同一技能在报告里两种写法，看着像两个技能
        s = canonical_skill(s)
        if len(s) < 2 or s in GENERIC_SKILLS:
            continue
        overlap = (
            (job_l and (s.lower() in job_l or job_l in s.lower()))
            or (title_l and (s.lower() in title_l or title_l in s.lower()))
        )
        if overlap and any(w in s.lower() for w in _ROLE_WORDS):
            continue
        out.append(s)
    # 大小写不同的同一个词只留第一次出现的写法：LLM 常同时给出 LLM / llm 而占掉两个名额
    seen: dict[str, str] = {}
    for s in out:
        seen.setdefault(s.lower(), s)
    return list(seen.values())[:5]


def relevance(title: str, job: str) -> float:
    """标题与目标岗位的字面重合度（0-1），用于排序，不做硬过滤以免误杀。"""
    a, b = set(title or ""), set(job or "")
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _backfill_skills(postings: list[JobPosting], job: str) -> None:
    """技能补全：对技能为空的具体岗位，定向搜一次 JD 摘要，再批量抽取。

    为什么不用抓取正文：招聘站正文靠 JS 渲染，Jina 抓回来是 HTML 壳子或乱码，
    而约束 3 又不允许硬闯反爬 —— 所以只在「搜索摘要」这一层做补全。
    """
    need = [p for p in postings if not p.skills and not is_placeholder(p.company)]
    if not need:
        return
    # 样本量涨到 12 条后，逐条补技能会吃掉 32 次搜索预算的大半；
    # 技能只用于第 7 段归纳，不值得挤占租金/消费的额度
    skipped = max(0, len(need) - MAX_SKILL_BACKFILL)
    need = need[:MAX_SKILL_BACKFILL]
    if skipped:
        logger.info(f"[job] 技能补全只覆盖前 {MAX_SKILL_BACKFILL} 条，另有 {skipped} 条留空")

    blocks = []
    started = time.monotonic()
    # JD 摘要里的用词跟着方向走（框架名 / Django·Celery / 需求分析），
    # 一律用「熟悉 掌握」搜回来只有福利与学历
    tail = _DIRECTION_SKILL_TAIL[_direction(job)]
    for i, p in enumerate(need, 1):
        # 公司名 + 岗位类别 + 技能词：只搜公司名会被福利/学历型摘要淹没
        snippets = " ".join(
            r["content"]
            for r in web_search(f"{p.company} {job} {tail}", max_results=3)
        )
        blocks.append(f"[{i}] 公司：{p.company} ｜ 岗位：{p.title}（城市：{p.city}）\n文本：{snippets[:700] or '（无）'}")
    # 这里是「逐条岗位各搜一次」的串行外部请求，很容易在日志里隐身，
    # 单独记耗时才能判断它是不是拖慢岗位步骤的主因
    logger.info(f"[job] 技能补全搜索 {len(need)} 条共 {time.monotonic() - started:.1f}s")

    data = chat_json(
        get_llm_by_type("basic"),
        SKILLS_SYSTEM,
        f"目标岗位类别：{job}\n\n" + "\n\n".join(blocks),
        default=[],
        tag="skills",
    )
    if not isinstance(data, list):
        return

    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index", 0))
        except (TypeError, ValueError):
            continue
        if not (1 <= idx <= len(need)):
            continue
        target = need[idx - 1]
        cleaned = _clean_skills([str(s) for s in (item.get("skills") or [])], job, target.title)
        if cleaned:
            target.skills = cleaned
    filled = sum(1 for p in need if p.skills)
    logger.info(f"[job] 技能补全：{filled}/{len(need)} 条填充成功")


def _merge_unique(base: list[JobPosting], extra: list[JobPosting]) -> list[JobPosting]:
    """跨轮次去重：严格轮和宽召回轮可能命中同一条岗位，重复会让中位数失真。"""
    index = {(p.url, p.company, p.salary_min, p.salary_max): p for p in base}
    for p in extra:
        key = (p.url, p.company, p.salary_min, p.salary_max)
        hit = index.get(key)
        if hit is None:
            index[key] = p
            base.append(p)
        elif not hit.skills and p.skills:
            hit.skills = p.skills        # 补上另一轮拿到的技能
    return base


def _collect_one_city(job: str, city: str, llm,
                      identity: str | None = None) -> tuple[list["JobPosting"], list[dict], dict]:
    """单城四级数据链采集。返回 (展示样本, 引用, 全量统计)。

    刻意不共享任何可变状态（不读写外部列表），因此可以被两个线程同时调用。
    """
    # ---- 第 0 层：本地岗位库（结构化、带链接，质量最高）----
    found = _from_db(job, city, identity)
    # 全量统计与展示样本分开取：一个决定报告里的分位（要全），一个撑报告里的表格（要少）
    stats = jobdb.stats_jobs(job, city, job_type=identity)
    stats["city"] = city
    # 白名单必须每步新建：全局单例会让上一步的链接留在记录里，等于没有校验
    whitelist = Whitelist()
    whitelist.record_urls([p.url for p in found])
    logger.info(
        f"[job] {city} 本地岗位库命中 {len(found)} 条展示样本（全量统计 {stats.get('n', 0)} 条，"
        f"{'充足' if stats.get('sufficient') else '不足'}）"
    )

    # ---- 第 1~3 层：搜索抽取 / 宽召回 / 估值 ----
    results: list[dict] = []
    raw = ""
    # 补搜索的两个条件：
    # - 展示样本凑不够 2 条（原有条件）
    # - **全量统计也不足 20 条**：能凑出 12 条样本不等于是「全量」，
    #   8 条算出来的 P50 只是「一个更小的样本」，要如实去补网络数据
    if len(found) < MIN_JOBS_PER_CITY or not stats.get("sufficient"):
        results = multi_search(_build_queries(job, city), max_results=8)
        whitelist.record(results)
        raw = format_search_results(results)

        web_found = _extract_pass(llm, job, city, results, raw, EXTRACT_SYSTEM, strict=True)
        logger.info(f"[job] {city} 搜索严格抽取 {len(web_found)} 条（目标 ≥{MIN_JOBS_PER_CITY}）")
        _merge_unique(found, web_found)

    if len(found) < MIN_JOBS_PER_CITY and results:
        logger.warning(f"[job] {city} 条数不足，进入宽召回模式")
        _merge_unique(found, _extract_pass(llm, job, city, results, raw, RELAX_SYSTEM, strict=False))

    if len(found) < MIN_JOBS_PER_CITY:
        _merge_unique(found, _estimate_jobs(job, city, results))

    if not found:
        logger.warning(f"[job] {city} 降级也失败，该项留空（报告会标注数据缺失）")

    kept = found[:KEEP_PER_CITY]
    return kept, _verified_citations(city, kept, results, whitelist), stats


def _verified_citations(city: str, kept: list["JobPosting"], results: list[dict],
                        whitelist: Whitelist) -> list[dict]:
    """给每条岗位算五级溯源（P39–P44），而不是「有 url 就当引用」。

    - 白名单外 → **剥链接**（模型编的），并标估值
    - 数值在搜索摘要里命中 → L3（权威域名 L4），这才允许进 G2 计数
    - 摘要没命中但链接活 → L2（可引用，不算有效引用）
    - 本地库岗位没有页面正文可比对，最高只能 L1/L2 —— 不制造 L3
    """
    text_by_url = {
        (r.get("url") or ""): " ".join(str(r.get(k) or "") for k in ("title", "content", "snippet"))
        for r in (results or []) if r.get("url")
    }
    states = check_urls([p.url for p in kept if p.url])

    cites: list[dict] = []
    for p in kept:
        if not p.url:
            continue
        if not whitelist.contains(p.url):
            logger.warning(f"[job] {city} 丢弃白名单外链接：{p.title} → {p.url}")
            p.url = ""
            p.is_estimated = True
            continue
        if p.is_estimated:
            continue        # 估值不配引用：估值不是「从某页读到的」

        state = states.get(p.url)
        hit = pair_in_source(p.salary_min, p.salary_max, text_by_url.get(p.url, ""))
        level = assign_level(url=p.url, link_alive=(state.ok if state else None),
                             value_hit=hit, domain=domain_of(p.url))
        cites.append({
            "title": f"{city}·{p.company} {p.title}",
            "url": p.url,
            "verify_level": int(level),
            "link_ok": (state.ok if state else None),
        })
    return cites


def collect_jobs(job: str, city_a: str, city_b: str,
                 identity: str | None = None) -> tuple[list["JobPosting"], list[dict], dict]:
    """步骤 1 主流程：为两城各采集 ≥2 条岗位。返回 (postings, citations, 全量统计)。

    四级数据链（每条数据都带 source + is_estimated，绝不冒充真实采集）：
        本地岗位库 → 严格抽取 → 宽召回抽取 → LLM 估值

    返回里第三个值 `salary_stats` 是 `{city: 全量统计}`：报告的分位要用它，
    展示表格仍用 `postings`（12 条）—— 两个口径分开，样本量与展示量互不牵制。

    两城之间并行（`ADVISOR_PARALLEL_CITIES=false` 可退回串行）：
    城市彼此完全独立，是这轮流程里最干净、收益最大的并行切分点。
    城市内部仍串行 —— 同城的多个 query 共享去重集合，且更容易被搜索源限流。
    """
    llm = get_llm_by_type("basic")
    per_city = map_cities(
        lambda city: _collect_one_city(job, city, llm, identity),
        [city_a, city_b],
        label="job/",
        # 子线程不继承线程本地作用域，必须显式把同一个 Budget 传下去
        budget=current_budget(),
    )

    postings: list[JobPosting] = []
    citations: list[dict] = []
    salary_stats: dict[str, dict] = {}
    for item in per_city:
        if not item:
            continue
        found, cites, stats = item
        postings.extend(found)
        citations.extend(cites)
        if stats.get("city"):
            salary_stats[stats["city"]] = stats

    # 技能补全是跨城市的批量调用（一次 LLM 处理所有缺口），保持串行
    _backfill_skills(postings, job)
    return postings, citations, salary_stats
