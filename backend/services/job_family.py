# -*- coding: utf-8 -*-
"""岗位实体对齐：把「名字不一样、其实是同一个岗位」的标题归到同一族。

为什么必须集中成一份表（三个下游都要用，散着写一定漂移）：

1. **入库去重**（`crawl_service`）：`Java开发` / `Java开发工程师` / `Java 开发（急招）`
   应视为同一条；否则同一岗位每次采集都新增一行，统计重复计数、推荐列表刷屏。
2. **本地库检索**（`advisor/tools/jobdb`）：用户搜「大模型应用开发」，库里写的是
   「LLM 应用工程师」「AIGC 应用开发」，只按原词 LIKE 是 0 命中，会静默降级成联网搜索。
3. **相关性判定**（`advisor/relevance`）：`后端开发` 与 `Python 后端` 同族；
   `后端开发` 与 `后端销售` 不同族（销售是另一族，不是「相关」）。

两条铁律：

- **宁缺毋滥**：族只按「技能栈是否真能互换」划分。`大模型算法`（训练）与
  `大模型应用开发`（应用层）刻意分族——把两者并了，薪资区间与技能要求都会混在一起。
- **级别不合并**：`高级后端开发` 与 `后端开发` 同族，但 `canonical_title` 不同
  （`高级后端开发·Java` vs `后端开发·Java`），去重不会把高级岗并进初级岗。
"""
from __future__ import annotations

import re
from collections import OrderedDict

from core.config import settings

