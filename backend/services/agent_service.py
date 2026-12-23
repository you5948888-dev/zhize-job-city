# -*- coding: utf-8 -*-
"""
Agent 服务（v2.0）

通过 Function Calling 让 LLM 自主调用查岗位接口，实现 Agent 模式。

工作流程：
  1. 用户问题 + 工具描述 → LLM
  2. LLM 输出工具调用 JSON：{"tool": "search_jobs", "arguments": {...}}
  3. 系统解析 JSON，调用对应工具执行
  4. 工具结果回填到 messages，再次调 LLM
  5. LLM 基于工具结果回答用户（或继续调工具）
  6. 重复直到 LLM 不再请求工具或达到最大迭代次数

设计要点：
  - 工具定义在 TOOLS 字典中，每个工具：name/description/parameters/func
  - LLM 输出严格 JSON，用正则 + json.loads 解析
  - 解析失败 → 把原始输出当作最终回答
  - 最大迭代次数由 settings.AGENT_MAX_ITERATIONS 控制（防死循环）
  - 全流程降级：LLM 不按格式输出时，直接返回 LLM 文本

参考：OpenAI Function Calling / ReAct Agent
"""
import json
import re
from typing import Callable, Generator, Optional

from sqlalchemy.orm import Session

from core.config import settings
from core.exceptions import ModelCallException
from core.logger import get_logger
from models.job import Job
from services.llm.provider import get_provider
from services.job_service import _month_equiv
from services.salary_parser import canonical_job_type, is_city_value, job_type_aliases, normalize_city
from services.salary_stats import MIN_SALARY
from services.skill_extractor import canonical_skill

logger = get_logger("agent_service")


# ==================== 工具定义 ====================
# 每个工具包含：description（给 LLM 看的说明）、parameters（参数说明）、func（执行函数）

def _tool_search_jobs(db: Session, **kwargs) -> dict:
    """
    工具：按条件搜索岗位
    支持参数：keyword/city/job_type/education/skill/salary_min/salary_max/limit
    """
    query = db.query(Job)

    # 关键词搜索（岗位名/公司/技能）
    keyword = kwargs.get("keyword")
    if keyword:
        kw = f"%{keyword}%"
        query = query.filter(
            (Job.job_title.like(kw)) |
            (Job.company.like(kw)) |
            (Job.skills.like(kw))
        )

    # 城市（同 job_service：等值 + 分隔符前缀兜住存量「北京·朝阳区」）
    city = kwargs.get("city")
    if city:
        city_name = normalize_city(city)[0] or str(city).strip()
        query = query.filter(
            (Job.city == city_name) | (Job.city.like(f"{city_name}·%"))
        )

    # 用工身份（走规范名，选「外包」时存量「合同工/劳务派遣」也命中）
    job_type = kwargs.get("job_type")
    if job_type:
        query = query.filter(Job.job_type.in_(job_type_aliases(job_type)))

    # 工作方式（与用工身份正交）
    work_mode = kwargs.get("work_mode")
    if work_mode:
        query = query.filter(Job.work_mode == work_mode)

    # 学历
    education = kwargs.get("education")
    if education:
        query = query.filter(Job.education.like(f"%{education}%"))

    # 技能：先对齐规范名，否则用户问 k8s / springboot 时库里存的是 Kubernetes / Spring Boot，查不到
    skill = canonical_skill(kwargs.get("skill") or "")
    if skill:
        query = query.filter(Job.skills.like(f"%{skill}%"))

    # 薪资区间
    salary_min = kwargs.get("salary_min")
    if salary_min is not None:
        query = query.filter(Job.salary_max >= float(salary_min))
    salary_max = kwargs.get("salary_max")
    if salary_max is not None:
        query = query.filter(Job.salary_min <= float(salary_max))

    # 限制返回数量（Agent 工具默认 10 条，避免上下文过长；负数在 SQLite 会变成不限量）
    raw_limit = kwargs.get("limit", 10)
    try:
        limit = int(10 if raw_limit is None else raw_limit)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(limit, 30))
    jobs = query.order_by(Job.created_at.desc()).limit(limit).all()

    return {
        "tool": "search_jobs",
        "count": len(jobs),
        "jobs": [
            {
                "id": j.id,
                "job_title": j.job_title,
                "company": j.company,
                "city": j.city,
                "salary": j.salary or "面议",
                "salary_min": j.salary_min,
                "salary_max": j.salary_max,
                "job_type": j.job_type,
                "education": j.education,
                "experience": j.experience,
                # 带上原始链接：前端 sources 卡片靠它跳转到招聘页，
                # 缺了这一项用户看到"岗位[3]"也无法查证
                "job_url": j.job_url or "",
                "skills": (j.skills or "")[:200],
            }
            for j in jobs
        ],
    }


