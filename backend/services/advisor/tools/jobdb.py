"""本地岗位库（aijob_analysis）适配器 —— 步骤 1 的「第 0 层」数据源。

为什么要接它：搜索摘要抽岗位的召回率和稳定性都不行（ddgs 限流、聚合页多）。
本地库里是**爬虫落库的结构化岗位**：公司 / 岗位 / 薪资上下限（已统一为元/月）/ 技能 / 原始链接，
正好一一对应我们 JobPosting 的字段，也天然满足「链接可追溯」。

取数口径（都是踩过坑之后加的）：
- `job_url` **排序优先而非硬过滤**：早期要求必须有链接，结果杭州/郑州两城共 39 条岗位
  因为 `job_url` 为空被全部剔除，命中 0 条 → 只能转去搜索。
  现改为「有链接的排前面」，没链接的照样贡献薪资样本（报告里标注"无原文"）。
- 排除**实习**：实习月薪普遍 4~8K，混进社招样本会把可支配收入中位数拉垮
- 只要 `salary_min>=3000` 的全职岗位（库里混有「算法设计-数控系统 1500-2500」这类脏数据）
- 纯可选：库连不上 / 没装驱动 / 查不到，一律返回 []，绝不抛异常（约束 1）

数据来源分工（重要）：
- **岗位数据**：优先本地爬虫库（结构化、已清洗、免费），库中不足才降级到网络搜索
- **成本数据**（租金/消费）：只能用搜索（Tavily），爬虫库没有这类数据
"""
import logging
import math
import re
import threading

from services.advisor.config import env_int, get_env
from services.advisor.data.cities import is_city_value, normalize
from services.job_family import family_aliases, family_of
from services.salary_stats import (
    DEFAULT_MIN_N,
    MIN_SALARY,
    STATS_TYPES,
    aggregate,
    months_of,
    clean_title,
    one_line,
)
from services.skill_extractor import split_skills

logger = logging.getLogger(__name__)

# 取数口径默认值来自 `services.salary_stats`（主站与顾问线共用），
# env 只用于排障时临时改，不要为某一处业务单独调。
_TYPES = tuple(t.strip() for t in get_env("JOB_DB_TYPES", ",".join(STATS_TYPES)).split(",") if t.strip())
_MIN_SALARY = env_int("JOB_DB_MIN_SALARY", MIN_SALARY)
# 抽样参数：多取候选再在 Python 里去重/分层，避免 `LIMIT n` 把「最近一次采集的那批」整批搬走
CANDIDATE_FACTOR = 5
MAX_PER_COMPANY = 2
FRESH_DAYS = env_int("JOB_DB_FRESH_DAYS", 180)
# 全量统计上限：超过就按 MOD(id, k) 等距抽样（确定性，可复现）
STATS_LIMIT = env_int("JOB_DB_STATS_LIMIT", 2000)
# 去重后少于此数 → 判为「本城该族样本不足」，调用方应退回搜索（Q9）
STATS_MIN_N = env_int("JOB_DB_STATS_MIN_N", DEFAULT_MIN_N)
_unavailable = False          # 连不上就整个进程不再重试，避免每步都卡超时
_conn = None
# pymysql 的 Connection 不是线程安全的：多智能体并行采集两城时，
# 两个线程共用同一连接会互相踩协议（报 Packet sequence number wrong）。
_lock = threading.Lock()
# 首次连接 / ping 重建也必须串行：两城并行时两个线程同时看到 `_conn is None`
# 会各建一条连接，后写入者覆盖全局变量，另一条直接泄漏（还可能被 ping 失败路径误关）
_connect_lock = threading.Lock()


# 清洗函数的实现在 `services.salary_stats`：去重键（公司 + 规范标题 + 城市）两边必须
# 同源，各写一份就会出现「同一个岗位在主站与报告里被算成两条」。
_one_line = one_line
_clean_title = clean_title


_JOB_SUFFIX_RE = re.compile(r"(开发工程师|工程师|应用|研发|开发|经理|专员|岗位|实习生|岗)$")