# ---------------------------------------------------------------- 族表
# name  = 规范名（统计/展示用）
# aliases = 能认出这个族的标题写法；越具体越靠前（匹配时按长度降序，长词优先）
FAMILIES: "OrderedDict[str, dict]" = OrderedDict([
    ("backend", {
        "name": "后端开发",
        "aliases": (
            "后端开发", "服务端开发", "后台开发", "服务端工程师", "后端工程师", "后端研发",
            "服务端研发", "java开发", "java工程师", "java后端", "python开发", "python后端",
            "python工程师", "go开发", "golang开发", "golang工程师", "go语言开发",
            "php开发", "php工程师", "node开发", "nodejs开发", "node.js开发",
            "c++开发", "c++工程师", "c#开发", ".net开发", "net开发", "rust开发",
            "微服务开发", "中间件开发", "server端", "backend",
        ),
    }),
    ("frontend", {
        "name": "前端开发",
        "aliases": (
            "前端开发", "web前端", "前端工程师", "前端研发", "h5开发", "小程序开发",
            "react开发", "vue开发", "angular开发", "大前端", "frontend",
            # 「Web应用开发工程师」：写「web + 应用开发」而不是「web前端」
            "web应用开发",
        ),
    }),
    ("fullstack", {
        "name": "全栈开发",
        "aliases": ("全栈工程师", "全栈开发", "fullstack", "full-stack", "全栈",
                    # 「大模型与agent全栈开发专家」「AI应用全栈工程实习生」：
                    # 「全栈」只有 2 字，会被「agent」「ai应用」抢走
                    "agent全栈", "ai应用全栈"),
    }),
    ("mobile", {
        "name": "移动端开发",
        "aliases": (
            "android开发", "android工程师", "ios开发", "ios工程师", "客户端开发",
            "移动端开发", "app开发", "flutter开发", "reactnative", "react native",
            # 鸿蒙是移动端第三条技术栈（实测 3 条「鸿蒙应用开发工程师」全落在未归类）
            "鸿蒙",
            # 「智能小程序研发部_iOS研发工程师实习生」：别名是「ios开发/ios工程师」，
            # 写成「iOS研发」就命不中；补研发写法（含字母仍走词边界，不会误吃拼写）
            "ios研发", "android研发",
        ),
    }),
    ("algorithm", {
        "name": "算法工程师",
        "aliases": (
            "算法工程师", "算法开发", "算法研究员", "机器学习", "深度学习",
            "计算机视觉", "cv算法", "nlp算法", "自然语言处理算法", "推荐算法",
            "搜索算法", "广告算法", "排序算法", "风控算法", "多模态算法",
            "强化学习", "语音算法", "图像算法", "大模型算法", "llm算法",
            "aigc算法", "ai算法", "模型训练", "训练框架", "算法设计",
            # 「人工智能算法实习生」是中文写法，含字母的 ai算法 断不进去；
            # 「Agent Harness算法实习生」只写「算法实习」，也不是完整别名
            "人工智能算法", "算法实习",
        ),
    }),
    ("llm_app", {
        "name": "大模型应用",
        "aliases": (
            "大模型应用", "大模型开发", "大模型工程师", "llm应用", "llm开发",
            "llm工程师", "aigc应用", "aigc开发", "aigc工程师", "agent开发",
            "agent工程师", "智能体开发", "智能体工程师", "rag工程师",
            "ai应用开发", "ai应用工程师", "ai工程师", "提示词工程师",
            "prompt工程师", "生成式ai", "genai",
            "ai应用研发", "ai开发", "agent应用", "ai智能体",
            "智能体应用", "大模型应用研发",
            # 「AI Agent 应用开发」去空白后是「aiagent应用开发」，
            # 「agent应用」会被前面 ai 的字母挡住（含字母别名走词边界断言），
            # 所以补整词 aiagent；ai_pm 侧同时补「agent产品经理」防止误吞
            "aiagent",
            # 「AI应用 / RAG / 智能体 / Agent」是同一件事的四种写法，标题里各写各的：
            # 「AI应用落地工程师」「RAG应用开发」「智能体平台」「Agent 开发」。
            # 裸词确实更宽，但误吞由 ai_pm 侧更长的组合词（ai应用产品经理 /
            # 智能体产品经理 / agent产品经理）先命中兜住 —— 长别名优先是这张表的排序保证。
            "ai应用", "rag应用", "rag开发", "rag", "智能体", "agent",
            # 「人工智能应用开发」「人工智能（大模型）应用开发（央企直签）」：
            # 含字母的别名走词边界断言，中文写成「人工智能」时一条都命不中，
            # 实测这类写法在未归类里占 10 行。**不能加裸「人工智能」**——
            # 4 字会把「人工智能讲师」抢进开发族（教育族别名只有 2 字，长度输）
            "人工智能应用", "人工智能开发", "人工智能研发",
        ),
    }),
    ("llm_infra", {
        "name": "大模型基础设施",
        "aliases": (
            # 与 llm_app 刻意分族：推理引擎/算子/部署/网关 是**基础设施**岗，
            # 技能栈（CUDA/TensorRT/vLLM/算子优化）和薪资带与「RAG/Agent 应用开发」
            # 完全不同。并进 llm_app 就是把两种口径放进同一个中位数。
            # 实测未归类里这一组 19 条，是「大模型应用」族被稀释的主要原因。
            "大模型基础设施", "大模型推理", "推理引擎", "推理框架", "大模型部署",
            "模型部署", "大模型算子", "算子开发", "大模型网关", "大模型工程化",
            "ai框架", "算力平台", "国产算力", "模型压缩", "推理加速",
        ),
    }),
    ("data_label", {
        "name": "AI 数据标注",
        "aliases": (
            # 标注/评测/训练师这类岗位薪资显著低于开发岗（多为 5-12K）。
            # 并进 llm_app 会把 828 条的「大模型应用」中位数往下拽，
            # 所以宁可单独成族、统计图上多数城市样本不足 3 条（不出图），
            # 也不让它污染主力族。
            # 刻意不收裸「评测」：「Windows平台开发工程师-大模型评测方向」是开发岗，
            # 收「评测」会把它错归到标注族
            "数据标注", "大模型标注", "标注员", "标注工程", "ai训练师", "训练师",
            "评测专员", "自动化评测", "数据质检", "出题",
        ),
    }),
    ("ai_pm", {
        "name": "AI 产品经理",
        "aliases": (
            "ai产品经理", "ai产品", "大模型产品经理", "大模型产品", "aigc产品经理",
            "aigc产品", "智能体产品经理", "ai产品设计",
            # 与 llm_app 的 aiagent 配套：长别名优先，Agent 产品经理仍归产品族
            "agent产品经理", "aiagent产品经理",
            # llm_app 加了裸「ai应用」后，这三类必须先被更长的别名接住，
            # 否则「AI应用产品经理」会被归成开发族（长度 7 > 4，排序上优先）
            "ai应用产品经理", "ai应用产品", "ai应用设计",
        ),
    }),
    ("pm", {
        "name": "产品经理",
        "aliases": ("产品经理", "产品设计", "产品专员", "product manager", "pm",
                    # 「API 平台产品经理（AI 应用 / 产品工程）」：职能词在括号里，
                    # 方向词在前，靠 6 字长别名先把职能认出来
                    "平台产品经理"),
    }),
    ("data_analysis", {
        "name": "数据分析",
        "aliases": (
            "数据分析", "数据分析师", "商业分析", "业务分析", "bi工程师", "bi开发",
            "数据运营分析", "经营分析",
        ),
    }),
    ("data_dev", {
        "name": "数据开发",
        "aliases": (
            "数据开发", "数据仓库", "数仓开发", "etl开发", "etl工程师", "大数据开发",
            "大数据工程师", "数据平台", "数据工程", "数据治理",
        ),
    }),
    ("data_science", {
        "name": "数据科学",
        "aliases": ("数据科学家", "数据挖掘", "数据建模", "用户画像", "算法建模"),
    }),
    ("test", {
        "name": "测试工程师",
        "aliases": (
            "测试工程师", "测试开发", "测开", "软件测试", "自动化测试", "性能测试",
            "功能测试", "qa工程师", "测试专家", "qa",
            # llm_app 加了裸「ai应用」后，「AI应用测试开发工程师」会被归成开发族。
            # 族回答的是「做什么」，测试岗就是测试岗，方向词不该改变职能 ——
            # 靠更长的组合词先命中（实测修回 4 条）
            "ai测试开发", "测试开发工程师",
        ),
    }),
    ("ops", {
        "name": "运维/DevOps",
        "aliases": (
            "运维开发", "运维工程师", "系统运维", "应用运维", "devops", "sre",
            "云计算工程师", "云原生", "云平台工程师", "k8s运维", "运维",
        ),
    }),
    ("dba", {
        "name": "数据库管理",
        "aliases": ("dba", "数据库管理员", "数据库工程师", "数据库开发"),
    }),
    ("security", {
        "name": "安全工程师",
        "aliases": (
            "安全工程师", "网络安全", "信息安全", "渗透测试", "安全研发",
            "风控安全", "安全专家",
        ),
    }),
    ("architect", {
        "name": "架构师",
        "aliases": (
            "系统架构师", "架构师", "技术架构", "技术专家", "技术负责人",
            "研发负责人", "cto", "技术经理",
            # 「AI应用架构师」的职能是架构，不是写业务代码
            "ai应用架构师",
        ),
    }),
    ("embedded", {
        "name": "嵌入式开发",
        "aliases": (
            "嵌入式开发", "嵌入式软件", "嵌入式工程师", "单片机", "驱动开发",
            "固件开发", "嵌入式",
            # 实测未归类的嵌入式写法：RTOS / IOT / 智能座舱 / VCU 应用层软件。
            # 都写「应用层软件开发」—— 裸「应用开发」不在这里加，那会把
            # 「餐饮应用工程师」「纤维及产品应用开发」这类非软件岗一起吞进来
            "rtos", "iot开发", "智能座舱", "座舱开发", "应用层软件", "vcu",
        ),
    }),
    ("hardware", {
        "name": "硬件工程师",
        "aliases": ("硬件工程师", "硬件开发", "电路设计", "pcb", "射频工程师", "模拟电路"),
    }),
    ("ui", {
        "name": "UI/UX 设计",
        "aliases": (
            "ui设计", "ui设计师", "ux设计", "交互设计", "视觉设计", "平面设计",
            "用户体验", "ui/ux",
        ),
    }),
    ("project", {
        "name": "项目管理",
        "aliases": ("项目经理", "项目主管", "pmo", "pmp", "交付经理", "实施经理",
                    # 「数据与AI应用项目经理」：方向词比职能词长，不加这条会被归成开发族
                    "ai应用项目经理"),
    }),
    ("presales", {
        "name": "售前/实施",
        "aliases": ("售前", "售后", "技术支持", "实施工程师", "解决方案工程师", "交付工程师"),
    }),
    ("sales", {
        "name": "销售",
        "aliases": ("销售", "大客户", "客户经理", "商务", "bd", "渠道"),
    }),
    ("operations", {
        "name": "运营",
        "aliases": (
            "内容运营", "用户运营", "产品运营", "新媒体运营", "电商运营", "社群运营",
            "活动运营", "直播运营", "运营",
            # 「豆包AI大模型内容策略运营（Agent方向）」：6 字长于「agent」，
            # 否则方向词会把这个运营岗拉进开发族
            "内容策略运营",
        ),
    }),
    ("hr", {
        "name": "人力资源",
        "aliases": ("hrbp", "人力资源", "招聘专员", "人事", "hr"),
    }),
    ("finance", {
        "name": "财务",
        "aliases": ("财务", "会计", "出纳", "审计"),
    }),
    ("admin", {
        "name": "行政",
        "aliases": ("行政", "前台", "文员", "行政助理"),
    }),
    ("customer", {
        "name": "客服",
        "aliases": ("客服", "客户服务", "呼叫中心", "在线客服", "售后客服"),
    }),
    ("education", {
        "name": "教育/培训",
        "aliases": ("讲师", "教师", "助教", "培训师", "课程顾问", "教研",
                    # 「AI课程研发」「AI课程经理」：AI 方向但职能是教研/课程，
                    # 归到开发族会把它们的薪资拉进开发族的中位数
                    "课程研发", "课程经理", "课程产品"),
    }),
])

