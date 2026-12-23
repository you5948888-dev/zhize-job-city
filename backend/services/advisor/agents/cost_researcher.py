"""CostResearcher（步骤 2 / 3）：采集两城的居住成本与日常消费。

一个 agent 服务两个步骤，靠 step.target 切换语义：
- target="rent"   → 单间/一居室月租金
- target="living" → 日常月消费（餐饮+交通+水电网+杂项）

与 JobResearcher 共用同一套「代码搜索 + LLM 抽取 + source_index 回填链接」模式。
"""
import logging

# 合理区间按**城市等级**取（city_tiers），本文件不再持有全局区间：
# 全局区间（800~20000）宽到能让「郑州租金 12240」过关，是失真结论的源头。
from services.advisor.data.city_tiers import prior_range, prior_value, sanity
from services.advisor.data.cities import normalize
from services.advisor.graph.state import CityCost, merge_costs
from services.advisor.llm import chat_json, get_llm_by_type
from services.advisor.budget import current as current_budget
from services.advisor.provenance import Whitelist, assign_level, domain_of, pair_in_source
from services.advisor.tools.concurrency import map_cities
from services.advisor.tools.linkcheck import check_urls
from services.advisor.tools.search import format_search_results, multi_search, url_by_index

logger = logging.getLogger(__name__)

FIELD_META = {
    "rent": {
        "label": "单间月租金",
        "queries": [
            "{city} 单间出租 月租金 多少钱",
            "{city} 租房均价 一居室 每月",
            "{city} 平均租金 整租 单间 价格",
        ],
        "scope": "合租单间或一居室整租的月租金；不要取床位、城中村、押一付三总价",
    },
    "living": {
        "label": "日常月消费",
        "queries": [
            "{city} 一个人 每月 生活开销 多少钱",
            "{city} 人均 每月 消费支出 生活成本",
            "{city} 月均消费 房租以外 生活费",
        ],
        "scope": "不含房租的日常开销（餐饮、交通、水电网、日用品）",
    },
}

EXTRACT_SYSTEM = """你是生活成本数据抽取助手。给定一组编号的搜索结果，抽取指定城市的数值。

严格输出 JSON（不要代码块、不要解释）：
{ "values": [ {"value": 2500, "source_index": 1, "note": "数据口径"}, {"value": 2600, "source_index": 3, "note": "…"} ] }

规则：
- 输出 **1~3 个候选值**，必须来自**不同编号**的结果（便于交叉验证，取中位数定稿）。
- value 是**整数**，单位：元/月；给的是区间就取中位，"年"要折算成"月"。
- 只取与指定口径一致的数值，口径不符的（如床位价、总价、含房租的消费）不要填。
- source_index 必须取自给定的搜索结果编号，**严禁自己编 URL 或编号**。
- 一条都找不到时输出 {"values": []}。
"""


def ensure_costs(costs: list[CityCost], city_a: str, city_b: str) -> list[CityCost]:
    """保证两城各有一个 CityCost 对象（幂等，重做时不丢已有字段）。

    先过 `merge_costs` 做规范名归并与字段级合并：`model_construct` / 反序列化
    可能绕过 validator 留下「杭州市」这类非规范城市名，直接以原始 `c.city`
    建索引会匹配不到「杭州」而被换成空对象（已采租金/消费静默丢失）。
    """
    exist = {c.city: c for c in merge_costs([], costs or [])}
    return [exist.get(normalize(c)) or CityCost(city=c) for c in (city_a, city_b)]


