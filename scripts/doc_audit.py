#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档体检（只读）：找出「文档与当前项目状态不一致」的地方。

为什么需要它：文档腐化是静默的 —— 没人会主动去翻 20 份 md 确认某一节是否过时，
等到有人照着文档操作失败时，才发现里面写的是三个版本前的表结构。
`selfcheck.py` 的 DOC-01 只校验「旧参数值不得作为当前规格」，覆盖面太窄。

检查四类：
  1. **失效链接**：markdown 相对链接指向不存在的文件（删文档后最常见的坑）；
  2. **版本漂移**：正文里写死的版本号与 CHANGELOG 最新版不一致；
  3. **幽灵引用**：提到了已删除的文档名 / 不存在的代码文件；
  4. **过时表述**：命中黑名单关键词（例如已被推翻的机制）。

用法：
    python scripts/doc_audit.py               # 全量体检
    python scripts/doc_audit.py --only docs   # 只看某个目录
    python scripts/doc_audit.py --strict      # 有高严重度问题时退出码 1（可挂 CI）
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

# 正文里允许出现旧文档名 / 旧版本号的上下文（修订记录、并档说明、取回示例）。
# 这类行**本来就该**提到已删文件，报出来只会制造噪音。
HISTORY_HINTS = (
    "修订", "历史", "旧版", "已删除", "已取代", "曾", "v1.", "归档", "并档", "取自",
    "原《", "git show", "取回", "并入", "示例", "仍是", "旧值",
)

# 已删除的文档名（2026-11-04 并档），正文再引用就是幽灵链接
GHOST_DOCS = (
    "城市择居_设计总纲",
    "城市择居_四系统融合方案",
    "城市择居_流程与架构",
    "城市择居系统_合并需求分析",
    "城市择居_点位设计定稿",
    "城市择居_细节审查表",
    "城市择居系统_需求分析_质疑与增强清单",
    "城市择居_下一代设计_头脑风暴",
    "城市择居系统_合并策略与决策方法",
    "择居决策系统_需求分析与技术实现",
)

# 已被推翻的机制 / 不存在的入口：出现即说明这份文档停在旧版本
STALE_PATTERNS = (
    (r"backupCount\s*=\s*0[^\n]*永久保留", "日志已改为 14 天/500MB 双上限清理"),
    (r"LogManage\.vue", "不存在的页面（日志面板在 Debug.vue）"),
    (r"日志永久保留", "日志已改为按保留期自动清理"),
    # 只匹配「整个 /api/advisor 前缀就是 10 次」，别把「其余接口仍是 10 次」的现状描述打成过时
    (r"/api/advisor`?\s*全前缀[^\n]*10\s*次", "限流已按成本拆分（status 120/分）"),
    (r"每个请求[^\n]*写入?数据库", "请求流水已改为 4xx/5xx/慢请求/采样才入库"),
)

_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_VER_RE = re.compile(r"\bv?(\d+\.\d+\.\d+)\b")


def current_version() -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"##\s*\[(\d+\.\d+\.\d+)\]", text)
    return m.group(1) if m else "0.0.0"


def _targets() -> list:
    paths = list(DOCS.glob("*.md"))
    for name in ("README.md", "AGENTS.md", "CHANGELOG.md", "PROGRESS.md"):
        p = ROOT / name
        if p.exists():
            paths.append(p)
    return sorted(paths)


def check_links(path: Path) -> list:
    problems = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        for raw in _LINK_RE.findall(line):
            target = raw.split("#")[0].strip()
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            if target.startswith("file:///"):
                # AGENTS.md 里的绝对路径：只取 docs/ 之后的部分做存在性判断
                idx = target.find("/docs/")
                if idx < 0:
                    continue
                target = target[idx + 1:]
                base = ROOT
            else:
                base = path.parent
            candidate = (base / target).resolve()
            if not candidate.exists():
                problems.append((lineno, "HIGH", f"失效链接 → {target}"))
    return problems


def check_ghosts(path: Path) -> list:
    problems = []
    # CHANGELOG 天生就要记录「删了哪几份」，对它做幽灵检查只会全是噪音
    if path.name == "CHANGELOG.md":
        return problems
    text = path.read_text(encoding="utf-8")
    for i, line in enumerate(text.splitlines(), 1):
        if any(h in line for h in HISTORY_HINTS):
            continue
        for ghost in GHOST_DOCS:
            if ghost in line:
                problems.append((i, "HIGH", f"引用了已删除文档《{ghost}》"))
    return problems


def check_stale(path: Path) -> list:
    problems = []
    # CHANGELOG 记录的就是「当时的旧机制」，拿当前口径去判它过时没有意义
    if path.name == "CHANGELOG.md":
        return problems
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if any(h in line for h in HISTORY_HINTS):
            continue
        for pattern, why in STALE_PATTERNS:
            if re.search(pattern, line):
                problems.append((i, "MED", f"过时表述：{why}"))
    return problems


def check_version(path: Path, current: str) -> list:
    """版本号滞后：正文写死 2.x.y 且低于当前版本，说明这份文档没跟上。"""
    problems = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if any(h in line for h in HISTORY_HINTS):
            continue
        for ver in _VER_RE.findall(line):
            if ver.startswith("2.") and ver != current and _older(ver, current):
                problems.append((i, "LOW", f"版本滞后：写了 {ver}，当前 {current}"))
    return problems


def _older(a: str, b: str) -> bool:
    try:
        return tuple(int(x) for x in a.split(".")) < tuple(int(x) for x in b.split("."))
    except ValueError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="文档体检（只读）")
    parser.add_argument("--only", default="", help="只看包含该子串的路径")
    parser.add_argument("--strict", action="store_true", help="有 HIGH 问题时退出码 1")
    parser.add_argument(
        "--versions",
        action="store_true",
        help="同时报告版本号滞后（历史表格噪音大，默认关闭）",
    )
    args = parser.parse_args()

    current = current_version()
    print(f"当前版本：{current}\n")

    total = {"HIGH": 0, "MED": 0, "LOW": 0}
    files_with_issues = 0

    for path in _targets():
        rel = str(path.relative_to(ROOT)).replace("\\", "/")
        if args.only and args.only not in rel:
            continue
        problems = check_links(path) + check_ghosts(path) + check_stale(path)
        if args.versions and path.name != "CHANGELOG.md":
            problems += check_version(path, current)
        if not problems:
            continue
        files_with_issues += 1
        print(f"── {rel}")
        for lineno, level, msg in sorted(problems):
            total[level] += 1
            print(f"   [{level}] L{lineno} {msg}")
        print()

    print("=" * 60)
    print(f"有问题的文件：{files_with_issues} 个")
    print(f"HIGH {total['HIGH']} / MED {total['MED']} / LOW {total['LOW']}")
    if args.strict and total["HIGH"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
