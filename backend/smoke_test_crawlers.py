# -*- coding: utf-8 -*-
"""
爬虫 Smoke Test 脚本 - 端到端验证每个爬虫能否跑通
首轮验证：51job（已迁移到 PlaywrightCrawler 基类）
也可跑全部 6 个平台做基线对比。

用法（在 backend/ 目录下执行）:
    python smoke_test_crawlers.py                  # 默认只测 51job (target_count=5)
    python smoke_test_crawlers.py --all           # 测全部 6 个平台
    python smoke_test_crawlers.py --platforms 51job
    python smoke_test_crawlers.py --target 10      # 调整目标数量
    python smoke_test_crawlers.py --headless       # 无头模式（首次登录需保持可见，不要加此参数）

说明:
    - headless 默认 False，方便首次手动登录
    - 首次跑某平台时浏览器会弹出，如需登录请在浏览器手动登录后回终端按回车
    - 每个平台用 1 个关键词 + 1 个城市，target_count=5，快速验证流程是否通
    - 跑完会输出汇总表，把终端完整日志贴回给 AI 分析
"""
import sys
import os
import time
import argparse
import traceback
from pathlib import Path

# 确保从 backend/ 目录运行时能导入 services
sys.path.insert(0, str(Path(__file__).resolve().parent))

# 平台 -> 采集函数的导入路径（懒加载，避免某个平台依赖缺失时全部崩）
PLATFORM_REGISTRY = {
    "51job":       ("services.crawlers.qiancheng_crawler", "crawl_51job", "前程无忧"),
    "boss":        ("services.crawlers.boss_crawler",       "crawl_boss",  "BOSS直聘"),
    "zhilian":     ("services.crawlers.zhilian_crawler",   "crawl_zhilian", "智联"),
    "nowcoder":    ("services.crawlers.nowcoder_crawler",  "crawl_nowcoder", "牛客"),
    "shixiseng":   ("services.crawlers.shixiseng_crawler", "crawl_shixiseng", "实习僧"),
    "liepin":      ("services.crawlers.liepin_crawler",     "crawl_liepin", "猎聘"),
}

# 首轮验证范围：已迁移到基类的 1 个平台
DEFAULT_PLATFORMS = ["51job"]

# 测试用关键词 + 城市（保持小，快速验证）
TEST_KEYWORDS = ["AI工程师"]
TEST_CITIES = ["北京"]


def import_crawler(module_path: str, func_name: str):
    """动态导入爬虫函数，失败时返回 None"""
    try:
        mod = __import__(module_path, fromlist=[func_name])
        return getattr(mod, func_name)
    except Exception as e:
        print(f"  ❌ 导入失败 {module_path}.{func_name}: {e}")
        traceback.print_exc()
        return None


def run_one_platform(key: str, target_count: int, headless: bool, login_only: bool = False) -> dict:
    """跑单个平台，返回结果 dict"""
    module_path, func_name, label = PLATFORM_REGISTRY[key]
    mode = "仅登录" if login_only else f"采集 target={target_count}"
    print("\n" + "#" * 70)
    print(f"# [{key}] {label}  ({mode}, headless={headless})")
    print("#" * 70)

    crawler_fn = import_crawler(module_path, func_name)
    if crawler_fn is None:
        return {"platform": key, "label": label, "ok": False, "rows": 0,
                "duration": 0, "error": "导入失败", "sample": None}

    start = time.time()
    try:
        # 51job 支持 headless 参数；其他平台旧签名无 headless（保持兼容）
        try:
            rows = crawler_fn(
                keywords=TEST_KEYWORDS,
                cities=TEST_CITIES,
                target_count=target_count,
                cancel_event=None,
                task_id=999,  # 测试用 task_id
                headless=headless,
                login_only=login_only,
            )
        except TypeError:
            # 旧签名不支持 headless/login_only，退回原签名
            rows = crawler_fn(
                keywords=TEST_KEYWORDS,
                cities=TEST_CITIES,
                target_count=target_count,
                cancel_event=None,
                task_id=999,
            )

        duration = round(time.time() - start, 1)
        rows = rows or []
        sample = rows[0] if rows else None
        ok = len(rows) > 0 if not login_only else True
        if login_only:
            print(f"\n  ✅ [{key}] 登录会话已保存到 profile 目录, 耗时 {duration}s")
        else:
            print(f"\n  ✅ [{key}] 完成: {len(rows)} 条, 耗时 {duration}s")
            if sample:
                print(f"  样本: {sample.get('job_title', '')} | {sample.get('company', '')} | {sample.get('salary', '')}")
        return {"platform": key, "label": label, "ok": ok, "rows": len(rows),
                "duration": duration, "error": None, "sample": sample}

    except Exception as e:
        duration = round(time.time() - start, 1)
        print(f"\n  ❌ [{key}] 异常: {e}")
        traceback.print_exc()
        return {"platform": key, "label": label, "ok": False, "rows": 0,
                "duration": duration, "error": str(e), "sample": None}