def _keywords(job: str) -> list[str]:
    """从岗位名派生 LIKE 关键词：「后端开发」→ 后端；「算法工程师」→ 算法。

    两个坑（都是实测踩到的）：
    - 用户会说「Python 开发」「AI 产品经理」（带空格），库里存的是「Python开发」，
      LIKE 直接匹配不上 → 空格版和无空格版各给一份
    - 只剥一层后缀时「大模型应用开发」停在「大模型应用」，仍然查不到「大模型算法工程师」
      → 连剥两层（应用/研发/开发这类泛活动词才剥，「算法」「数据」这类语义词不剥）
    """
    job = re.sub(r"\s+", "", (job or "").strip())
    base = job
    for _ in range(2):
        nxt = _JOB_SUFFIX_RE.sub("", base).strip()
        if not nxt or nxt == base:
            break
        base = nxt
    # 岗位族别名：用户搜「大模型应用开发」，库里可能写的是「LLM 应用工程师」「AIGC 应用开发」，
    # 只按原词 LIKE 是 0 命中，然后静默降级成联网搜索。取族内最长的 3 个中文别名补召回，
    # 不无脑全加 —— LIKE 参数越多扫得越慢，且宽词（如「运营」）会拉进大量无关岗位。
    kws = [job, base]
    family = family_of(job)
    if family:
        kws.extend([a for a in family_aliases(family) if len(a) >= 4][:3])
    # 空岗位名要保留 [""]：LIKE '%%' 等价于不过滤，coverage 校验依赖这个行为
    return list(dict.fromkeys(k for k in kws if k is not None)) or [""]


def _connect():
    global _conn, _unavailable
    with _connect_lock:
        if _unavailable:
            return None
        # 已有连接先探活：研究任务一轮可能跑十几分钟，
        # 空闲超过 MySQL wait_timeout 后旧连接已死，不 ping 会一直查询失败
        if _conn is not None:
            try:
                # 不传 reconnect=True：新版 pymysql 已废弃该参数，
                # 这里 ping 失败就关闭并走下面的新建逻辑
                _conn.ping()
                return _conn
            except Exception as e:  # noqa: BLE001
                logger.warning(f"[jobdb] 旧连接失效，重建: {e}")
                try:
                    _conn.close()
                except Exception:  # noqa: BLE001
                    logger.debug("_connect 处忽略异常", exc_info=True)
                _conn = None

        if get_env("JOB_DB_ENABLED", "true").lower() not in ("1", "true", "yes", "on"):
            _unavailable = True
            return None
        try:
            import pymysql  # 纯 Python 驱动，可选依赖

            _conn = pymysql.connect(
                host=get_env("JOB_DB_HOST", "127.0.0.1"),
                port=int(get_env("JOB_DB_PORT", "3306")),
                user=get_env("JOB_DB_USER", "root"),
                password=get_env("JOB_DB_PASSWORD", ""),
                # 库名一律小写：Windows 的 MySQL 大小写不敏感，Linux 默认敏感，
                # 写 "AIjob_analysis" 会出现「本机查得到数据、服务器一条都没有」
                database=get_env("JOB_DB_NAME", "aijob_analysis"),
                charset="utf8mb4",
                connect_timeout=3,
                read_timeout=5,
            )
            logger.info("[jobdb] 已连接本地岗位库")
        except Exception as e:
            _unavailable = True
            logger.warning(f"[jobdb] 连不上岗位库，跳过该数据源（降级到搜索）: {e}")
            return None
        return _conn


def _drop(conn) -> None:
    """
    丢弃一条可疑连接：关闭并清空全局缓存，下次 _connect() 会新建。

    不加锁是刻意的 —— conn 已处于异常状态，此时若另一线程正在用它，
    它自己也会走重试路径；为了「关一条坏连接」去抢查询用的锁，反而会把
    正常查询卡在 close() 后面。
    """
    global _conn
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        logger.debug("_drop 处忽略异常", exc_info=True)
    with _connect_lock:
        if _conn is conn:
            _conn = None


