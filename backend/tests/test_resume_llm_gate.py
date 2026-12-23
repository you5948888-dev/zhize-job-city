# -*- coding: utf-8 -*-
"""简历链路（解析 / 分析 / 按 JD 优化）的**同步**模型并发闸门守卫。

背景：`services/llm/concurrency.llm_slot()` 是 `asyncio.Semaphore`，只覆盖了网页 SSE 与
Agent 两条**异步**链路。简历链路走的是工作线程里的同步 `provider.chat`
（`resume_service.parse_resume_with_llm` 由 `run_in_threadpool` 调用；
`resume_analyzer_service._llm_text` 由 `asyncio.to_thread` 调用），拿不到 asyncio 原语，
于是整条简历链路**没有闸门**：

  - 能同时打多少路模型只由线程池上限决定（`THREAD_POOL_SIZE` 默认 120）；
  - 而 `core/config.py` 里 `LLM_MAX_CONCURRENCY` 的注释写的是「同时进行中的模型调用数上限」。

多用户同时上传简历时，内网 vLLM 的并发槽位会被简历链路打满，聊天链路跟着一起变慢，
日志里还看不出是谁打满的（简历上传的日志只有「开始解析 / 解析完成」）。

这里锁定：
  - 同步闸门真的限住峰值，且不能把并发压成 1（限死等于牺牲吞吐）
  - 等不到槽位按 429 语义尽早失败，而不是无限期挂住
  - 异常路径必须释放槽位
  - 解析失败时**降级为规则解析并标注**，不能让整条上传链路 500
  - 两个调用点都真的套上了闸门（防止以后有人把 `with` 删掉）
"""
import asyncio
import inspect
import threading
import time

import pytest

from core.config import settings
from core.exceptions import RateLimitException
from services import resume_service as rs
from services import resume_analyzer_service as rss
from services.llm import concurrency

SAMPLE = """张三
电话：13800138000
邮箱：zhangsan@example.com
学历：本科
3年 Python 后端开发经验
期望城市：北京/上海
技能：Python、Django、MySQL、Redis
"""


@pytest.fixture(autouse=True)
def _reset_sync_semaphore():
    """每个用例前后清缓存：同步闸门是模块级单例，不清会跨用例串味。"""

    def _clear():
        concurrency._sync_sem = None
        concurrency._sync_limit = -1

    _clear()
    yield
    _clear()


class _FakeProvider:
    """只统计「同时在跑的模型调用数」，不联网。"""

    def __init__(self, hold: float = 0.08):
        self.hold = hold
        self.active = 0
        self.peak = 0
        self.calls = 0
        self._lock = threading.Lock()

    def chat(self, messages, **kwargs):
        with self._lock:
            self.active += 1
            self.calls += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.hold)
        finally:
            with self._lock:
                self.active -= 1
        return '{"name": "张三", "skills": ["Python"]}'


def _run_parallel(fn, count: int) -> None:
    threads = [threading.Thread(target=fn) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)


# ---------------------------------------------------------------- 1. 闸门本身


def test_gate_disabled_when_limit_is_zero(monkeypatch):
    """0 = 关闭闸门（断网演练 / 本地开发不想被 429 打断）。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 0)

    with concurrency.llm_slot_sync():
        pass

    assert concurrency._sync_sem is None, "关闭时不应创建信号量"


def test_limit_caps_peak_without_serializing(monkeypatch):
    """上限 2：峰值必须是 2 —— 写成 1 是牺牲吞吐，写成 6 等于没闸门。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    active = 0
    peak = 0
    lock = threading.Lock()

    def worker():
        nonlocal active, peak
        with concurrency.llm_slot_sync():
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.08)
            with lock:
                active -= 1

    _run_parallel(worker, 6)

    assert peak == 2, f"峰值并发 {peak}，与配置的上限 2 不符"


def test_queue_timeout_raises_rate_limit(monkeypatch):
    """等槽位超时抛 429 业务异常：宁可明确拒绝，也不让用户干等两分钟。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 0.05)

    with concurrency.llm_slot_sync():
        with pytest.raises(RateLimitException):
            with concurrency.llm_slot_sync():
                pass


def test_slot_released_after_exception(monkeypatch):
    """调用方抛异常也必须释放槽位，否则一次失败就永久少一个并发位。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 5)

    with pytest.raises(RuntimeError):
        with concurrency.llm_slot_sync():
            raise RuntimeError("boom")

    with concurrency.llm_slot_sync():
        assert True


