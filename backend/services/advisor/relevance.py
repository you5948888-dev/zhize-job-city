# -*- coding: utf-8 -*-
"""岗位相关性（P42 / 甲-4 / 乙-8）。

**同一个函数**同时给质量分（决定重做）和 G4（决定能不能交付）——
两套实现会让「评分说相关、Gate 说不相关」，而没人知道该信哪个。

旧实现用字符集合交集：`前端开发工程师` vs `后端开发` 会得 0.75（共享"开发/工程师"）。
这里改成「同义词组命中 + 一票否决词」，宁严不宽：
销售/客服/行政岗共享的是"经理/专员"这类泛词，不是岗位方向。
"""
from __future__ import annotations

from services.job_family import family_of

# 一票否决词：出现在标题里且目标岗位本身不属于这一类 → 直接判不相关
REJECT_WORDS = (
    "销售", "客户经理", "客服", "行政", "人事", "招聘专员", "运营", "市场",
    "商务", "bd", "保险", "房产", "中介", "讲师", "助教", "咨询顾问",
)

# 同义词组：命中同组即算相关（组内任一关键词出现在目标岗位，任一出现在标题）
SYNONYM_GROUPS: list[tuple[str, ...]] = [
    ("后端", "服务端", "后台", "server", "java", "go", "golang", "python", "php", "node", "c++", "rust"),
    ("前端", "web前端", "vue", "react", "angular", "小程序", "h5"),
    ("算法", "机器学习", "深度学习", "nlp", "cv", "推荐", "搜索算法", "大模型", "llm", "ai"),
    ("数据", "数据分析", "数据开发", "数据仓库", "bi", "etl", "数仓", "大数据", "spark", "flink"),
    ("测试", "qa", "自动化测试", "测试开发", "测开"),
    ("运维", "devops", "sre", "k8s", "kubernetes", "云计算", "运维开发"),
    ("产品经理", "产品", "pm", "产品设计"),
    ("ui", "ux", "交互设计", "视觉设计", "平面设计"),
    ("嵌入式", "单片机", "驱动开发", "固件"),
    ("安全", "网络安全", "渗透", "安全工程师"),
]

# 泛词：单独出现不构成相关性（"开发/工程师/经理" 在几乎所有技术岗标题里都有）
GENERIC_WORDS = ("开发", "工程师", "研发", "技术", "经理", "专员", "助理", "高级", "资深", "初级")

# 非技术岗族：族不同且一方是这类时直接判不相关（后端 vs 后端销售、产品经理 vs 产品运营）
# 技术岗之间即便族不同也不在这里否决——例如「大模型应用开发」与「大模型算法工程师」
# 分属两族，但用户问「大模型」时期望两者都被召回，交给后面的词组逻辑保召回。
_REJECT_FAMILIES = {"sales", "customer", "admin", "operations", "hr", "finance", "education", "presales"}


def _norm(text: str) -> str:
    return (text or "").lower().replace(" ", "")


def relevance_hit(target: str, title: str) -> bool:
    """判断一条岗位标题是否与目标岗位同类。"""
    t, j = _norm(target), _norm(title)
    if not t or not j:
        return False

    # 0) 实体对齐优先：岗位族是唯一权威（services/job_family.py 一份表决定入库去重、
    #    检索扩展与这里）。同族直接相关，不看字面像不像。
    tf, jf = family_of(target), family_of(title)
    if tf and jf:
        if tf == jf:
            return True
        # 一方是销售/运营/客服类、另一方不是 → 不相关（技术族之间的差异留给下面保召回）
        if (tf in _REJECT_FAMILIES) != (jf in _REJECT_FAMILIES):
            return False

    # 1) 一票否决：标题是销售/客服类，而目标不是 → 不相关
    target_rejected = any(w in t for w in REJECT_WORDS)
    if not target_rejected and any(w in j for w in REJECT_WORDS):
        return False

    # 2) 同义词组：目标与标题落在同一组的词表里
    for group in SYNONYM_GROUPS:
        if any(k in t for k in group) and any(k in j for k in group):
            return True

    # 3) 退化：目标岗位名本身（≥2 字）出现在标题里
    if len(t) >= 2 and t in j:
        return True

    # 4) 目标的最短有效词（去掉泛词后的其余部分）出现在标题里
    tokens = [tok for tok in _split(t) if len(tok) >= 2 and tok not in GENERIC_WORDS]
    return any(tok in j for tok in tokens)


def _split(text: str) -> list[str]:
    """按泛词切开（不做分词，避免引入 jieba 这种重依赖）。"""
    parts = [text]
    for w in GENERIC_WORDS:
        nxt: list[str] = []
        for p in parts:
            nxt.extend([x for x in p.split(w) if x])
        parts = nxt
    return parts


def relevance_rate(titles: list[str], target: str) -> float:
    titles = [t for t in titles if t]
    if not titles:
        return 0.0
    return sum(1 for t in titles if relevance_hit(target, t)) / len(titles)