# 级别：只用于 canonical 去重，不参与族判定
LEVELS = ("初级", "中级", "高级", "资深", "专家", "首席", "leader", "负责人", "主管", "总监")

# 技术语言/技术栈标签：只对技术族生效（「Java 讲师」不该被标成 Java）
LANGUAGE_TAGS = (
    "Java", "Python", "Go", "C++", "C#", "PHP", "Rust", "Kotlin", "Swift",
    "Scala", "Ruby", "Node.js", "TypeScript", "JavaScript", ".NET",
)
_LANGUAGE_FAMILIES = {"backend", "frontend", "fullstack", "mobile", "algorithm",
                      "llm_app", "llm_infra", "data_dev"}

# 标题噪声：招聘站爱在标题里塞这些，去掉后同一岗位才认得出来
_NOISE_WORDS = (
    "急招", "急聘", "热招", "高薪", "诚聘", "招聘", "双休", "包吃住", "五险一金",
    "五险", "一金", "周末双休", "提供住宿", "接受实习", "可实习", "长期有效",
    "base", "jd",
)

# 中英文别名放在同一张表里按长度降序：只有统一排序，「AI 产品经理」才会先命中
# ai_pm 的「ai产品经理」（7 字）而不是 pm 的「产品经理」（4 字）
_ALIAS_INDEX: list[tuple[str, str, re.Pattern | None]] = []
for _key, _meta in FAMILIES.items():
    for _alias in _meta["aliases"]:
        _a = _alias.lower().replace(" ", "")
        if re.search(r"[a-z]", _a):
            _ALIAS_INDEX.append((
                _a, _key,
                re.compile(r"(?<![a-z0-9])" + re.escape(_a) + r"(?![a-z0-9])"),
            ))
        else:
            _ALIAS_INDEX.append((_a, _key, None))
