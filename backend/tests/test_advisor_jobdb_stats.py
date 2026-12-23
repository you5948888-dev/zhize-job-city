"""全量薪资统计（jobdb._summarize_rows）：去重口径是这一层的核心。

`stats_jobs` 需要真实 MySQL，这里只测纯函数部分 —— 去重写错会让「全量」
悄悄变成「去重前的样本量」，而那正是这次要消除的东西。
"""
from services.advisor.tools import jobdb


def test_summarize_rows_dedups_same_company_and_title():
    """同公司同标题的重复发布只算一条（多平台同发是常态）。

    薪资取组内中位数：取最大值会系统性抬高，取最小值会让用户期望落空。
    """
    rows = [
        ("A公司", "大模型应用开发工程师", 20000, 30000, "BOSS直聘"),
        ("A公司", "大模型应用开发工程师", 24000, 36000, "猎聘"),
        ("B公司", "大模型应用开发工程师", 15000, 20000, "BOSS直聘"),
    ]
    s = jobdb._summarize_rows(rows, "杭州")

    assert s["n"] == 2, "同公司同标题必须合并"
    assert s["companies"] == 2
    # A 组中点 25000 / 30000 → 27500；B 组 17500
    assert sorted(s["points"]) == [17500.0, 27500.0]
    assert sorted(s["mins"]) == [15000.0, 22000.0]
    assert sorted(s["maxs"]) == [20000.0, 33000.0]
    assert s["platforms"] == {"BOSS直聘": 2, "猎聘": 1}


def test_summarize_rows_keeps_different_titles_separate():
    """不同岗位不合并：同公司的两个岗位是两个薪资样本。"""
    rows = [
        ("A公司", "大模型应用开发工程师", 20000, 30000, "BOSS直聘"),
        ("A公司", "大模型算法工程师", 30000, 50000, "BOSS直聘"),
    ]
    s = jobdb._summarize_rows(rows, "杭州")

    assert s["n"] == 2
    assert s["platforms"] == {"BOSS直聘": 2}


def test_summarize_rows_handles_empty_and_missing_fields():
    assert jobdb._summarize_rows([], "杭州")["n"] == 0

    s = jobdb._summarize_rows([(None, "", 10000, 20000, None)], "杭州")
    assert s["n"] == 1
    assert s["companies"] == 1
    assert s["platforms"] == {"未知": 1}, "平台缺失要归到「未知」，不能丢样本"


def test_from_db_passes_pay_months_to_posting(monkeypatch):
    """本地库行 → JobPosting 必须带上年发薪月数。

    丢了 `pay_months` 时不会有任何报错：回退口径只是静默按 12 薪算，
    于是同一份库上「全量统计」与「回退口径」给出两个中位数。
    """
    from services.advisor.agents import job_researcher as jr

    monkeypatch.setattr(jr.jobdb, "query_jobs", lambda *a, **k: [
        {"company": "A公司", "title": "后端开发", "salary_min": 20000, "salary_max": 25000,
         "salary_months": 15, "skills": [], "url": "https://x/1", "platform": "BOSS直聘"},
    ])
    out = jr._from_db("后端开发", "杭州")

    assert len(out) == 1
    assert out[0].pay_months == 15
    assert out[0].salary_min == 20000, "月基薪保持原值，折算交给 calc.monthly_equiv"


def test_summarize_rows_folds_salary_months():
    """SQL 多查的那一列（salary_months）必须真的进到月等效折算里。

    顾问线与主站共用 aggregate，但列顺序由这里的 SQL 决定：
    列名映射写错（或缺列）时会静默按 12 薪统计，报告里的可支配收入就偏低。
    """
    rows = [
        ("A公司", "大模型应用开发工程师", 20000, 20000, "BOSS直聘", 12),
        ("B公司", "大模型应用开发工程师", 20000, 20000, "BOSS直聘", 15),
    ]
    s = jobdb._summarize_rows(rows, "杭州")

    assert sorted(s["points"]) == [20000.0, 25000.0], "15 薪要折成 25000 月等效"
    assert s["months_adjusted"] == 1