def query_jobs(job: str, city: str, limit: int = 5,
               job_type: str | None = None) -> list[dict]:
    """按岗位 + 城市查本地库。返回
    [{company, title, salary_min, salary_max, salary_months, skills, url, job_type, platform}]。

    `salary_min/max` 是**月基薪**；`salary_months` 是年发薪月数（缺省 12）。
    两者分开返回而不是在这里折成月等效：展示表格要显示岗位实发的月基薪，
    只有参与分位计算时才折算 —— 折算动作统一在调用方用 `calc.monthly_equiv` 做一次。

    `job_type` 传了就只看该用工身份（见 `types_for`）。
    """
    # 库里的 city 由各平台爬虫各写各的（「杭州」「杭州市」都有），
    # 请求侧先归一，再靠下面的 LIKE 兜住后缀差异
    city = normalize(city)
    if not city:
        return []           # 空城市会让 `city LIKE '%%'` 退化成匹配全国岗位
    types = types_for(job_type)
    conn = _connect()
    if conn is None:
        return []

    try:
        out = _query(conn, job, city, limit, types)
    except Exception as e:  # noqa: BLE001
        # 一轮研究要跑十几分钟，中途 MySQL 掉连接不算异常（实测报过
        # SSLV3_ALERT_BAD_RECORD_MAC）。不重试的代价是整城的真实岗位被记成
        # 0 条、静默降级到搜索：实测库里杭州有 202 条，报告却按「无数据」
        # 判定，可信度从强掉到弱 —— 纯可靠性问题，不是数据问题。
        # 查询是只读的，重试一次没有任何副作用。
        logger.warning(f"[jobdb] 查询失败，重建连接后重试 1 次: {e}")
        _drop(conn)
        conn = _connect()
        if conn is None:
            return []
        try:
            out = _query(conn, job, city, limit, types)
        except Exception as e2:  # noqa: BLE001
            logger.warning(f"[jobdb] 重试仍失败（降级到搜索）: {e2}")
            _drop(conn)
            return []

    if not out:
        _explain_empty(city, job)
    return out


def _sample_rows(rows: list[dict], limit: int) -> list[dict]:
    """每公司 ≤2 条 + 按平台轮转。

    为什么不能直接 `LIMIT n`：SQL 排序是「有链接 + 最近采集」，取前 N 条等于把
    **最近一次采集的那批**整批搬进报告 —— 库里 BOSS 占 87%，还常见同一公司多个岗位，
    于是「两城各 12 条」看着样本很足，实际可能只来自一家公司、一个平台。
    """
    retained: list[dict] = []
    per_company: dict[str, int] = {}
    for row in rows:
        company = row.get("company") or "（未披露）"
        if per_company.get(company, 0) >= MAX_PER_COMPANY:
            continue
        per_company[company] = per_company.get(company, 0) + 1
        retained.append(row)

    buckets: dict[str, list[dict]] = {}
    for row in retained:
        buckets.setdefault(row.get("platform") or "未知", []).append(row)

    out: list[dict] = []
    keys = list(buckets)
    while len(out) < limit:
        moved = False
        for key in keys:
            if not buckets[key]:
                continue
            out.append(buckets[key].pop(0))
            moved = True
            if len(out) >= limit:
                break
        if not moved:
            break
    return out


_warned_default_types = False


def types_for(job_type: str | None = None) -> tuple[str, ...]:
    """用工身份 → 参与取数的 job_type 集合。

    不传 = env 里的 `JOB_DB_TYPES`（默认社招 + 校招，保持旧行为）；
    传了就**只用这一个值**。身份必须单算的理由见 `advisor/identity.py`：
    社招与校招的差价方向按城市翻转，混算等于两边都不准。

    混算兜底**保留但会告警**：直接改成默认「社招」更糟 —— router 没跑到时
    会把校招数据静默印成社招结论，而混算至少两边都在里面。
    只告警一次：一次研究要查十几个城市/岗位组合，每次都打就是噪声。
    """
    global _warned_default_types
    value = (job_type or "").strip()
    if value:
        return (value,)
    if not _warned_default_types:
        _warned_default_types = True
        logger.warning(
            f"[jobdb] 未指定用工身份，回落到混算口径 {_TYPES} —— "
            f"身份应由 router 的 detect_identity 给出"
        )
    return _TYPES


