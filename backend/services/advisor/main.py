"""城市择居决策研究助手 —— 命令行入口。

用法：
    uv run main.py "做后端开发,去杭州还是郑州"
    uv run main.py "做后端开发,去杭州还是郑州" --review
    uv run main.py "你好"
"""
import argparse
import logging
import sys

# Windows 控制台默认 GBK，先切 UTF-8，否则中文乱码
if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

from services.advisor.config import get_env, load_env  # noqa: E402
from services.advisor.graph.builder import graph  # noqa: E402

logging.basicConfig(
    level=get_env("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("city-choice")


def _new_state(question: str) -> dict:
    return {
        "question": question,
        "intent": "",
        "chat_reply": "",
        "job": "",
        "city_a": "",
        "city_b": "",
        "plan": [],
        "current_step": -1,
        "jobs": [],
        "costs": [],
        "incomes": [],
        "citations": [],
        "final_report": "",
        "report_path": "",
        "logs": [],
    }


def main() -> None:
    load_env()

    parser = argparse.ArgumentParser(description="城市择居决策研究助手")
    parser.add_argument("question", nargs="+", help='决策问题，如："做后端开发,去杭州还是郑州"')
    parser.add_argument("--review", action="store_true", help="规划完成后暂停，等待 [ACCEPT] / [EDIT]")
    args = parser.parse_args()
    question = " ".join(args.question)

    logger.info(f"搜索引擎 = {get_env('SEARCH_APIS') or get_env('SEARCH_API', 'duckduckgo')}")
    logger.info(f"人工审核 = {'开启' if args.review else '关闭'}")
    logger.info(f"研究问题：{question}")

    config = {
        "recursion_limit": int(get_env("RECURSION_LIMIT", "50")),
        "configurable": {"review": args.review},
    }

    final = None
    try:
        for event in graph.stream(_new_state(question), config=config, stream_mode="values"):
            final = event
    except KeyboardInterrupt:
        print("\n已中断")
        return
    except Exception as e:  # 兜底：任何未预期的异常都不该变成 traceback 糊一脸
        logger.error(f"主流程异常终止：{e!r}")
        print(f"\n运行失败：{e}")
        return

    if not final:
        print("未产生任何输出")
        return

    if final.get("intent") == "chat":
        return  # chat_node 已打印回复

    print("\n" + "=" * 60)
    print("研究计划执行情况")
    print("=" * 60)
    for s in final.get("plan") or []:
        mark = "✓" if s.status == "done" else " "
        tag = "搜索" if s.step_type == "search" else "计算"
        extra = f"（质量分 {s.score}，重做 {s.retry} 次）" if s.step_type == "search" else ""
        print(f"  [{mark}] {s.index}. ({tag}) {s.title} {extra}")

    print("\n" + "=" * 60)
    print("研究报告")
    print("=" * 60 + "\n")
    print(final.get("final_report", "（报告生成失败）"))

    path = final.get("report_path")
    if path:
        print(f"\n报告已保存至：{path}")


if __name__ == "__main__":
    main()
