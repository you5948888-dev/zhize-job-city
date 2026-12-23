# -*- coding: utf-8 -*-
"""岗位发布日期解析（差距 #45）。

背景：`jobs.publish_date` 是 `String(50)`，各平台往上写什么的都有——
`2026-07-01`、`7月27日`、`刚刚`、`3天前`、`面议`。以前没有任何代码读它，
所以「按发布日期判断过期」这件事一直做不了，清理只能按 `created_at`（入库时间）。

第 38 轮取证发现更关键的事实：**636 行里只有 28 行（4.4%）有发布日期**，
且现有值全是标准 `YYYY-MM-DD`。所以本模块的定位是两件事：

1. 提供一个**保守**的解析器：认得出就返回 `date`，认不出返回 `None`。
   `None` 不等于「没有」，而是「不知道」——调用方必须显式决定怎么处理未知值，
   绝不能当成「很早以前」批量清掉。
2. 让覆盖率**可观测**（见 `job_service.publish_date_coverage`）：
   只有 4.4% 有日期时，按发布日期清理等于放弃 96% 的岗位 ——
   这个事实必须写在用户看到的地方，而不是藏在代码里。

刻意不做：不做模糊猜测（`上个月`、`近期`、`N 周前`）。猜错的代价是删掉有效岗位，
而「不知道」的代价只是回退到入库时间——两者不对称。
"""
import re
from datetime import date, timedelta
from typing import Optional

# 明确「没有日期含义」的占位值：这些是平台写死的文案，不是格式问题
_NULL_VALUES = {
    "", "面议", "不限", "不限时间", "长期", "长期有效", "长期招聘",
    "招满即止", "招满为止", "持续招聘", "随时到岗",
    "-", "—", "/", "未知", "暂无", "nan", "none", "null",
}

# 「今天」
_TODAY_WORDS = {"今天", "今日", "刚刚", "即时", "刚刚发布", "今日发布"}

# 「昨天」
_YESTERDAY_WORDS = {"昨天", "昨日", "昨天发布", "昨日发布"}

# 2026-07-01 / 2026/7/1 / 2026.07.01 / 2026年7月1日 / 带时间戳
_ISO_LIKE_RE = re.compile(
    r"^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?(?:[ T].*)?$"
)

# 7月1日 / 07-01 / 7.1（缺年份）
_MONTH_DAY_RE = re.compile(r"^(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?$")

# 3天前
_REL_DAYS_RE = re.compile(r"^(\d+)\s*天前$")

# 5小时前 / 30分钟前 —— 同一天
_REL_SMALL_RE = re.compile(r"^(\d+)\s*(?:小时|分钟|秒)前$")


def parse_publish_date(text, today: Optional[date] = None) -> Optional[date]:
    """
    把平台原文解析成 `date`；认不出返回 `None`。

    `today` 可注入，便于测试「12月31日」在跨年时归到哪一年。
    """
    if text is None:
        return None

    raw = str(text).strip().replace("\u3000", " ")
    if raw.lower() in _NULL_VALUES:
        return None

    today = today or date.today()

    if raw in _TODAY_WORDS:
        return today
    if raw in _YESTERDAY_WORDS:
        return today - timedelta(days=1)

    match = _REL_DAYS_RE.match(raw)
    if match:
        days = int(match.group(1))
        # 「0天前」等价今天；负数不可能，防御一下
        return today - timedelta(days=max(days, 0))

    if _REL_SMALL_RE.match(raw):
        return today

    match = _ISO_LIKE_RE.match(raw)
    if match:
        year, month, day = (int(match.group(i)) for i in (1, 2, 3))
        try:
            return date(year, month, day)
        except ValueError:
            # 2026-02-30 这种：脏值，按「不知道」处理
            return None

    match = _MONTH_DAY_RE.match(raw)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        try:
            candidate = date(today.year, month, day)
        except ValueError:
            return None
        # 招聘站的「12月20日」在次年 1 月看到时，指的是去年
        if candidate > today:
            try:
                return date(today.year - 1, month, day)
            except ValueError:
                return None
        return candidate

    return None


def format_publish_date(text, today: Optional[date] = None) -> Optional[str]:
    """解析并格式化为 `YYYY-MM-DD`；认不出返回 None（供迁移/回填使用）。"""
    parsed = parse_publish_date(text, today=today)
    return parsed.isoformat() if parsed else None


# 详情页正文里夹带的发布时间/刷新时间（第 45 轮，差距 #47）。
# 实测实习僧详情页正文头部形如「大客户代表实习生 2023-11-15 19:10:04 刷新 250-300/天」，
# 库内 20 条有正文的实习僧岗位 20/20 含这个时间，但爬虫只把正文存进 description，
# publish_date 一直是空串。只认「日期+时分秒+刷新/发布/更新」或显式标签，
# 不把「截止日期：2026-09-30」或正文里随口提到的日期当成发布日期。
_TEXT_DATETIME_KEYWORD_RE = re.compile(
    r"(?P<date>\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?)"
    r"\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:刷新|发布|更新)(?=\s|$|[，,。；;])"
)
_TEXT_LABELED_DATE_RE = re.compile(
    r"(?:发布于|发布时间|发布日期|更新于|更新时间|更新日期|刷新时间)"
    r"\s*[:：]?\s*(?P<date>\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?)"
)


def extract_publish_date_from_text(text) -> Optional[str]:
    """从详情页正文里提取明确的发布/刷新日期，返回 `YYYY-MM-DD` 或 None。

    只取第一个能解析成功的明确日期；找不到或日期非法返回 None（不猜）。
    """
    if not text:
        return None
    raw = str(text)
    for pattern in (_TEXT_DATETIME_KEYWORD_RE, _TEXT_LABELED_DATE_RE):
        for match in pattern.finditer(raw):
            formatted = format_publish_date(match.group("date"))
            if formatted:
                return formatted
    return None
