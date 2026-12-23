# -*- coding: utf-8 -*-
"""
平台级反检测配置模块
为每个招聘平台定制独立的反检测策略，包括：
  1. 风控关键词（不同平台风控信号不同）
  2. 采集节奏参数（翻页间隔、长停顿频率）
  3. 行为模拟强度（鼠标移动、滚动、随机动作）
  4. 详情页反爬策略（仅猎聘需要）
"""
import random
import time
from dataclasses import dataclass, field
from typing import List, Tuple, Optional


@dataclass
class PlatformAntiDetectConfig:
    """平台反检测配置"""
    platform_name: str
    
    # ===== 风控检测 =====
    risk_url_keywords: List[str] = field(default_factory=lambda: ["login", "signin", "passport", "verify", "captcha"])
    risk_page_text: List[str] = field(default_factory=lambda: ["安全验证", "验证码", "滑块", "请登录", "登录失效", "账号异常"])
    risk_sample_length: int = 500  # 采样页面文本长度
    
    # ===== 采集节奏 =====
    page_interval_min: float = 2.0  # 翻页最小间隔（秒）
    page_interval_max: float = 4.0  # 翻页最大间隔（秒）
    long_pause_interval: int = 5  # 每 N 页插入一次长停顿
    long_pause_min: float = 10.0  # 长停顿最小秒数
    long_pause_max: float = 20.0  # 长停顿最大秒数
    city_switch_delay_min: float = 3.0  # 城市切换最小延迟
    city_switch_delay_max: float = 6.0  # 城市切换最大延迟
    keyword_switch_delay_min: float = 5.0  # 关键词切换最小延迟
    keyword_switch_delay_max: float = 10.0  # 关键词切换最大延迟
    
    # ===== 行为模拟强度 =====
    mouse_move_enabled: bool = True  # 是否启用鼠标移动模拟
    scroll_enabled: bool = True  # 是否启用滚动模拟
    random_idle_actions: bool = True  # 是否启用随机闲置动作
    idle_action_probability: float = 0.3  # 触发闲置动作的概率
    
    # ===== 详情页反爬（仅猎聘） =====
    detail_page_enabled: bool = False  # 是否启用详情页采集
    max_detail_per_run: int = 15  # 单次采集最多访问详情页数量
    detail_interval_min: float = 3.0  # 详情页访问最小间隔
    detail_interval_max: float = 6.0  # 详情页访问最大间隔
    detail_long_pause_interval: int = 5  # 每 N 个详情页插入长停顿
    detail_long_pause_min: float = 10.0  # 详情页长停顿最小秒数
    detail_long_pause_max: float = 20.0  # 详情页长停顿最大秒数
    
    # ===== Referer 伪装 =====
    use_referer: bool = True  # 是否使用 Referer 头
    
    def get_page_interval(self) -> float:
        """获取随机翻页间隔"""
        base = random.uniform(self.page_interval_min, self.page_interval_max)
        # 添加 ±30% 抖动
        jitter = base * random.uniform(-0.3, 0.3)
        return max(1.0, base + jitter)
    
    def should_long_pause(self, page_count: int) -> bool:
        """判断是否应该插入长停顿"""
        return page_count > 0 and page_count % self.long_pause_interval == 0
    
    def get_long_pause_duration(self) -> float:
        """获取长停顿时长"""
        return random.uniform(self.long_pause_min, self.long_pause_max)
    
    def get_city_switch_delay(self) -> float:
        """获取城市切换延迟"""
        return random.uniform(self.city_switch_delay_min, self.city_switch_delay_max)
    
    def get_keyword_switch_delay(self) -> float:
        """获取关键词切换延迟"""
        return random.uniform(self.keyword_switch_delay_min, self.keyword_switch_delay_max)
    
    def should_idle_action(self) -> bool:
        """判断是否执行闲置动作"""
        return self.random_idle_actions and random.random() < self.idle_action_probability
    
    def get_detail_interval(self) -> float:
        """获取详情页访问间隔"""
        return random.uniform(self.detail_interval_min, self.detail_interval_max)
    
    def should_detail_long_pause(self, detail_count: int) -> bool:
        """判断详情页是否应该插入长停顿"""
        return detail_count > 0 and detail_count % self.detail_long_pause_interval == 0
    
    def get_detail_long_pause_duration(self) -> float:
        """获取详情页长停顿时长"""
        return random.uniform(self.detail_long_pause_min, self.detail_long_pause_max)


# ===== 各平台反检测配置 =====

# BOSS直聘：反爬最强，靠账号风控（非技术检测）
# - 不使用 UA 伪装（Cookie 与 UA 绑定）
# - 不使用 Stealth JS 注入（DrissionPage 自带）
# - 靠 API 监听 + 登录态复用
# - 风控熔断是关键
BOSS_CONFIG = PlatformAntiDetectConfig(
    platform_name="BOSS直聘",
    risk_url_keywords=["login", "verify", "captcha", "safe"],
    risk_page_text=["安全验证", "验证码", "滑块", "拖动", "异常", "登录失效", "账号被封", "访问频繁", "请稍后再试"],
    page_interval_min=2.0,
    page_interval_max=3.0,
    long_pause_interval=5,
    long_pause_min=10.0,
    long_pause_max=20.0,
    city_switch_delay_min=3.0,
    city_switch_delay_max=5.0,
    keyword_switch_delay_min=5.0,
    keyword_switch_delay_max=8.0,
    mouse_move_enabled=False,  # DrissionPage 不需要
    scroll_enabled=True,  # 仅用于触发翻页
    random_idle_actions=True,
    idle_action_probability=0.2,  # 较低概率，减少触发风控
    detail_page_enabled=False,
    use_referer=False,  # API 模式不需要
)

