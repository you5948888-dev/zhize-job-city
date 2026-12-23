# -*- coding: utf-8 -*-
"""薪资统计口径层 —— **全项目唯一一处**。

## 为什么必须收成一份

实测同一批库，两条链路给出的城市中位数差到 25%：

| 城市 | 主站 `job_service.get_salary_stats` | 顾问 `advisor/tools/jobdb` |
|---|---|---|
| 上海 | 20000（n=202） | 25000（n=157） |
| 杭州 | 19500（n=232） | 21000（n=190） |

四个根因：类型过滤（主站含实习/兼职/外包）、薪资下限（主站无）、
去重（主站不去重，同岗多平台重复计数）、统计量（主站只用均值+中位数，无分位）。
这些是**口径**，不是「不同业务需要不同算法」——口径分散在两地，数字就永远对不上。

所以本模块只负责一件事：**给定一批岗位行，算出可复算的分位**。
「取哪些行」（城市 / 岗位族 / 用工身份 / 时间窗）是业务参数，留在调用方。

## 四条数量纪律（与 advisor/calc.py 同源）

- 缺失不是 0：薪资缺失的行直接丢弃，不按 0 计入
- n < 3 不出 P25/P75：两点中位数等于均值，没有抗离群性
- 口径是「月等效」而不是「月基薪」：「30-50K·13薪」的年包比「30-50K」高 8.3%，
  折算只在 aggregate 里做一次（详见该函数 docstring）
- 均值必须与分位同源：`mean_mid` 是「月中点」的均值，与 P50 同一个池子；
  `avg_min` / `avg_max` 是上下限各自求均值（用于画区间），**不是**分布信息，
  两者并排展示时不能读成「均值 vs 中位数」的差别
"""
from __future__ import annotations

import math
import re
import statistics

from services.job_family import canonical_title

# ============================================================ 一、口径常量
#
# 改这里就是改全项目。env 覆盖只用于排障（例如临时关掉薪资下限看脏数据全貌），
# 不要为某一处业务单独调参 —— 那正是口径分裂的起点。

MIN_SALARY = 3000          # 低于此值视为脏数据/日薪未折算（库里混有 1500-2500 的数控岗）
MIN_QUANTILE_N = 3         # 能出 P25/P75 的最小样本；n=2 只给 P50
STATS_TYPES = ("社招", "校招")   # 顾问线取数口径；主站传 job_type=None 表示全量五值
DEFAULT_MIN_N = 20         # 判「样本充分」的门槛（与 JOB_DB_STATS_MIN_N 默认值一致）

# 年发薪月数（N 薪）。12 = 缺省口径（无年终奖信息），不是「0 个月」。
# 区间与 `advisor/contract.PAY_MONTHS_MIN/MAX` 一致，两边相等由测试锁住；
# 超出 24 一律按 12：真实数据最高 24（「24薪」），再高基本是解析误吃
# （「月薪8000」的数字、招聘人数），宁可少折算也不能凭空放大。
MONTHS_MIN = 12
MONTHS_MAX = 24


# ============================================================ 二、清洗

def one_line(text) -> str:
    """去掉换行/多余空白：库里有些字段带换行，写进 markdown 表格会把列冲错位。"""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def months_of(value) -> int:
    """年发薪月数归一：缺省 / 脏值 / 越界一律回 12。

    12 是「没有年终奖信息」，不是「0 个月」—— 把缺失当 0 会让整批样本薪资归零；
    越界按 12 是故意偏保守：`salary_months` 只能从原文「·13薪」提，
    一旦提到 60、8000 这种数字，说明正则误吃，折算会把统计凭空放大十几倍。
    """
    try:
        months = int(float(value))
    except (TypeError, ValueError):
        return MONTHS_MIN
    return months if MONTHS_MIN <= months <= MONTHS_MAX else MONTHS_MIN


def clean_title(raw, job_type: str = "") -> str:
    """修库里的脏标题：牛客来源存成了「社招 | 人形机器人多智能体算法开发工程师」。

    取最长片段而不是第一段：营销前缀（社招/急招）通常短，岗位名通常长。
    """
    parts = [p.strip() for p in re.split(r"[|｜]", one_line(raw)) if p.strip()]
    parts = [p for p in parts if p != (job_type or "")]
    return max(parts, key=len) if parts else ""


# ============================================================ 三、分位

