# -*- coding: utf-8 -*-
"""岗位下拉「按族分组」的守卫（第 35 轮，差距 #43）。

背景与裁定的关系必须写清楚，否则后人会把「分组」改成「合并」：

差距 #43 的原诉求是「一个岗位族只出现一次」。取证后发现合并会破坏筛选正确性：
族名「后端开发」要覆盖 `Java开发` 只能靠 LIKE 英文别名，而 `LIKE '%go%'`
会命中 django / google / mongo。**合并后结果要么漏、要么脏**。

所以第 35 轮裁定：只做「同族归组」（选中值仍是原写法），不合并成族名。
本文件锁定三件事：

1. 分组视图把同族写法收进同一组，且组内保留原写法（不是合并成族名）；
2. `job_titles`（采集关键词候选）不受影响，仍是精确写法；
3. 筛选语义是**族级扩展**：选族名「后端开发」要命中 `Java开发` / `Python后端开发`，
   但 `django开发工程师` 这类带裸英文片段的标题不能被 `%go%` 脏命中 ——
   扩展只走 `like_safe_aliases`（中文 + 中英混合词），裸英文别名一律不参与。
"""
import json

import pytest

import models  # noqa: F401
from database.session import Base
from models.job import Job
from schemas.job import JobFilter
from services import job_service


@pytest.fixture
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _job(title, **kw):
    return Job(
        platform=kw.pop("platform", "BOSS直聘"),
        job_title=title,
        company=kw.pop("company", "A公司"),
        city=kw.pop("city", "杭州"),
        **kw,
    )


def test_same_family_titles_are_grouped(db):
    """Java开发 / Java开发工程师 / 服务端开发 归到「后端开发」组。"""
    db.add_all([
        _job("Java开发"),
        _job("Java开发工程师"),
        _job("服务端开发"),
        _job("大模型应用开发工程师"),
    ])
    db.commit()

    groups = {g["label"]: g for g in job_service.get_filter_options(db)["job_family_groups"]}
    backend = groups["后端开发"]

    assert backend["count"] == 3
    # 组内按 count 降序，三者同为 1 条时顺序不稳定，这里只断言集合
    assert {t["value"] for t in backend["titles"]} == {"Java开发", "Java开发工程师", "服务端开发"}
    assert "大模型应用" in groups


def test_grouped_view_does_not_merge_values(db):
    """分组 ≠ 合并：组里必须保留原写法，否则前端选项值会变成族名。"""
    db.add_all([_job("Java开发"), _job("服务端开发")])
    db.commit()

    groups = job_service.get_filter_options(db)["job_family_groups"]
    values = [t["value"] for g in groups for t in g["titles"]]
    assert sorted(values) == ["Java开发", "服务端开发"]
    assert "后端开发" not in values


def test_job_titles_keep_exact_wording(db):
    """采集关键词候选用的是 job_titles，必须保持精确写法。"""
    db.add_all([_job("Java开发"), _job("服务端开发")])
    db.commit()

    options = job_service.get_filter_options(db)
    assert set(options["job_titles"]) == {"Java开发", "服务端开发"}
    assert "job_family_groups" in options


def test_unknown_family_kept_as_own_group(db):
    """认不出族的标题自成一组，label 用原文，不瞎归到某个族。"""
    db.add_all([_job("神秘岗位XYZ")])
    db.commit()

    groups = job_service.get_filter_options(db)["job_family_groups"]
    assert [g["label"] for g in groups] == ["神秘岗位XYZ"]


# ==================== 采集页族候选：族表全集（第 46 轮） ====================

def test_crawl_family_groups_include_families_missing_from_db(db):
    """采集页必须能看到「库里 0 条」的族，否则新族永远采不进来。

    筛选下拉（`job_family_groups`）只能给库内出现过的族 —— 选一个 0 条的族会筛出
    空列表，看起来像 bug。但采集页的需求正好相反：库里没有的族才是要去采的。
    早先两者同源，形成死循环：新族不出现 → 选不到 → 永远采不回来，
    用户只能手输关键词，而手输的词**不会展开**（展开只认恰为族名的词）。
    """
    db.add(_job("大模型应用开发工程师"))
    db.commit()

    options = job_service.get_filter_options(db)
    crawl_keys = {g["key"] for g in options["crawl_family_groups"]}

    assert "backend" in crawl_keys, "库里 0 条的后端族也必须能选"
    assert "llm_app" in crawl_keys
    # 筛选下拉仍然只给库内出现过的族
    assert {g["key"] for g in options["job_family_groups"]} == {"llm_app"}


