# -*- coding: utf-8 -*-
"""
人类行为模拟模块
参考 Scrapling / CloakBrowser / boss-zhipin-scraper 的反检测思路：
  1. 随机鼠标轨迹（贝塞尔曲线插值，模拟真人移动）
  2. 随机滚动节奏（小步多次 + 偶尔大步）
  3. 随机停留时长（非固定 sleep）
  4. 随机键盘敲击间隔

降低被识别为 bot 的概率。
"""
import random
import time
import math
from typing import Optional, Tuple

from core.logger import get_logger

logger = get_logger("human_behavior")


def human_sleep(min_sec: float = 1.0, max_sec: float = 3.0) -> float:
    """随机人类停留时长（非均匀分布，偏向较短值）"""
    # 偏向较短值的分布（更像人类随机停顿）
    delay = min_sec + (max_sec - min_sec) * (random.random() ** 2)
    time.sleep(delay)
    return delay


async def human_mouse_move(page, target_x: Optional[int] = None, target_y: Optional[int] = None) -> None:
    """
    模拟人类鼠标移动到目标位置。
    使用贝塞尔曲线插值生成中间点，避免直线移动被检测。

    Args:
        page: Playwright Page 对象
        target_x/y: 目标坐标，None 则随机选位置
    """
    try:
        # 获取视口尺寸
        viewport = page.viewport_size or {"width": 1280, "height": 800}
        vw, vh = viewport["width"], viewport["height"]

        if target_x is None:
            target_x = random.randint(100, vw - 100)
        if target_y is None:
            target_y = random.randint(100, vh - 100)

        # 生成贝塞尔曲线轨迹
        # 起点：随机偏移当前位置
        steps = random.randint(15, 30)
        # 控制点：在起点和终点之间随机偏移
        ctrl1_x = random.uniform(0, vw)
        ctrl1_y = random.uniform(0, vh)
        ctrl2_x = random.uniform(0, vw)
        ctrl2_y = random.uniform(0, vh)

        prev_x, prev_y = 0, 0
        for i in range(steps + 1):
            t = i / steps
            # 三次贝塞尔曲线
            x = (
                (1 - t) ** 3 * prev_x
                + 3 * (1 - t) ** 2 * t * ctrl1_x
                + 3 * (1 - t) * t ** 2 * ctrl2_x
                + t ** 3 * target_x
            )
            y = (
                (1 - t) ** 3 * prev_y
                + 3 * (1 - t) ** 2 * t * ctrl1_y
                + 3 * (1 - t) * t ** 2 * ctrl2_y
                + t ** 3 * target_y
            )
            page.mouse.move(x, y)
            time.sleep(random.uniform(0.005, 0.02))
        prev_x, prev_y = target_x, target_y
    except Exception:
        # 鼠标轨迹模拟失败不影响采集结果，但排查「疑似机器人」时要能看到
        logger.debug("鼠标轨迹模拟失败", exc_info=True)


def human_scroll(page, scrolls: int = None, direction: str = "down") -> None:
    """
    模拟人类滚动行为：小步多次 + 偶尔大步 + 随机停顿
    """
    if scrolls is None:
        scrolls = random.randint(2, 5)

    for _ in range(scrolls):
        # 小步滚动
        delta = random.randint(100, 400)
        if direction == "up":
            delta = -delta
        try:
            page.mouse.wheel(0, delta)
        except Exception:
            # 兼容旧版 API
            try:
                page.evaluate(f"window.scrollBy(0, {delta})")
            except Exception:
                logger.debug("human_scroll 处忽略异常", exc_info=True)
        time.sleep(random.uniform(0.3, 0.8))

    # 偶尔大步
    if random.random() < 0.3:
        delta = random.randint(500, 1000)
        if direction == "up":
            delta = -delta
        try:
            page.mouse.wheel(0, delta)
        except Exception:
            try:
                page.evaluate(f"window.scrollBy(0, {delta})")
            except Exception:
                logger.debug("human_scroll 处忽略异常", exc_info=True)
        time.sleep(random.uniform(0.5, 1.0))


def human_click_with_delay(page, selector: str, timeout: int = 5000) -> bool:
    """
    模拟人类点击：先移动鼠标到元素附近 → 短暂停留 → 点击
    """
    try:
        el = page.wait_for_selector(selector, timeout=timeout)
        if not el:
            return False
        # 移动到元素附近
        box = el.bounding_box()
        if box:
            offset_x = random.uniform(-5, 5)
            offset_y = random.uniform(-5, 5)
            # 同步版的鼠标移动（直接用 mouse API）
            page.mouse.move(
                box["x"] + box["width"] / 2 + offset_x,
                box["y"] + box["height"] / 2 + offset_y,
            )
            time.sleep(random.uniform(0.1, 0.3))
        el.click()
        time.sleep(random.uniform(0.3, 0.8))
        return True
    except Exception:
        return False


def human_type(page, text: str, selector: Optional[str] = None) -> None:
    """
    模拟人类键盘输入：每个字符间隔随机
    """
    try:
        if selector:
            el = page.wait_for_selector(selector, timeout=5000)
            if el:
                el.click()
                time.sleep(random.uniform(0.2, 0.5))
        for char in text:
            page.keyboard.type(char)
            time.sleep(random.uniform(0.05, 0.2))
    except Exception:
        logger.debug("human_type 处忽略异常", exc_info=True)


def random_action_batch(page) -> None:
    """
    随机执行一组"无意义"动作，让浏览器看起来更像有人在用。
    可在采集间隔期调用。
    """
    actions = [human_scroll, lambda p: _move_once(p)]
    for _ in range(random.randint(1, 3)):
        random.choice(actions)(page)
        time.sleep(random.uniform(0.5, 1.5))


def _move_once(page) -> None:
    """同步版单次鼠标移动（不依赖 async）"""
    try:
        viewport = page.viewport_size or {"width": 1280, "height": 800}
        target_x = random.randint(50, viewport["width"] - 50)
        target_y = random.randint(50, viewport["height"] - 50)
        # 简化轨迹：3-5 步移动
        steps = random.randint(3, 5)
        prev_x, prev_y = random.randint(0, 100), random.randint(0, 100)
        for i in range(steps + 1):
            t = i / steps
            x = prev_x + (target_x - prev_x) * t
            y = prev_y + (target_y - prev_y) * t
            page.mouse.move(x, y)
            time.sleep(random.uniform(0.02, 0.06))
    except Exception:
        logger.debug("_move_once 处忽略异常", exc_info=True)
