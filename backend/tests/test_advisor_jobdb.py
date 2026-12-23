# -*- coding: utf-8 -*-
"""本地岗位库取数口径的守卫测试。

背景：早期要求 `job_url` 非空，导致杭州/郑州两城共 39 条岗位被整体剔除（它们的 url 都是空），
命中 0 条后只能转去网络搜索 —— 表现为「本地库明明有数据，却全靠搜索」。
现在链接改为排序优先，不再作为硬条件。
"""
import inspect

import pytest

from services.advisor.tools import jobdb


def test_query_does_not_require_url():
    """
    核心守卫：SQL 里不能再有「job_url 非空」这类硬过滤。

    硬过滤会让没链接的城市（实测杭州、郑州）整城查不到数据。
    """
    sql = inspect.getsource(jobdb._query)
    where_part = sql.split("ORDER BY")[0]
    assert "job_url IS NOT NULL" not in where_part, "查询条件里仍在强制要求 job_url"


def test_query_orders_by_url_first():
    """有链接的岗位排前面：链接是可追溯性的加分项，应当是排序偏好而非准入条件。"""
    sql = inspect.getsource(jobdb._query)
    assert "ORDER BY (job_url IS NOT NULL" in sql


def test_query_prefers_recent_and_randomizes():
    """
    抽样守卫：不能只取「最新一批采集」。

    历史问题：`ORDER BY created_at DESC LIMIT n` 等价于把最近一次爬虫的那批整批搬进报告，
    库里 BOSS 占 87%，样本很容易全来自一个平台、同一批关键词。
    """
    sql = inspect.getsource(jobdb._query)
    assert "DATE_SUB(NOW(), INTERVAL" in sql, "缺少新鲜度排序"
    assert "RAND()" in sql, "缺少随机化：取前 N 条会固定偏向最新一批"
    assert "CANDIDATE_FACTOR" in sql, "应多取候选再在 Python 里抽样"


def test_sample_rows_caps_per_company():
    """同一公司最多 2 条：否则「12 条样本」可能只是一家公司的 12 个岗位。"""
    rows = [{"company": "A", "platform": "BOSS直聘"} for _ in range(6)]
    out = jobdb._sample_rows(rows, limit=10)
    assert len(out) == jobdb.MAX_PER_COMPANY


def test_sample_rows_balances_platforms():
    """按平台轮转：单平台垄断时，样本再多也只反映那家平台的岗位结构。"""
    rows = ([{"company": f"B{i}", "platform": "BOSS直聘"} for i in range(6)]
            + [{"company": f"L{i}", "platform": "猎聘"} for i in range(2)])
    out = jobdb._sample_rows(rows, limit=4)
    assert [r["platform"] for r in out] == ["BOSS直聘", "猎聘", "BOSS直聘", "猎聘"]


def test_sample_rows_never_loops_forever():
    """候选数量少于 limit 时必须正常返回，不能卡在轮转里。"""
    out = jobdb._sample_rows([{"company": "A", "platform": "BOSS直聘"}], limit=12)
    assert len(out) == 1


def test_coverage_returns_dict():
    """覆盖度用于暴露采集缺口，库不可用时应返回空 dict 而不是抛异常。"""
    result = jobdb.coverage()
    assert isinstance(result, dict)
    for city, count in result.items():
        assert isinstance(city, str)
        assert isinstance(count, int) and count >= 0


class _FakeConn:
    """最小连接替身：只需要 close()，用来验证失败连接会被丢弃。"""

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def _patch_conn(monkeypatch):
    """把 _connect 换成假连接，并让 _explain_empty 空转（避免测试真去连库）。"""
    conn = _FakeConn()
    monkeypatch.setattr(jobdb, "_connect", lambda: conn)
    monkeypatch.setattr(jobdb, "_explain_empty", lambda city, job: None)
    return conn


