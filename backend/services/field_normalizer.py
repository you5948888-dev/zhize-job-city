# -*- coding: utf-8 -*-
"""
字段标准化解析器
参考 51job-spider / boss-zhipin-scraper 的字段清洗最佳实践，
统一薪资 / 学历 / 经验 / 公司规模 等异构表达。

输出结构化字段，便于 RAG embedding 加权、统计图表、前端筛选。
"""
import re
from typing import Tuple, Optional


# ===== 薪资解析 =====

def parse_salary_raw(salary_text: str) -> Tuple[Optional[int], Optional[int], str, int]:
    """
    解析薪资字符串（展示口径，保留原始单位，不做月薪折算）。
    返回 (min, max, unit, months)
    - unit: "月" / "天" / "年" / ""
    - months: 14薪/13薪 等，默认 12

    支持的格式：
      - "15-25K/月" "15k-25k" "15000-25000元/月"
      - "200-300元/天" "200/天"
      - "15K·14薪" "15-25K·14薪"
      - "面议" "" "薪资面议"

    与 services.salary_parser.parse_salary 的区别（两者不可混用）：
      - salary_parser.parse_salary：入库口径，一律折算成月薪（日薪 ×21.75），返回 3 元组
      - 本函数：展示口径，日薪保持原始日值，返回 4 元组（多一个 months）
    """
    if not salary_text:
        return None, None, "", 12
    text = salary_text.strip().replace(" ", "").lower()

    if "面议" in text or text in ("", "-"):
        return None, None, "", 12

    months = 12
    # 14薪/13薪
    m = re.search(r"[·\*](\d+)薪", text)
    if m:
        months = int(m.group(1))
        text = text[:m.start()]

    # 按天
    if "/天" in text or "/日" in text or "元/天" in text or "元/日" in text:
        nums = re.findall(r"(\d+\.?\d*)", text.replace("元/天", "").replace("元/日", "").replace("/天", "").replace("/日", ""))
        if len(nums) >= 2:
            return int(float(nums[0])), int(float(nums[1])), "天", months
        elif len(nums) == 1:
            v = int(float(nums[0]))
            return v, v, "天", months

    # 按月（含 K 单位）
    if "/月" in text or "k" in text or "元/月" in text or "k/月" in text:
        nums = re.findall(r"(\d+\.?\d*)", text.replace("k/月", "").replace("k", "").replace("元/月", "").replace("/月", "").replace(",", ""))
        if len(nums) >= 2:
            mn, mx = float(nums[0]), float(nums[1])
            # K 单位
            if "k" in text or mn < 1000:
                mn *= 1000
                mx *= 1000
            return int(mn), int(mx), "月", months
        elif len(nums) == 1:
            v = float(nums[0])
            if "k" in text or v < 1000:
                v *= 1000
            return int(v), int(v), "月", months

    # 按年
    if "/年" in text or "万/年" in text:
        nums = re.findall(r"(\d+\.?\d*)", text.replace("万/年", "").replace("/年", ""))
        if len(nums) >= 2:
            mn, mx = float(nums[0]), float(nums[1])
            if "万" in text:
                mn *= 10000
                mx *= 10000
            return int(mn / 12), int(mx / 12), "月", months

    # 兜底：纯数字范围
    nums = re.findall(r"(\d+\.?\d*)", text)
    if len(nums) >= 2:
        mn, mx = float(nums[0]), float(nums[1])
        if mn < 1000:
            mn *= 1000
            mx *= 1000
        return int(mn), int(mx), "月", months
    if len(nums) == 1:
        v = float(nums[0])
        if v < 1000:
            v *= 1000
        return int(v), int(v), "月", months

    return None, None, "", 12


def normalize_salary_range(salary_text: str) -> str:
    """标准化薪资为展示文本 '15-25K/月·14薪' 或 '200-300元/天'"""
    mn, mx, unit, months = parse_salary_raw(salary_text)
    if mn is None:
        return salary_text or "面议"
    # 日薪：保持元为单位，不做 K 换算
    if unit == "天":
        if mn == mx:
            base = f"{mn}元"
        else:
            base = f"{mn}-{mx}元"
        return f"{base}/天"
    # 月薪/年薪：转 K 显示
    if mn == mx:
        base = f"{mn // 1000}K"
    else:
        base = f"{mn // 1000}-{mx // 1000}K"
    suffix = f"·{months}薪" if months != 12 else ""
    return f"{base}/{unit}{suffix}" if unit else f"{base}{suffix}"


# ===== 学历标准化 =====