def test_crawl_family_groups_expose_all_keywords(db):
    """每个族要同时给出「自动展开的几个」和「全量写法」，否则用户以为采全了。

    实测「大模型应用」族有 33 种中文写法，只展开 6 个时其余 27 种在界面上看不见 ——
    这正是「按族采集关键词不全」的直接原因。
    """
    options = job_service.get_filter_options(db)
    group = next(g for g in options["crawl_family_groups"] if g["key"] == "llm_app")

    assert set(group["crawl_keywords"]) <= set(group["all_keywords"])
    assert len(group["all_keywords"]) > len(group["crawl_keywords"])
    assert group["all_keywords"][0] == "大模型应用"


def test_crawl_family_groups_all_have_expandable_keywords(db):
    """每个候选都必须能展开成多个搜索词，否则「按族采集」是假的。"""
    options = job_service.get_filter_options(db)

    for group in options["crawl_family_groups"]:
        assert group["label"], f"{group['key']} 缺展示名"
        assert len(group["crawl_keywords"]) >= 2, \
            f"{group['label']} 只会搜一个词，等于没有按族展开"
        assert group["crawl_keywords"][0] == group["label"], \
            "第一个搜索词必须是族名，否则前端预览对不上"


def test_crawl_family_groups_sorted_by_row_count(db):
    """有数据的族排前（0 条的排后并保持族表顺序），界面上才能一眼分开。"""
    db.add_all([_job("大模型应用开发"), _job("LLM应用工程师")])
    db.commit()

    groups = job_service.get_filter_options(db)["crawl_family_groups"]
    counts = [g["count"] for g in groups]

    assert counts == sorted(counts, reverse=True), "必须按库内条数降序"
    assert groups[0]["key"] == "llm_app" and groups[0]["count"] == 2


def test_groups_sorted_by_total_count(db):
    """组按岗位总数降序：最常见的族排最前，用户不用往下翻。"""
    db.add_all([
        _job("Java开发"), _job("Java开发工程师"), _job("服务端开发"),
        _job("产品经理"),
    ])
    db.commit()

    groups = job_service.get_filter_options(db)["job_family_groups"]
    assert groups[0]["label"] == "后端开发"
    assert groups[0]["count"] == 3


def test_groups_carry_crawl_keywords_for_preview(db):
    """采集页要能「先看到会搜哪几个词」：组里必须带展开后的搜索词。

    请求数近似 ×N，不能让用户点了族名才发现；N 由 `CRAWL_KEYWORDS_PER_FAMILY`
    统一控制（默认 6），这里断言不写死数字，避免调参就得改测试。
    """
    from services.job_family import CRAWL_KEYWORDS_PER_FAMILY

    db.add_all([_job("大模型应用开发"), _job("LLM应用工程师")])
    db.commit()

    groups = job_service.get_filter_options(db)["job_family_groups"]
    group = next(g for g in groups if g["key"] == "llm_app")

    assert group["label"] == "大模型应用"
    assert len(group["crawl_keywords"]) == CRAWL_KEYWORDS_PER_FAMILY
    assert group["crawl_keywords"][0] == "大模型应用"
    assert all(not kw.isascii() for kw in group["crawl_keywords"]), "裸英文不当搜索词"


def test_create_crawl_task_expands_family_keywords(db):
    """选族名 → 落库的是展开后的词，不做隐藏动作。

    校验点两条：**存进去的就是真会跑的**（任务列表要能对账）；
    非族名的词原样保留（不能把「数据分析」之外的词也一起改了）。
    """
    from schemas.job import CrawlTaskCreate
    from services import crawl_service
    from services.job_family import CRAWL_KEYWORDS_PER_FAMILY

    task = crawl_service.create_crawl_task(
        db,
        CrawlTaskCreate(platform="BOSS直聘", keywords=["大模型应用", "神秘岗位XYZ"],
                        cities=["杭州"], target_count=20),
        user_id=None,
    )
    stored = json.loads(task.keywords)

    assert stored[0] == "大模型应用", "用户选的词排第一"
    assert set(stored) >= {"大模型应用", "大模型开发"}, "族名没有展开"
    assert "神秘岗位XYZ" in stored, "认不出族的词必须原样保留"
    assert len(stored) == CRAWL_KEYWORDS_PER_FAMILY + 1, "族内展开词 + 1 个原样词"


def test_create_crawl_task_keeps_concrete_title_asis(db):
    """具体写法不展开：`大模型应用开发` 是标题，不是族名。

    静默放大成 3 个词会让「任务详情里的关键词」与「实际请求数」脱节。
    """
    from schemas.job import CrawlTaskCreate
    from services import crawl_service

    task = crawl_service.create_crawl_task(
        db,
        CrawlTaskCreate(platform="BOSS直聘", keywords=["大模型应用开发"],
                        cities=["杭州"], target_count=20),
    )

    assert json.loads(task.keywords) == ["大模型应用开发"]