_ALIAS_INDEX.sort(key=lambda x: len(x[0]), reverse=True)


def _normalize(text: str) -> str:
    """全角转半角 + 去空白 + 小写。不做繁简/拼音归一（中文招聘标题里基本用不到）。"""
    s = str(text or "")
    s = s.translate(str.maketrans({"（": "(", "）": ")", "【": "[", "】": "]",
                                   "［": "[", "］": "]", "　": " "}))
    s = re.sub(r"\s+", "", s)
    return s.lower()


_BRACKET_RE = re.compile(r"[(\[（【]([^)\]}）】]*)[)\]】）]")


def _strip_noise(text: str) -> str:
    """去掉营销词与括号里的噪声/城市；方向性括号（如「AI方向」）保留。

    `str(text or "")` 不是防御性冗余：`job_title` 在 `models/job.py` 声明了
    `nullable=False`，但存量里**确实有空标题行**（实测遍历全表算岗位族时被真实数据
    触发 AttributeError）。统计链路要遍历全库，这里崩一次就是整页统计 500。
    """
    s = str(text or "")
    for w in _NOISE_WORDS:
        s = s.replace(w, "")
    # 括号内是短词（多半是城市、急招）就整段丢；较长且非噪声的保留（可能是「AI方向」）
    def _drop(match: re.Match) -> str:
        inner = match.group(1)
        if any(w in inner for w in _NOISE_WORDS) or len(inner) <= 3:
            return ""
        return inner
    s = _BRACKET_RE.sub(_drop, s)
    return s


