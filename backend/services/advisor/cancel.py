# -*- coding: utf-8 -*-
"""任务取消信号。

背景：城市研究从「跟着 HTTP 请求跑」改成「后台线程跑、SSE 订阅」之后，
任务已经和浏览器连接解耦 —— 解耦就必须能叫停，否则用户发错一次问题，
只能干等两三分钟并烧掉二十来次搜索额度。

取消粒度是**节点边界**，不硬杀线程：
httpx / pymysql 的连接在强杀后会处于未知状态，下一次复用直接报错；
而等当前节点跑完最多多花几十秒，代价可控。

约定：`state["cancel_event"]` 是一个 `threading.Event`（任务管理器塞进去的）。
CLI 直跑或单元测试没有这个字段时，本模块全部退化为空操作。
"""
from __future__ import annotations


class TaskCancelled(RuntimeError):
    """研究被用户取消：在节点边界抛出，由任务管理器收尾。"""


def check_cancelled(state) -> None:
    """节点入口调用：已置位就抛 TaskCancelled，让图在节点边界停下。"""
    if not isinstance(state, dict):
        return
    event = state.get("cancel_event")
    if event is not None and event.is_set():
        raise TaskCancelled("用户取消了本次研究")