def _tool_count_jobs(db: Session, **kwargs) -> dict:
    """工具：统计岗位数量（按维度分组）"""
    from sqlalchemy import func

    group_by = kwargs.get("group_by", "city")  # city/platform/job_type/education

    if group_by == "city":
        raw_rows = db.query(Job.city, func.count(Job.id)).group_by(Job.city).all()
        counter: dict[str, int] = {}
        for raw_city, cnt in raw_rows:
            city = normalize_city(raw_city)[0]
            if not is_city_value(city):
                continue
            counter[city] = counter.get(city, 0) + int(cnt or 0)
        groups = [
            {"name": name, "count": n}
            for name, n in sorted(counter.items(), key=lambda x: (-x[1], x[0]))
        ]
        return {
            "tool": "count_jobs",
            "group_by": "city",
            "total_groups": len(groups),
            "groups": groups,
        }
    elif group_by == "platform":
        rows = db.query(Job.platform, func.count(Job.id)).group_by(Job.platform).order_by(func.count(Job.id).desc()).all()
        key_name = "platform"
    elif group_by == "job_type":
        # 与仪表盘/筛选同一口径：读侧也过 canonical_job_type 合并「全职/社招」
        # 「合同工/劳务派遣/外包」「远程/社招」，并排除空值，避免同一类型分裂成多组
        raw_rows = (
            db.query(Job.job_type, func.count(Job.id))
            .filter(Job.job_type.isnot(None))
            .group_by(Job.job_type)
            .all()
        )
        counter: dict[str, int] = {}
        for raw_type, cnt in raw_rows:
            job_type_name = canonical_job_type(raw_type)
            if not job_type_name:
                continue
            counter[job_type_name] = counter.get(job_type_name, 0) + int(cnt or 0)
        groups = [
            {"name": name, "count": n}
            for name, n in sorted(counter.items(), key=lambda x: (-x[1], x[0]))
        ]
        return {
            "tool": "count_jobs",
            "group_by": "job_type",
            "total_groups": len(groups),
            "groups": groups,
        }
    elif group_by == "education":
        rows = db.query(Job.education, func.count(Job.id)).filter(Job.education.isnot(None), Job.education != "").group_by(Job.education).all()
        key_name = "education"
    else:
        return {"tool": "count_jobs", "error": f"不支持的 group_by: {group_by}"}

    groups = [{"name": r[0], "count": r[1]} for r in rows]
    return {
        "tool": "count_jobs",
        "group_by": key_name,
        "total_groups": len(groups),
        "groups": groups,
    }