# ---------------------------------------------------------------- 2. 两个调用点真的接上了


def test_both_resume_call_sites_use_the_gate():
    """守卫：解析与分析是两个独立调用点，只接一个等于半个闸门。"""
    assert "llm_slot_sync()" in inspect.getsource(rs.parse_resume_with_llm)
    assert "llm_slot_sync()" in inspect.getsource(rss.ResumeAnalyzerService._llm_text)


def test_parse_resume_llm_peak_is_capped(monkeypatch):
    """简历上传（线程池路径）并发 6 份，模型侧同一瞬间最多 2 个。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 10)

    fake = _FakeProvider(hold=0.1)
    monkeypatch.setattr("services.llm.provider.get_provider", lambda *a, **k: fake)

    _run_parallel(lambda: rs.parse_resume_with_llm(SAMPLE * 3), 6)

    assert fake.calls == 6
    assert fake.peak == 2, f"简历解析峰值并发 {fake.peak}，闸门没生效"


def test_resume_analyzer_llm_peak_is_capped(monkeypatch):
    """简历分析（asyncio.to_thread 路径）并发 5 次，模型侧同一瞬间最多 2 个。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 10)

    fake = _FakeProvider(hold=0.1)
    monkeypatch.setattr(rss.resume_analyzer_service, "provider", fake)

    async def run():
        await asyncio.gather(
            *[
                rss.resume_analyzer_service.analyze_resume(SAMPLE * 2)
                for _ in range(5)
            ]
        )

    asyncio.run(run())

    assert fake.calls == 5
    assert fake.peak == 2, f"简历分析峰值并发 {fake.peak}，闸门没生效"


# ---------------------------------------------------------------- 3. 排队失败要降级而不是 500


def test_queue_timeout_degrades_to_rules_instead_of_failing(monkeypatch, tmp_path):
    """槽位排不上 → 规则解析兜底 + 标注降级；上传接口仍是 200，不是 500。"""
    monkeypatch.setattr(settings, "LLM_SYNC_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_QUEUE_TIMEOUT", 0.05)
    monkeypatch.setattr(
        "services.llm.provider.get_provider", lambda *a, **k: _FakeProvider(hold=5)
    )

    entered = threading.Event()
    release = threading.Event()

    def hog():
        with concurrency.llm_slot_sync():
            entered.set()
            release.wait(5)

    holder = threading.Thread(target=hog)
    holder.start()
    assert entered.wait(2), "没能占住槽位，用例本身失效"

    resume_file = tmp_path / "resume.txt"
    resume_file.write_text(SAMPLE * 3, encoding="utf-8")

    try:
        result = rs.parse_resume(str(resume_file), "txt")
    finally:
        release.set()
        holder.join(timeout=5)

    assert result["degraded"] is True
    assert result["status"] == "parsed_degraded"
    assert "稍后重试" in (result["degraded_reason"] or "")
    # 规则解析仍在跑：电话/邮箱这类确定性字段不能因为模型排队就丢掉
    assert result["phone"] == "13800138000"


# ---------------------------------------------------------------- 4. 降级状态不能写丢


def test_upload_route_persists_parse_status():
    """
    守卫：`parse_resume()` 已经算好了 `parsed_degraded`，路由不能再写死 "parsed"。

    写死之后，库里的简历永远只有 parsed / failed 两种值：
    「AI 解析」与「规则兜底」在历史列表里长得一模一样，用户只能看一次性的 toast，
    事后回看完全分不出这份简历的字段是模型读出来的还是正则猜出来的。
    """
    from api.routes import resume as resume_routes

    src = inspect.getsource(resume_routes.upload_resume)
    assert 'parse_result.get("status")' in src, "上传路由没采用解析结果里的 status"
    assert 'resume.status = "parsed"' not in src, "上传路由又把降级状态写死成 parsed"


def test_match_endpoint_accepts_degraded_resume():
    """降级简历也是「解析完成」，匹配入口必须放行，否则用户传完简历点匹配直接 400。"""
    from api.routes import resume as resume_routes

    src = inspect.getsource(resume_routes.match_resume_to_jobs)
    assert "parsed_degraded" in src, (
        "匹配入口只认 status == 'parsed'，降级简历会被判成「尚未解析完成」"
    )