# 猎聘：详情页风控强
# - DOM 模式 + 详情页技能提取
# - 详情页需要五层反检测策略
# - 列表页使用基类默认反检测
LIEPIN_CONFIG = PlatformAntiDetectConfig(
    platform_name="猎聘",
    risk_url_keywords=["login", "signin", "passport", "verify", "captcha"],
    risk_page_text=["安全验证", "验证码", "滑块", "请登录", "登录失效", "账号异常", "访问过于频繁"],
    page_interval_min=3.0,
    page_interval_max=5.0,
    long_pause_interval=5,
    long_pause_min=15.0,
    long_pause_max=25.0,
    city_switch_delay_min=5.0,
    city_switch_delay_max=8.0,
    keyword_switch_delay_min=8.0,
    keyword_switch_delay_max=15.0,
    mouse_move_enabled=True,
    scroll_enabled=True,
    random_idle_actions=True,
    idle_action_probability=0.4,
    # 详情页反爬配置
    detail_page_enabled=True,
    max_detail_per_run=15,
    detail_interval_min=3.0,
    detail_interval_max=6.0,
    detail_long_pause_interval=5,
    detail_long_pause_min=10.0,
    detail_long_pause_max=20.0,
    use_referer=True,
)

# 智联招聘：中等风控
# - DOM 模式
# - 安全验证页需要特殊处理
ZHILIAN_CONFIG = PlatformAntiDetectConfig(
    platform_name="智联",
    risk_url_keywords=["login", "signin", "passport", "verify", "captcha", "safe-check"],
    risk_page_text=["安全验证", "验证码", "滑块", "请登录", "登录失效", "账号异常"],
    page_interval_min=2.5,
    page_interval_max=4.5,
    long_pause_interval=5,
    long_pause_min=12.0,
    long_pause_max=20.0,
    city_switch_delay_min=3.0,
    city_switch_delay_max=6.0,
    keyword_switch_delay_min=5.0,
    keyword_switch_delay_max=10.0,
    mouse_move_enabled=True,
    scroll_enabled=True,
    random_idle_actions=True,
    idle_action_probability=0.3,
    detail_page_enabled=False,
    use_referer=True,
)

# 前程无忧：中等风控
# - API 拦截模式
# - 翻页点击选择器特殊
QIANCHENG_CONFIG = PlatformAntiDetectConfig(
    platform_name="前程无忧",
    risk_url_keywords=["login", "signin", "passport", "verify", "captcha"],
    risk_page_text=["安全验证", "验证码", "滑块", "请登录", "登录失效", "账号异常"],
    page_interval_min=2.5,
    page_interval_max=4.5,
    long_pause_interval=5,
    long_pause_min=12.0,
    long_pause_max=20.0,
    city_switch_delay_min=3.0,
    city_switch_delay_max=6.0,
    keyword_switch_delay_min=5.0,
    keyword_switch_delay_max=10.0,
    mouse_move_enabled=True,
    scroll_enabled=True,
    random_idle_actions=True,
    idle_action_probability=0.3,
    detail_page_enabled=False,
    use_referer=True,
)

# 牛客：风控较弱
# - DOM 模式
# - 无需登录
# - 反检测强度可以较低
NOWCODER_CONFIG = PlatformAntiDetectConfig(
    platform_name="牛客",
    risk_url_keywords=["login", "signin", "passport", "verify", "captcha"],
    risk_page_text=["安全验证", "验证码", "滑块", "请登录"],
    page_interval_min=2.0,
    page_interval_max=4.0,
    long_pause_interval=6,
    long_pause_min=8.0,
    long_pause_max=15.0,
    city_switch_delay_min=2.0,
    city_switch_delay_max=5.0,
    keyword_switch_delay_min=3.0,
    keyword_switch_delay_max=8.0,
    mouse_move_enabled=True,
    scroll_enabled=True,
    random_idle_actions=True,
    idle_action_probability=0.2,
    detail_page_enabled=False,
    use_referer=True,
)

# 实习僧：风控较弱
# - DOM 模式
# - 无需登录
# - 反检测强度可以较低
SHIXISENG_CONFIG = PlatformAntiDetectConfig(
    platform_name="实习僧",
    risk_url_keywords=["login", "signin", "passport", "verify", "captcha"],
    risk_page_text=["安全验证", "验证码", "滑块", "请登录"],
    page_interval_min=2.0,
    page_interval_max=4.0,
    long_pause_interval=6,
    long_pause_min=8.0,
    long_pause_max=15.0,
    city_switch_delay_min=2.0,
    city_switch_delay_max=5.0,
    keyword_switch_delay_min=3.0,
    keyword_switch_delay_max=8.0,
    mouse_move_enabled=True,
    scroll_enabled=True,
    random_idle_actions=True,
    idle_action_probability=0.2,
    detail_page_enabled=False,
    use_referer=True,
)

# 平台配置映射表
PLATFORM_CONFIGS = {
    "BOSS直聘": BOSS_CONFIG,
    "猎聘": LIEPIN_CONFIG,
    "智联": ZHILIAN_CONFIG,
    "前程无忧": QIANCHENG_CONFIG,
    "牛客": NOWCODER_CONFIG,
    "实习僧": SHIXISENG_CONFIG,
}


def get_platform_config(platform_name: str) -> PlatformAntiDetectConfig:
    """获取平台反检测配置，默认返回中等强度配置"""
    return PLATFORM_CONFIGS.get(platform_name, ZHILIAN_CONFIG)
