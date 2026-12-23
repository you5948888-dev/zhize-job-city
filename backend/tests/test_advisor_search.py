"""搜索源适配：Bocha 解析 + 源选择开关。

只测纯函数与配置逻辑，**不联网**：真实调用需要 key 与额度，
手工验证见 `backend/scripts/check_search.py`（或直接跑一次研究看日志）。
"""
from services.advisor.tools import search


def _payload(pages):
    return {"code": 200, "data": {"webPages": {"value": pages}}}


def test_deepseek_base_strips_chat_endpoint(monkeypatch):
    """主项目存的是完整 chat 端点，直接拼会得到 .../chat/completions/tools/search。"""
    monkeypatch.setattr(
        search, "get_env",
        lambda k, d=None: "https://api.deepseek.com/v1/chat/completions"
        if k == "DEEPSEEK_BASE_URL" else (d or ""),
    )
    assert search._deepseek_base() == "https://api.deepseek.com/v1"


def test_deepseek_base_keeps_plain_base(monkeypatch):
    monkeypatch.setattr(
        search, "get_env",
        lambda k, d=None: "https://api.deepseek.com/v1" if k == "DEEPSEEK_BASE_URL" else (d or ""),
    )
    assert search._deepseek_base() == "https://api.deepseek.com/v1"


def test_parse_deepseek_content_fallbacks():
    """content → summary → snippet 的优先级，以及无 url 条目丢弃。

    summary 是 600~800 字的「给模型读」摘要，snippet 只有 100~200 字还常被截半句 ——
    成本调研要从这里抽数字，片段越短越容易抽出「押一付三总价」这类错值。
    """
    rows = search._parse_deepseek({"results": [
        {"title": "A", "url": "https://a.com", "content": "正文", "summary": "长摘要", "snippet": "短"},
        {"title": "B", "url": "https://b.com", "summary": "长摘要2", "snippet": "短2"},
        {"title": "C", "url": "https://c.com", "snippet": "只有片段"},
        {"title": "无链接", "url": "", "summary": "x"},
    ]}, 10)

    assert [r["url"] for r in rows] == ["https://a.com", "https://b.com", "https://c.com"]
    assert rows[0]["content"] == "正文", "开了 need_content 就用正文"
    assert rows[1]["content"] == "长摘要2"
    assert rows[2]["content"] == "只有片段"


def test_parse_deepseek_keeps_authority_signals():
    """authority / rerank_score 随结果带出（暂未被引用体系消费，但不能丢）。"""
    rows = search._parse_deepseek({"results": [
        {"title": "A", "url": "https://a.com", "summary": "s", "authority": 3,
         "rerank_score": 2.07, "site_name": "潮新闻", "date": "2026-10-26T16:00:00+00:00"},
    ]}, 5)

    assert rows[0]["authority"] == 3
    assert rows[0]["rerank_score"] == 2.07
    assert rows[0]["site_name"] == "潮新闻"


def test_parse_deepseek_tolerates_broken_shapes():
    for bad in ({}, {"results": None}, {"results": [None, "x", 1]}, [], "x", None):
        assert search._parse_deepseek(bad, 5) == []


def test_parse_deepseek_respects_max_results():
    rows = search._parse_deepseek(
        {"results": [{"url": f"https://x/{i}"} for i in range(10)]}, 4)
    assert len(rows) == 4


def test_deepseek_requires_key(monkeypatch):
    monkeypatch.setattr(search, "_AVAIL", {})
    monkeypatch.setattr(search, "get_env",
                        lambda k, d=None: "" if k == "DEEPSEEK_API_KEY" else (d or ""))
    assert search._available("deepseek") is False


def test_parse_bocha_prefers_summary_and_drops_url_less():
    """summary 优先于 snippet；没有 url 的条目必须丢。

    url 是整个引用体系的地基（编号回填、存活校验、L0–L4），
    留一条空 url 进去，报告里就会出现一个点不开的引用。
    """
    rows = search._parse_bocha(_payload([
        {"name": "杭州租房", "url": "https://a.com/1", "snippet": "短", "summary": "完整摘要"},
        {"name": "无链接", "url": "", "snippet": "x"},
        {"name": "", "url": "https://b.com/2", "snippet": "只有片段"},
    ]), 10)

    assert [r["url"] for r in rows] == ["https://a.com/1", "https://b.com/2"]
    assert rows[0]["content"] == "完整摘要", "summary 比 snippet 完整，应优先"
    assert rows[1]["content"] == "只有片段", "没有 summary 时退回 snippet"
    assert rows[0]["title"] == "杭州租房"


def test_parse_bocha_tolerates_broken_shapes():
    """服务端返回残缺结构时给空列表，不能抛异常（搜索失败只该降级）。"""
    for bad in ({}, {"data": None}, {"data": {"webPages": None}},
                {"data": {"webPages": {"value": None}}}, [], "x", None):
        assert search._parse_bocha(bad, 5) == []


def test_parse_bocha_respects_max_results():
    rows = search._parse_bocha(_payload([{"url": f"https://x/{i}"} for i in range(10)]), 3)
    assert len(rows) == 3


def test_bocha_requires_key(monkeypatch):
    """没配 key 时该源直接不可用，且**不消耗搜索预算**。"""
    monkeypatch.setattr(search, "_AVAIL", {})
    monkeypatch.setattr(search, "get_env",
                        lambda k, d=None: "" if k == "BOCHA_API_KEY" else (d or ""))
    assert search._available("bocha") is False


def test_engines_parse_failover_list(monkeypatch):
    """`SEARCH_APIS=bocha, ddg` 要能被解析成按序 failover 的列表。"""
    monkeypatch.setattr(search, "get_env",
                        lambda k, d=None: " bocha , DDG ,, tavily " if k == "SEARCH_APIS" else (d or ""))
    assert search._engines() == ["bocha", "duckduckgo", "tavily"]
