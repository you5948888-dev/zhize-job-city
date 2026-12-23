# -*- coding: utf-8 -*-
"""文档口径守卫：项目名称、定位、版本号必须全仓一致。

为什么值得一条测试：
- 第 24 轮发现 gap-list 里三条记录与代码不符（账目缺陷）；
- 第 1 轮修过「main.py 写 1.1.0、实际 2.1.2」，到 v2.4.0 时又漂回 2.2.0 —— 同一类问题复发说明
  「靠人记得同步」不成立；
- 更名/重定位（v2.2.0「智择 ZhiZe · AI 求职与城市择居决策平台」）之后，14 份 docs 里有 6 份
  还在讲旧名字与旧定位（「实习岗位分析系统」），新读者读到的第一句话就是错的。

测试只断言「口径一致」，不锁死文档正文：
- 旧名称允许出现在「曾用名」这类显式说明里（历史不该被抹掉），但不能以系统自称的形式出现
- 版本号以 CHANGELOG 最新条目为唯一事实来源，main.py 与 PROGRESS.md 必须跟上
"""
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

CANONICAL_NAME = "智择 ZhiZe · AI 求职与城市择居决策平台"
# 只要文档自称系统，就必须落到这个定位上（四段决策链）
CANONICAL_POSITIONING = ("岗位洞察", "简历匹配", "智能问答", "城市择居")

# 已退役的名称：可以出现在「曾用名」说明里，但不能继续作为系统自称
RETIRED_NAMES = ("学生实习岗位采集与分析系统", "AI 岗位智能分析系统")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _latest_changelog_version() -> str:
    text = _read(REPO_ROOT / "CHANGELOG.md")
    hit = re.search(r"^##\s*\[(\d+\.\d+\.\d+)\]", text, re.M)
    assert hit, "CHANGELOG.md 里找不到 `## [x.y.z]` 形式的版本条目"
    return hit.group(1)


def _progress_version() -> str:
    text = _read(REPO_ROOT / "PROGRESS.md")
    hit = re.search(r"当前版本\s*v?(\d+\.\d+\.\d+)", text)
    assert hit, "PROGRESS.md 里找不到「当前版本 vX.Y.Z」"
    return hit.group(1)


def test_app_version_matches_changelog_and_progress():
    """main.py 的 version 必须等于 CHANGELOG 最新条目、也等于 PROGRESS 的当前版本。"""
    import main

    expected = _latest_changelog_version()
    assert main.app.version == expected, (
        f"main.py version={main.app.version} 与 CHANGELOG 最新 {expected} 不一致"
    )
    assert _progress_version() == expected, (
        f"PROGRESS.md 当前版本 {_progress_version()} 与 CHANGELOG 最新 {expected} 不一致"
    )


def test_readme_badge_matches_version():
    """README 顶部的 version badge 是最容易被看见的版本号，不能落后。"""
    text = _read(REPO_ROOT / "README.md")
    badge = re.search(r"badge/version-(\d+\.\d+\.\d+)-", text)
    assert badge, "README.md 缺少 version badge"
    assert badge.group(1) == _latest_changelog_version()


@pytest.mark.parametrize(
    "rel_path",
    ["README.md", "AGENTS.md", "PROGRESS.md", "DISCLAIMER.md"]
    + [f"docs/{p.name}" for p in sorted(DOCS_DIR.glob("*.md"))],
)
def test_every_doc_uses_canonical_name(rel_path: str):
    """每份文档都必须出现规范名称 —— 否则新读者拿到的第一手信息就是过期的。"""
    path = REPO_ROOT / rel_path
    assert path.exists(), f"{rel_path} 不存在"
    assert CANONICAL_NAME in _read(path), f"{rel_path} 未同步项目名称「{CANONICAL_NAME}」"


@pytest.mark.parametrize("rel_path", ["README.md", "PROGRESS.md"] + [
    f"docs/{p.name}" for p in sorted(DOCS_DIR.glob("*.md"))
])
def test_positioning_states_four_segments(rel_path: str):
    """定位必须写全四段决策链：只写「岗位采集」等于把项目说回 v1.x。"""
    text = _read(REPO_ROOT / rel_path)
    missing = [seg for seg in CANONICAL_POSITIONING if seg not in text]
    assert not missing, f"{rel_path} 定位缺少决策链环节：{missing}"


@pytest.mark.parametrize(
    "rel_path",
    ["README.md", "AGENTS.md", "PROGRESS.md"]
    + [f"docs/{p.name}" for p in sorted(DOCS_DIR.glob("*.md"))],
)
def test_retired_names_only_in_history_notes(rel_path: str):
    """退役名称只允许出现在带「曾用名」的说明行，不能继续当系统自称。"""
    for lineno, line in enumerate(_read(REPO_ROOT / rel_path).splitlines(), 1):
        for retired in RETIRED_NAMES:
            if retired in line:
                assert "曾用名" in line, (
                    f"{rel_path}:{lineno} 仍用退役名称「{retired}」自称，"
                    f"应改为「{CANONICAL_NAME}」（如确为历史说明，需在该行标注「曾用名」）"
                )


def test_removed_dead_crawler_rule_parser_not_reintroduced_without_wiring():
    """gap-list #54：可配置化爬虫规则从未实现（文档已声明），v1.0 留下的 `rule_parser.py`
    零引用却躺在仓库里 —— v2.13.3 裁定删除。

    守卫：文件不得回归；文件树不得再列出；真要可配置化规则必须同时有调用方，
    不能只放一个孤立类让文档/仓库/代码三方再次打架。
    """
    crawler_dir = REPO_ROOT / "backend" / "services" / "crawlers"
    assert not (crawler_dir / "rule_parser.py").exists(), (
        "零引用的 rule_parser.py 又回来了：要么接线并补测试，要么别放进仓库"
    )
    for rel in ("docs/文件索引与功能清单.md", "docs/新手学习指南.md"):
        for lineno, line in enumerate(_read(REPO_ROOT / rel).splitlines(), 1):
            assert "rule_parser" not in line, (
                f"{rel}:{lineno} 仍把已删除的 rule_parser 列为仓库文件"
            )
    handover = _read(REPO_ROOT / "docs" / "交接文档.md")
    for lineno, line in enumerate(handover.splitlines(), 1):
        if "rule_parser" in line:
            assert "删除" in line and "未实现" in line, (
                f"docs/交接文档.md:{lineno} 把 rule_parser 当成现有能力/模块描述了"
            )
