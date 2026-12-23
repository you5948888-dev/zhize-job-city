# -*- coding: utf-8 -*-
"""岗位实体对齐的守卫测试。

这组用例钉住三件事（三者同时成立才算「对齐做对了」）：

1. **同义不同名 → 同族**：`大模型应用开发` / `LLM 应用工程师` / `AIGC 应用开发` / `RAG 工程师`
   在招聘站上是同一个岗位的不同写法，入库去重与相关性判定都必须当成同一类。
2. **该分开的必须分开**：`大模型算法`（训练）与 `大模型应用`（应用层）、
   `数据分析` 与 `数据开发`、`产品经理` 与 `产品运营` —— 并了就会把薪资区间与技能要求混在一起。
3. **级别不合并**：`高级后端开发` 与 `后端开发` 同族，但规范标题不同，去重不能吞掉高级岗。
"""
import pytest

from services.job_family import (
    FAMILIES,
    LIKE_ALIAS_LIMIT,
    canonical_title,
    employment_of,
    family_aliases,
    family_name,
    family_of,
    level_of,
    like_safe_aliases,
    same_family,
    specialty_of,
)


@pytest.mark.parametrize("title", [
    "Java开发", "Java开发工程师", "Java 开发（急招）", "java后端", "Python后端开发",
    "服务端开发工程师", "Go开发工程师", "后端研发（杭州）",
])
def test_backend_variants_same_family(title):
    assert family_of(title) == "backend", f"{title} 没归到后端族"


@pytest.mark.parametrize("title", [
    "大模型应用开发", "大模型应用开发工程师", "LLM应用工程师", "AIGC应用开发",
    "Agent开发", "智能体开发工程师", "RAG工程师", "AI应用开发", "Prompt工程师",
])
def test_llm_app_variants_same_family(title):
    assert family_of(title) == "llm_app", f"{title} 没归到大模型应用族"


@pytest.mark.parametrize("title", [
    "大模型算法工程师", "NLP算法工程师", "CV算法工程师", "推荐算法工程师",
    "机器学习工程师", "AIGC算法工程师",
])
def test_algorithm_variants_same_family(title):
    assert family_of(title) == "algorithm", f"{title} 没归到算法族"


@pytest.mark.parametrize("title", ["AI产品经理", "大模型产品经理", "AIGC产品经理", "智能体产品经理"])
def test_ai_pm_not_swallowed_by_generic_pm(title):
    """「AI 产品经理」必须先命中 ai_pm，不能被「产品经理」抢先归成普通 PM。"""
    assert family_of(title) == "ai_pm"


def test_intern_not_merged_with_fulltime():
    """聘用类型必须进规范名：实习/校招与社招不能互相覆盖（第 34 轮误合并事故的守卫）。

    事故背景：`大模型应用开发实习生` 与 `大模型应用开发工程师` 同族、规范名都是
    「大模型应用」，合并时实习岗被并入正式岗，薪资与 JD 串味。
    """
    assert employment_of("大模型应用开发实习生") == "实习"
    assert employment_of("校招大模型应用开发工程师") == "校招"
    assert employment_of("AI应用开发工程师") == ""

    assert canonical_title("大模型应用开发实习生") == "大模型应用·实习"
    assert canonical_title("校招大模型应用开发工程师") == "大模型应用·校招"
    assert canonical_title("大模型应用开发工程师") == "大模型应用"
    assert canonical_title("大模型应用开发实习生") != canonical_title("大模型应用开发工程师")


def test_must_stay_separate():
    """刻意分族的几对：并了会让薪资/技能口径混在一起。"""
    assert not same_family("大模型算法工程师", "大模型应用开发")
    assert not same_family("数据分析师", "数据开发工程师")
    assert not same_family("产品经理", "产品运营")
    assert not same_family("后端开发", "后端销售")
    assert not same_family("测试工程师", "后端开发")


def test_same_family_positive():
    assert same_family("Java开发", "Python后端")
    assert same_family("大模型应用开发", "LLM 应用工程师")
    assert same_family("算法工程师", "推荐算法工程师")