def _query(conn, job: str, city: str, limit: int, types: tuple[str, ...]) -> list[dict]:
    kws = _keywords(job)
    title_clause = " OR ".join(["job_title LIKE %s"] * len(kws))
    type_clause = ", ".join(["%s"] * len(types)) or "''"
    # 多取候选再在 Python 里做去重与分层：窗口函数在 MySQL 5.7 上会直接报错，
    # 而「多取几十行」是最便宜的保险
    candidate = min(max(limit * CANDIDATE_FACTOR, 40), 300)
    sql = f"""
        SELECT company, job_title, salary_min, salary_max, skills, job_url, job_type, platform,
               salary_months
        FROM jobs
        WHERE (city = %s OR city LIKE %s)
          AND ({title_clause})
          AND salary_min >= %s AND salary_max >= salary_min
          AND job_type IN ({type_clause})
        ORDER BY (job_url IS NOT NULL AND job_url <> '') DESC,
                 (created_at >= DATE_SUB(NOW(), INTERVAL %s DAY)) DESC,
                 RAND()
        LIMIT %s
    """
    params = ([city, f"%{city}%"] + [f"%{k}%" for k in kws] + [_MIN_SALARY]
              + list(types) + [FRESH_DAYS, candidate])

    # 串行化访问共享连接：查询本身很快（毫秒级），加锁的代价远小于并发踩协议
    with _lock:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    out = []
    for company, title, s_min, s_max, skills, url, jtype, platform, months in rows:
        jt = (jtype or "").strip()
        fixed_title = _clean_title(title, jt)
        if not fixed_title:
            continue
        out.append({
            "company": _one_line(company),
            "title": fixed_title,
            "salary_min": int(float(s_min)),
            "salary_max": int(float(s_max)),
            # 年发薪月数：展示表格与回退口径都要用，缺省由 12 兜住（历史行是 NULL）
            "salary_months": months_of(months),
            # 走统一拆分：兼容历史行里的「、」「,」分隔，并把 k8s/springboot 这类写法
            # 对齐成 Kubernetes/Spring Boot，否则库里的技能和搜索抽取的技能是两套词
            "skills": split_skills(skills),
            "url": (url or "").strip(),
            "job_type": jt,
            # 平台用于「样本是否被单一渠道垄断」的披露，也用于抽样时的分层
            "platform": _one_line(platform),
        })
    sampled = _sample_rows(out, limit)
    logger.info(
        f"[jobdb] {city} / {job} 命中 {len(out)} 条，按公司/平台抽样后 {len(sampled)} 条"
    )
    return sampled


# SQL 列 → aggregate 字段名。按名映射而不是按位置解包：
# 加列时（salary_months 就是这么加的）只需在 SELECT 里补一列，
# 少一列也只是缺省 12，不会把整条链路解包崩掉。
_STATS_COLUMNS = ("company", "title", "salary_min", "salary_max",
                  "platform", "salary_months")


def _summarize_rows(rows: list[tuple], city: str) -> dict:
    """行 → 去重后的统计。

    去重键、组内取中位、分位取整、年发薪月数折算这些**口径**都在
    `services.salary_stats.aggregate`，这里只做「SQL 元组 → dict」的适配。
    历史上这套逻辑在本文件里独立实现过一份，与主站统计各算一套，
    同一批库给出相差 25% 的城市中位数 —— 不要再在本地重算。
    """
    return aggregate(
        [dict(zip(_STATS_COLUMNS, row), city=city) for row in rows],
        city=city,
        min_samples=STATS_MIN_N,
    )


