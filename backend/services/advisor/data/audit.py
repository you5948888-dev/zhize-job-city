# -*- coding: utf-8 -*-
"""城市主数据审计：把「岗位库里出现的城市」与「成本先验表收录的城市」对一次账。

为什么需要：
    择居报告的成本区间按**城市等级**取先验。库里出现但先验表没收录的城市
    （以及「全国」这类根本不是城市的脏值）会静默落到「其他」档 ——
    区间最宽、校验最松、结论最松，而报告表面看不出任何异常。
    这类问题不会报错，只能靠主动对账发现。

跑法：
    cd backend && python -m services.advisor.data.audit

输出四类，处理方式完全不同：
    1. 非城市脏值   —— 采集入库前就该拦掉（「全国」「不限」「远程」）
    2. 未收录城市   —— 真实城市但缺 tier，补录后成本先验才生效
    3. 写法不一致   —— 同一城市有多种原始写法（「杭州」+「杭州市」），会撑出两行
    4. 有先验无岗位 —— 采集覆盖缺口，研究时该城只能靠搜索，数据质量差一档
"""
import sys

from services.advisor.data.cities import NON_CITY, known_cities, normalize


def audit_cities(raw: dict[str, int], known: set[str] | None = None) -> dict:
    """
    纯函数：给定「原始城市名 → 岗位数」，产出四类问题。

    raw 必须是**未归一**的原始值，否则写法不一致这一类永远为空。
    """
    known = set(known_cities()) if known is None else set(known)

    non_city: dict[str, int] = {}
    unlisted: dict[str, int] = {}
    grouped: dict[str, dict[str, int]] = {}

    for name, count in (raw or {}).items():
        key = normalize(name)
        if not key:
            continue
        if key in NON_CITY:
            non_city[name] = non_city.get(name, 0) + int(count)
            continue
        # 同一规范名下累积所有原始写法，稍后据此判断是否混写
        grouped.setdefault(key, {})[name] = int(count)
        if key not in known:
            unlisted[key] = unlisted.get(key, 0) + int(count)

    inconsistent = {key: forms for key, forms in grouped.items() if len(forms) > 1}
    empty = sorted(known - set(grouped))

    return {
        "non_city": dict(sorted(non_city.items(), key=lambda kv: kv[1], reverse=True)),
        "unlisted": dict(sorted(unlisted.items(), key=lambda kv: kv[1], reverse=True)),
        "inconsistent": inconsistent,
        "empty": empty,
        "total": sum(int(v) for v in (raw or {}).values()),
    }


def _render(result: dict) -> str:
    lines = [f"岗位库共 {result['total']} 条岗位，城市审计结果：", ""]

    def section(title: str, items, hint: str):
        lines.append(f"【{title}】{hint}")
        if not items:
            lines.append("  （无）")
        else:
            for item in items:
                lines.append(f"  {item}")
        lines.append("")

    section(
        "非城市脏值",
        [f"{name}  {count} 条" for name, count in result["non_city"].items()],
        "采集入库前应拦掉，否则会污染城市维度统计",
    )
    section(
        "未收录城市",
        [f"{name}  {count} 条" for name, count in result["unlisted"].items()],
        "成本将按「其他」档估值，需补 tier 到 city_tiers._CITIES",
    )
    section(
        "写法不一致",
        [f"{key}  ←  {' / '.join(f'{form}({n})' for form, n in forms.items())}"
         for key, forms in result["inconsistent"].items()],
        "归一后已是同一城市；建议采集侧统一写法",
    )
    section(
        "有先验但无岗位",
        result["empty"],
        "研究时该城只能靠网络搜索，数据质量天然差一档（不一定是缺陷）",
    )
    return "\n".join(lines)


def main() -> int:
    from services.advisor.tools import jobdb  # 延迟导入：只有跑脚本时才需要驱动

    if not jobdb.available():
        print("岗位库不可用（检查 .env 的 DB_* 与 pymysql），无法审计。")
        return 1

    raw = jobdb.raw_city_distribution()
    if not raw:
        print("岗位库为空，没有可审计的城市数据。")
        return 0

    print(_render(audit_cities(raw)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