def _title_candidates(title: str) -> list[str]:
    """族匹配的候选写法，按「保真度」从高到低。

    同一个岗位在标题里会被写成：
        大模型应用开发工程师
        大模型（财富方向）应用开发工程师
        [急招] 大模型应用开发
    括号一插进来，纯子串匹配就断了（第 36 轮取证：125 个标题因此没归族）。

    逐级放宽而不是直接放宽，是为了让「AI（产品）经理」这类标题仍按原样
    优先判定 —— 先去噪再匹配会把括号里的方向词也抹掉，可能改变族归属。
    """
    # 存量里有 `job_title` 空行（列声明了非空，数据里有）。不兜住的话第三级
    # `_BRACKET_RE.sub("", None)` 直接 TypeError —— 遍历全表算族时整页统计 500
    title = str(title or "")
    stripped = _strip_noise(title)
    return [
        _normalize(title),
        _normalize(stripped),
        # 第三级从**原始标题**删括号：「（财富方向）」这类方向词会被
        # _strip_noise 原样保留成「财富方向」，插在「大模型」与「应用」中间，
        # 子串依然断。只有整段删掉括号才能拼回「大模型应用开发工程师」
        _normalize(_BRACKET_RE.sub("", title)),
    ]


# ============================================================ AI 开发岗兜底
#
# 别名表永远追不上招聘标题的花样：「应用开发工程师（AI大模型方向）」
# 「AI智能开发工程师」「java（AI）应用开发」「大模型AI创新应用开发」……
# 实测「AI 语义 + 开发职能但没有标准族名」的标题有 35 条长期 NULL，
# 一条条补别名是补不完的，所以改成**规则兜底**。
#
# 只在别名全部落空之后才生效，这是关键：所以
#   「AI课程研发」      → 教育族别名「课程研发」先命中
#   「AI应用产品经理」  → ai_pm 的更长短语先命中
#   「餐饮应用工程师」  → 没有 AI 语义 → 仍然 None
#   「软件开发工程师」  → 没有 AI 语义 → 仍然 None
_AI_HINT_RE = re.compile(
    r"(?<![a-z])(ai|llm|aigc|agent|rag|gpt)(?![a-z])|大模型|智能体|人工智能|生成式"
)
_DEV_HINT_RE = re.compile(r"开发|研发|工程师|程序开发|架构")
# 反例：带职能词但其实是市场/售前/采购。「终端AI处理器芯片市场及应用开发AE工程师」
# 就是这样被兜底吞进来的（AE = 现场应用工程师，本质是售前）
_NON_DEV_RE = re.compile(r"市场|销售|商务|售前|采购|渠道|ae工程师")


def _ai_dev_fallback(text: str) -> str | None:
    """AI 语义 + 开发职能 − 市场/售前类 → `llm_app`；任一条件不满足就是 None。"""
    if not text:
        return None
    if _NON_DEV_RE.search(text):
        return None
    if _AI_HINT_RE.search(text) and _DEV_HINT_RE.search(text):
        return "llm_app"
    return None


def family_of(title: str) -> str | None:
    """岗位标题 → 族 key；认不出返回 None（宁可 None，也不要瞎归）。

    长别名优先，所以「AI 产品经理」不会被「产品经理」抢走，
    「大模型算法工程师」不会被「大模型」抢走。
    别名全落空后，再用「AI 语义 + 开发职能」规则兜一层（见 `_ai_dev_fallback`）。
    """
    candidates = _title_candidates(title)
    for s in candidates:
        if not s:
            continue
        for alias, key, pattern in _ALIAS_INDEX:
            if pattern is None:
                if alias in s:
                    return key
            elif pattern.search(s):
                return key
    # 兜底只认最高保真的候选（原文归一化），避免「删括号后的残缺串」误触发
    return _ai_dev_fallback(candidates[0]) if candidates else None


