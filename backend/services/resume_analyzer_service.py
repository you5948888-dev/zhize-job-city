# -*- coding: utf-8 -*-
"""
简历分析与优化服务
提供简历内容分析、技能匹配度计算、基于JD的简历优化建议
"""
import asyncio
import json
import re
from typing import Dict, List, Optional, Any, Tuple
from core.config import settings
from core.logger import get_logger
from services.llm.concurrency import llm_slot_sync
from services.llm.provider import get_provider

logger = get_logger(__name__)


# 技能词的「两侧不能是字母/数字/+#」边界。纯子串匹配会把 `Go` 判进 `Django`、`Google`，
# 把 `Java` 判进 `JavaScript`，于是简历写 Django 也被算作会 Go —— 技能数、评分一起虚高。
# `+#` 判进左边界是为了让 `C++` / `C#` 这类以符号结尾的技能词不被误切。
_SKILL_EDGE_BEFORE = r"(?<![A-Za-z0-9+#])"
_SKILL_EDGE_AFTER = r"(?![A-Za-z0-9+#])"


def _skill_present(skill: str, text: str) -> bool:
    """技能词是否作为一个独立词出现在文本里（中文技能按子串，两侧边界自然成立）。"""
    pattern = _SKILL_EDGE_BEFORE + re.escape(skill) + _SKILL_EDGE_AFTER
    return re.search(pattern, text, re.IGNORECASE) is not None


def _brief(exc: Exception, limit: int = 120) -> str:
    """异常摘要：给用户看的降级原因要带「为什么」，但不能把长堆栈塞进响应体。"""
    text = str(exc).strip() or type(exc).__name__
    return text[:limit]


def _coerce_skill_list(value: Any) -> List[str]:
    """把 LLM 返回的技能字段归一为去重后的非空字符串列表。

    模型可能把技能写成 "Python, Java" 字符串、[{"name": "Python"}] 或混入
    null / 数字：字符串会被逐字符当成技能标签（匹配率按字符算），非字符串项
    进入 re.escape 会抛 TypeError 让整次优化直接失败。
    """
    if isinstance(value, str):
        items = re.split(r"[,，、;；\n]+", value)
    elif isinstance(value, list):
        items = value
    else:
        return []
    out: List[str] = []
    seen = set()
    for item in items:
        if isinstance(item, dict):
            item = item.get("name") or item.get("skill")
        if not isinstance(item, str):
            continue
        name = item.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


# 前端折叠面板按这四个中文字段取值（见 ResumeOptimizer.vue）
_SUGGESTION_FIELDS = ("优化点", "当前问题", "优化建议", "示例表述")
_SECTION_FIELDS = ("skills_description", "project_description")