def quantile(values: list[float], q: float) -> float | None:
    """线性插值分位（与 numpy 默认一致，保证可复算）。"""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return float(xs[0])
    pos = (len(xs) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return float(xs[lo])
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _round_unit(value: float | None, unit: int) -> float | None:
    if value is None:
        return None
    return round(value / unit) * unit if unit > 1 else float(value)


# ============================================================ 四、聚合（核心）

def aggregate(rows, *, city: str = "", unit: int = 100,
              min_samples: int = DEFAULT_MIN_N) -> dict:
    """一批岗位行 → 去重后的分位统计。

    `rows` 每项是 dict，至少给 `company` / `title` / `salary_min` / `salary_max`；
    `platform` / `job_type` / `salary_months` 可选。

    **去重键 = 公司 + 规范化标题 + 城市**：同一岗位常在同城多平台重复发布，
    不去重会把热门岗的权重放大（实测 BOSS 占全库 87%，同岗多投是常态）。
    组内取中点中位数：取最大值系统性抬高，取最小值让用户期望落空。

    **金额口径 = 月等效**：`salary_min/max` 只是月基薪，「30-50K·13薪」的年包比
    同样写「30-50K」高 8.3%。所以入池前统一乘 `months/12`。
    实测库内 1192 条中 303 条（25.4%）原文带「N薪」、其中 301 条 ≥13 薪 ——
    不折算等于让 25% 的岗位按 12 薪参与混算，系统性低估 8%~100%，
    而报告第 2 段早已写着「发薪月数已折算为月等效」。折算只在这一处做：
    调用方只管把 `salary_months` 带进来，**不要各自先乘一遍**（会乘两次）。

    `unit` 取整到百元：显示的 20K~35K 与分位必须同源，否则「可复算」立刻站不住。
    """
    groups: dict[tuple, list[tuple[float, float, float]]] = {}
    platforms: dict[str, int] = {}
    companies: set[str] = set()
    months_adjusted = 0

    for row in rows:
        comp = one_line(row.get("company")) or "（未披露）"
        title = clean_title(row.get("title"), row.get("job_type") or "") \
            or one_line(row.get("title"))
        lo = float(row.get("salary_min") or 0)
        hi = float(row.get("salary_max") or 0)
        if hi < lo:
            lo, hi = hi, lo
        if lo <= 0 and hi <= 0:
            continue                      # 缺失不是 0
        months = months_of(row.get("salary_months"))
        if months != MONTHS_MIN:
            factor = months / MONTHS_MIN
            lo, hi = lo * factor, hi * factor
            months_adjusted += 1
        key = (comp, canonical_title(title), city or one_line(row.get("city")))
        groups.setdefault(key, []).append(((lo + hi) / 2, lo, hi))
        p = one_line(row.get("platform")) or "未知"
        platforms[p] = platforms.get(p, 0) + 1
        companies.add(comp)

    points = [statistics.median([g[0] for g in v]) for v in groups.values()]
    mins = [statistics.median([g[1] for g in v]) for v in groups.values()]
    maxs = [statistics.median([g[2] for g in v]) for v in groups.values()]

    n = len(groups)
    note = ""
    if n == 0:
        note = "无样本"
    elif n < MIN_QUANTILE_N:
        note = "孤证" if n == 1 else "仅 2 条样本，代表值等于两点均值"

    p50 = _round_unit(quantile(points, 0.5), unit) if points else None
    p25 = _round_unit(quantile(points, 0.25), unit) if n >= MIN_QUANTILE_N else None
    p75 = _round_unit(quantile(points, 0.75), unit) if n >= MIN_QUANTILE_N else None

    return {
        "n": n,
        "raw_n": len(rows),
        "points": points,
        "mins": mins,
        "maxs": maxs,
        "p25": p25,
        "p50": p50,
        "p75": p75,
        # 与 p50 同源（同一个 points 池），可以直接和分位并列解读
        "mean_mid": round(statistics.mean(points), 1) if points else None,
        # 上下限各自均值：用来画「平均月薪下限/上限」两条线，
        # 与分位不同源，不要读成「均值 vs 中位数」。数值同样是**月等效**，
        # 否则画出来的区间线是月基薪、中位数是月等效，两条线对不上
        "avg_min": round(statistics.mean(mins), 1) if mins else None,
        "avg_max": round(statistics.mean(maxs), 1) if maxs else None,
        # 做过月等效折算的原始行数（去重前）。只用于披露，
        # 不参与计算：告诉读者「这张图里有多少条不是 12 薪」
        "months_adjusted": months_adjusted,
        "platforms": platforms,
        "companies": len(companies),
        "sufficient": n >= min_samples,
        "note": note,
    }


def filter_salary_floor() -> int:
    """统一薪资下限。调用方在 SQL / ORM 里用它，不要各自写死。"""
    return MIN_SALARY
