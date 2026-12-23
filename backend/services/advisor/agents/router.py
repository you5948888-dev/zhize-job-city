"""Router（意图分流器）。

只做一件事：把用户输入分成「闲聊」或「研究」，并抽出 job / city_a / city_b。
LLM 失败时降级到规则抽取；规则也抽不出城市则按闲聊处理 —— 宁可不研究，也不乱研究。

对应验收标准 1：`uv run main.py "你好"` 不进入规划与采集。
"""
import logging
import re

from services.advisor import decision
from services.advisor.data.cities import is_known, normalize
from services.advisor.identity import detect_identity, identity_label
from services.advisor.llm import chat_json, get_llm_by_type

logger = logging.getLogger(__name__)

SYSTEM = """你是意图识别助手，负责判断用户输入属于哪一类，并抽取结构化字段。

判断规则：
- 意图=research：用户在比较两个（或多个）城市做某个职业/岗位的选择，例如"做后端开发，去杭州还是郑州"。
- 意图=chat：问候、闲聊、吐槽、与城市选择无关的问题。

输出严格 JSON（不要代码块、不要解释）：
{
  "intent": "research" 或 "chat",
  "job": "岗位名称，如 后端开发 / Python 开发 / 算法工程师 / 大模型应用开发 / AI 产品经理",
  "city_a": "第一个城市",
  "city_b": "第二个城市",
  "reply": "意图=chat 时的直接回复文案；意图=research 时填空字符串"
}

要求：
- job 只写岗位本身，不要带"工作""岗位"之外的修饰词。
- 城市名不带"市"字多余前缀、不带标点。
"""


def _as_text(value) -> str:
    """LLM 字段值是列表/数字/None 时一律当空串，不能因为形状不对把整轮研究抛崩。"""
    return value if isinstance(value, str) else ""


def _clean(s: str) -> str:
    return re.sub(r"[，,。？?！!、\s]", "", _as_text(s)).strip()


_JOB_PREFIX = r"^(做|干|从事|当|搞|想做|想干|想去|想当|我是|想去当)+"
_CITY_MARKER = re.compile(r"(去|到|在|回)\s*([\u4e00-\u9fa5]{2,5})")
_CITY_RE = re.compile(r"^[\u4e00-\u9fa5]{2,5}$")


_CITY_TAIL = re.compile(r"(比较好|比较好一些|更好|更好一些|怎么样|如何|划算|不错|更有前途|好|呢|吧|啊)+$")


def _is_multi_city(question: str) -> bool:
    """三城及以上判定：`A还是B还是C` 与 `去A、B还是C` 两个常见写法都要拦住。

    规则兜底 `_rule_extract` 只切第一个「还是」，枚举写法的第三城会被静默丢掉；
    而且只检查 `count("还是")` 时，规则兜底在判到那一行之前就已经把问题当闲聊返回了。
    """
    q = question or ""
    if q.count("还是") >= 2:
        return True
    # 城市名 token 不能再吞掉「去/到/在/回」：否则「老家在郑州，去杭州还是南京」
    # 会把「去杭州」当成第二座城市，把带背景城市的正常两城对比误判成三城
    city = r"(?:(?!去|到|在|回)[\u4e00-\u9fa5]){2,5}"
    sep = r"\s*[、,，和与及跟]\s*"
    if re.search(rf"(?:去|到|在|回)\s*{city}(?:{sep}{city})+\s*还是", q):
        return True
    if re.search(rf"还是\s*{city}(?:{sep}{city})+", q):
        return True
    return False


def _clean_city(s: str) -> str:
    s = re.sub(r"[，,。？?！!、\s市省]", "", s or "")
    return _CITY_TAIL.sub("", s)


def _clean_job(s: str) -> str:
    s = re.sub(r"[，,。？?！!、\s]", "", s or "")
    s = re.sub(_JOB_PREFIX, "", s)
    # 再砍掉口语前缀："帮我看看做数据分析" → "数据分析"
    for verb in ("从事", "做", "干", "当", "搞"):
        pos = s.rfind(verb)
        if pos != -1:
            s = s[pos + len(verb):]
            break
    return re.sub(r"(怎么样|如何|有前途吗|好不好|岗位|职位)$", "", s)