def _tool_salary_stats(db: Session, **kwargs) -> dict:
    """工具：薪资统计（按城市或岗位类型）"""
    from sqlalchemy import func

    group_by = kwargs.get("group_by", "city")

    if group_by == "city":
        # 口径与主站/顾问一致：月等效（月基薪 × coalesce(months,12) ÷ 12）+ 薪资下限，
        # 城市先归一合并再算，排除「全国」这类无单一归属的值
        rows = db.query(
            Job.city,
            func.sum(_month_equiv(Job.salary_min)),
            func.count(_month_equiv(Job.salary_min)),
            func.sum(_month_equiv(Job.salary_max)),
            func.count(_month_equiv(Job.salary_max)),
            func.count(Job.id),
        ).filter(
            Job.salary_min.isnot(None),
            Job.salary_min >= MIN_SALARY,
        ).group_by(Job.city).all()

        merged: dict[str, dict] = {}
        for raw_city, sum_min, n_min, sum_max, n_max, cnt in rows:
            city = normalize_city(raw_city)[0]
            if not is_city_value(city):
                continue
            agg = merged.setdefault(
                city,
                {"sum_min": 0.0, "n_min": 0, "sum_max": 0.0, "n_max": 0, "count": 0},
            )
            agg["sum_min"] += float(sum_min or 0)
            agg["n_min"] += int(n_min or 0)
            agg["sum_max"] += float(sum_max or 0)
            agg["n_max"] += int(n_max or 0)
            agg["count"] += int(cnt or 0)

        stats = []
        for city, agg in merged.items():
            if agg["count"] < 2:
                continue
            stats.append({
                "name": city,
                "avg_min": round(agg["sum_min"] / agg["n_min"], 0) if agg["n_min"] else 0,
                "avg_max": round(agg["sum_max"] / agg["n_max"], 0) if agg["n_max"] else 0,
                "count": agg["count"],
            })
        stats.sort(key=lambda x: (-x["count"], x["name"]))
        return {"tool": "salary_stats", "group_by": "city", "stats": stats}

    elif group_by == "job_type":
        # 同 city 分支：先按库内原始 job_type 取出月等效，再按规范名合并，
        # 否则「全职/社招」「合同工/外包」被拆成两组，和仪表盘/筛选口径不一致
        rows = db.query(
            Job.job_type,
            _month_equiv(Job.salary_min),
            _month_equiv(Job.salary_max),
        ).filter(
            Job.salary_min.isnot(None),
            Job.salary_min >= MIN_SALARY,
            Job.job_type.isnot(None),
        ).all()
        merged_types: dict[str, dict] = {}
        for raw_type, eq_min, eq_max in rows:
            job_type_name = canonical_job_type(raw_type)
            if not job_type_name:
                continue
            agg = merged_types.setdefault(
                job_type_name,
                {"sum_min": 0.0, "n_min": 0, "sum_max": 0.0, "n_max": 0, "count": 0},
            )
            if eq_min is not None:
                agg["sum_min"] += float(eq_min)
                agg["n_min"] += 1
            if eq_max is not None:
                agg["sum_max"] += float(eq_max)
                agg["n_max"] += 1
            agg["count"] += 1
        stats = [
            {
                "name": name,
                "avg_min": round(agg["sum_min"] / agg["n_min"], 0) if agg["n_min"] else 0,
                "avg_max": round(agg["sum_max"] / agg["n_max"], 0) if agg["n_max"] else 0,
                "count": agg["count"],
            }
            for name, agg in merged_types.items()
        ]
        stats.sort(key=lambda x: (-x["count"], x["name"]))
        return {"tool": "salary_stats", "group_by": "job_type", "stats": stats}
    else:
        return {"tool": "salary_stats", "error": f"不支持的 group_by: {group_by}"}


# 工具注册表：name → {description, parameters, func}
TOOLS = {
    "search_jobs": {
        "description": "按条件搜索岗位列表。支持关键词、城市、岗位类型、工作方式、学历、技能、薪资区间筛选。",
        "parameters": {
            "keyword": "关键词（搜索岗位名/公司/技能）",
            "city": "城市名，如 北京/上海/杭州/深圳",
            "job_type": "用工身份：实习/校招/社招/兼职/外包",
            "work_mode": "工作方式：现场/混合/远程",
            "education": "学历要求，如 本科/硕士/博士",
            "skill": "技能名，如 Python/PyTorch/RAG",
            "salary_min": "最低月薪（元/月）",
            "salary_max": "最高月薪（元/月）",
            "limit": "返回数量，默认 10，最大 30",
        },
        "func": _tool_search_jobs,
    },
    "count_jobs": {
        "description": "按维度统计岗位数量分布（按城市/平台/岗位类型/学历分组）。",
        "parameters": {
            "group_by": "分组维度：city/platform/job_type/education",
        },
        "func": _tool_count_jobs,
    },
    "salary_stats": {
        "description": "薪资统计：按城市或岗位类型计算平均薪资。",
        "parameters": {
            "group_by": "分组维度：city/job_type",
        },
        "func": _tool_salary_stats,
    },
}