def print_summary(results: list):
    """打印汇总表"""
    print("\n\n" + "=" * 70)
    print("Smoke Test 汇总")
    print("=" * 70)
    print(f"{'平台':<10}{'状态':<8}{'条数':<8}{'耗时':<10}{'说明'}")
    print("-" * 70)
    for r in results:
        status = "✅ 通过" if r["ok"] else "❌ 失败"
        err = r["error"] or ("采集 0 条" if not r["ok"] else "")
        print(f"{r['label']:<10}{status:<8}{r['rows']:<8}{r['duration']}s{'':<4}{err}")
    print("=" * 70)
    ok_count = sum(1 for r in results if r["ok"])
    print(f"通过: {ok_count}/{len(results)}")

    # 失败的提示下一步
    failed = [r for r in results if not r["ok"]]
    if failed:
        print("\n失败平台诊断建议:")
        for r in failed:
            print(f"  - {r['label']}: {r['error'] or '采集到 0 条，可能未登录/被反爬/API 结构变更'}")
    else:
        print("\n🎉 全部通过！可进入下一阶段（迁移 4 个 DOM 型爬虫）")


def main():
    parser = argparse.ArgumentParser(description="爬虫 Smoke Test")
    parser.add_argument("--all", action="store_true", help="测全部 6 个平台")
    parser.add_argument("--platforms", type=str, default="", help="逗号分隔的平台名，如 51job")
    parser.add_argument("--target", type=int, default=5, help="目标数量，默认 5")
    parser.add_argument("--headless", action="store_true", help="无头模式（首次登录不要用）")
    parser.add_argument("--login-only", action="store_true",
                        help="仅打开浏览器做登录，不采集。登录后关闭浏览器即保存登录态")
    args = parser.parse_args()

    if args.all:
        keys = list(PLATFORM_REGISTRY.keys())
    elif args.platforms:
        keys = [k.strip() for k in args.platforms.split(",") if k.strip()]
        invalid = [k for k in keys if k not in PLATFORM_REGISTRY]
        if invalid:
            print(f"未知平台: {invalid}，可选: {list(PLATFORM_REGISTRY.keys())}")
            return
    else:
        keys = DEFAULT_PLATFORMS

    mode = "仅登录" if args.login_only else "采集"
    print("=" * 70)
    print(f"即将{mode}: {keys}")
    if not args.login_only:
        print(f"关键词: {TEST_KEYWORDS}  城市: {TEST_CITIES}  target={args.target}  headless={args.headless}")
    print("⚠️  浏览器会弹出，登录后关闭浏览器窗口即保存登录态")
    print("=" * 70)
    try:
        input("\n>>> 按回车开始（Ctrl+C 取消）...")
    except (KeyboardInterrupt, EOFError):
        print("已取消")
        return

    results = []
    for key in keys:
        try:
            r = run_one_platform(key, args.target, args.headless, login_only=args.login_only)
            results.append(r)
        except KeyboardInterrupt:
            print(f"\n⚠️  用户中断，跳过剩余平台")
            break

    print_summary(results)


if __name__ == "__main__":
    main()