def _extract_value(field: str, city: str, results: list[dict]) -> tuple[int, str, int, tuple[int, int] | None]:
    """
    从检索材料中抽取真实数值：多候选 + 取中位数，避免被个别极端页面带偏（如 550 元的床位价）。

    合法区间按**城市等级**判定，而不是全局区间：
    全局区间（800~20000）宽到可以让"郑州租金 12240"这种荒谬值过关，
    最终把可支配收入算成负数、报告结论完全失真。

    判定走 `city_tiers.sanity()`，不再在这里手写 `low <= value <= high`：
    同一件事写两遍，早晚会一处改了一处没改（阈值只写一处的纪律）。

    返回值第三个是**参与中位数的来源条数**，第四个是候选区间（供回验）：
    这是可信度最直接的刻度——同样显示 2500 元，"3 个来源取中位"和"某篇帖子说 2500"
    完全是两回事，报告里必须能区分。
    """
    meta = FIELD_META[field]
    low, high = prior_range(city, field)
    context = format_search_results(results) if results else "（无检索材料）"
    data = chat_json(
        get_llm_by_type("basic"),
        EXTRACT_SYSTEM,
        f"城市：{city}\n项目：{meta['label']}\n口径：{meta['scope']}\n"
        f"合理区间：{low}~{high} 元/月\n\n搜索结果：\n{context}",
        default={},
        tag=f"{field}[{city}]",
    )

    rows = (data or {}).get("values") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        rows = [data] if isinstance(data, dict) and "value" in data else []  # 兼容旧格式

    cands: list[tuple[int, str]] = []
    seen_urls: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            value = int(float(row.get("value", 0)))
        except (TypeError, ValueError, OverflowError):
            logger.warning(
                f"[cost] {city} {meta['label']} 候选 value={row.get('value')!r} 不是有效有限数值，丢弃"
            )
            continue
        if not sanity(value, city, field):
            logger.warning(
                f"[cost] {city} {meta['label']} 候选值 {value} 不在该城市区间 {low}~{high}，丢弃"
            )
            continue
        # 有检索材料时必须有可解析的来源编号：越界/缺失的编号不能拿 results[0] 顶替，
        # 否则会把一个来源里根本没有的数字挂到首条结果的链接上（伪溯源）。
        url = url_by_index(results, row.get("source_index"))
        if results and not url:
            logger.warning(
                f"[cost] {city} {meta['label']} 候选 source_index={row.get('source_index')!r} "
                "无效，丢弃（无法溯源）"
            )
            continue
        # 同一链接重复回引只能算 1 个来源；否则一个页面报三个数就能把「孤证」刷成「3 源交叉」
        if url and url in seen_urls:
            logger.warning(
                f"[cost] {city} {meta['label']} 候选来源 {url} 重复，丢弃（不足为多源交叉）"
            )
            continue
        if url:
            seen_urls.add(url)
        cands.append((value, url))

    if not cands:
        return 0, "", 0, None

    if len(cands) > 1:
        logger.info(f"[cost] {city} {meta['label']} 候选值：{[c[0] for c in cands]}，取中位数")
        spread = max(c[0] for c in cands) / max(1, min(c[0] for c in cands))
        if spread >= 2:
            # 分歧过大时中位数本身也不可靠，留痕以便事后判断该不该重采
            logger.warning(f"[cost] {city} {meta['label']} 候选离散度 {spread:.1f}x，分歧较大")

    values = sorted(c[0] for c in cands)
    n = len(values)
    median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) // 2
    median = median // 10 * 10
    url = min(cands, key=lambda c: abs(c[0] - median))[1]
    # 一并返回候选区间：回验时「摘要里写着 1800-2200」比「摘要里正好有 2000」更常见，
    # 中位数本身就是从区间派生的，用区间回验才符合事实
    return median, url, len(cands), (values[0], values[-1])


def _store_result(field: str, cost: CityCost, meta: dict, *, value: int, url: str,
                  samples: int, estimated: bool, note: str,
                  level: int = 0, link_ok: bool | None = None) -> tuple[CityCost, dict]:
    """统一写回字段、渲染引用标题与说明行：真实路径与兜底路径共用一份口径。"""
    # link_ok 必须一起写回：estimated 只说「数字是不是猜的」，说不了「引用能不能打开」。
    # 只留在 citation 里，下游计分就看不见「链接已判死」，仍按多源交叉给满分。
    if field == "rent":
        cost.rent, cost.rent_estimated, cost.rent_url, cost.rent_samples = \
            value, estimated, url, samples
        cost.rent_link_ok = link_ok
    else:
        cost.living, cost.living_estimated, cost.living_url, cost.living_samples = \
            value, estimated, url, samples
        cost.living_link_ok = link_ok

    # 引用标题里写明数据强度：报告读者要能一眼看出「3 源交叉」还是「孤证」
    if estimated:
        strength = f"估值，{note}"
    elif samples > 1:
        strength = f"{samples} 个来源取中位"
    else:
        strength = "单一来源"
    if link_ok is False:
        # 数字有依据、但点开无法复核：标题必须如实写，否则读者以为引用是活的
        strength += "，来源链接已失效"
    logger.info(f"[cost] {cost.city} {meta['label']} = {value}（{strength}）")

    # 估值也留一条说明行（url 为空）：读者需要知道「这个数字没有来源」，
    # 但它不是引用 —— G2 只对 url 为空的之外的条目计数
    cite = {"title": f"{cost.city} {meta['label']}（{strength}）", "url": url,
            "verify_level": int(level), "link_ok": link_ok}
    return cost, cite


