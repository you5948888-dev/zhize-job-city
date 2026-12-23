# -*- coding: utf-8 -*-
"""薪资解析一致性审计（只读，不写库）。

## 为什么需要这个脚本

`jobs.salary` 是原文，`salary_min/max/unit/months` 是解析结果。两者一旦不一致，
后面所有统计（分位、月等效、城市对比、顾问报告）都在算一个**假数字**，
而且不会报错 —— 这正是「13 薪被丢掉」那轮事故能潜伏很久的原因。

迁移脚本只处理了两种缺口：`salary_min/max` 为 NULL、月数被 `DEFAULT 12` 预填。
它**不负责**回答「已经落库的数值本身对不对」，那是本脚本的事：

    conda run -n jobai python scripts/audit_salary_parse.py            # 全表体检
    conda run -n jobai python scripts/audit_salary_parse.py --platform BOSS直聘
    conda run -n jobai python scripts/audit_salary_parse.py --limit 30 # 只看前 30 条明细

## 判定分类（互斥程度：一条可能同时命中多项）

| 代码 | 含义 | 严重度 |
|---|---|---|
| `unparsed` | 原文有数字但解析不出（解析盲区，整条岗位进不了统计） | 高 |
| `stored_null` | 解析出数值但库里是 NULL（回填漏了） | 高 |
| `value_mismatch` | 数值偏差 > 1% | 高 |
| `unit_mismatch` | 单位不一致（天/月/年）→ 月等效可能差 21.75 倍 | 高 |
| `months_marker_missed` | 原文有「N薪」但库里是 12 | 高 |
| `months_mismatch` | 月数不一致（非 12 场景） | 中 |
| `drift` | 偏差 ≤ 1%（浮点/取整差，正常噪声） | 低 |

## 退出码

默认总是 0（体检不是门禁）。加 `--strict` 时「高严重度」项 > 0 则退出 1，
方便挂到 CI 或发布前检查。
"""
import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from database.session import engine
from services.salary_parser import parse_salary

REL_TOL = 0.01          # 1% 以内视为噪声（浮点、四舍五入）
HIGH = ("unparsed", "stored_null", "value_mismatch", "unit_mismatch", "months_marker_missed")

SCAN_SQL = """
    SELECT id, platform, company, job_title, salary,
           salary_min, salary_max, salary_unit, salary_months
    FROM jobs
    WHERE salary IS NOT NULL AND TRIM(salary) <> ''
"""


def classify(row, parsed) -> list[str]:
    """比对「库里的值」与「原文重算的值」，返回命中的问题代码列表。

    先按原文重算、再和落库值比 —— 反过来做（拿库里的值去猜原文）永远自洽，
    查不出任何问题。
    """
    lo, hi, unit, months = parsed
    stored_lo, stored_hi = row.salary_min, row.salary_max
    stored_unit, stored_months = row.salary_unit, row.salary_months
    issues: list[str] = []

    if lo is None:
        # 面议/薪资待定：原文没有数字，解析不出是正确的
        return issues
    if stored_lo is None or stored_hi is None:
        return ["stored_null"]

    for a, b in ((stored_lo, lo), (stored_hi, hi)):
        if a == b:
            continue
        denom = max(abs(float(lo)), 1.0)
        issues.append("value_mismatch" if abs(float(a) - b) / denom > REL_TOL else "drift")

    if (stored_unit or "月") != (unit or "月"):
        issues.append("unit_mismatch")

    if stored_months is None:
        issues.append("months_mismatch") if months != 12 else issues.append("drift")
    elif int(stored_months) != int(months):
        # 原文写了 N薪、库里却是 12：回填漏项，比一般月数不一致更该单独暴露
        issues.append("months_marker_missed" if months != 12 and int(stored_months) == 12
                      else "months_mismatch")

    return issues


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="薪资解析一致性审计（只读）")
    parser.add_argument("--platform", help="只审计某个平台")
    parser.add_argument("--limit", type=int, default=10, help="明细最多打印几条（默认 10）")
    parser.add_argument("--strict", action="store_true", help="有高严重度问题时退出码 1")
    args = parser.parse_args(argv)

    sql = SCAN_SQL + (" AND platform = :platform" if args.platform else "") + " ORDER BY id"
    params = {"platform": args.platform} if args.platform else {}

    counter: Counter[str] = Counter()
    by_platform: dict[str, Counter] = defaultdict(Counter)
    samples: dict[str, list[tuple]] = defaultdict(list)
    total = 0
    clean = 0

    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()

        for row in rows:
            total += 1
            issues = classify(row, parse_salary(row.salary or ""))
            hard = [i for i in issues if i in HIGH]
            if not hard:
                clean += 1
            for code in set(issues):
                counter[code] += 1
                by_platform[row.platform or "未知"][code] += 1
                if len(samples[code]) < args.limit:
                    samples[code].append(
                        (row.id, row.platform, row.company, row.salary,
                         row.salary_min, row.salary_max, row.salary_unit, row.salary_months)
                    )

    print(f"[scan] 有薪资原文的岗位：{total} 条，高严重度问题 0 条的：{clean} 条")
    if not total:
        print("没有可审计的数据。")
        return 0

    print("\n[统计] 问题代码命中次数（一条可能命中多项）")
    for code, cnt in counter.most_common():
        tag = "高" if code in HIGH else ("低" if code == "drift" else "中")
        print(f"  [{tag}] {code:<22} {cnt:>5} 条")

    print("\n[统计] 按平台")
    for platform, c in sorted(by_platform.items(), key=lambda kv: -sum(kv[1].values())):
        brief = ", ".join(f"{k}={v}" for k, v in c.most_common())
        print(f"  {platform:<10} {brief}")

    if samples:
        print("\n[明细] 各分类示例（id / 平台 / 公司 / 原文 / 库内 min~max / 单位 / 月数）")
        for code, items in samples.items():
            print(f"\n  -- {code} --")
            for it in items:
                jid, platform, company, raw, lo, hi, unit, months = it
                print(f"  #{jid} {platform} {(company or '')[:12]:<12} "
                      f"{str(raw)[:24]:<24} -> {lo}~{hi} {unit or '-'} {months}")

    hard_total = sum(counter[c] for c in HIGH)
    print(f"\n[结论] 高严重度合计 {hard_total} 条。")
    if hard_total:
        print("  这些行的统计值不可信：先修解析规则，再跑 migrate_salary_months.py --rebuild --apply 回填。")
    else:
        print("  库内结构化值与原文一致，统计口径可以作为基线。")

    if args.strict and hard_total:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