def stats_jobs(job: str, city: str, job_type: str | None = None) -> dict:
    """全量统计（不抽样）：返回薪资中点列表、去重后条数、平台分布。

    `job_type` 传了就只统计该用工身份的岗位。身份单算后样本会减少
    （实测北京 260 → 社招 192 / 校招 77），由 `sufficient` 如实反映 ——
    不足 20 条时调用方退回搜索，而不是退回「社招+校招混算」冒充。

    **为什么不复用 `query_jobs` 的抽样**：12 条样本的 P50 实测在 20000~25750 之间跳
    （同一问题连跑三次），而可支配收入直接用这个 P50 —— 报告等于每次都换个答案。
    全量算出来的分位是确定的，同一问题两次一致，报告才能对账。

    去重口径（Q13）：`company + 规范化标题 + city`，同组多条取中点中位数。
    同一岗位常在同城多个平台重复发布，不去重会把热门岗的权重放大。

    规模兜底（Q12）：超过 `JOB_DB_STATS_LIMIT` 行时按 `MOD(id, k) = 0` **等距抽样**，
    仍然是确定性的（不是 `ORDER BY RAND()`）；`sampled=True` 供报告标注。

    族过滤后不足 `JOB_DB_STATS_MIN_N` 条时 `sufficient=False`：调用方应退回搜索，
    而不是把 8 条包装成「全量」——那只是把一个更小的样本叫做全量。
    """
    empty = {
        "n": 0, "raw_n": 0, "total": 0, "points": [],
        "platforms": {}, "companies": 0, "sampled": False, "sufficient": False,
    }
    city = normalize(city)
    if not city:
        return empty
    types = types_for(job_type)
    conn = _connect()
    if conn is None:
        return empty

    kws = _keywords(job)
    title_clause = " OR ".join(["job_title LIKE %s"] * len(kws))
    type_clause = ", ".join(["%s"] * len(types)) or "''"
    where = (
        f"(city = %s OR city LIKE %s) AND ({title_clause}) "
        f"AND salary_min >= %s AND salary_max >= salary_min AND job_type IN ({type_clause})"
    )
    params = [city, f"%{city}%"] + [f"%{k}%" for k in kws] + [_MIN_SALARY] + list(types)

    try:
        with _lock:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM jobs WHERE {where}", params)
                total = int(cur.fetchone()[0] or 0)
                if total == 0:
                    return empty
                step = max(1, math.ceil(total / STATS_LIMIT))
                sql = (
                    "SELECT company, job_title, salary_min, salary_max, platform, "
                    "salary_months "
                    f"FROM jobs WHERE {where}"
                )
                q_params = list(params)
                if step > 1:
                    sql += " AND MOD(id, %s) = 0"
                    q_params.append(step)
                cur.execute(sql + " ORDER BY id", q_params)
                rows = cur.fetchall()
    except Exception as e:  # noqa: BLE001  统计失败只是退回抽样，不影响主流程
        logger.warning(f"[jobdb] 全量统计失败（该城退回抽样）: {e}")
        return empty

    out = _summarize_rows(rows, city)
    out.update({
        "raw_n": len(rows),
        "total": total,
        "sampled": len(rows) < total,
        "sufficient": out["n"] >= STATS_MIN_N,
    })
    logger.info(
        f"[jobdb] {city} / {job} 全量统计：库内 {total} 条，取 {len(rows)} 条"
        f"{'（等距抽样）' if len(rows) < total else ''}，去重后 {out['n']} 条；"
        f"平台 {out['platforms']}"
    )
    return out