def _build_tools_description() -> str:
    """构造给 LLM 看的工具描述文本"""
    lines = []
    for name, tool in TOOLS.items():
        params_str = ", ".join([f'"{p}": {desc}' for p, desc in tool["parameters"].items()])
        lines.append(f'- 工具名: {name}\n  说明: {tool["description"]}\n  参数(JSON): {{{params_str}}}')
    return "\n".join(lines)


def _parse_tool_call(text: str) -> Optional[dict]:
    """
    从 LLM 输出中解析工具调用 JSON。
    支持：
      - 纯 JSON: {"tool": "search_jobs", "arguments": {...}}
      - 带 markdown 代码块: ```json ... ```
      - 混杂文本中的 JSON（含嵌套 arguments 对象）
    """
    if not text:
        return None

    # 优先尝试提取 ```json ... ``` 代码块
    code_block_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if code_block_match:
        try:
            data = json.loads(code_block_match.group(1))
            # 与另外两条路径同口径：带 "tool" 字段的对象才是工具调用。
            # 普通 JSON 代码块（例如模型回答 JSON 示例）不能被误判成工具调用去执行
            if isinstance(data, dict) and "tool" in data:
                return data
        except json.JSONDecodeError:
            logger.debug("_parse_tool_call 处忽略异常", exc_info=True)

    # 尝试匹配 {"tool": ...} 模式
    # 用平衡括号匹配：从 {"tool" 开始，到对应的闭合 }（支持嵌套 arguments 对象）
    json_match = re.search(r'\{\s*"tool"\s*:.*\}', text, re.DOTALL)
    if json_match:
        candidate = json_match.group(0)
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # 贪婪匹配可能多吃了内容，尝试逐步收缩到能解析的最小 JSON
            # 从后往前尝试每个 } 作为结束位置
            idx = candidate.rfind("}")
            while idx > 0:
                try:
                    return json.loads(candidate[:idx+1])
                except json.JSONDecodeError:
                    idx = candidate.rfind("}", 0, idx)
            pass

    # 整段当 JSON 试一次
    try:
        data = json.loads(text.strip())
        if isinstance(data, dict) and "tool" in data:
            return data
    except json.JSONDecodeError:
        logger.debug("_parse_tool_call 处忽略异常", exc_info=True)

    return None


def _execute_tool(tool_call: dict, db: Session) -> dict:
    """执行工具调用"""
    tool_name = tool_call.get("tool")
    arguments = tool_call.get("arguments", {}) or {}

    if tool_name not in TOOLS:
        return {"error": f"未知工具: {tool_name}", "available_tools": list(TOOLS.keys())}

    tool = TOOLS[tool_name]
    try:
        result = tool["func"](db, **arguments)
        logger.info(f"工具 {tool_name} 执行成功，参数={arguments}")
        return result
    except Exception as e:
        logger.warning(f"工具 {tool_name} 执行失败: {e}", exc_info=True)
        # 原始异常可能带 SQL/表名/连接串；只进日志，回填给 LLM 的必须是通用文案
        return {"error": "工具执行失败，请检查参数后重试", "tool": tool_name}


# ==================== Agent 主流程 ====================

