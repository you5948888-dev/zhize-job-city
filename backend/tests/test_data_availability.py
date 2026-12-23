# -*- coding: utf-8 -*-
"""数据可用性守卫（第 42 轮，差距 #50）。

「数据在库里」和「数据能被用上」是两件事。这一轮前面几处问题都是后者：

- BOSS 643 条 `job_url` 全空 —— 数据在，但链接用不了
- ChromaDB 636 / BM25 167 而 MySQL 739 —— 数据在，但问答搜不到

所以这里不看字段覆盖率（那是采集侧的事），只看**出口是否通**：
接口能不能查到、分页是否稳定、两套索引跟不跟得上事实表。

本文件的定位：环境里没数据就 skip，有数据就必须自洽。
索引落后会直接红，报错里带上修复命令——让「忘了同步」变成一条失败的测试，
而不是一个需要人记得的运维动作。
"""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    import main

    try:
        with TestClient(main.app) as c:
            yield c
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"MySQL 不可用，跳过集成测试：{exc}")


@pytest.fixture(scope="module")
def db_counts(client):
    from database.session import SessionLocal
    from models.job import Job

    db = SessionLocal()
    try:
        total = db.query(Job).count()
        if not total:
            pytest.skip("岗位库为空，跳过数据可用性检查")
        latest = (
            db.query(Job).order_by(Job.id.desc()).limit(5).all()
        )
        return {
            "total": total,
            "latest": [(j.id, j.job_title, j.platform) for j in latest],
        }
    finally:
        db.close()


# ==================== 接口出口 ====================

@pytest.mark.integration
def test_search_total_matches_db(client, db_counts):
    """列表接口的总数必须等于事实表条数——少一条都说明筛选条件被意外加上了。"""
    resp = client.post("/api/jobs/search", json={"page": 1, "page_size": 1})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == db_counts["total"], (
        f"接口返回 total={body['total']}，库内 {db_counts['total']} 条"
    )
    assert body["pages"] == (db_counts["total"] + 0) // 1 or body["pages"] >= 1


@pytest.mark.integration
def test_pagination_is_stable_across_pages(client):
    """
    相邻两页不能出现同一条岗位。

    历史上出过：`created_at` 同批采集大量重复，只按它 order_by 会让 MySQL
    在页边界上返回重叠结果（同一岗位既在第 1 页又第 2 页，同时另一条谁都看不到）。
    """
    first = client.post("/api/jobs/search", json={"page": 1, "page_size": 20}).json()
    second = client.post("/api/jobs/search", json={"page": 2, "page_size": 20}).json()

    if not second["items"]:
        pytest.skip("数据不足两页")

    ids_first = {item["id"] for item in first["items"]}
    ids_second = {item["id"] for item in second["items"]}
    overlap = ids_first & ids_second
    assert not overlap, f"第 1、2 页出现重复岗位：{sorted(overlap)}"


@pytest.mark.integration
def test_latest_jobs_are_queryable(client, db_counts):
    """最新入库的岗位必须能通过列表接口查到——采完就看不见等于没采。"""
    job_id, title, platform = db_counts["latest"][0]
    resp = client.post(
        "/api/jobs/search",
        json={"platform": platform, "page": 1, "page_size": 100, "sort_by": "id", "sort_order": "desc"},
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert job_id in ids, f"最新岗位 id={job_id}（{title}）在当前平台前 100 条里查不到"


@pytest.mark.integration
def test_filter_options_cover_every_platform_in_db(client, db_counts):
    """下拉项必须覆盖库里真实存在的平台，否则用户筛不到那批数据。"""
    from database.session import SessionLocal
    from models.job import Job

    db = SessionLocal()
    try:
        platforms = {p for (p,) in db.query(Job.platform).distinct().all() if p}
    finally:
        db.close()

    resp = client.get("/api/jobs/filter-options")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    options = body.get("platforms") or []
    # 允许接口返回 [{label,value}] 或 ["BOSS直聘", ...] 两种形态
    labels = {o["value"] if isinstance(o, dict) else o for o in options}
    missing = platforms - labels
    assert not missing, f"筛选下拉缺少库内平台：{sorted(missing)}"


# ==================== 索引与事实表一致性 ====================

@pytest.mark.integration
def test_chroma_count_matches_mysql(db_counts):
    """
    向量库条数必须等于岗位表条数。

    RAG 只查 ChromaDB、不查 MySQL，所以这里少一条就意味着
    「这条岗位在问答里不存在」，而且不会有任何报错。
    """
    from services.rag.rag_service import _get_collection

    chroma_count = _get_collection().count()
    assert chroma_count == db_counts["total"], (
        f"ChromaDB {chroma_count} 条 / MySQL {db_counts['total']} 条，索引落后。\n"
        f"修复：python sync_hybrid_index.py"
        f"（或管理员调 POST /api/chat/rag/sync；"
        f"确认 RAG_AUTO_SYNC_AFTER_CRAWL=true 让采集后自动补）"
    )


@pytest.mark.integration
def test_bm25_index_matches_mysql(db_counts):
    """BM25 稀疏索引同样要对得上——它和向量库是两套独立索引，只补一个等于半残。"""
    from services.rag.sparse_retriever import BM25Retriever

    retriever = BM25Retriever()
    if not retriever.load_index():
        pytest.skip("BM25 索引文件不存在，跳过（首次部署需先构建）")

    assert retriever.num_docs == db_counts["total"], (
        f"BM25 索引 {retriever.num_docs} 篇 / MySQL {db_counts['total']} 条，索引落后。\n"
        f"修复：python sync_hybrid_index.py"
    )