def test_canonical_merges_noise_but_keeps_level():
    """去重口径：营销词/城市括号要合并，级别与技术栈要保留。"""
    assert canonical_title("Java开发") == canonical_title("Java 开发（急招）") == "后端开发·Java"
    assert canonical_title("Java开发（杭州）") == "后端开发·Java"
    # 级别不同 → 不同规范名，避免高级岗被并进普通岗
    assert canonical_title("高级Java开发") == "高级后端开发·Java"
    assert canonical_title("高级Java开发") != canonical_title("Java开发")
    # 无技术栈的同类岗位仍然合并
    assert canonical_title("大模型应用开发") == canonical_title("LLM应用工程师") == "大模型应用"


def test_unknown_family_falls_back_to_cleaned_title():
    """认不出的岗位不瞎归族，但至少要能合并「（急招）」这类差异。"""
    assert family_of("神秘岗位XYZ") is None
    assert canonical_title("神秘岗位XYZ") == "神秘岗位XYZ"
    assert canonical_title("神秘岗位XYZ（急招）") == "神秘岗位XYZ"


def test_language_tag_only_for_tech_family():
    assert specialty_of("Java开发") == "Java"
    assert specialty_of("Python后端") == "Python"
    # 教育岗不该被打上 Java 标签
    assert specialty_of("Java讲师") == ""
    assert family_of("Java讲师") == "education"


def test_level_and_family_name_helpers():
    assert level_of("资深后端开发") == "资深"
    assert level_of("后端开发") == ""
    assert family_name("backend") == "后端开发"
    assert family_name("大模型应用开发") == "大模型应用"


def test_title_filter_expands_to_family():
    """岗位筛选按族放宽：选「大模型应用开发」要能命中「LLM 应用工程师」。"""
    from services.job_service import _title_clause

    sql = str(_title_clause("大模型应用开发").compile(compile_kwargs={"literal_binds": True}))
    assert sql.count("LIKE") >= 3, "只按原文 LIKE，「LLM 应用工程师」搜不出来"
    assert "大模型应用开发" in sql


def test_crawl_dedup_uses_canonical_title():
    """入库去重：标题只差后缀/营销词时不能重复插入。"""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from services.crawl_service import _find_existing_job

    db = MagicMock()
    base = MagicMock()
    db.query.return_value.filter.return_value = base
    base.filter.return_value.first.return_value = None       # 精确标题未命中
    candidate = SimpleNamespace(job_title="Java开发工程师")
    base.limit.return_value.all.return_value = [candidate]

    job = SimpleNamespace(platform="BOSS直聘", company="某公司", job_title="Java 开发（急招）")
    assert _find_existing_job(db, job) is candidate


def test_crawl_dedup_keeps_different_level():
    """高级岗不能被并进普通岗。"""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from services.crawl_service import _find_existing_job

    db = MagicMock()
    base = MagicMock()
    db.query.return_value.filter.return_value = base
    base.filter.return_value.first.return_value = None
    base.limit.return_value.all.return_value = [SimpleNamespace(job_title="高级Java开发")]

    job = SimpleNamespace(platform="BOSS直聘", company="某公司", job_title="Java开发")
    assert _find_existing_job(db, job) is None


def test_family_aliases_chinese_and_most_common_first():
    """检索扩展只取前几个别名，所以顺序必须按「常用程度」而不是「字符串长度」。"""
    aliases = family_aliases("llm_app")
    assert aliases, "族别名为空，检索扩展会失效"
    assert aliases[0] == "大模型应用", "首个别名应是最常用的那个"
    assert all(not any(c.isascii() and c.isalpha() for c in a) for a in aliases)


def test_crawl_keywords_cover_more_than_three_variants():
    """采一个族只搜 3 个词是「关键词不全」的根因（实测族内中文写法最多 33 种）。

    现在默认展开 `CRAWL_KEYWORDS_PER_FAMILY`（6）个，且必须是**中文优先**：
    按别名表原序取会把小写的「llm应用」排在「智能体开发」前面，搜出来一堆噪声。
    """
    from services.job_family import CRAWL_KEYWORDS_PER_FAMILY, crawl_keywords

    words = crawl_keywords("llm_app")

    assert len(words) == CRAWL_KEYWORDS_PER_FAMILY >= 6
    assert words[0] == "大模型应用"
    assert "智能体开发" in words, "纯中文高频写法要优先于小写字母写法"
    assert not any(w.isascii() for w in words), "裸英文别名不能当搜索词"


