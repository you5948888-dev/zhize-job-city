# -*- coding: utf-8 -*-
"""
薪资解析工具 - 将各种薪资文本统一换算为 元/月

支持格式示例:
  "200-300元/天"  →  月薪 = 日薪 × 21.75
  "4-8K/月"       →  月薪 = 4000-8000
  "15-25万/年"    →  月薪 = 万×10000÷12
  "4-8K·13薪"     →  月薪 = 4000-8000（额外年薪月数单独记录）
  "面议"          →  None, None
"""
import re
from typing import Optional, Tuple


def parse_salary(salary_text: str) -> Tuple[Optional[float], Optional[float], Optional[str], int]:
    """
    解析薪资文本。

    Returns:
        (salary_min, salary_max, salary_unit, months)
        salary_min/max 为**月基薪**（元），salary_unit 为原始单位（天/月/年），
        months 为年发薪月数（默认 12；文本写「·13薪」则为 13）。
        年薪口径（salary_unit == "年"）固定回 12：年包总额已是全年实发，
        再乘 N/12 就是重复计算。
        无法解析时返回 (None, None, None, 12)。

    为什么必须把 months 一起返回：`salary_min/max` 只是月基薪，
    「30-50K·13薪」的年包比「30-50K」高 8.3%。报告的 2 段此前写着
    「发薪月数已折算为月等效」—— 月数不返回，那句话就是假的。
    """
    if not salary_text or salary_text.strip() in ("面议", "薪资面议", ""):
        return None, None, None, 12

    text = salary_text.strip().replace(" ", "").replace("—", "-").replace("–", "-").replace("至", "-")

    # 匹配 "N薪" (如 13薪, 14薪)
    # 12~24 之外视为误匹配：原文里「薪」可能出现两次（「13薪 · 薪资面议」），
    # 也可能出现「月薪8000」里的数字 —— 用区间把它挡住
    bonus_months = 12
    bonus_match = re.search(r"(\d+)\s*薪", text)
    if bonus_match:
        months = int(bonus_match.group(1))
        if 12 <= months <= 24:
            bonus_months = months

    # 模式1: "200-300元/天" 或 "200-300/天"
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-]\s*(\d+(?:\.\d+)?)\s*元?\s*/\s*天", text)
    if m:
        daily_min = float(m.group(1))
        daily_max = float(m.group(2))
        monthly_min = round(daily_min * 21.75, 1)
        monthly_max = round(daily_max * 21.75, 1)
        return monthly_min, monthly_max, "天", bonus_months

    # 模式2: "4-8K/月" / "4K-8K/月" / "15K-25K"
    # 左端单位可有可无，右端必须带 K/千 作为锚点，
    # 这样既能覆盖 "4-8K" 也能覆盖 "15K-25K"，又不会误吃 "1-2万"
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*[Kk千]?\s*[-~]\s*(\d+(?:\.\d+)?)\s*[Kk千]",
        text,
    )
    if m:
        low_num = float(m.group(1))
        high_num = float(m.group(2))
        # 数字 >= 1000 时不 × 1000（如 "18000-38000K" 中 18000 已是元单位，K 是冗余后缀）
        # 数字 < 1000 时 × 1000（如 "4-8K" → 4000-8000）
        low = low_num if low_num >= 1000 else low_num * 1000
        high = high_num if high_num >= 1000 else high_num * 1000
        return low, high, "月", bonus_months

    # 模式3: 带"万"的薪资。
    #
    # ⚠️ 这里必须区分「月薪」还是「年薪」：
    #   原正则写成 r"...万\s*/?\s*年?"，"年?" 是可选的，
    #   于是 "1-2万"（招聘里绝大多数指月薪）也被当成年薪 ÷12，
    #   得出 833/1666 元/月 —— 典型的量级错误。
    #   只有明确出现 年薪/年包/每年//年 时才按年薪折算。
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-~]\s*(\d+(?:\.\d+)?)\s*万", text)
    if m:
        low_wan = float(m.group(1))
        high_wan = float(m.group(2))
        is_annual = bool(re.search(r"/\s*年|每年|年薪|年包|万\s*/\s*年|万每年", text))
        if is_annual:
            # 年薪口径下总额已是全年实发，再按「N薪」折算就是重复计算：
            # 这里固定回 12，让 statistics 的 months/12 折算因子为 1
            return (round(low_wan * 10000 / 12, 1), round(high_wan * 10000 / 12, 1),
                    "年", 12)
        return round(low_wan * 10000, 1), round(high_wan * 10000, 1), "月", bonus_months

    # 模式3b: 混合单位区间 "7千-1.4万"（真实数据里存在）
    # 必须先于"单个万"处理，否则右半截会被单独抓出来，丢掉左半截
    m = re.search(r"(\d+(?:\.\d+)?)\s*千\s*[-~]\s*(\d+(?:\.\d+)?)\s*万", text)
    if m:
        low = float(m.group(1)) * 1000
        high = float(m.group(2)) * 10000
        return round(low, 1), round(high, 1), "月", bonus_months

    # 模式3c: 单个"1.5万"。仅在文本不存在区间时使用，
    # 否则 "7千-1.4万" 这类会被误判成 (14000, 14000)
    if "-" not in text and "~" not in text:
        m = re.search(r"(\d+(?:\.\d+)?)\s*万", text)
        if m:
            wan = float(m.group(1))
            if re.search(r"/\s*年|每年|年薪|年包|万每年", text):
                return (round(wan * 10000 / 12, 1), round(wan * 10000 / 12, 1),
                        "年", 12)
            return round(wan * 10000, 1), round(wan * 10000, 1), "月", bonus_months

    # 模式4: "8000-15000/月" (纯数字)
    m = re.search(r"(\d+)\s*[-]\s*(\d+)\s*/\s*月", text)
    if m:
        return float(m.group(1)), float(m.group(2)), "月", bonus_months

    # 模式5: "8000-15000元/月"
    m = re.search(r"(\d+)\s*[-]\s*(\d+)\s*元?\s*/\s*月", text)
    if m:
        return float(m.group(1)), float(m.group(2)), "月", bonus_months

    # 模式4b: "6000-8000元"（纯数字区间 + 元，既没有 K/千 锚点，也没有「/月」）
    # 实测 2 条「6000-8000元·13薪」正是这种形态：上面的分支全都对不上，
    # 直接落到 return None —— 这不是「差一点」，是整条数据从统计里消失。
    # 用 {4,} 限定四位以上，挡住「1-2」这类短数字，避免误吃
    m = re.search(r"(\d{4,})\s*[-~]\s*(\d{4,})\s*元?", text)
    if m:
        return float(m.group(1)), float(m.group(2)), "月", bonus_months

    return None, None, None, 12


