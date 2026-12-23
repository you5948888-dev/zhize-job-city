# -*- coding: utf-8 -*-
"""
轻量滑动窗口限流器（内存版，适用于单进程部署）。

为什么自己实现而不是直接上 slowapi：
  - 只需要保护少数几个高成本接口，不必引入额外的依赖与配置体系
  - 命中时要复用项目统一的错误响应格式（ExceptionFactory.rate_limited）
  - 多实例部署时把 SlidingWindowLimiter 换成 Redis ZSET 即可，
    命令语义（ZREMRANGEBYSCORE + ZCARD + ZADD）与这里完全一致，调用方无需改动
"""
import time
import threading
from collections import deque


class SlidingWindowLimiter:
    """
    滑动窗口限流。

    相比固定窗口计数，滑动窗口不会在窗口切换的瞬间放行两倍流量。
    deque 里只保留窗口内的时间戳，命中判断与过期清理都是 O(过期记录数)。
    """

    def __init__(self, max_requests: int, window_seconds: int, max_keys: int = 10000):
        if max_requests <= 0 or window_seconds <= 0:
            raise ValueError("max_requests 与 window_seconds 必须为正数")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        """
        记录一次访问。

        Returns:
            (是否放行, 当前窗口内已累计的访问次数)
        """
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = deque()
                self._hits[key] = q

            # 丢弃滑出窗口的旧记录
            while q and q[0] <= cutoff:
                q.popleft()

            if len(q) >= self.max_requests:
                return False, len(q)

            q.append(now)

            # 防止不同 IP / 用户把 key 撑到无限大
            if len(self._hits) > self.max_keys:
                self._sweep(cutoff)

            return True, len(q)

    def _sweep(self, cutoff: float) -> None:
        """清掉窗口内已无任何记录的 key，控制内存占用"""
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]:
            self._hits.pop(key, None)