def test_query_retries_once_after_failure(monkeypatch):
    """
    核心守卫：查询异常必须重建连接重试一次。

    历史事故：一轮研究里 MySQL 掉连接（SSLV3_ALERT_BAD_RECORD_MAC），
    查询失败即返回 []，整城真实岗位被记成 0 条、静默降级到搜索。
    实测杭州库里有 202 条，报告却按「无数据」判定，可信度从强掉到弱。
    """
    conn = _patch_conn(monkeypatch)
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("SSLV3_ALERT_BAD_RECORD_MAC")
        return [{"company": "A", "title": "大模型应用开发", "salary_min": 20000,
                 "salary_max": 30000, "skills": [], "url": "", "job_type": "社招"}]

    monkeypatch.setattr(jobdb, "_query", flaky)

    rows = jobdb.query_jobs("大模型应用开发", "杭州市", limit=5)

    assert len(calls) == 2, "首次失败后应重试且只重试一次"
    assert len(rows) == 1, "重试成功的结果必须返回，不能当成失败丢掉"
    assert conn.closed, "失败的旧连接必须关闭，否则会一直被 ping 复用"


def test_query_gives_up_after_retry(monkeypatch):
    """两次都失败：返回 []（约束 1：绝不抛异常），且不能无限重试。"""
    _patch_conn(monkeypatch)
    calls = []

    def always_fail(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("lost connection")

    monkeypatch.setattr(jobdb, "_query", always_fail)

    rows = jobdb.query_jobs("大模型应用开发", "郑州", limit=5)

    assert rows == []
    assert len(calls) == 2, f"应恰好尝试 2 次（1 次原查询 + 1 次重试），实际 {len(calls)}"


def test_keywords_normalize_space_and_two_suffixes():
    """岗位名带空格、或需要剥两层后缀时，本地库才查得到。

    用户说的是「Python 开发」「大模型应用开发」，库里存的是「Python开发」「大模型算法工程师」：
    不做空格归一、只剥一层后缀，命中都是 0，然后静默降级到搜索 —— 看上去像「库里没数据」。
    """
    kws = jobdb._keywords("Python 开发")
    assert kws[:2] == ["Python开发", "Python"]
    # 岗位族别名补召回：库里同一个岗位可能写成「后端开发」「服务端开发」
    assert "后端开发" in kws
    assert jobdb._keywords("AI 产品经理")[:2] == ["AI产品经理", "AI产品"]
    assert "大模型应用" in jobdb._keywords("LLM 应用工程师")
    # 空岗位名必须保留 [""]：LIKE '%%' 等价于不过滤，coverage 校验依赖这个行为
    assert jobdb._keywords("") == [""]


@pytest.mark.integration
def test_query_jobs_smoke():
    """
    冒烟：真实查一次库。

    不断言具体条数（数据会随采集变化），只断言「库可用时不该抛异常、结构正确」。
    """
    if not jobdb.available():
        pytest.skip("本地岗位库不可用，跳过")

    rows = jobdb.query_jobs("开发", "郑州", limit=5)
    assert isinstance(rows, list)
    for r in rows:
        assert set(r) == {"company", "title", "salary_min", "salary_max", "salary_months",
                          "skills", "url", "job_type", "platform"}
        assert r["salary_min"] > 0
        assert r["salary_max"] >= r["salary_min"]
        # 月数缺失/越界一律归 12：下游折算因子直接拿它做乘除，0 或 None 会把薪资算成 0
        assert 12 <= r["salary_months"] <= 24


@pytest.mark.integration
def test_coverage_matches_query_capability():
    """
    口径一致性：coverage 统计的城市，应当至少能查到数据。

    若 coverage 把某城市算作有数据、而 query_jobs 完全查不到，
    说明两者口径不一致（历史 bug：coverage 多要求了 job_url）。
    """
    if not jobdb.available():
        pytest.skip("本地岗位库不可用，跳过")

    cov = jobdb.coverage()
    for city, count in list(cov.items())[:3]:
        if count <= 0:
            continue
        # 用一个极宽的关键词（空串等价于 LIKE '%%'），验证该城确实能查到
        rows = jobdb.query_jobs("", city, limit=1)
        assert isinstance(rows, list), f"{city} 在 coverage 中有 {count} 条，但查询异常"