def detect_job_type(
    title: str,
    description: str = "",
    salary_text: str = "",
    experience: str = "",
) -> str:
    """
    从岗位标题、描述、薪资、经验中检测**用工身份**。

    只回答「什么身份」，取值必须落在 JOB_TYPES 内。两个历史取值已在此归一：
      - 全职   → 社招（社招默认就是全职正式岗，显式写「全职」也是同一类）
      - 合同工 / 劳务派遣 → 外包（都是非正式编制/第三方用工，求职者心智一致）

    「远程」不在这里判定：工作地点是**另一个维度**，走 detect_work_mode()。
    混进本字段会互斥互吞——「远程实习」只能二选一，而真实答案是实习 + 远程。

    判定优先级：兼职 > 实习 > 外包 > 校招 > 社招（默认）
    """
    text = f"{title} {description}".lower()
    
    # ===== 第一步：兼职判定（优先级最高） =====
    parttime_keywords = [
        "兼职", "part-time", "parttime", "part time",
        "临时工", "日结", "周结", "小时工", "钟点工",
        "按小时", "按天结算", "灵活用工",
    ]
    for kw in parttime_keywords:
        if kw in text:
            return "兼职"
    
    # 薪资按小时计：基本是兼职
    if salary_text:
        salary_lower = salary_text.lower().replace(" ", "")
        if any(unit in salary_lower for unit in ["/小时", "元/时", "元/小时", "每小时"]):
            return "兼职"
    
    # ===== 第二步：实习判定 =====
    intern_keywords = [
        "实习", "实习生", "intern", "internship",
        "暑期实习", "日常实习", "寒假实习",
    ]
    for kw in intern_keywords:
        if kw in text:
            return "实习"
    
    # 薪资按天计且经验要求"在校"：实习
    if salary_text:
        salary_lower = salary_text.lower().replace(" ", "")
        if any(unit in salary_lower for unit in ["/天", "元/天", "/日", "元/日"]):
            if experience and "在校" in experience:
                return "实习"
    
    # ===== 第三步：外包/第三方用工判定 =====
    # 外包、外派、驻场、劳务派遣、合同工归为同一类：都不是用工方的正式编制。
    # 求职者筛「外包」时想看的是「这条是不是非正式编制」，法律形态细分留在原始文本里。
    outsourcing_keywords = [
        "外包", "外派", "驻场", "驻场开发",
        "人力外包", "项目外包", "技术外包",
        "劳务派遣", "派遣制", "派遣",
        "合同工", "合同制", "短期合同", "固定期限",
        "contractor", "项目制",
    ]
    for kw in outsourcing_keywords:
        if kw in text:
            return "外包"

    # 注意：刻意不收「短期」「临时」「contract」这类弱词。
    # 「短期内快速迭代」「临时方案」在正常 JD 里到处都是，收进来等于给误判白送。

    # ===== 第四步：校招判定 =====
    campus_keywords = [
        "校招", "应届", "应届生", "应届毕业生",
        "毕业生", "校园招聘", "春招", "秋招", "campus",
        "在校", "在校生", "毕业生优先",
    ]
    for kw in campus_keywords:
        if kw in text:
            return "校招"
    
    # 经验字段含"应届"或"在校"
    if experience:
        exp_text = experience.strip().lower()
        if "应届" in exp_text or "在校" in exp_text:
            return "校招"
    
    # ===== 第五步：默认社招 =====
    # 显式写「全职」的也落这里：社招默认就是全职正式岗，拆成两个值只会让人问
    # 「全职和社招有什么区别」，而答案是没有区别。
    return "社招"


