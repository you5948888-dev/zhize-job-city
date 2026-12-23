"""两城采集的并发工具。

为什么只并行「城市」这一维：
- 城市之间完全独立（各自搜索、各自调 LLM），是最干净的并行切分；
- 同一城市内的多个 query 必须串行 —— 它们共享去重集合，且 DuckDuckGo 对突发批量请求更容易限流。

并发度固定为 2：研究场景只有两城，且搜索源与内网 LLM 都扛不住更高并发。
任一城市异常只影响它自己（返回 None），另一个城市的数据照常产出。
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from services.advisor.config import get_env

logger = logging.getLogger(__name__)


def parallel_enabled() -> bool:
    """并行开关（默认开）。搜索源被限流或内网 LLM 不稳时，置 false 退回串行。"""
    return get_env("ADVISOR_PARALLEL_CITIES", "true").lower() in ("1", "true", "yes", "on")


def map_cities(fn, items: list, label: str = "", budget=None) -> list:
    """
    对每个「城市任务单元」执行 fn(unit)。

    单元可以是城市名字符串，也可以是带 `.city` 属性的对象（如 CityCost）。
    `budget` 会绑定到每个子线程：ThreadPoolExecutor **不继承**线程本地作用域，
    不显式传下去，子线程里的搜索 / 抓取 / LLM 调用就都不记账。

    Returns:
        与 items 同序的结果列表；某个单元失败时该位置为 None，调用方需过滤。
    """
    items = list(items or [])
    if not items:
        return []

    if len(items) == 1 or not parallel_enabled():
        return [_safe(fn, it, label, i, budget) for i, it in enumerate(items)]

    results: list = [None] * len(items)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="advisor-city") as pool:
        futures = {pool.submit(_safe, fn, it, label, i, budget): i for i, it in enumerate(items)}
        for fut in as_completed(futures):
            results[futures[fut]] = fut.result()
    return results


def _safe(fn, unit, label: str, idx: int, budget=None):
    """单个单元执行的隔离层：捕获一切异常，避免一个城市拖垮整轮研究。"""
    from services.advisor.budget import bind

    if budget is not None:
        bind(budget)
    try:
        return fn(unit)
    except Exception as e:  # noqa: BLE001
        name = getattr(unit, "city", unit)
        logger.warning(f"[parallel] {label}#{idx}({name}) 采集异常（该单元降级为空）: {e}")
        return None