def _prior_fallback(field: str, cost: CityCost, meta: dict, reason: str = "城市先验，无检索来源") -> tuple[CityCost, dict]:
    """纯先验兜底：无检索来源、样本 0、显式标估值。单城异常也走这里，不能直接丢掉该城。"""
    value = prior_value(cost.city, field)
    return _store_result(field, cost, meta, value=value, url="", samples=0,
                         estimated=True, note=reason)


def _collect_one_city(field: str, cost: CityCost, meta: dict) -> tuple[CityCost, dict | None]:
    """单城采集（可并行）。就地修改传入的 cost 副本，返回 (cost, citation 或 None)。"""
    queries = [q.format(city=cost.city) for q in meta["queries"]]
    results = multi_search(queries, max_results=5)

    value, url, samples, span = _extract_value(field, cost.city, results)
    est, est_note = False, ""
    if value <= 0:
        # 降级不再让 LLM「凭常识估算」：实测它会给出「郑州租金 12240 元」这类荒谬值，
        # 而全局区间拦不住。改用城市等级先验中位数——区间受控、结果稳定，还省一次 LLM 调用。
        value = prior_value(cost.city, field)
        url = ""
        samples = 0
        est, est_note = True, "城市先验，无检索来源"
        logger.warning(
            f"[cost] {cost.city} {meta['label']} 未取到真实数据，使用城市先验值 {value}（标注为估值）"
        )

    # —— 三道闸门：白名单 → 存活 → 数值回验（P39–P44）——
    # 必须在写回字段、拼引用标题**之前**跑完：闸门会剥掉链接、把样本数归零，
    # 先写后判就会留下「estimated=True 但 samples=3」的自相矛盾状态。
    level, link_ok = 0, None
    if url:
        whitelist = Whitelist()
        whitelist.record(results)
        if not whitelist.contains(url):
            logger.warning(f"[cost] {cost.city} {meta['label']} 丢弃白名单外链接：{url}")
            url = ""
            # 链接不可信 → 退回「无来源」口径：样本数不归零，报告会同时显示
            # 「估值」和「3 个来源取中位」
            samples = 0
            est, est_note = True, "来源链接未通过白名单"
        else:
            state = check_urls([url]).get(url)
            link_ok = state.ok if state else None
            text = next((" ".join(str(r.get(k) or "") for k in ("title", "content", "snippet"))
                         for r in results if r.get("url") == url), "")
            lo, hi = span if span else (value, value)
            hit = pair_in_source(lo, hi, text)
            level = assign_level(url=url, link_alive=link_ok, value_hit=hit, domain=domain_of(url))
    elif value > 0 and not est:
        # 有数字却没有链接：只可能来自「无检索材料」时模型的自述，按估值处理
        est, est_note = True, "无可用来源链接"

    return _store_result(
        field, cost, meta, value=value, url=url, samples=samples,
        estimated=est, note=est_note, level=level, link_ok=link_ok,
    )


def collect_cost(field: str, city_a: str, city_b: str, costs: list[CityCost]) -> tuple[list[CityCost], list[dict]]:
    """步骤 2/3 主流程：为两城各采到 1 个可用数值。返回 (costs, citations)。

    两城并行（各自持有独立的 CityCost 深拷贝，不存在共享写入）；
    返回的仍是**两城完整列表**，只更新本步骤负责的字段，
    另一半字段由 ensure_costs 深拷贝保留，交给 merge_costs 合并。
    """
    meta = FIELD_META[field]
    base = [c.model_copy(deep=True) for c in ensure_costs(costs, city_a, city_b)]

    per_city = map_cities(
        lambda cost: _collect_one_city(field, cost, meta),
        base,
        label=f"cost/{field}/",
        budget=current_budget(),
    )

    new_costs: list[CityCost] = []
    citations: list[dict] = []
    for idx, item in enumerate(per_city):
        if item is None:
            # 单城异常（_safe 已记 warning）不能把该城从 costs 里删掉：
            # 下游 calculator 会按缺失字段默认 0 做减法，租金被当成 0、可支配收入虚高。
            # 降级成城市先验（estimated=True, samples=0），与「没取到数据」走同一口径。
            item = _prior_fallback(field, base[idx], meta, reason="采集异常，城市先验")
        cost, cite = item
        new_costs.append(cost)
        if cite:
            citations.append(cite)
    return new_costs, citations