# 工具判定走非流式调用，推理型模型的思考过程同样吃 max_tokens。
# 给 800 时可能整段配额都花在思考上、正文为空，于是「无工具调用」被误判成答案。
# provider 层有 MIN_MAX_TOKENS 兜底，这里是第二道保险。
# 注意：必须**严格大于** provider 的下限（当前 1024）。曾写成 1024，与下限相等，
# 意味着这道「保险」在思考型模型上等于没加 —— 兜底后仍然是同一配额。
# 根治手段是关掉思考（.env 的 QWEN_EXTRA_BODY），这里只做兜底。
TOOL_DECISION_MAX_TOKENS = 2048

# 工具调用 JSON 的开头特征（允许被 markdown 代码块包裹）
_TOOL_JSON_HEAD = re.compile(r'^\s*(?:```(?:json)?\s*)?\{\s*"tool"\s*:', re.DOTALL)

AGENT_ERROR_TEXT = "抱歉，Agent 模式调用模型失败，请稍后重试或切换到 RAG 模式。"
EMPTY_ANSWER_TEXT = "抱歉，这次没有生成有效回答（可能是推理过程占满了输出配额），请重试或切换到 RAG 模式。"
TOOL_LOOP_TEXT = "抱歉，Agent 连续调用工具后仍没能给出结论，请把问题问得更具体些，或切换到 RAG 模式。"


def _account_usage(usage: dict, messages: list, response: str) -> None:
    """
    记录一次模型调用的用量（工具判定的非流式调用与收尾流式调用共用）。

    messages 每次都是全量重发，所以累计的是真实 prompt 消耗，
    不是只数最后一条 —— 工具结果回填后上下文会变长，这部分不能漏。
    """
    if usage is None:
        return
    usage["llm_calls"] = usage.get("llm_calls", 0) + 1
    usage["prompt_chars"] = usage.get("prompt_chars", 0) + sum(
        len(m.get("content") or "") for m in messages
    )
    usage["completion_chars"] = usage.get("completion_chars", 0) + len(response or "")