def _explain_empty(city: str, job: str) -> None:
    """
    查不到时说明原因，三种情况处理方式完全不同：

      1. 库里没有这个城市 → 采集覆盖缺口，要补跑爬虫
      2. 有但只采到实习（被类型口径排除）→ 数据口径问题，同样要补采
      3. 有社招但没有匹配「后端开发」这类词的岗位（库里多为 AI/大模型岗）
         → 搜索兜底是合理的，不必改代码

    不区分的话日志里只有「命中 0 条」，排查时分不清该补数据还是改条件。
    """
    conn = _connect()
    if conn is None:
        return

    type_clause = ", ".join(["%s"] * len(_TYPES)) or "''"
    try:
        with _lock:
            with conn.cursor() as cur:
                cur.execute(
                    # 与 query_jobs 同口径（含 LIKE）：库里若存的是「杭州市」，
                    # 只用 city=%s 精确匹配会查空，把「有数据」误报成「采集缺口」
                    "SELECT job_type, COUNT(*) FROM jobs "
                    "WHERE (city=%s OR city LIKE %s) GROUP BY job_type",
                    (city, f"%{city}%"),
                )
                dist = cur.fetchall()
                cur.execute(
                    f"SELECT COUNT(*) FROM jobs WHERE (city=%s OR city LIKE %s) "
                    f"AND job_type IN ({type_clause}) AND salary_min >= %s",
                    [city, f"%{city}%"] + list(_TYPES) + [_MIN_SALARY],
                )
                eligible = int(cur.fetchone()[0])
    except Exception:  # noqa: BLE001
        return

    if not dist:
        logger.info(f"[jobdb] {city} 库中无任何岗位数据 → 采集覆盖缺口，该城降级到网络搜索")
        return

    summary = "、".join(f"{t or '未知'}:{c}" for t, c in dist)
    if eligible == 0:
        logger.warning(
            f"[jobdb] {city} 库中只有 {'/'.join(_TYPES)} 口径外的数据（类型分布：{summary}）"
            f" → 采集缺口，该城降级到网络搜索"
        )
    else:
        logger.info(
            f"[jobdb] {city} 库中有 {eligible} 条可用岗位，但标题都不含「{job}」相关词"
            f"（类型分布：{summary}）→ 属正常现象，降级到网络搜索补充"
        )


def coverage() -> dict:
    """
    各城市在**可用口径内**的岗位数量，用于暴露采集覆盖缺口。

    例：{'北京': 88, '郑州': 20, '杭州': 0} —— 杭州为 0 说明只采到实习，
    城市研究里该城的岗位只能靠搜索，数据质量天然差一档。
    """
    conn = _connect()
    if conn is None:
        return {}
    type_clause = ", ".join(["%s"] * len(_TYPES)) or "''"
    try:
        with _lock:
            with conn.cursor() as cur:
                cur.execute(
                    # 口径与 query_jobs 保持一致：不再强制要求链接（链接只影响排序），
                    # 否则会把「有数据但没链接」的城市显示成 0，误导成采集缺口
                    f"SELECT city, COUNT(*) FROM jobs "
                    f"WHERE job_type IN ({type_clause}) AND salary_min >= %s "
                    f"GROUP BY city ORDER BY COUNT(*) DESC",
                    list(_TYPES) + [_MIN_SALARY],
                )
                rows = cur.fetchall()
    except Exception:  # noqa: BLE001
        return {}

    # SQL 的 GROUP BY 按原始字符串分组，库里同时存在「杭州」「杭州市」时会出现两格。
    # 这里按规范名再聚合一次，前端看到的就是一座城市一个数
    out: dict[str, int] = {}
    for name, count in rows:
        # 「全国」这类取值是真实岗位但没有单一城市归属，放进覆盖度会凭空多出一座城市
        if not is_city_value(name):
            continue
        key = normalize(name)
        out[key] = out.get(key, 0) + int(count)
    return dict(sorted(out.items(), key=lambda kv: kv[1], reverse=True))


def raw_city_distribution() -> dict[str, int]:
    """
    各城市**原始写法**的岗位数，不做任何归一。

    供主数据审计使用：只有看原始值才能发现「全国」这类非城市脏值，
    以及「杭州」「杭州市」混写。归一后的 coverage() 会把这两类问题一起抹平，
    恰恰是审计最想看见的东西。
    """
    conn = _connect()
    if conn is None:
        return {}
    try:
        with _lock:
            with conn.cursor() as cur:
                cur.execute("SELECT city, COUNT(*) FROM jobs GROUP BY city ORDER BY COUNT(*) DESC")
                rows = cur.fetchall()
    except Exception:  # noqa: BLE001
        return {}
    return {(name or "").strip(): int(count) for name, count in rows}


def available() -> bool:
    return _connect() is not None
