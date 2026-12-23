# -*- coding: utf-8 -*-
"""把 `except ...: pass` 改成「至少留一行 debug 日志」。

为什么要有这个脚本（而不是靠人记得）：
`except: pass` 是日志体系的天敌 —— 失败被吞掉，日志里看不出任何异常。
v2.9.1「智联预热登录卡 5 分钟」的直接成因就是它：页面被关掉的异常被 `pass` 掉了，
循环只能空转到超时。全仓这类写法有 58 处（非测试代码），靠人工一处处找必然漏。

口径（与 docs/日志规范.md 一致）：
  - 降级为 `logger.debug(..., exc_info=True)`：关闭/清理/可选增强路径，
    不需要人盯，但排查时要能翻到；
  - **业务失败路径应手工改成 `warning`**：脚本无法判断语义，跑完请 review diff，
    把「失败会影响用户结果」的位置提级（脚本会在输出里标注文件名+行号供核对）。

用法：
    python -m scripts.fix_silent_except            # dry-run，只列清单
    python -m scripts.fix_silent_except --apply    # 真改
"""
import argparse
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"tests", "e2e", "scripts", "__pycache__", "browser_profiles", "output"}

_EXCEPT_RE = re.compile(r"^(\s*)except\b[^:]*:\s*(#.*)?$")
_PASS_RE = re.compile(r"^\s*pass\s*$")
_DEF_RE = re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)")
_HAS_LOGGER_RE = re.compile(r"^logger\s*=\s*(get_logger|logging\.getLogger)\(", re.M)


def _iter_files():
    for path in BACKEND.rglob("*.py"):
        parts = set(path.parts)
        if parts & SKIP_DIRS:
            continue
        if path.name.startswith("test_"):
            continue
        yield path


def _enclosing_func(lines, idx: int) -> str:
    indent = len(lines[idx]) - len(lines[idx].lstrip())
    for i in range(idx - 1, -1, -1):
        m = _DEF_RE.match(lines[i])
        if m and len(m.group(1)) < indent:
            return m.group(2)
    return "module"


def _ensure_logger(lines, module: str) -> list:
    text = "\n".join(lines)
    if _HAS_LOGGER_RE.search(text):
        return lines

    # 插到最后一个顶层 import/from 之后，保持 import 块整洁
    last_import = -1
    for i, line in enumerate(lines[:120]):
        if re.match(r"^(import|from)\s", line):
            last_import = i
    insert_at = last_import + 1 if last_import >= 0 else 0
    block = [
        "",
        "from core.logger import get_logger",
        "",
        f'logger = get_logger("{module}")',
    ]
    return lines[:insert_at] + block + lines[insert_at:]


def process(path: Path, apply: bool) -> list:
    lines = path.read_text(encoding="utf-8").splitlines()
    hits = []
    for i, line in enumerate(lines):
        m = _EXCEPT_RE.match(line)
        if not m:
            continue
        if i + 1 >= len(lines) or not _PASS_RE.match(lines[i + 1]):
            continue
        pass_indent = len(lines[i + 1]) - len(lines[i + 1].lstrip())
        func = _enclosing_func(lines, i)
        hits.append((i + 2, func, pass_indent))

    if not hits or not apply:
        return hits

    # 从后往前替换，行号不会错位
    for lineno, func, indent in reversed(hits):
        idx = lineno - 1
        lines[idx] = (
            " " * indent
            + f'logger.debug("{func} 处忽略异常", exc_info=True)'
        )

    lines = _ensure_logger(lines, path.stem)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description="把 except: pass 改为 debug 日志")
    parser.add_argument("--apply", action="store_true", help="真正写入（默认 dry-run）")
    args = parser.parse_args()

    total = 0
    for path in sorted(_iter_files()):
        hits = process(path, args.apply)
        if not hits:
            continue
        total += len(hits)
        rel = path.relative_to(BACKEND)
        for lineno, func, _ in hits:
            print(f"{'改' if args.apply else '待改'} {rel}:{lineno}  ({func})")

    print(f"\n共 {total} 处" + ("（已写入）" if args.apply else "（dry-run，加 --apply 才写）"))
    if not args.apply and total:
        print("提示：关闭/清理路径保持 debug；业务失败路径请手工提级为 warning。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
