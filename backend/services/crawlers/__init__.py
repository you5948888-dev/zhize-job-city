# -*- coding: utf-8 -*-
"""
采集器统一出口模块

约定：每个平台提供一个 crawl_xxx 入口函数，签名统一为：
    crawl_xxx(keywords, cities, target_count, cancel_event, task_id, **kwargs) -> List[dict]

平台清单：
    - BOSS直聘   → crawl_boss        (DrissionPage + joblist 接口监听)
    - 猎聘        → crawl_liepin      (Playwright + API 拦截)
    - 牛客        → crawl_nowcoder    (Playwright + API 拦截)
    - 实习僧      → crawl_shixiseng   (Playwright + DOM 解析)
    - 智联        → crawl_zhilian     (Playwright + API 拦截)
    - 前程无忧    → crawl_51job       (Playwright + DOM 解析)

新增平台：实现 crawl_xxx 函数 → 在此导出 → 在 crawl_service._get_crawler() 注册。
"""
from .boss_crawler import crawl_boss
from .nowcoder_crawler import crawl_nowcoder
from .shixiseng_crawler import crawl_shixiseng
from .zhilian_crawler import crawl_zhilian
from .liepin_crawler import crawl_liepin
from .qiancheng_crawler import crawl_51job

__all__ = [
    "crawl_boss",
    "crawl_nowcoder",
    "crawl_shixiseng",
    "crawl_zhilian",
    "crawl_liepin",
    "crawl_51job",
]