def _clean_text(value: Any) -> str:
    """把模型返回的字段值收成前端可安全渲染的字符串。

    None/容器/布尔一律丢弃（bool 是 int 子类要单独拦），数值转文本——
    否则 `[object Object]`、`True` 或嵌套数组会被直接插进模板。
    """
    if isinstance(value, str):
        return value.strip()
    if value is None or isinstance(value, (bool, list, dict, tuple, set)):
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _coerce_suggestions(value: Any) -> List[Dict[str, str]]:
    """把模型返回的优化建议归一成前端可直接渲染的对象数组。

    模型偶尔返回 `[null, "补 Python"]`、数字、嵌套对象或缺字段：
    原样下发会让 `suggestion.优化点` 读到 undefined 显示空白折叠标题，
    且列表非空还会被当成功结果、不标降级。
    """
    if not isinstance(value, list):
        return []
    out: List[Dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        normalized = {field: _clean_text(item.get(field)) for field in _SUGGESTION_FIELDS}
        if not any(normalized.values()):
            continue
        if not normalized["优化点"]:
            # 折叠面板标题取自「优化点」，缺字段时给中性标签而不是空标题
            normalized["优化点"] = "优化建议"
        out.append(normalized)
    return out


def _coerce_sections(value: Any) -> Dict[str, str]:
    """优化片段只认两个字符串字段，多余键与容器值一律丢弃。

    模型返回 `{}`、`{"foo": "bar"}` 或字段是对象时，原实现原样透出还标
    非降级；归一后两个字段都为空的响应由调用方判为不可解析并降级。
    """
    if not isinstance(value, dict):
        return {}
    out = {field: _clean_text(value.get(field)) for field in _SECTION_FIELDS}
    return out if any(out.values()) else {}


class ResumeAnalyzerService:
    """简历分析与优化服务"""
    
    def __init__(self):
        # get_provider 要求显式传模型名：此前漏传导致模块级单例在 import 阶段
        # 直接抛 TypeError，整个后端无法启动（只有真跑 import 才暴露）
        self.provider = get_provider(settings.RESUME_PARSE_MODEL)

    async def _llm_text(
        self,
        prompt: str,
        system: str,
        temperature: float = 0.3,
        max_tokens: int = 800,
    ) -> str:
        """
        统一的一次性（非流式）LLM 调用入口。

        两个必须在这里修掉的坑：

        1) **方法名**：Provider 抽象层只有 `chat(messages, ...)` / `chat_stream` /
           `chat_stream_async`，**没有 `generate`**。此前四处都写
           `await self.provider.generate(prompt)`，调用当场 AttributeError，
           而四处又都被 `except Exception` 兜成「降级」——于是「简历分析」的 LLM 建议、
           「按 JD 优化」的全部结论**从未产出过一次**，接口还稳定返回 success=True。
        2) **线程**：`chat()` 内部是同步 httpx，直接在 async 函数里 await 会把事件循环
           堵满整个模型响应时间（推理模型可达数十秒），期间所有请求一起排队。
           走 `asyncio.to_thread` 让等待发生在工作线程里。

        参数约定：provider 收的是 messages 列表，不是裸 prompt 字符串。
        """
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]

        def _call_model() -> str:
            # 同步闸门：to_thread 里的调用不属于任何事件循环，asyncio 版的 llm_slot()
            # 用不了。不套这条，简历分析的并发只由 asyncio 默认执行器决定（最多 32 路），
            # 与「同一瞬间模型调用数有上限」的说法不符。排队超时抛 429，
            # 由调用方的降级分支带进 degraded_reason。
            with llm_slot_sync():
                return self.provider.chat(
                    messages, temperature=temperature, max_tokens=max_tokens
                )

        text = await asyncio.to_thread(_call_model)
        return (text or "").strip()
    
    async def analyze_resume(self, resume_content: str) -> Dict[str, Any]:
        """
        分析简历内容，提取关键信息并给出优化建议
        
        Args:
            resume_content: 简历文本内容
            
        Returns:
            分析结果字典
        """
        try:
            # 1. 提取简历基本信息
            basic_info = self._extract_basic_info(resume_content)
            
            # 2. 分析技能匹配度
            skills_analysis = self._analyze_skills(resume_content)
            
            # 3. 分析工作经验
            experience_analysis = self._analyze_experience(resume_content)
            
            # 4. 生成优化建议
            optimization_tips, tips_degraded_reason = await self._generate_optimization_tips(
                resume_content, basic_info, skills_analysis, experience_analysis
            )
            
            return {
                "success": True,
                "data": {
                    "basic_info": basic_info,
                    "skills_analysis": skills_analysis,
                    "experience_analysis": experience_analysis,
                    "optimization_tips": optimization_tips,
                    # 降级必须外显：规则建议与模型建议的数量、粒度差一个量级，
                    # 不标注的话用户会把「模型没连上」当成「我的简历只值得两条建议」
                    "tips_source": "rules" if tips_degraded_reason else "llm",
                    "degraded": bool(tips_degraded_reason),
                    "degraded_reason": tips_degraded_reason,
                    "overall_score": self._calculate_overall_score(
                        skills_analysis, experience_analysis
                    )
                }
            }
        except Exception as e:
            # 细节只进日志（含 exc_info），不把 str(e) 回给用户：里可能带内部路径/地址/密钥
            logger.error(f"简历分析失败: {type(e).__name__}: {str(e)}", exc_info=True)
            return {"success": False, "error": "简历分析失败，请稍后重试"}
    
    async def optimize_resume_for_job(
        self, 
        resume_content: str, 
        job_description: str
    ) -> Dict[str, Any]:
        """
        基于岗位JD优化简历
        
        Args:
            resume_content: 简历文本内容
            job_description: 岗位描述(JD)
            
        Returns:
            优化建议字典
        """
        try:
            # 1. 分析JD关键要求
            jd_requirements = await self._analyze_jd_requirements(job_description)
            
            # 2. 对比简历与JD的匹配度。
            #    没有技能基准就不要算分：`0/1 = 0%` 不是「你和这个岗位完全不匹配」，
            #    而是「JD 没解析出来」。此前降级路径照样返回 match_score=0.0，
            #    前端把它画成 0% 红色进度条 —— 等于用假数据给用户判了死刑。
            if jd_requirements.get("required_skills") or jd_requirements.get("preferred_skills"):
                match_analysis = self._match_resume_with_jd(
                    resume_content, jd_requirements
                )
            else:
                match_analysis = self._unavailable_match_analysis(
                    jd_requirements.get("degraded_reason")
                    or "未能从岗位描述中提取到技能要求"
                )
            
            # 3. 生成针对性优化建议
            optimization_suggestions, suggestions_reason = await self._generate_jd_based_optimization(
                resume_content, job_description, jd_requirements, match_analysis
            )

            # 4. 生成优化后的简历片段示例
            optimized_sections, sections_reason = await self._generate_optimized_sections(
                resume_content, job_description, optimization_suggestions
            )

            # 降级必须覆盖全部子步骤：JD 解析成功但建议/示例生成失败时，
            # 只标 JD 会显示「非降级」却给空示例或通用建议
            degraded_reasons = []
            if jd_requirements.get("degraded"):
                degraded_reasons.append(
                    jd_requirements.get("degraded_reason") or "岗位要求解析降级"
                )
            elif match_analysis.get("available") is False:
                degraded_reasons.append(match_analysis.get("note") or "岗位匹配度不可用")
            if suggestions_reason:
                degraded_reasons.append(suggestions_reason)
            if sections_reason:
                degraded_reasons.append(sections_reason)
            degraded = bool(degraded_reasons)
            degraded_reason = (
                "；".join(dict.fromkeys(r for r in degraded_reasons if r))
                if degraded_reasons else None
            )

            return {
                "success": True,
                "data": {
                    "jd_requirements": jd_requirements,
                    "match_analysis": match_analysis,
                    "optimization_suggestions": optimization_suggestions,
                    "optimized_sections": optimized_sections,
                    # 匹配度不可用时为 None（不是 0）：0 是一个结论，None 才是「没有依据」
                    "match_score": match_analysis.get("overall_match_score"),
                    "degraded": degraded,
                    "degraded_reason": degraded_reason,
                }
            }
        except Exception as e:
            # 同上：优化失败给用户可行动的统一文案，内部异常只写日志
            logger.error(f"简历优化失败: {type(e).__name__}: {str(e)}", exc_info=True)
            return {"success": False, "error": "简历优化失败，请稍后重试"}
    
    def _extract_basic_info(self, content: str) -> Dict[str, Any]:
        """提取简历基本信息"""
        info = {
            "has_contact_info": bool(re.search(r'[\w\.-]+@[\w\.-]+\.\w+', content)),
            "has_phone": bool(re.search(r'1[3-9]\d{9}', content)),
            "has_education": bool(re.search(r'(本科|硕士|博士|学士|研究生|大专)', content)),
            "has_experience": bool(re.search(r'(\d+年|工作经验|项目经历)', content)),
            "sections_found": []
        }
        
        # 检测简历模块
        section_keywords = {
            "个人信息": ["姓名", "性别", "年龄", "联系方式"],
            "教育背景": ["教育", "学历", "毕业院校", "专业"],
            "工作经验": ["工作经验", "工作经历", "实习经历"],
            "项目经历": ["项目经历", "项目经验"],
            "技能特长": ["技能", "专业技能", "技术栈"],
            "自我评价": ["自我评价", "个人总结", "自我介绍"]
        }
        
        for section, keywords in section_keywords.items():
            if any(kw in content for kw in keywords):
                info["sections_found"].append(section)
        
        return info
    
    def _analyze_skills(self, content: str) -> Dict[str, Any]:
        """分析简历中的技能"""
        # 常见技术技能关键词
        tech_skills = {
            "编程语言": ["Python", "Java", "JavaScript", "C++", "Go", "Rust", "TypeScript", "PHP"],
            "前端框架": ["React", "Vue", "Angular", "Next.js", "Nuxt.js"],
            "后端框架": ["Django", "Flask", "FastAPI", "Spring", "Express", "Nest.js"],
            "数据库": ["MySQL", "PostgreSQL", "MongoDB", "Redis", "Elasticsearch"],
            "云服务": ["AWS", "Azure", "阿里云", "腾讯云", "Docker", "Kubernetes"],
            "AI/ML": ["机器学习", "深度学习", "TensorFlow", "PyTorch", "NLP", "大模型", "LLM"]
        }
        
        found_skills = {}
        for category, skills in tech_skills.items():
            matched = [s for s in skills if _skill_present(s, content)]
            if matched:
                found_skills[category] = matched
        
        return {
            "found_skills": found_skills,
            "total_skills_count": sum(len(v) for v in found_skills.values()),
            "skill_categories_covered": len(found_skills)
        }
    
    def _analyze_experience(self, content: str) -> Dict[str, Any]:
        """分析工作经验"""
        # 提取工作年限
        year_match = re.search(r'(\d+)\s*年.*?经验', content)
        years = int(year_match.group(1)) if year_match else None
        
        # 检测项目经历数量（简历常用三种标题都要计入，否则「项目经验」得 0 个）
        project_count = len(re.findall(r'项目(?:经历|经验|描述)', content))
        
        # 检测是否有量化成果
        has_quantified_results = bool(re.search(
            r'(\d+%|\d+倍|提升\d+|节省\d+|增长\d+)', content
        ))
        
        return {
            "years_of_experience": years,
            "project_count": project_count,
            "has_quantified_results": has_quantified_results,
            "experience_level": self._get_experience_level(years)
        }
    
    def _get_experience_level(self, years: Optional[int]) -> str:
        """根据年限判断经验等级"""
        if years is None:
            return "未知"
        elif years < 1:
            return "应届/实习"
        elif years < 3:
            return "初级"
        elif years < 5:
            return "中级"
        elif years < 10:
            return "高级"
        else:
            return "资深/专家"
    
    def _calculate_overall_score(self, skills: Dict, experience: Dict) -> int:
        """计算简历整体评分"""
        score = 60  # 基础分
        
        # 技能加分
        score += min(skills.get("total_skills_count", 0) * 2, 20)
        
        # 经验加分
        if experience.get("has_quantified_results"):
            score += 10
        
        if experience.get("project_count", 0) >= 2:
            score += 10
        
        return min(score, 100)
    
    async def _generate_optimization_tips(
        self, content: str, basic_info: Dict, skills: Dict, experience: Dict
    ) -> Tuple[List[str], Optional[str]]:
        """
        生成优化建议。

        返回 (tips, degraded_reason)：degraded_reason 为 None 表示模型建议已并入，
        非 None 时说明只剩规则建议，调用方要把原因透出给用户。
        """
        tips = []
        
        # 基本信息检查
        if not basic_info.get("has_contact_info"):
            tips.append("建议添加邮箱联系方式")
        if not basic_info.get("has_phone"):
            tips.append("建议添加手机号码")
        
        # 技能建议
        if skills.get("total_skills_count", 0) < 5:
            tips.append("建议补充更多相关技术技能")
        
        # 经验建议
        if not experience.get("has_quantified_results"):
            tips.append("建议用数据量化工作成果（如：提升XX%、节省XX小时）")
        
        if experience.get("project_count", 0) < 2:
            tips.append("建议补充2-3个代表性项目经历")
        
        # 使用LLM生成更详细的建议
        try:
            llm_tips = await self._get_llm_optimization_tips(content)
        except Exception as e:
            logger.warning(f"LLM建议生成失败，仅返回规则建议: {e}")
            return tips, f"模型调用失败：{_brief(e)}，以下仅为规则检查结果"
        
        if not llm_tips:
            logger.warning("LLM 未返回可用建议，仅返回规则建议")
            return tips, "模型未返回可用建议，以下仅为规则检查结果"
        
        tips.extend(llm_tips)
        return tips, None
    
    async def _get_llm_optimization_tips(self, content: str) -> List[str]:
        """使用LLM生成优化建议（空响应返回空列表，由调用方判定降级）"""
        prompt = f"""请分析以下简历内容，给出3-5条具体的优化建议，每条建议单独一行，以数字编号开头：

简历内容：
{content[:2000]}

请从以下角度给出建议：
1. 内容完整性
2. 表达专业性
3. 亮点突出度
4. 格式规范性

建议："""
        
        response = await self._llm_text(
            prompt,
            system="你是资深简历顾问。只输出建议条目，每条一行、以数字编号开头，不要开场白与总结。",
            max_tokens=600,
        )
        tips = [
            tip.strip()
            for tip in response.split('\n')
            if tip.strip() and tip.strip()[0].isdigit()
        ]
        return tips[:5]
    
    async def _analyze_jd_requirements(self, jd_content: str) -> Dict[str, Any]:
        """分析岗位JD要求"""
        prompt = f"""请分析以下岗位JD，提取关键要求：

{jd_content[:2000]}

请以JSON格式返回，包含以下字段：
- required_skills: 必备技能列表
- preferred_skills: 加分技能列表
- experience_requirements: 经验要求
- education_requirements: 学历要求
- key_responsibilities: 主要职责列表
- job_highlights: 岗位亮点

只返回JSON，不要其他内容："""
        
        try:
            response = await self._llm_text(
                prompt,
                system="你是招聘分析助手，只输出 JSON，不要解释。",
                temperature=0.1,
                max_tokens=1200,
            )
            # 尝试解析JSON
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group())
                if isinstance(parsed, dict):
                    # 模型返回的技能字段形状不可信：字符串、对象数组都见过。
                    # 不归一会把字符串逐字符当技能标签（"Python" 拆成 P/y/t…），
                    # 非字符串项进入 re.escape 会抛 TypeError 让整次优化直接失败
                    parsed["required_skills"] = _coerce_skill_list(parsed.get("required_skills"))
                    parsed["preferred_skills"] = _coerce_skill_list(parsed.get("preferred_skills"))
                    if not parsed["required_skills"] and not parsed["preferred_skills"]:
                        # 模型给了结构却没有可用技能：顶层必须带原因，
                        # 否则前端 degraded 分支会回退成「模型服务不可用」误导用户
                        parsed["degraded"] = True
                        parsed["degraded_reason"] = (
                            parsed.get("degraded_reason")
                            or "模型未从岗位描述中提取到技能要求"
                        )
                    else:
                        parsed.setdefault("degraded", False)
                        parsed.setdefault("degraded_reason", None)
                    return parsed
            logger.warning("JD 分析未拿到 JSON，降级为关键词提取")
            degraded_reason = "模型未返回可解析的 JD 结构"
        except json.JSONDecodeError as e:
            logger.warning(f"JD 分析 JSON 解析失败: {e}")
            degraded_reason = "模型返回的 JD 结构无法解析"
        except Exception as e:
            logger.warning(f"JD分析失败: {e}")
            degraded_reason = f"模型调用失败：{_brief(e)}"
        
        # 降级处理：简单关键词提取
        return self._simple_jd_analysis(jd_content, degraded_reason)
    
    def _simple_jd_analysis(
        self, jd_content: str, degraded_reason: str = "未使用模型解析"
    ) -> Dict[str, Any]:
        """
        简单JD分析（降级方案）。

        `degraded=True` 是给上层判断「能不能算匹配分」用的：
        技能列表为空不代表岗位没有要求，只代表我们没解析出来，
        拿空列表去算 `0/1=0%` 会把降级说成「不匹配」。
        """
        return {
            "required_skills": [],
            "preferred_skills": [],
            "experience_requirements": "详见JD",
            "education_requirements": "详见JD",
            "key_responsibilities": [],
            "job_highlights": [],
            "degraded": True,
            "degraded_reason": degraded_reason,
        }
    
    def _match_resume_with_jd(
        self, resume_content: str, jd_requirements: Dict
    ) -> Dict[str, Any]:
        """匹配简历与JD要求"""
        required_skills = jd_requirements.get("required_skills", [])
        preferred_skills = jd_requirements.get("preferred_skills", [])
        
        # 技能匹配：同样必须按词边界，不能 `go in Django`
        matched_required = [s for s in required_skills if _skill_present(s, resume_content)]
        matched_preferred = [s for s in preferred_skills if _skill_present(s, resume_content)]
        
        missing_required = [s for s in required_skills if s not in matched_required]
        
        # 计算匹配分数：两个维度各自只在「JD 写了该类要求」时计分，缺失的维度返回 None
        # 而不是 0——「JD 没写必备技能」不等于「必备技能一项都不会」，与加分技能为空
        # 时返回 None 对称。总分仍不补权：缺失维度不加分，只写必备技能时满分 70、
        # 只写加分技能时满分 30。
        required_score = (
            len(matched_required) / len(required_skills) * 100
            if required_skills else None
        )
        preferred_score = (
            len(matched_preferred) / len(preferred_skills) * 100
            if preferred_skills else None
        )
        if required_score is None and preferred_score is None:
            return self._unavailable_match_analysis("JD 未包含任何技能要求")
        if preferred_score is None:
            overall_score = required_score * 0.7
        elif required_score is None:
            overall_score = preferred_score * 0.3
        else:
            overall_score = required_score * 0.7 + preferred_score * 0.3
        
        return {
            "available": True,
            "matched_required_skills": matched_required,
            "matched_preferred_skills": matched_preferred,
            "missing_required_skills": missing_required,
            "required_match_rate": None if required_score is None else round(required_score, 1),
            "preferred_match_rate": None if preferred_score is None else round(preferred_score, 1),
            "overall_match_score": round(overall_score, 1)
        }
    
    def _unavailable_match_analysis(self, reason: str) -> Dict[str, Any]:
        """
        JD 没有可用的技能基准时的匹配结果。

        所有比率一律 None：给 0 等于宣称「一项都不匹配」，
        而真实情况是「我们没读出 JD 要求什么」。前端据此显示「不可用」而不是 0%。
        """
        return {
            "available": False,
            "note": reason,
            "matched_required_skills": [],
            "matched_preferred_skills": [],
            "missing_required_skills": [],
            "required_match_rate": None,
            "preferred_match_rate": None,
            "overall_match_score": None,
        }
    
    async def _generate_jd_based_optimization(
        self, 
        resume_content: str, 
        jd_content: str,
        jd_requirements: Dict,
        match_analysis: Dict
    ) -> Tuple[List[Dict[str, str]], Optional[str]]:
        """生成基于JD的优化建议，返回 (建议列表, 降级原因或 None)"""
        missing_skills = match_analysis.get("missing_required_skills", [])
        
        prompt = f"""基于以下岗位要求和简历内容，给出针对性的优化建议：

岗位要求：
{jd_content[:1500]}

简历内容：
{resume_content[:1500]}

缺失的关键技能：{', '.join(missing_skills[:5])}

请给出5条具体的优化建议，每条包含：
1. 优化点名称
2. 当前问题
3. 优化建议
4. 示例表述

以JSON数组格式返回："""
        
        try:
            response = await self._llm_text(
                prompt,
                system="你是简历优化顾问，只输出 JSON 数组，不要解释。",
                max_tokens=1600,
            )
            json_match = re.search(r'\[[\s\S]*\]', response)
            if json_match:
                parsed = json.loads(json_match.group())
                suggestions = _coerce_suggestions(parsed)
                if suggestions:
                    return suggestions, None
            degrade_reason = "模型未返回可解析的优化建议"
        except Exception as e:
            logger.warning(f"优化建议生成失败，降级为按缺失技能生成: {e}")
            degrade_reason = f"优化建议模型生成失败：{_brief(e)}"

        # 降级处理：只能围绕「缺失技能」逐条给建议，模型能给的问题诊断这里给不了
        suggestions = []
        for skill in missing_skills[:3]:
            suggestions.append({
                "优化点": f"补充{skill}技能",
                "当前问题": f"简历中未体现{skill}相关经验",
                "优化建议": f"在技能列表或项目经历中添加{skill}",
                "示例表述": f"熟悉{skill}，有相关项目实践经验"
            })

        if suggestions:
            degrade_reason += "，已按缺失技能给出基础建议"
        else:
            degrade_reason += "，未生成针对性优化建议"
        return suggestions, degrade_reason
    
    async def _generate_optimized_sections(
        self,
        resume_content: str,
        jd_content: str,
        suggestions: List[Dict]
    ) -> Tuple[Dict[str, str], Optional[str]]:
        """生成优化后的简历片段示例，返回 (片段字典, 降级原因或 None)"""
        prompt = f"""基于以下优化建议，为简历生成优化后的技能描述和项目经历示例：

优化建议：
{json.dumps(suggestions[:3], ensure_ascii=False, indent=2)}

岗位要求：
{jd_content[:1000]}

请生成：
1. 优化后的技能特长描述（100-150字）
2. 优化后的项目经历描述示例（150-200字）

以JSON格式返回，包含 skills_description 和 project_description 字段："""
        
        try:
            response = await self._llm_text(
                prompt,
                system="你是简历写作助手，只输出 JSON，不要解释。",
                max_tokens=1200,
            )
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group())
                sections = _coerce_sections(parsed)
                if sections:
                    return {field: sections[field] for field in _SECTION_FIELDS}, None
            degrade_reason = "模型未返回可解析的优化片段"
        except Exception as e:
            logger.warning(f"优化片段生成失败: {e}")
            degrade_reason = f"优化片段模型生成失败：{_brief(e)}"

        # 返回空串而不是「待生成」这种哨兵值：哨兵会漏进导出/复制的文本里，
        # 前端也已改为按真值判断是否渲染
        return {"skills_description": "", "project_description": ""}, degrade_reason


# 创建服务实例
resume_analyzer_service = ResumeAnalyzerService()