def test_family_search_aliases_expose_full_list():
    """界面要能看见族内全部写法，不能只给展开的那几个。"""
    from services.job_family import crawl_keywords, family_search_aliases

    all_words = family_search_aliases("llm_app")
    expanded = crawl_keywords("llm_app")

    assert len(all_words) > len(expanded), "族内写法必须多于自动展开的个数"
    assert set(expanded) <= set(all_words), "展开词必须是全量写法的子集"
    assert all_words[0] == "大模型应用"
    assert not any(w.isascii() for w in all_words)
    assert family_search_aliases("不存在的族") == ()


def test_expand_crawl_keywords_only_for_family_labels():
    """采集关键词按族展开：**只有族名**才展开，具体写法按原样搜。

    这条是「用户只看到通用岗位名、实际岗位名字五花八门」的直接修复：
    选族名「大模型应用」→ 实际去搜「大模型应用」「大模型开发」「大模型工程师」。

    反过来必须不展开「大模型应用开发」：它是**具体写法**，静默放大成 3 个词会让
    界面上「我选了 1 个词」与「实际发了 3 倍请求」对不上，成本就不可见了。
    """
    from services.job_family import CRAWL_KEYWORDS_PER_FAMILY, expand_crawl_keywords

    kw = expand_crawl_keywords(["大模型应用"])
    assert kw[0] == "大模型应用", "用户选的词必须排第一"
    assert len(kw) == CRAWL_KEYWORDS_PER_FAMILY
    assert {"大模型开发", "大模型工程师"} <= set(kw)
    assert all(family_of(a) == "llm_app" for a in kw), "展开不能跨族"

    # 幂等：再展开一次结果完全不变
    assert expand_crawl_keywords(kw) == kw

    # 具体写法 / 认不出族的词一律原样保留
    assert expand_crawl_keywords(["大模型应用开发"]) == ["大模型应用开发"]
    assert expand_crawl_keywords(["神秘岗位XYZ"]) == ["神秘岗位XYZ"]
    # 裸英文不做搜索词
    assert all(not a.isascii() for a in expand_crawl_keywords(["后端开发"]))
    # 展示名带空格也要认得出（前端给的就是展示名）
    assert len(expand_crawl_keywords(["AI 产品经理"])) == CRAWL_KEYWORDS_PER_FAMILY


def test_like_safe_aliases_keeps_mixed_drops_bare_english():
    """LIKE 扩展：中英混合词保留，裸英文单词必须排除。

    `LIKE '%java开发%'` 安全（中文锁死词边界），`LIKE '%go%'` 会命中 django/google/mongo。
    """
    aliases = like_safe_aliases("backend")
    assert "后端开发" == aliases[0], "中文别名仍按常用度排在最前"
    assert "java开发" in aliases and "python后端" in aliases, "混合词被误排除了"
    assert "java" not in aliases and "go" not in aliases and "backend" not in aliases
    # 族名本身要能覆盖大模型应用的各家写法
    llm = like_safe_aliases("llm_app")
    assert {"llm应用", "aigc应用", "agent开发"} <= set(llm)
    assert "aiagent" not in llm, "裸字母串同样可能脏命中"
    assert len(llm) <= LIKE_ALIAS_LIMIT


# ==================== 第 36 轮：词序插入与括号噪声（差距 #46） ====================

def test_family_of_tolerates_wording_insertions():
    """中文标题会把「开发」写成「研发」、或在中间插「应用」，纯子串对不上。

    真实库取证：这些写法占了未归族行数的一半以上。
    """
    cases = {
        "AI应用研发工程师": "llm_app",
        "AI 应用研发工程师": "llm_app",
        "ai开发工程师": "llm_app",
        "AI Agent 应用开发工程师": "llm_app",
        "AI Agent研发工程师": "llm_app",
        "AI智能体应用开发工程师": "llm_app",
        "AI大模型与智能体应用研发工程师": "llm_app",
    }
    for title, expected in cases.items():
        assert family_of(title) == expected, f"{title} 未归到 {expected}"


def test_family_of_tolerates_bracket_noise():
    """「大模型（财富方向）应用开发工程师」：括号里的方向词插在族名中间。

    三级候选按保真度从高到低尝试，只在整段删括号后才会拼回「大模型应用」。
    """
    assert family_of("大模型（财富方向）应用开发工程师") == "llm_app"
    assert family_of("［急招］大模型应用开发工程师") == "llm_app"