def agent_chat_stream(
    db: Session,
    user_message: str,
    history_messages: list,
    model_name: str = None,
    on_jobs=None,
    usage: dict = None,
) -> Generator[str, None, None]:
    """
    Agent 流式对话主流程。

    Args:
        db: 数据库 session
        user_message: 用户问题
        history_messages: 历史消息 [{"role": "...", "content": "..."}]
        model_name: 使用的模型名
        on_jobs: 可选回调，参数为工具返回的岗位列表（dict）。
            Agent 模式下 LLM 会引用"具体岗位编号"，若不给上层这份数据，
            前端就永远拿不到来源，用户无法查证回答依据。
        usage: 可选 dict，回填中间调用的数量与字符数。
            工具判定用的是非流式调用，调用方此前只能看到最后的流式 token，
            这些中间消耗完全没进 TokenUsage —— agent 模式的成本被严重低估。

    Yields:
        str: 最终回答的 token 流（不包含工具调用过程）
    """
    if model_name is None:
        model_name = settings.DEFAULT_MODEL

    provider = get_provider(model_name)
    tools_desc = _build_tools_description()
    system_prompt = settings.get_prompt("agent", tools_description=tools_desc)

    # 构建消息列表：system + history + user
    messages = [{"role": "system", "content": system_prompt}]
    for m in history_messages[-6:]:  # 最近 3 轮
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": user_message})

    max_iter = settings.AGENT_MAX_ITERATIONS
    usage = usage if usage is not None else {}

    for iteration in range(max_iter):
        # 非流式调用，获取完整响应（判断是否要调工具）
        try:
            response = provider.chat(
                messages, temperature=0.3, max_tokens=TOOL_DECISION_MAX_TOKENS
            )
        except ModelCallException as e:
            # 内部异常（含上游响应体、内网地址）只进日志，不回显给用户
            logger.error(f"Agent 第 {iteration + 1} 次调用失败: {e}", exc_info=True)
            yield AGENT_ERROR_TEXT
            return

        _account_usage(usage, messages, response)

        if not response.strip():
            # 推理型模型把配额烧在思考上时，content 就是空的。
            # 以前这里会被判成「无工具调用」，于是把空串当最终回答推给用户 ——
            # 界面上是一条完全空白的回复，落库也是空的。
            logger.warning(f"Agent 迭代 {iteration + 1}: 返回空内容，疑似思考占满输出配额")
            continue

        # 尝试解析工具调用
        tool_call = _parse_tool_call(response)

        if tool_call is None:
            if _TOOL_JSON_HEAD.match(response):
                # 是工具调用 JSON 但解析不出来（被截断/缺字段），
                # 直接当答案给用户，屏幕上就是一屏花括号
                logger.warning(
                    f"Agent 迭代 {iteration + 1}: 工具调用解析失败，原始输出={response[:200]}"
                )
                yield TOOL_LOOP_TEXT
                return
            # 没有工具调用，response 就是最终回答，直接 yield
            logger.info(f"Agent 迭代 {iteration+1}: 无工具调用，输出最终回答")
            yield response
            return

        # 执行工具
        logger.info(f"Agent 迭代 {iteration+1}: 调用工具 {tool_call.get('tool')}")
        tool_result = _execute_tool(tool_call, db)

        # 把工具命中的岗位回传给上层（用于推 SSE sources + 落库）
        if on_jobs is not None:
            hit_jobs = tool_result.get("jobs")
            if isinstance(hit_jobs, list) and hit_jobs:
                try:
                    on_jobs(hit_jobs)
                except Exception as cb_err:  # noqa: BLE001
                    logger.warning(f"on_jobs 回调失败（不影响回答）: {cb_err}")

        # 把工具调用 + 结果加入 messages，让 LLM 看到上下文
        messages.append({"role": "assistant", "content": json.dumps(tool_call, ensure_ascii=False)})
        messages.append({
            "role": "user",
            "content": f"工具执行结果：\n{json.dumps(tool_result, ensure_ascii=False, indent=2)}\n\n请基于以上数据回答我的问题，必须引用具体岗位编号。",
        })

        # 如果是最后一次迭代，强制让 LLM 给最终答案
        if iteration == max_iter - 1:
            messages.append({
                "role": "user",
                "content": "已达到最大迭代次数，请直接基于已有数据回答，不要再调用工具。",
            })

    # 迭代用尽，流式输出最终回答
    logger.info("Agent 工具迭代完成，流式输出最终回答")
    # 最终流式调用的 messages 是完整上下文（system + 历史 + 工具结果），
    # prompt 字数必须计入 usage；completion 由上层按最终回答字数另计
    _account_usage(usage, messages, "")
    emitted, head = 0, ""
    try:
        for token in provider.chat_stream(messages, temperature=0.5, max_tokens=2048):
            head += token
            # 收尾阶段仍在吐工具调用 JSON，说明它没按「直接回答」的指令收手。
            # 只检查开头 64 字符：正文里偶尔提到 {"tool": ...} 不该被误伤
            if len(head) <= 64 and _TOOL_JSON_HEAD.match(head):
                logger.warning("Agent 收尾仍输出工具调用，已拦截")
                yield TOOL_LOOP_TEXT
                return
            emitted += len(token)
            yield token
    except ModelCallException as e:
        # 与主循环失败同口径：内部异常只进日志，给用户带「切换到 RAG 模式」的统一文案，
        # 不能让 ModelCallException 冒到路由变成通用「AI 回复失败」
        logger.error(f"Agent 收尾流式调用失败: {e}", exc_info=True)
        yield AGENT_ERROR_TEXT
        return

    if emitted == 0:
        yield EMPTY_ANSWER_TEXT


def agent_chat(
    db: Session,
    user_message: str,
    history_messages: list,
    model_name: str = None,
) -> str:
    """Agent 非流式对话（汇总所有 token）"""
    chunks = []
    for token in agent_chat_stream(db, user_message, history_messages, model_name):
        chunks.append(token)
    return "".join(chunks)
