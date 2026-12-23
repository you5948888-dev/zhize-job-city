# -*- coding: utf-8 -*-
"""城市名归一化：让「杭州」「杭州市」「杭州 市」在状态里是同一个 key。

为什么必须有：
    合并器（merge_jobs / merge_costs / merge_incomes）拿 city 字符串当 dict key，
    报告与前端也用 `c.city == other.city` 做精确匹配。只要两处写法不一致
    （LLM 抽出「杭州市」、提示词写「杭州」、库里存「杭州」），就会出现
    「同一城市在对比表里占两行」——串行跑完全看不出来，一重做/一并行就冒出来。

边界（刻意保守）：
    - 只做四类归一：空白 / 全角 / 行政区划后缀 / 显式别名
    - **不做前缀匹配**：「南京路」不该被并进南京。运行时猜错比不猜更糟，
      长尾脏值交给审计脚本发现，不在请求链路上赌
    - **未收录城市原样返回**：下面的 37 城只是常用样本，不是权威白名单，
      没收录不代表用户问的城市不存在（嘉兴、绍兴都不在表里），不能借此拒绝服务
"""
import re
import unicodedata

# 复用先验表里的城市清单，避免再维护第二份「有哪些城市」的事实源。
# city_tiers 才是 tier / 成本区间的事实源，这里只借它的城市名。
from services.advisor.data.city_tiers import _CITIES

# 显式别名：只收口语里真会出现、且不会与其他城市混淆的写法。
# 刻意不收「穗」「江城」这类多义简称——归错比不归更麻烦。
_ALIASES: dict[str, str] = {
    "帝都": "北京",
    "魔都": "上海",
    "羊城": "广州",
    "鹏城": "深圳",
    "蓉城": "成都",
    "山城": "重庆",
}

# 行政区划后缀，按长度降序匹配（「自治区」必须先于「区」类判断）
_SUFFIXES = ("特别行政区", "自治区", "自治州", "地区", "市", "省")

# 不是城市的取值：爬虫的「全国」、筛选器的「不限」、远程岗的地域描述。
# 必须用名单而不是字符规则——「全国」同样是 2 个汉字，靠形状判断不出来。
NON_CITY = frozenset({"全国", "不限", "远程", "居家", "多地", "其他", "未知", "海外"})


def _strip_suffix(name: str) -> str:
    """剥掉一层行政区划后缀；剥完为空则原样返回（防止「市」单独输入变成空串）。"""
    for suffix in _SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def normalize(name: str) -> str:
    """
    城市名 → 规范名。幂等：normalize(normalize(x)) == normalize(x)。

    >>> normalize("杭州市")
    '杭州'
    >>> normalize("鹏城市")
    '深圳'
    >>> normalize("南京路")     # 不做前缀猜测
    '南京路'
    """
    # NFKC 把全角字符（如全角空格、全角括号）折成半角，再统一去空白
    text = unicodedata.normalize("NFKC", str(name or ""))
    text = re.sub(r"\s+", "", text)
    if not text:
        return ""

    # 先查原名，再查剥后缀后的核心名，覆盖「羊城市」这类「别名+后缀」
    hit = _ALIASES.get(text)
    if hit:
        return hit
    core = _strip_suffix(text)
    return _ALIASES.get(core, core)


def is_known(name: str) -> bool:
    """是否在先验表收录范围内。未收录不代表非法，只意味着成本走「其他」档。"""
    return normalize(name) in _CITIES


def is_city_value(name: str) -> bool:
    """
    是否可作为**城市维度的统计取值**（覆盖率、按城市筛选等）。

    返回 False 不代表数据无效：牛客的「全国」岗位是真实岗位，
    只是没有单一城市归属，参与城市统计没有意义（会凭空多出一座叫「全国」的城市）。
    """
    key = normalize(name)
    return bool(key) and key not in NON_CITY


def known_cities() -> tuple[str, ...]:
    """收录城市清单（规范名），供审计脚本与 health 接口使用。"""
    return tuple(_CITIES)
