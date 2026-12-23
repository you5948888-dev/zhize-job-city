"""搜索工具：DeepSeek Search / Bocha / DuckDuckGo / Tavily，none 用于断网演练。

对外只有两个函数：
- web_search(query, max_results) -> list[{title, url, content}]
- format_search_results(results) -> str   # 带 [n] 编号，供 LLM 回引，杜绝编造链接

**DeepSeek 现在确实是搜索源**：`POST /v1/tools/search` 与 chat 共用一把 key、同一个
base，5 元/1000 次**成功**请求（无结果不计费），Search QPS 100。
返回里除了 title/url，还带 `summary`（600~800 字，本来就是给模型读的）、
`authority`（0~4，-1 未知）、`rerank_score`（0~3）、`site_name`、`date` ——
后四个是**免费的可信度信号**，目前只随结果带出、尚未被引用体系消费。

历史教训：这份文档是后上线的，早前按「DeepSeek 只有 chat/models/balance」下过结论，
并据此接了 Bocha。改成默认走 DeepSeek，Bocha 保留为可选 failover。
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from services.advisor.config import env_int, get_env

logger = logging.getLogger(__name__)

MAX_CONTENT = env_int("SEARCH_MAX_CONTENT_LEN", 800)

_AVAIL: dict[str, bool] = {}


def _engines() -> list[str]:
    """搜索源列表，按优先级排列。`SEARCH_APIS=tavily,duckduckgo` 覆盖旧变量。"""
    raw = get_env("SEARCH_APIS") or get_env("SEARCH_API", "duckduckgo")
    out: list[str] = []
    for e in raw.split(","):
        e = e.strip().lower()
        if e == "ddg":
            e = "duckduckgo"
        if e and e not in out:
            out.append(e)
    return out


def _available(engine: str) -> bool:
    """可用性判定：没 Key 的付费源、没装包的依赖，直接跳过且**不消耗预算**。"""
    if engine in _AVAIL:
        return _AVAIL[engine]
    if engine in ("none", "off", ""):
        ok = False
    elif engine == "deepseek":
        ok = bool(get_env("DEEPSEEK_API_KEY"))
        if not ok:
            logger.warning("[search] SEARCH_APIS 含 deepseek 但未配 DEEPSEEK_API_KEY，跳过")
    elif engine == "bocha":
        ok = bool(get_env("BOCHA_API_KEY"))
        if not ok:
            logger.warning("[search] SEARCH_APIS 含 bocha 但未配 BOCHA_API_KEY，跳过")
    elif engine == "tavily":
        ok = bool(get_env("TAVILY_API_KEY"))
        if not ok:
            logger.warning("[search] SEARCH_APIS 含 tavily 但未配 TAVILY_API_KEY，跳过")
    elif engine == "duckduckgo":
        try:
            try:
                import ddgs  # noqa: F401
            except ImportError:
                import duckduckgo_search  # noqa: F401
            ok = True
        except ImportError:
            logger.warning("[search] 未安装 ddgs / duckduckgo_search，跳过该源")
            ok = False
    else:
        logger.warning(
            f"[search] 未知搜索源 {engine}（可选 deepseek / bocha / tavily / duckduckgo / none）"
        )
        ok = False
    _AVAIL[engine] = ok
    return ok


def _multi_source() -> bool:
    """是否合并多个源。默认关闭（failover 已能抗限流，合并更费配额）。"""
    return get_env("SEARCH_MULTI_SOURCE", "false").lower() in ("1", "true", "yes", "on")


def _clip(text: str) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text[:MAX_CONTENT]


# ============ 引擎实现：失败一律 [] ============

def _ddgs_search(query: str, max_results: int) -> list[dict]:
    try:
        try:
            from ddgs import DDGS
        except ImportError:  # 老版本包名
            from duckduckgo_search import DDGS

        with DDGS() as d:
            items = list(d.text(query, max_results=max_results))
        logger.info(f"[search] DuckDuckGo 命中 {len(items)} 条: {query}")
        return [
            {
                "title": it.get("title") or "",
                "url": it.get("href") or it.get("url") or "",
                "content": _clip(it.get("body") or it.get("content") or ""),
            }
            for it in items
        ]
    except Exception as e:
        logger.warning(f"[search] DuckDuckGo 失败（降级）: {e}")
        return []


def _deepseek_base() -> str:
    """从 `DEEPSEEK_BASE_URL` 推导 tools 的 base。

    主项目存的是**完整 chat 端点**（`.../chat/completions`），而 tools 接口是
    `.../v1/tools/search` —— 直接拼接会得到 `.../chat/completions/tools/search`。
    """
    url = get_env("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1/chat/completions")
    url = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if url.endswith(suffix):
            return url[: -len(suffix)]
    return url or "https://api.deepseek.com/v1"


def _parse_deepseek(data: dict, max_results: int) -> list[dict]:
    """DeepSeek Search 响应 → 统一结构（纯函数，便于单测）。

    `{results:[{title,url,snippet,summary,content,site_name,date,authority,rerank_score}]}`

    内容取 `content → summary → snippet`：`summary` 是 600~800 字的「给模型读」摘要，
    而 `snippet` 只有 100~200 字且常被截成半句 —— 成本调研要靠它抽数字，
    片段越短越容易抽出「押一付三总价」这类错值。
    """
    if not isinstance(data, dict):
        return []
    results = data.get("results") or []
    out: list[dict] = []
    for it in results:
        if not isinstance(it, dict):
            continue
        url = (it.get("url") or "").strip()
        if not url:
            continue
        out.append({
            "title": (it.get("title") or "").strip(),
            "url": url,
            "content": _clip(it.get("content") or it.get("summary") or it.get("snippet") or ""),
            # 以下四项暂未被引用体系消费，随结果带出即可：
            # authority 0~4（-1 未知）、rerank_score 0~3、站点名、发布时间
            "authority": it.get("authority"),
            "rerank_score": it.get("rerank_score"),
            "site_name": it.get("site_name"),
            "date": it.get("date"),
        })
        if len(out) >= max_results:
            break
    return out


def _deepseek_search(query: str, max_results: int) -> list[dict]:
    """DeepSeek 官方搜索（`POST /v1/tools/search`），与 chat 共用同一把 key。"""
    api_key = get_env("DEEPSEEK_API_KEY")
    if not api_key:
        logger.warning("[search] 选了 DeepSeek Search 但未配 DEEPSEEK_API_KEY，跳过并降级")
        return []
    try:
        import httpx

        url = get_env("DEEPSEEK_SEARCH_URL") or _deepseek_base() + "/tools/search"
        payload = {
            "query": query,
            "count": max(1, min(max_results, 50)),
            # 正文动辄上万字，而 _clip 只留 800 字符；summary 本就是为模型准备的，
            # 默认不开正文。要做「正文精确回验」时再打开并把 SEARCH_MAX_CONTENT_LEN 调大。
            "need_content": get_env("DEEPSEEK_SEARCH_NEED_CONTENT", "false").lower()
            in ("1", "true", "yes", "on"),
        }
        with httpx.Client(timeout=float(get_env("DEEPSEEK_SEARCH_TIMEOUT", "25"))) as client:
            resp = client.post(url, json=payload,
                               headers={"Authorization": f"Bearer {api_key}"})
        if resp.status_code != 200:
            # 402 = 余额不足（与 key 无效的 401 要区分开），429 = QPS 超限（Search 100/s）
            logger.warning(f"[search] DeepSeek HTTP {resp.status_code}: {resp.text[:200]}")
            return []
        items = _parse_deepseek(resp.json(), max_results)
        logger.info(f"[search] DeepSeek 命中 {len(items)} 条: {query}")
        return items
    except Exception as e:
        logger.warning(f"[search] DeepSeek 失败（降级）: {e}")
        return []


def _parse_bocha(data: dict, max_results: int) -> list[dict]:
    """Bocha 响应 → 统一结构（纯函数，便于单测各种残缺形状）。

    结构：`{code:200, data:{webPages:{value:[{name,url,snippet,summary,...}]}}}`
    `summary` 是服务端生成的摘要，比 `snippet` 完整（snippet 常被截成半句话），优先用它。
    没有 url 的条目直接丢：引用体系靠 url 回填编号，空 url 无法溯源。
    """
    if not isinstance(data, dict):
        return []
    pages = ((data.get("data") or {}).get("webPages") or {}).get("value") or []
    out: list[dict] = []
    for it in pages:
        if not isinstance(it, dict):
            continue
        url = (it.get("url") or "").strip()
        if not url:
            continue
        out.append({
            "title": (it.get("name") or "").strip(),
            "url": url,
            "content": _clip(it.get("summary") or it.get("snippet") or ""),
        })
        if len(out) >= max_results:
            break
    return out


def _bocha_search(query: str, max_results: int) -> list[dict]:
    """Bocha 博查 Web Search（中文索引，替代 Tavily）。

    它是**外部搜索服务**，不是 DeepSeek —— DeepSeek 官方 API 没有搜索端点，
    LLM 仍然只负责「读结果 + 回引编号」。
    """
    api_key = get_env("BOCHA_API_KEY")
    if not api_key:
        logger.warning("[search] 选了 Bocha 但未配 BOCHA_API_KEY（写到 .env 里），跳过并降级")
        return []
    try:
        import httpx

        payload = {
            "query": query,
            "count": max(1, min(max_results, 20)),
            "summary": True,
            # noLimit：成本/租房要的是「当前行情」，卡时效会把最新帖子滤掉
            "freshness": get_env("BOCHA_FRESHNESS", "noLimit"),
        }
        with httpx.Client(timeout=float(get_env("BOCHA_TIMEOUT", "20"))) as client:
            resp = client.post(
                get_env("BOCHA_URL", "https://api.bochaai.com/v1/web-search"),
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
            )
        if resp.status_code != 200:
            # 403 常见于「key 有效但没额度」，必须把服务端 message 记下来，
            # 否则现场只看到「命中 0 条」，会误判成「这个城市没有数据」
            logger.warning(f"[search] Bocha HTTP {resp.status_code}: {resp.text[:200]}")
            return []
        items = _parse_bocha(resp.json(), max_results)
        logger.info(f"[search] Bocha 命中 {len(items)} 条: {query}")
        return items
    except Exception as e:
        logger.warning(f"[search] Bocha 失败（降级）: {e}")
        return []


def _tavily_search(query: str, max_results: int) -> list[dict]:
    api_key = get_env("TAVILY_API_KEY")
    if not api_key:
        logger.warning("[search] 选了 Tavily 但未配 TAVILY_API_KEY（写到 .env 里），跳过并降级")
        return []
    try:
        from tavily import TavilyClient

        items = TavilyClient(api_key).search(query, max_results=max_results).get("results", [])
        logger.info(f"[search] Tavily 命中 {len(items)} 条: {query}")
        return [
            {
                "title": it.get("title") or "",
                "url": it.get("url") or "",
                "content": _clip(it.get("content") or ""),
            }
            for it in items
        ]
    except Exception as e:
        logger.warning(f"[search] Tavily 失败（降级）: {e}")
        return []


# ============ 对外接口 ============

def web_search(query: str, max_results: int = 5) -> list[dict]:
    """执行搜索，返回统一结构的结果列表（每条带 `engine`）。任何失败都返回 []。

    信源策略：
    - 默认 **failover**：按 `SEARCH_APIS` 顺序尝试，拿到结果就停
    - `SEARCH_MULTI_SOURCE=true` 时**合并**所有可用源（召回更全，但吃配额）

    单源的致命问题不是慢，而是「一个源限流 → 整条链路降级成估值」，
    报告看起来照常出，数字全变成猜的。
    """
    from services.advisor.budget import charge

    engines = [e for e in _engines() if _available(e)]
    if not engines:
        logger.info("[search] 无可用搜索源（未配 Key / 未装依赖 / 显式关闭）")
        return []

    multi = _multi_source()
    rows: list[dict] = []
    for engine in engines:
        # 记账放在真正发起请求前：没 Key 的源不该扣预算，发起后失败则该扣
        if not charge("search"):
            logger.warning("[search] 搜索调用已达预算上限，停止继续搜索")
            break
        if engine == "deepseek":
            part = _deepseek_search(query, max_results)
        elif engine == "bocha":
            part = _bocha_search(query, max_results)
        elif engine == "tavily":
            part = _tavily_search(query, max_results)
        else:
            part = _ddgs_search(query, max_results)
        for r in part:
            r["engine"] = engine
        rows.extend(part)
        if part and not multi:
            break          # failover：拿到就不再打后续源

    seen: set[str] = set()
    out: list[dict] = []
    for r in rows:
        url = r.get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(r)
    if out:
        used = sorted({r.get("engine") for r in out})
        logger.info(f"[search] {len(out)} 条（源：{'、'.join(used)}）: {query}")
    return out


def _parallel_queries() -> bool:
    """
    同一城市的多条 query 是否并发（默认关）。

    默认串行是踩过坑的结论：多条 query 共享去重集合，且 DuckDuckGo 对突发批量
    请求容易限流。要走 Tavily 这类有明确配额的付费源时，再打开：
        SEARCH_PARALLEL_QUERIES=true
        SEARCH_QUERY_WORKERS=3
    """
    return get_env("SEARCH_PARALLEL_QUERIES", "false").lower() in ("1", "true", "yes", "on")


def _query_workers() -> int:
    """并发度解析：env 写错（空串/带注释/小数）回落 3，不能让整轮研究直接抛 ValueError。"""
    raw = get_env("SEARCH_QUERY_WORKERS", "3")
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        logger.warning(f"[search] SEARCH_QUERY_WORKERS={raw!r} 不是整数，回落 3")
        return 3


def multi_search(queries: list[str], max_results: int = 5) -> list[dict]:
    """多 query 搜索合并去重（提升凑够条数的概率）。"""
    queries = [q for q in (queries or []) if q]
    if not queries:
        return []

    started = time.monotonic()
    parallel = _parallel_queries()
    if parallel:
        workers = min(_query_workers(), len(queries))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="advisor-search") as pool:
            batches = list(pool.map(lambda q: web_search(q, max_results), queries))
    else:
        batches = []
        for q in queries:
            t0 = time.monotonic()
            batches.append(web_search(q, max_results))
            logger.info(f"[search] 单条 query {time.monotonic() - t0:.1f}s: {q}")

    seen, out = set(), []
    for rows in batches:
        for r in rows:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            out.append(r)

    # 搜索是除 LLM 外最大的耗时项，必须留痕，否则「慢在搜索还是慢在模型」永远说不清
    logger.info(
        f"[search] {len(queries)} 条 query 共 {time.monotonic() - started:.1f}s，"
        f"去重后 {len(out)} 条（{'并行' if parallel else '串行'}）"
    )
    return out


def format_search_results(results: list[dict]) -> str:
    """编号化搜索结果。LLM 抽取时必须回引 [n]，链接由代码按编号回填 —— 从源头杜绝编造 URL。"""
    if not results:
        return "（无检索结果）"
    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"[{i}] {r.get('title') or '(无标题)'}\n链接: {r.get('url')}\n摘要: {r.get('content')}")
    return "\n\n".join(lines)


def url_by_index(results: list[dict], idx) -> str:
    """按 LLM 回引的编号取真实 URL（越界返回空串）。"""
    try:
        i = int(idx)
    except (TypeError, ValueError):
        return ""
    return results[i - 1]["url"] if 1 <= i <= len(results) else ""