def detect_work_mode(title: str, description: str = "") -> str:
    """
    检测**工作方式**（在哪儿上班），与 detect_job_type() 正交。

    对标 schema.org JobPosting.jobLocationType = TELECOMMUTE：
    远程从来不是 employmentType 的一个取值。国内 JD 里「远程」「居家」
    「混合办公」是高频筛选条件，必须单独成字段，否则会被用工身份吞掉。

    取值：现场（默认）/ 混合 / 远程
    """
    text = f"{title} {description}".lower()

    hybrid_keywords = [
        "混合办公", "混合remote", "弹性办公", "弹性工作",
        "每周居家", "每周远程", "部分远程", "hybrid",
    ]
    for kw in hybrid_keywords:
        if kw in text:
            return "混合"

    remote_keywords = [
        "远程", "remote", "居家办公", "在家办公", "线上办公",
        "wfh", "work from home", "分布式办公", "全远程",
    ]
    for kw in remote_keywords:
        if kw in text:
            return "远程"

    return "现场"


# ============ 两个正交维度：单一真源 ============
# 招聘数据建模里，「用工身份」与「工作方式」是两个独立维度：
#   - job_type  回答「什么身份」：实习 / 校招 / 社招 / 兼职 / 外包
#   - work_mode 回答「在哪上班」：现场 / 混合 / 远程
# 全项目只认这份枚举：后端筛选项、前端下拉、统计图都从这里取，
# 不要在 job_service / 前端再写一份（历史上三处各写各的，饼图有「外包」
# 而下拉没有，选出 0 条）。
JOB_TYPES = (
    "实习",
    "校招",
    "社招",
    "兼职",
    "外包",
)

WORK_MODES = (
    "现场",
    "混合",
    "远程",
)

# 旧版 job_type 的 8+1 个取值 → 现在的 5 个。
# 存量数据没重算之前，**读取（统计/筛选项）也必须过一遍**，否则饼图上
# 会同时出现「外包」和「合同工」两个语义相同的扇区。
_LEGACY_JOB_TYPE_ALIASES = {
    "全职": "社招",
    # 「远程」当年混进了身份字段。能落到远程分支，说明标题/描述里没有兼职、
    # 实习关键词，按默认身份（社招）兜底；工作方式交给 work_mode 重算。
    "远程": "社招",
    "合同工": "外包",
    "劳务派遣": "外包",
}