def test_filter_is_family_level_not_exact(db):
    """`job_title` 筛选本来就是族级扩展（第 33 轮 `_title_clause`）。

    选「Java开发」会命中族内中文别名 —— 这解释了为什么下拉里同族多种写法
    是**冗余选项**（结果高度重叠），也解释了为什么分组比合并更合适：
    合并成族名不会增加命中范围，只会让「选 Java 还是选后端」这个选择消失。
    """
    db.add_all([
        _job("Java开发"),
        _job("后端开发"),
        _job("服务端开发"),
    ])
    db.commit()

    hit = {j.job_title for j in job_service.query_jobs(db, JobFilter(job_title="Java开发")).items}
    # 选英文写法：自身 + 族内前 3 个中文别名
    assert "Java开发" in hit
    assert len(hit) >= 2


# ==================== 岗位族直选筛选（v2.9） ====================

def test_filter_by_family_accepts_key_and_label(db):
    """族筛选：key（backend）与展示名（后端开发）等价，结果按 `jobs.job_family` 列取。

    与 `job_title` 的区别：标题筛选靠 LIKE 猜写法，族筛选是入库时算好的一列，
    跨写法一次拿全（`Java开发` / `服务端开发` 不必逐个选）。
    """
    db.add_all([
        _job("Java开发", job_family="backend"),
        _job("服务端开发", job_family="backend"),
        _job("大模型应用开发", job_family="llm_app"),
    ])
    db.commit()

    by_key = {j.job_title for j in job_service.query_jobs(db, JobFilter(job_family="backend")).items}
    by_label = {j.job_title for j in job_service.query_jobs(db, JobFilter(job_family="后端开发")).items}

    assert by_key == {"Java开发", "服务端开发"}
    assert by_label == by_key, "展示名与 key 必须是同一个口径"


def test_family_filter_excludes_rows_without_family(db):
    """`job_family` 为空的历史行不参与族筛选 —— 它们属于「未归类」，不该混进具体族。"""
    db.add_all([
        _job("Java开发", job_family="backend"),
        _job("神秘岗位XYZ"),          # 未归类（列 NULL）
    ])
    db.commit()

    hit = {j.job_title for j in job_service.query_jobs(db, JobFilter(job_family="backend")).items}
    assert hit == {"Java开发"}


def test_unknown_family_returns_empty_instead_of_everything(db):
    """认不出的族必须回空表：放开条件会让「选错族却看到全库」比空表更难排查。"""
    db.add(_job("Java开发", job_family="backend"))
    db.commit()

    result = job_service.query_jobs(db, JobFilter(job_family="no_such_family"))
    assert result.total == 0


def test_family_filter_combines_with_other_conditions(db):
    """族与城市/类型是「与」关系，不能被后一个条件覆盖掉。"""
    db.add_all([
        _job("Java开发", job_family="backend", city="杭州", job_type="社招"),
        _job("服务端开发", job_family="backend", city="北京", job_type="社招"),
        _job("大模型应用开发", job_family="llm_app", city="杭州", job_type="社招"),
    ])
    db.commit()

    result = job_service.query_jobs(db, JobFilter(job_family="backend", city="杭州"))
    assert {j.job_title for j in result.items} == {"Java开发"}


def test_family_name_covers_mixed_aliases_but_not_bare_english(db):
    """选族名要能覆盖同族的主流写法，但**不能**靠裸英文别名瞎命中。

    旧实现按「含字母就排除」一刀切，把 `java开发` `python后端` 这类**安全**混合词也丢了，
    于是「后端开发」查不到 Java / Python 岗 —— 而这两类在库里占大头。
    现在只排除裸英文：`LIKE '%go%'` 仍会命中 django / google / mongo，所以 `go` 不参与扩展。
    """
    db.add_all([
        _job("Java开发"),
        _job("Python后端开发"),
        _job("后端开发"),
        _job("MongoDB 运维工程师"),    # 含 "go"，若放裸 "%go%" 就会被拉进后端族
    ])
    db.commit()

    hit = {j.job_title for j in job_service.query_jobs(db, JobFilter(job_title="后端开发")).items}
    assert "Java开发" in hit, "族名应覆盖 java开发 这类安全混合别名"
    assert "Python后端开发" in hit
    assert "后端开发" in hit
    assert "MongoDB 运维工程师" not in hit, "裸英文别名一旦参与 LIKE 就会跨族脏命中"