def test_bracket_tolerance_does_not_steal_ai_pm():
    """放宽匹配不能把 AI 产品岗抢到开发族：长别名优先仍然生效。"""
    assert family_of("AI Agent 产品经理") == "ai_pm"
    assert family_of("AI产品经理") == "ai_pm"
    assert family_of("智能体产品经理") == "ai_pm"


def test_unknown_direction_stays_none():
    """方向不明的标题必须留在 None：归到任意一族都是瞎猜。

    「软件开发工程师（2026年应届毕业生）」前后端都可能，宁可让下拉多一行。
    """
    assert family_of("软件开发工程师（2026年应届毕业生）") is None
    assert family_of("RA Operation Intern ID211143") is None


# ==================== 第 44 轮：AI 应用 / RAG / 智能体 / Agent 同族 ====================

@pytest.mark.parametrize("title", [
    "AI应用", "AI 应用工程师", "AI应用落地工程师", "AI应用研发工程师",
    "RAG应用开发", "RAG 应用工程师", "RAG检索增强工程师", "RAG开发",
    "智能体", "智能体平台开发", "多智能体系统工程师",
    "Agent 开发工程师", "Agent应用开发", "AI Agent 工程师",
])
def test_llm_app_broader_synonyms(title):
    """「AI应用 / RAG / 智能体 / Agent」是同一件事的四种写法，都要归到大模型应用。

    真实库取证：这几种写法长期落在「未归类」里（157 行 NULL 的大头），
    不归族就等于「大类 × 城市」统计里永远少一块。
    """
    assert family_of(title) == "llm_app", f"{title} 没归到大模型应用族"


@pytest.mark.parametrize("title", [
    "AI应用产品经理", "AI 应用产品", "AI应用产品设计",
    "智能体产品经理", "Agent 产品经理", "AI Agent 产品经理",
])
def test_broader_synonyms_do_not_steal_ai_pm(title):
    """放宽到裸词后，产品岗必须仍归 ai_pm：靠更长的组合词先命中。

    「AI应用产品经理」含「AI应用」，若不靠长度优先，会被归成开发族 ——
    这类误吞在统计里表现为「大模型应用族凭空多出产品岗」。
    """
    assert family_of(title) == "ai_pm", f"{title} 被开发族抢走了"


def test_broader_synonyms_do_not_steal_algorithm():
    """算法族不能被「智能体」「agent」抢走：训练岗与应用岗刻意分族。"""
    assert family_of("大模型算法工程师") == "algorithm"
    assert family_of("多智能体强化学习算法工程师") == "algorithm"


def test_broader_synonyms_merge_into_one_canonical():
    """同族不同写法要合并成同一个规范名，否则去重键失效、统计重复计数。"""
    assert canonical_title("AI应用开发") == "大模型应用"
    assert canonical_title("RAG应用开发") == "大模型应用"
    assert canonical_title("智能体平台开发") == "大模型应用"
    assert canonical_title("Agent 开发工程师") == "大模型应用"


# ==================== 第 45 轮：未归类收口（只剩真正方向不明的） ====================

@pytest.mark.parametrize("title, expected", [
    # 「人工智能」是中文写法，含字母的别名（ai应用开发）词边界断不进去 → 实测 10 行未归类
    ("人工智能应用开发", "llm_app"),
    ("人工智能（大模型）应用开发（央企直签）", "llm_app"),
    ("人工智能开发", "llm_app"),
    ("人工智能研发", "llm_app"),
    # 移动端第三栈
    ("鸿蒙应用开发工程师", "mobile"),
    ("鸿蒙应用开发（双休 全额社保和公积金）", "mobile"),
    ("智能小程序研发部_iOS研发工程师实习生(J61297)", "mobile"),
    # 嵌入式：RTOS / IOT / 座舱 / VCU 都写「应用层软件开发」
    ("rtos应用开发工程师(base西安+双休+反馈快)", "embedded"),
    ("IOT开发工程师", "embedded"),
    ("智能座舱开发工程师（大模型方向）", "embedded"),
    ("商用车VCU应用层软件开发工程师", "embedded"),
    # 前端
    ("Web应用开发工程师（需全勤6个月）", "frontend"),
    # 教研/课程：AI 方向但职能不是开发，混进开发族会拉偏中位数
    ("AI课程研发", "education"),
    ("AI课程经理", "education"),
])
def test_unclassified_titles_now_have_family(title, expected):
    """真实库里取证到的未归类写法，必须归到正确族。

    这批标题长期落在 `job_family IS NULL`，而 NULL 行会被「大类 × 城市」统计
    直接排除（统计页只提示「已排除 N 条」），等于 10% 的样本静默消失。
    """
    assert family_of(title) == expected, f"{title} 未归到 {expected}"