def _rule_extract(question: str) -> dict | None:
    """规则兜底：从「做X，去A还是B」这类句式里抽 job / city_a / city_b。

    注意顺序：**不能先按逗号截断** —— "做后端开发，去杭州还是郑州" 里逗号在「去」之前，
    先截断会把「去杭州」丢掉，导致把「开发」误当成城市。
    """
    if "还是" not in question:
        return None

    left, right = question.split("还是", 1)
    city_b = _clean_city(re.split(r"[，,。？?！!]", right)[0])

    hits = list(_CITY_MARKER.finditer(left))
    if hits:
        last = hits[-1]                       # 取最后一个「去X」，避免被前文干扰
        city_a = _clean_city(last.group(2))
        job = _clean_job(left[: last.start()])
    else:
        # 没有「去/到」标记时，退一步：取 left 末尾的 2-3 字地名，剩下的当岗位
        tail = re.split(r"[，,、\s]", left.strip())[-1]
        if not _CITY_RE.match(tail) or len(tail) < 2:
            return None
        city_a = _clean_city(tail)
        job = _clean_job(left[: -len(tail)])

    if not job or not (2 <= len(city_a) <= 5) or not (2 <= len(city_b) <= 5):
        return None
    # 同城不再直接丢成闲聊：要走到下面的决策判定，给「需要两个不同城市」的明确文案，
    # 否则用户只会收到一句「你好，我可以帮你…」，看起来像系统没听懂
    if city_a in job or city_b in job:
        return None
    return {"job": job, "city_a": city_a, "city_b": city_b}


def route(question: str) -> dict:
    """返回可写回 State 的字段字典。"""
    # 三城以上先拦：在调 LLM / 规则兜底之前判，否则规则分支会先把它当闲聊或只取两城继续研究
    if _is_multi_city(question):
        logger.info("[router] 提到 3 个及以上城市，要求先选两个")
        return {"intent": "reject", "chat_reply": decision.MULTI_CITY_MSG,
                "job": "", "city_a": "", "city_b": ""}

    # 身份用关键词规则定，不交给 LLM：可解释、可复算、不花 token，
    # 且能立刻写进报告口径段（详见 advisor/identity.py 里的城市翻转数据）
    identity = detect_identity(question)
    llm = get_llm_by_type("basic")
    data = chat_json(
        llm,
        SYSTEM,
        f"用户输入：{question}",
        default=None,
        tag="router",
    )

    intent = ""
    job = city_a = city_b = ""
    reply = ""

    if isinstance(data, dict):
        intent = str(data.get("intent", "")).strip().lower()
        job = _clean(data.get("job"))
        city_a = _clean(data.get("city_a"))
        city_b = _clean(data.get("city_b"))
        reply = _as_text(data.get("reply")).strip()

    if intent not in ("chat", "research") or (intent == "research" and not (job and city_a and city_b)):
        # LLM 不可用或结果不可信 → 走规则
        logger.warning("[router] LLM 结果不可用，启用规则兜底")
        hit = _rule_extract(question)
        if hit:
            intent, job, city_a, city_b = "research", hit["job"], hit["city_a"], hit["city_b"]
        else:
            intent, job, city_a, city_b = "chat", "", "", ""

    if intent == "chat":
        reply = reply or "你好！我可以帮你做「做某个岗位，去 A 城市还是 B 城市」这类决策研究。输入你的问题试试吧。"
        logger.info("[router] 判定为闲聊，不启动研究流程")
        return {"intent": "chat", "chat_reply": reply, "job": "", "city_a": "", "city_b": ""}

    # 城市归一放在这里（LLM 分支与规则分支的汇合点），下游全部按规范名工作：
    # 状态里的 city 是合并器 key，也是报告与前端精确匹配的依据
    city_a, city_b = normalize(city_a), normalize(city_b)
    for city in (city_a, city_b):
        if city and not is_known(city):
            # 不拦截：37 城只是常用样本，嘉兴、绍兴这类真实城市没收录很正常。
            # 拦掉等于把「未收录」误判成「不存在」，成本要花在报告标注上，不是拒绝服务
            logger.info(f"[router] 城市「{city}」未收录于成本先验表，按「其他」档处理（结果会标注估值）")

    # 决策类型（P11）：判定必须可解释，报告会原样引用 decision_note
    dtype, note = decision.classify(question, city_a, city_b)
    if dtype == decision.DecisionType.SAME_CITY:
        msg = decision.reject_message(question, dtype)
        logger.info(f"[router] 同城拒答：{msg}")
        return {"intent": "reject", "chat_reply": msg,
                "job": job, "city_a": city_a, "city_b": city_b,
                "decision_type": dtype.value, "decision_note": note}

    logger.info(f"[router] 判定为研究：job={job}, city_a={city_a}, city_b={city_b}，"
                f"用工身份={identity_label(identity)}，{decision.explain(dtype, note)}")
    return {"intent": "research", "job": job, "city_a": city_a, "city_b": city_b,
            "chat_reply": "", "decision_type": dtype.value,
            "identity": identity_label(identity),
            "decision_note": decision.explain(dtype, note)}
