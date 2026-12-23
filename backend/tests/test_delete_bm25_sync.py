# -*- coding: utf-8 -*-
"""删除岗位后重建 BM25 的守卫（第 42 轮，差距 #50）。

对称性问题：采集后会同步索引（v2.6.0 补的），但**删除后不会**。

`delete_jobs_from_chroma` 只清向量库，而 BM25 是独立的 pickle 文件，
不会自动感知 MySQL 的删除。留着旧索引的后果是稀疏召回返回已删除的 job_id：
幽灵岗位进入 RRF 融合结果 → 下游按 id 查 MySQL 查不到 → 检索质量下降但**没有报错**。

这正是本轮反复出现的模式：数据在 MySQL 删了，派生索引不知道，链路静默劣化。

本文件钉住：
1. 混合检索关闭时不重建（稀疏索引根本不会被用到）；
2. 开启时删除后必须重建一次；
3. 批量删除**只在全部批次结束后重建一次**，不是每批一次；
4. 重建失败不能拖累已经 commit 的删除。
"""
import pytest

from services import job_service
from services.rag import rag_service as rag_mod
from services.rag import sparse_retriever as sr_mod


class _Job:
    def __init__(self, job_id):
        self.id = job_id


class _Query:
    def __init__(self, jobs):
        self._jobs = jobs

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self._jobs

    def first(self):
        # 忽略 filter 条件：测试用传入列表模拟「查到了 / 没查到」
        return self._jobs[0] if self._jobs else None

    def delete(self, synchronize_session=False):
        # purge_job_references 走 Query.delete 清引用行；假库没有引用行
        return 0


class _FakeDB:
    def __init__(self, jobs):
        self._jobs = jobs
        self.deleted = []
        self.commits = 0

    def query(self, model):
        return _Query(self._jobs)

    def delete(self, obj):
        self.deleted.append(obj.id)

    def commit(self):
        self.commits += 1


@pytest.fixture
def rebuild_calls(monkeypatch):
    """记录 BM25 重建被调用几次，并默认成功。"""
    calls = []

    def fake_build(db):
        calls.append(db)
        return 3

    monkeypatch.setattr(sr_mod, "build_bm25_index_from_db", fake_build)
    monkeypatch.setattr(rag_mod, "delete_jobs_from_chroma", lambda ids: None)
    return calls


def test_rebuild_skipped_when_hybrid_disabled(rebuild_calls, monkeypatch):
    """混合检索关闭时稀疏索引不会被用到，不必白跑全量重建。"""
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", False, raising=False)

    job_service._rebuild_bm25_after_delete(_FakeDB([]))

    assert rebuild_calls == []


def test_rebuild_called_when_hybrid_enabled(rebuild_calls, monkeypatch):
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", True, raising=False)

    job_service._rebuild_bm25_after_delete(_FakeDB([]))

    assert len(rebuild_calls) == 1


def test_rebuild_failure_does_not_raise(rebuild_calls, monkeypatch):
    """删除已经 commit，索引重建失败只能告警——不能把删除结果回滚成 500。"""
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", True, raising=False)
    monkeypatch.setattr(
        sr_mod, "build_bm25_index_from_db",
        lambda db: (_ for _ in ()).throw(RuntimeError("pickle 坏了")),
    )

    job_service._rebuild_bm25_after_delete(_FakeDB([]))  # 不能抛


def test_delete_jobs_batch_triggers_rebuild(rebuild_calls, monkeypatch):
    """勾选删除走 batch 路径，删完必须重建一次。"""
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", True, raising=False)

    db = _FakeDB([_Job(1), _Job(2), _Job(3)])
    deleted = job_service.delete_jobs_batch(db, [1, 2, 3])

    assert deleted == 3
    assert sorted(db.deleted) == [1, 2, 3]
    assert len(rebuild_calls) == 1, "批量删除后应重建一次索引"


def test_delete_single_job_triggers_rebuild(rebuild_calls, monkeypatch):
    """单条删除同样要重建，否则稀疏召回里会留下这条幽灵。"""
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", True, raising=False)

    db = _FakeDB([_Job(7)])
    assert job_service.delete_job(db, 7) is True

    assert len(rebuild_calls) == 1


def test_delete_missing_job_does_not_rebuild(rebuild_calls, monkeypatch):
    """删不存在的岗位直接返回 False，不该白跑一次索引重建。"""
    from core.config import settings as real_settings
    monkeypatch.setattr(real_settings, "HYBRID_SEARCH_ENABLED", True, raising=False)

    db = _FakeDB([])
    assert job_service.delete_job(db, 999) is False

    assert rebuild_calls == []