@pytest.mark.parametrize("title, expected", [
    # 第 46 轮：大模型基础设施（推理/部署/算子/网关/工程化）—— 与「应用开发」分族
    ("大模型推理引擎研发工程师（多个site）", "llm_infra"),
    ("顶尖实习-大模型推理框架开发(多模态)", "llm_infra"),
    ("大模型部署基础设施工程师", "llm_infra"),
    ("大模型网关开发工程师 外企正编 base可选", "llm_infra"),
    ("大模型工程化/AI框架开发工程师：Python", "llm_infra"),
    ("研究实习生(大模型算子库开发)", "llm_infra"),
    ("AI国产算力迁移调优工程师", "llm_infra"),
    # 第 46 轮：AI 数据标注/评测 —— 与开发岗分族（薪资带差一个量级）
    ("大模型数据标注", "data_label"),
    ("ai训练师（机器人采集）", "data_label"),
    ("大模型自动化评测实习生-AI数据与安全", "data_label"),
    ("线上标注员", "data_label"),
])
def test_infra_and_label_families(title, expected):
    """推理/部署岗与标注/评测岗各自成族。

    两者并进 `llm_app` 都会污染主力族的中位数：基础设施薪资高、标注岗薪资低，
    828 条的「大模型应用」里混进 35 条异质样本，P50 就成了谁都不代表。
    """
    assert family_of(title) == expected, f"{title} 未归到 {expected}"


@pytest.mark.parametrize("title", [
    "大模型应用开发工程师",     # 应用层，不是基础设施
    "大模型算法工程师",         # 训练侧
    "Agent 开发工程师",
])
def test_infra_does_not_steal_application_or_algorithm(title):
    """新增族不能抢走原有归属：长别名优先 + 分族是刻意的。"""
    assert family_of(title) in {"llm_app", "algorithm"}


@pytest.mark.parametrize("title", [
    # 「AI 语义 + 开发职能」但没有标准族名 —— 靠规则兜底进 llm_app
    "应用开发工程师（AI大模型方向）",
    "AI智能开发工程师",
    "java（AI）应用开发（上市公司年薪25-35w）",
    "大模型AI创新应用开发",
    "AI软件研发工程师",
])
def test_ai_plus_dev_falls_back_to_llm_app(title):
    """规则兜底：AI 语义 + 开发职能 → llm_app。

    这类标题 35 条长期 NULL，靠一条条补别名永远补不完；
    兜底放在别名之后，所以课程/产品/标注这些「有 AI 语义但不是开发」的岗不会被抢。
    """
    assert family_of(title) == "llm_app", f"{title} 没走兜底规则"


def test_ai_fallback_does_not_swallow_non_dev():
    """兜底必须两条都满足：只有 AI 语义没有开发职能的不能进开发族。"""
    assert family_of("AI课程研发") == "education"      # 教育族别名先命中
    assert family_of("AI应用产品经理") == "ai_pm"      # 更长短语先命中
    assert family_of("AI电商应用优化师") is None
    assert family_of("RA Operation Intern ID211143") is None
    # 带「工程师/开发」但本质是市场/售前：兜底必须排除，否则芯片厂的 AE 会被算成 AI 开发
    assert family_of("终端AI处理器芯片市场及应用开发AE工程师") is None


@pytest.mark.parametrize("title", [
    "软件开发工程师（2026年应届毕业生）",   # 前后端都可能
    "应用开发工程师",                      # 没说哪个方向
    "软件开发",                            # 同上
    "餐饮应用工程师",                      # 「应用」不是软件应用
    "纤维及产品应用开发工程师",             # 同上
])
def test_vague_app_dev_titles_stay_none(title):
    """「应用开发」不能一刀切成某族：加裸「应用开发」别名会把这些非软件岗一起吞。

    宁可留 None（统计页多一行「已排除 N 条」），也不要制造假归类 ——
    假归类不会有人发现，却会永久污染对应族的薪资中位数。
    """
    assert family_of(title) is None, f"{title} 被误归族了"