def family_name(title_or_key: str) -> str:
    """族 key → 规范名；传入标题也行（认不出就原样返回）。"""
    meta = FAMILIES.get(title_or_key)
    if meta:
        return meta["name"]
    key = family_of(title_or_key)
    return FAMILIES[key]["name"] if key else (title_or_key or "")


def same_family(a: str, b: str) -> bool:
    """两个标题是否同一岗位族。两边都认得出时以族为准，否则退回「原文互相包含」。"""
    fa, fb = family_of(a), family_of(b)
    if fa and fb:
        return fa == fb
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return False
    return na in nb or nb in na


def level_of(title: str) -> str:
    """提取级别（高级/资深/专家…）。级别进 canonical，避免把高级岗并进初级岗。"""
    s = _normalize(title)
    for lv in LEVELS:
        if lv in s:
            return lv
    return ""


def specialty_of(title: str) -> str:
    """提取技术栈标签（Java/Python/Go…），只对技术族生效。"""
    key = family_of(title)
    if key not in _LANGUAGE_FAMILIES:
        return ""
    s = _normalize(title)
    for tag in LANGUAGE_TAGS:
        t = tag.lower()
        if t in (".net", "node.js"):
            if t in s:
                return tag
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", s):
            return tag
    return ""


# 聘用类型：实习 / 校招 / 社招。
# **必须进 canonical**：第 34 轮存量合并时漏了它，「大模型应用开发实习生」与
# 「大模型应用开发工程师」同属一个族、规范名都是「大模型应用」，结果实习岗被并进正式岗
# （薪资、JD、技能一起串味）。族只回答「做什么」，聘用类型回答「什么身份」，两者缺一不可。
_EMPLOYMENT_MARKERS = (
    ("实习", "实习"),
    ("intern", "实习"),
    ("校招", "校招"),
    ("应届", "校招"),
    ("社招", "社招"),
)


def employment_of(title: str) -> str:
    """提取聘用类型（实习/校招/社招），认不出返回空串。"""
    s = _normalize(title)
    for marker, label in _EMPLOYMENT_MARKERS:
        if re.search(r"(?<![a-z])" + marker + r"(?![a-z])", s):
            return label
    return ""


def canonical_title(title: str) -> str:
    """去重用的规范标题。

    认得出的族 → `高级后端开发·Java·实习`（级别 + 族名 + 技术栈 + 聘用类型）
    认不出的族 → 去掉营销词/城市括号后的原文（至少能合并「（急招）」这类差异）

    注意：这是**去重/统计**口径，不是展示口径——`job_researcher` 抓到的
    title 仍然保留原文，否则与目标岗位的字面重合度会失真。
    """
    raw = str(title or "").strip()
    if not raw:
        return ""
    key = family_of(raw)
    if not key:
        return _strip_noise(raw).strip() or raw
    level, name = level_of(raw), FAMILIES[key]["name"]
    # 级别黏在族名上（高级后端开发·Java）：三段式「高级·后端开发·Java」在去重键里没必要，
    # 也更不像人能一眼认出的岗位名
    head = f"{level}{name}" if level else name
    parts = [head, specialty_of(raw), employment_of(raw)]
    return "·".join(p for p in parts if p)


# 方向限定词：出现在一方而另一方没有时，说明是**同族不同岗**，不能合并。
# 反例（第 34 轮真实数据）：`核心AI部门 移动端大模型应用开发工程师` 与
# `大模型应用开发工程师` 同公司同平台、canonical 都是「大模型应用」，
# 但一个是移动端一个是通用端，合并会直接吞掉一条真实岗位。
_QUALIFIERS = (
    "移动端", "客户端", "前端", "后端", "服务端", "全栈", "数据", "测试", "运维",
    "算法", "产品", "设计", "嵌入式", "硬件", "交付", "实施", "售前",
    "java", "python", "go", "c++", "php", "node", "rust",
)


