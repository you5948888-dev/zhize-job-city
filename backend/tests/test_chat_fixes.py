# -*- coding: utf-8 -*-
"""本轮 4 个 bug 修复的守卫测试。

证据都在 logs/app.log：
  1. 17:50:31 删除采集任务 → 17:50:37 后台线程报 ObjectDeletedError，
     紧接着 PendingRollbackError 把整个 Session 弄脏
  2. 17:44:26 / 17:44:37 / 17:44:43 三次 /recommend 各 2.4~3.0s（每次都调 LLM）
  3. 17:44:09 创建的会话标题恒为「新会话」，模型名写死 mimo-v2.5 而实际跑 deepseek-flash
"""
import pytest

from api.routes.chat import create_conversation
from core.config import settings
from schemas.conversation import ConversationCreate
from services import chat_service, crawl_service


# ==================== 1. 采集任务状态更新 ====================

class _Row:
    """最小任务行替身。"""

    def __init__(self):
        self.status = None
        self.error_message = None
        self.collected_count = None
        self.finished_at = None
        self.started_at = None


class _Query:
    def __init__(self, row):
        self._row = row

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._row


class _FakeDB:
    """只实现 _save_task_status 用到的 query / commit / rollback。"""

    def __init__(self, row=None, fail_query=False):
        self.row = row
        self.fail_query = fail_query
        self.commits = 0
        self.rollbacks = 0

    def query(self, *args, **kwargs):
        if self.fail_query:
            raise RuntimeError("PendingRollbackError: previous exception during flush")
        return _Query(self.row)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_save_task_status_skips_when_task_deleted():
    """任务行已被删：不能 commit，更不能抛异常炸掉后台线程。"""
    db = _FakeDB(row=None)

    assert crawl_service._save_task_status(db, 69, status="completed") is False
    assert db.commits == 0, "任务不存在时 commit 会重新触发 ObjectDeletedError"


def test_save_task_status_rolls_back_dirty_session():
    """Session 已处于待回滚状态：必须 rollback，否则这条连接后续 SQL 全失败。"""
    db = _FakeDB(row=None, fail_query=True)

    assert crawl_service._save_task_status(db, 69, status="failed") is False
    assert db.rollbacks == 1


def test_save_task_status_writes_fields():
    row = _Row()
    db = _FakeDB(row=row)

    assert crawl_service._save_task_status(
        db, 69, status="completed", collected_count=12
    ) is True
    assert (row.status, row.collected_count) == ("completed", 12)
    assert db.commits == 1


# ==================== 2. 推荐问题缓存 ====================

class _MsgQuery:
    def __init__(self, count, rows):
        self._count = count
        self._rows = rows

    def filter(self, *args, **kwargs):
        return self

    def count(self):
        return self._count

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def all(self):
        return self._rows


class _RecDB:
    def __init__(self, count, rows=None):
        self._q = _MsgQuery(count, rows or [])

    def query(self, *args, **kwargs):
        return self._q


def test_recommendations_are_cached(monkeypatch):
    """
    消息数不变时必须命中缓存。

    前端在每次流式 done 后都会拉一次 /recommend，而这里每次都要非流式调
    LLM（实测 2.4~3.0s），不缓存等于每次提问完白等 3 秒 + 白付一次 token。
    """
    chat_service.clear_recommendation_cache()
    calls = []

    def fake_llm(messages, model_name=None):
        calls.append(1)
        return "问题一\n问题二\n问题三"

    monkeypatch.setattr(chat_service, "call_llm", fake_llm)
    db = _RecDB(count=4)

    first = chat_service.get_recommendations(db, 900001)
    second = chat_service.get_recommendations(db, 900001)

    assert first == second == ["问题一", "问题二", "问题三"]
    assert len(calls) == 1, "同一个 (会话, 消息数) 只该调一次 LLM"


def test_recommendations_cache_invalidated_by_new_message(monkeypatch):
    """消息数变了（用户又提问了）必须重新生成，不能一直返回旧追问。"""
    chat_service.clear_recommendation_cache()
    calls = []

    def fake_llm(messages, model_name=None):
        calls.append(1)
        return f"问题{len(calls)}"

    monkeypatch.setattr(chat_service, "call_llm", fake_llm)

    chat_service.get_recommendations(_RecDB(count=2), 900002)
    chat_service.get_recommendations(_RecDB(count=4), 900002)

    assert len(calls) == 2


def test_recommendations_do_not_cache_failure(monkeypatch):
    """LLM 失败返回的兜底文案不能缓存，否则用户会一直看到它。"""
    chat_service.clear_recommendation_cache()
    calls = []

    def boom(messages, model_name=None):
        calls.append(1)
        raise RuntimeError("model down")

    monkeypatch.setattr(chat_service, "call_llm", boom)
    db = _RecDB(count=4)

    chat_service.get_recommendations(db, 900003)
    chat_service.get_recommendations(db, 900003)

    assert len(calls) == 2, "失败结果不缓存，第二次仍应重试"


# ==================== 3. 会话默认模型 ====================

class _ConvDB:
    def __init__(self):
        self.added = None

    def add(self, obj):
        self.added = obj

    def commit(self):
        pass

    def refresh(self, obj):
        obj.id = 1


class _User:
    id = 1
    username = "tester"


def test_create_conversation_defaults_to_server_model():
    """
    不传 model_name 时必须落到 settings.DEFAULT_MODEL。

    写死 "mimo-v2.5" 的环境在没配 MiMo key 时，前端默认选中它，
    用户一发消息就是 401；而且日志里实际跑的是 deepseek-flash，两边对不上。
    """
    assert settings.DEFAULT_MODEL in {
        m["name"] for m in chat_service.get_available_models()
    }, "DEFAULT_MODEL 必须注册在 AVAILABLE_MODELS 里，否则建会话会被拒"

    result = create_conversation(
        req=ConversationCreate(), user=_User(), db=_ConvDB(), request=None,
    )

    assert result["model_name"] == settings.DEFAULT_MODEL


def test_create_conversation_rejects_unknown_model():
    """显式传了不存在的模型：仍要拒绝，不能静默替换成默认值。"""
    from core.exceptions import BadRequestException

    with pytest.raises(BadRequestException):
        create_conversation(
            req=ConversationCreate(model_name="not-a-real-model"),
            user=_User(), db=_ConvDB(), request=None,
        )