# 学历优先级映射：原始表达 → 标准化
# 匹配时按 key 长度降序（见 normalize_education），无需手工维护顺序
EDUCATION_MAP = {
    "不限": "不限",
    "无": "不限",
    "学历不限": "不限",
    "初中": "初中",
    "中技": "中技",
    "高中": "高中",
    "中专": "中专",
    "职高": "高中",
    "职业高中": "高中",
    "大专": "大专",
    "专科": "大专",
    "高职": "大专",
    "大专以上": "大专",
    "本科": "本科",
    "本科以上": "本科",
    "统招本科": "本科",
    "学士": "本科",
    "bachelor": "本科",
    "硕士": "硕士",
    "硕士研究生": "硕士",
    "研究生": "硕士",
    "硕士以上": "硕士",
    "master": "硕士",
    "博士": "博士",
    "博士研究生": "博士",
    "博士以上": "博士",
    "phd": "博士",
}


def normalize_education(text: str) -> str:
    """
    标准化学历。

    按 key 长度降序做子串匹配：否则 "博士研究生" 会先被 "研究生" 命中，
    被误判成硕士。
    """
    if not text:
        return "不限"
    text = text.strip().replace(" ", "")
    if text in EDUCATION_MAP:
        return EDUCATION_MAP[text]
    for k in sorted(EDUCATION_MAP, key=len, reverse=True):
        if k in text.lower():
            return EDUCATION_MAP[k]
    return text


# ===== 经验标准化 =====

def normalize_experience(exp_text: str) -> str:
    """
    标准化经验为展示文本。

    区间必须看上界：旧实现只取第一个数字，"1-3年" 被归成 "1年以下"、
    "3-5年" 归成 "1-3年"、"5-10年" 归成 "3-5年"、"10年以上" 归成 "5-10年"，
    整个筛选分布整体下移一档；单数字（"3年"）仍按自身分桶。
    返回: "在校" / "应届" / "1年以下" / "1-3年" / "3-5年" / "5-10年" / "10年以上" / "不限"
    """
    if not exp_text:
        return "不限"
    text = exp_text.strip()
    if "在校" in text:
        return "在校"
    if "应届" in text:
        return "应届"
    if any(kw in text for kw in ["无需经验", "经验不限", "不限"]):
        return "应届"

    # 提取数字（兼容小数）
    nums = re.findall(r"(\d+(?:\.\d+)?)", text)
    if not nums:
        return text

    # "10年以上" / "3年及以上" 是下限语义，按门槛落到对应桶；
    # 不能按单数字的 <=10 规则吃掉，否则 "10年以上" 永远筛不出来
    if "以上" in text and len(nums) == 1:
        n = int(float(nums[0]))
        if n >= 10:
            return "10年以上"
        if n >= 5:
            return "5-10年"
        if n >= 3:
            return "3-5年"
        if n >= 1:
            return "1-3年"
        return "1年以下"

    # 区间取上限（1-3年 → 1-3年，3-5年 → 3-5年，5-10年 → 5-10年）；
    # 单值按自身（3年 → 1-3年，与旧行为一致）
    n = int(float(nums[1])) if len(nums) >= 2 else int(float(nums[0]))
    if n <= 1:
        return "1年以下"
    if n <= 3:
        return "1-3年"
    if n <= 5:
        return "3-5年"
    if n <= 10:
        return "5-10年"
    return "10年以上"


# ===== 公司规模标准化 =====

def normalize_company_size(size_text: str) -> str:
    """标准化公司规模"""
    if not size_text:
        return "未知"
    text = size_text.strip().replace(" ", "")
    if "少于" in text or "20人以下" in text or "0-20" in text:
        return "少于20人"
    if "20-99" in text or "20-100" in text:
        return "20-99人"
    if "100-499" in text or "100-500" in text:
        return "100-499人"
    if "500-999" in text or "500-1000" in text:
        return "500-999人"
    if "1000-9999" in text or "1000-10000" in text:
        return "1000-9999人"
    if "10000" in text or "万" in text:
        return "10000人以上"
    return text


# ===== 综合标准化入口 =====

def normalize_all(row: dict) -> dict:
    """对岗位行做全字段标准化（原地修改并返回）"""
    salary = row.get("salary", "") or ""
    mn, mx, unit, months = parse_salary_raw(salary)
    row["salary_min"] = mn
    row["salary_max"] = mx
    row["salary_unit"] = unit
    row["salary_months"] = months
    row["salary_display"] = normalize_salary_range(salary)

    row["education"] = normalize_education(row.get("education", ""))
    row["experience"] = normalize_experience(row.get("experience", ""))
    row["company_size"] = normalize_company_size(row.get("company_size", ""))
    return row