def conflicting_qualifier(a: str, b: str) -> bool:
    """两个标题的方向限定词是否冲突（一方有、另一方没有）。"""
    na, nb = _normalize(a), _normalize(b)
    return any((q in na) != (q in nb) for q in _QUALIFIERS)


def family_aliases(key: str) -> tuple[str, ...]:
    """族内中文别名（供检索扩展），**保持表里的定义顺序**——表是手写的，
    越靠前越常用（`后端开发` 比 `服务端工程师` 更值得拿去 LIKE）。"""
    meta = FAMILIES.get(key or "")
    if not meta:
        return ()
    return tuple(a for a in meta["aliases"] if not re.search(r"[a-z]", a))


# LIKE 扩展的别名上限：再多就是全表扫 ×N 个 OR，收益却只在边角写法上。
# 表要是继续长大（或岗位表破了十万行），应改成入库时算好 `job_family` 列直接等值筛选。
LIKE_ALIAS_LIMIT = 20


def like_safe_aliases(key: str, limit: int = LIKE_ALIAS_LIMIT) -> tuple[str, ...]:
    """可以安全用于 `LIKE '%x%'` 的族内别名：中文别名在前，中英混合词在后。

    **裸英文别名必须排除**：`LIKE '%go%'` 会命中 django / google / mongo，
    `LIKE '%pm%'` 会命中「项目经理」，`LIKE '%hr%'` 会命中「shrimp」。这是历史上
    「族名不能合并成一项」的直接原因。

    但**带中文的混合词没有这个问题**：`java开发` / `python后端` / `ai应用开发` /
    `agent开发` / `.net开发` —— 中文已经锁死了词边界，`LIKE '%java开发%'` 既能命中
    「Java开发工程师」，也不会误伤别的岗位。旧实现按 `re.search(r"[a-z]")` 一刀切，
    把这一整类安全别名也排除了，于是「后端开发」这个族名查不到库里占大头的 Java / Python 岗。
    """
    meta = FAMILIES.get(key or "")
    if not meta:
        return ()
    pure_cn, mixed = [], []
    for a in meta["aliases"]:
        if a.isascii():
            continue                      # 裸英文：LIKE 不安全
        if re.search(r"[a-z]", a, re.I):
            mixed.append(a)
        else:
            pure_cn.append(a)
    return tuple(dict.fromkeys(pure_cn + mixed))[:limit]


# ============================================================ 采集关键词的族展开
#
# 为什么采集侧也要展开：爬虫的搜索词决定「能捞到什么标题」。用户选的是一族
# （「大模型应用」），但库里真实的标题是「LLM应用工程师」「AIGC应用开发」「Agent开发」
# —— 只用一个词去搜，另外几种写法永远采不到。
#
# 代价是显式的：每多一个搜索词就多一轮翻页，请求数近似 ×N。所以：
# - **只有恰为族名的关键词才展开**（输具体写法就按原样搜），界面前端能精确预览到；
# - 展开个数由 `CRAWL_KEYWORDS_PER_FAMILY` 控制（默认 6，env 可调）：
#   原来的 3 个只覆盖最高频写法，长尾写法（「LLM应用工程师」「AIGC应用开发」）采不到，
#   用户体感就是「关键词不全」；但全展开最多 33 个词 = 请求 ×33，
#   反爬风险与耗时会一起炸，所以给一个可调的中间值，剩下的写法在采集页可单独勾选；
# - 裸英文别名不做搜索词（`go` / `pm` 搜回来大量无关结果）；
# - 展开结果必须显示给用户看，不能偷偷多发请求（成本可见）。

CRAWL_KEYWORDS_PER_FAMILY = settings.CRAWL_KEYWORDS_PER_FAMILY

# 展示名 → 族 key（归一化后比较：`AI 产品经理` 与 `ai产品经理` 是同一个族名）
_LABEL_INDEX: dict[str, str] = {_normalize(m["name"]): k for k, m in FAMILIES.items()}