def canonical_job_type(value: str) -> str:
    """
    把任意来源的取值收敛到 JOB_TYPES（判定函数 / 入库 / 统计共用）。

    未知值原样返回，不静默改名 —— 真脏数据要能被看见，
    而不是被悄悄算进「社招」里。
    """
    if not value:
        return ""
    text = str(value).strip()
    return _LEGACY_JOB_TYPE_ALIASES.get(text, text)


def job_type_aliases(value: str) -> list:
    """
    某个规范类型在库里可能存在的全部写法（含规范名本身）。

    筛选「外包」时，存量数据里还躺着「合同工」「劳务派遣」两条，
    只按等值查会漏掉它们 —— 用户看到的下拉文案和实际命中集合必须一致。
    """
    canon = canonical_job_type(value)
    if not canon:
        return []
    return [canon, *[raw for raw, c in _LEGACY_JOB_TYPE_ALIASES.items() if c == canon]]

# 岗位类型描述
JOB_TYPE_DESCRIPTIONS = {
    "实习": "在校学生短期实践",
    "校招": "应届毕业生招聘",
    "社招": "社会招聘（默认，含全职正式岗）",
    "兼职": "非全职灵活用工",
    "外包": "外包/外派/驻场/派遣/合同制",
}


# 「没有单一城市归属」的取值。真实岗位，但归到哪个城市都错：
# 城市分布图里出现一根「全国」柱子毫无意义，按城市筛选时还会混进结果。
# 处理原则是**数据不删、统计排除**（同一套口径见 services/advisor/data/cities.py）。
_NON_CITY_VALUES = {
    "全国", "不限", "多地", "多个城市", "若干城市",
    "远程", "线上", "在家", "居家", "remote", "home",
    "未知", "其他", "其它", "面议", "-", "—", "/", "无",
}

# 只在「明显是行政区划后缀且去掉后还有字」时才剥，避免把「都市」剥成「都」
_CITY_SUFFIXES = ("特别行政区", "地区", "市")

_CITY_SEPARATORS = ("·", "|", "/", "-", "\u2010", "—", " ")


def is_city_value(city: str) -> bool:
    """是否为「可归属到单一城市」的取值（供统计与筛选项过滤用）。"""
    if not city:
        return False
    return city.strip().lower() not in _NON_CITY_VALUES


def normalize_city(city_str: str) -> tuple:
    """
    城市格式归一：'北京市·朝阳区' → ('北京', '朝阳区')

    ★ 写入与读取都要走这里：
      - 写入（crawl_service 入库）—— 同一城市只存一种写法
      - 读取（筛选项 / 城市分布统计）—— 兜住历史脏数据，两种写法合并计数

    只做保守处理：全角空格、分隔符、行政区划后缀。
    不做前缀匹配、不做别名联想 —— 把「南京路」并进「南京」比留一条脏值更糟。

    本函数**不判断**「是不是城市」，那是 is_city_value() 的事：
    「全国」要保持原样入库，只是统计时排除，不能篡改原始数据。
    """
    if not city_str:
        return "", ""
    text = str(city_str).replace("\u3000", " ").strip()
    if not text:
        return "", ""

    district = ""
    for sep in _CITY_SEPARATORS:
        if sep in text:
            head, _, tail = text.partition(sep)
            text, district = head.strip(), tail.strip()
            break

    for suffix in _CITY_SUFFIXES:
        if len(text) > len(suffix) and text.endswith(suffix):
            text = text[: -len(suffix)].strip()
            break

    return text, district


def parse_city(city_str: str) -> tuple:
    """兼容旧调用名，语义同 normalize_city()。"""
    return normalize_city(city_str)


def normalize_experience(exp_text: str) -> str:
    """
    标准化经验要求（写入侧口径；与 field_normalizer 共用同一套分桶逻辑）。

    空值返回 ""（不伪造经验要求）；区间按上界分桶、下限语义（"10年以上"）
    按门槛落桶，避免把 "1-3年" 归成 "1年以下"、把 "10年以上" 归成 "5-10年"。
    """
    if not exp_text:
        return ""
    from services.field_normalizer import normalize_experience as _normalize_experience
    return _normalize_experience(exp_text)