def crawl_keywords(key: str, total: int | None = None) -> tuple[str, ...]:
    """族 → 采集用的搜索词（族名 + 最常用的中文写法，最多 `total` 个）。

    `total` 缺省取 `CRAWL_KEYWORDS_PER_FAMILY`（默认 6）。
    认不出族返回空元组：不要拿一个猜的词去扩大采集范围。
    """
    total = total or CRAWL_KEYWORDS_PER_FAMILY
    # 直接取「全量写法」的前 N 个：中文写法排在前面（裸英文已在 helper 里滤掉），
    # 比按别名表原序取更能保证这 N 个都是能搜出结果的写法
    return family_search_aliases(key)[:total]


def family_search_aliases(key: str) -> tuple[str, ...]:
    """族内**全部**可搜写法（中文优先，去掉裸英文），供界面「补全关键词」用。

    与 `crawl_keywords` 的分工：那是「选族名时会自动展开的几个词」（成本 ×N，要克制），
    这是「这个族还有哪些写法可以搜」（让人看见全貌，按需单勾，单勾不展开）。
    两者都过滤裸英文别名（`go`/`pm` 会搜回大量无关结果），顺序都是中文在前。
    """
    meta = FAMILIES.get(key or "")
    if not meta:
        return ()
    pure_cn, mixed = [], []
    for a in meta["aliases"]:
        a = (a or "").strip()
        if not a or a.isascii():
            continue
        (mixed if re.search(r"[a-z]", a, re.I) else pure_cn).append(a)
    return tuple(dict.fromkeys([meta["name"], *pure_cn, *mixed]))


def crawl_family_options() -> list[dict]:
    """采集页的族候选：**族表全集**（不是「库里出现过的族」）。

    为什么必须全表：采集是「先有鸡才有蛋」。`get_filter_options` 的
    `job_family_groups` 是按库内标题聚合出来的（筛选下拉只能这么给 ——
    选一个 0 条的族会得到空列表，看起来像 bug），但采集页要的正好相反：
    新族在库里 0 条时如果不出现在候选里，用户永远没法从界面发起这个族的采集，
    只能手输关键词，而手输的词又**不会展开**（展开只认恰为族名的词）。

    实测后果：v2.7.0 之前「AI 数据标注」「大模型基础设施」这类岗位只能靠
    关键词碰运气，采回来的标题散在 20 多种写法里。

    `crawl_keywords` 为空的族跳过（展开不了，选了也只有一个词）。
    """
    out: list[dict] = []
    for key, meta in FAMILIES.items():
        words = crawl_keywords(key)
        if not words:
            continue
        out.append({
            "key": key,
            "label": meta["name"],
            "crawl_keywords": list(words),
            # 全貌：这个族一共能搜多少种写法。前端用它渲染「其余写法」，
            # 让「关键词不全」的问题在界面上可见、可补（单勾不展开，成本不翻倍）
            "all_keywords": list(family_search_aliases(key)),
        })
    return out


def expand_crawl_keywords(keywords: list[str],
                          total: int | None = None) -> list[str]:
    """族名 → 同族的 `total` 个搜索词；**只有恰为族名**的关键词才展开。

    为什么要这么窄：展开会让请求数近似 ×3，必须让人「看得见才发生」。
    若按 `family_of()` 的宽松匹配展开，用户手输「大模型应用开发」这种**具体写法**
    也会被悄悄放大成 3 个词 —— 界面无法预测，成本就不可见了。
    所以规则锁死：**选族名（下拉里那一项）才展开，输具体写法就按原样搜**。

    这也让展开天然幂等：族名展开出的词里，只有族名自己还是族名。
    """
    total = total or CRAWL_KEYWORDS_PER_FAMILY
    out: list[str] = []
    for raw in keywords or []:
        kw = (raw or "").strip()
        if not kw:
            continue
        family = label_family(kw)
        group = [kw]
        if family:
            # 复用 crawl_keywords：中文写法优先，且保证「界面预览 = 实际展开」是同一个函数产出的
            for word in crawl_keywords(family, total):
                if word not in group:
                    group.append(word)
                if len(group) >= total:
                    break
        out.extend(group)
    return list(dict.fromkeys(out))


def label_family(text: str) -> str | None:
    """族名（展示名）→ 族 key；不是族名返回 None。

    `AI 产品经理` / `ai产品经理` 都算同一个族名 —— 前端下拉给的是展示名，
    用户手输时常常去掉空格，比较前统一归一化。
    """
    return _LABEL_INDEX.get(_normalize(text))
