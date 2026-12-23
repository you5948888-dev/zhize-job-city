# 智择 ZhiZe · 开发进度


## 当前版本 v2.13.61

**最后更新**：2026-12-22
**系统定位**：智择 ZhiZe · AI 求职与城市择居决策平台 —— 岗位洞察 / 简历匹配 / 智能问答 / 城市择居
**技术栈**：FastAPI + SQLAlchemy + MySQL 8.0 + Vue 3 + Element Plus + ECharts + ChromaDB + Playwright + DrissionPage + fontTools
**代码规模**：约 5.2 万行（Python ≈4.1 万 / Vue+JS ≈1.1 万，含 tests，排除 node_modules、dist、`__pycache__`，v2.9.0 实测）| 29 份文档（`docs/` 24 份 md + 仓库根 5 份）| 78 个路由（`api/routes/*.py` 装饰器计数，v2.11.1 实测）| 1119 项测试（1119 passed / 0 skipped，2026-12-22 实测）

---

## 版本更新记录

| 版本 | 日期 | 关键更新 |
|------|------|----------|

| v2.13.61 | 2026-12-22 | **第 101 轮：闭环第 100 轮登记的 #213（`ensure_costs` 城市归一兜底）。该函数以原始 `c.city` 建 dict，绕过校验的 `CityCost.model_construct(city="杭州市")` 匹配不到「杭州」，返回全新空对象导致已采租金/样本数/来源链接静默丢失；改为先过 `merge_costs` 按规范名归并并字段级合并，再用 `normalize()` 索引两城。守卫测试新增 1 项断言非规范城市名保留字段 |
| v2.13.60 | 2026-12-22 | **第 100 轮：对尚未整表走查的「城市择居 · 成本采集链路」（`services/advisor/agents/cost_researcher.py`）按 §8 走查，闭环 #210（候选 `inf`/`1e309` 在 `int(float(...))` 抛 `OverflowError`，整轮两城成本被 `_safe` 吞成空列表；捕获并告警跳过该候选）、#211（重复 `source_index` 刷成「3 个来源取中位」，越界/缺失编号回退 `results[0].url` 伪溯源；有检索结果时要求有效编号并按 URL 去重）、#212（单城异常被 `collect_cost` 直接丢弃，后续由 `ensure_costs` 重建空对象致 calculator 按租金 0 减法；异常城改走 `_prior_fallback` 城市先验估值并抽出 `_store_result` 统一写回与引用）；另登记 #213（`ensure_costs` 未按规范城市名匹配，绕过校验的非规范对象会丢字段）** |
| v2.13.59 | 2026-12-22 | **第 99 轮：收口第 98 轮登记项 #207/#208，并修复日志守卫随机采样偶发红 #209。#207：`dispatcher.sanitize_plan` 的 `_has_res` 只认旧状态 `role`，真实 `Step` 用 `target`，导致 done 步骤被误判假完成重置 pending；改认 `role or target`。#208：`reporter_node` 报告文件名只到秒，同城同对并发任务同秒完成互相覆盖；抽出 `nodes._write_report` 独占创建、冲突追加序号，两份报告均保留。#209：`test_request_traffic_is_not_persisted_by_default` 依赖默认 1% 随机采样偶发失败，用例内固定 `LOG_SAMPLE_RATE=0.0` 消除随机性** |
| v2.13.58 | 2026-12-22 | **第 98 轮：对尚未整表走查的「城市择居 · 图编排、调度与质量评分」（`services/advisor/graph/nodes.py`、`edges.py`、`builder.py`、`state.py`、`agents/scorer.py`、`dispatcher.py`、`agents/reporter.py` 统计判据、`config.py`）按 §8 走查，闭环 #204（某城无岗位时 `calculator_node` 构造 `IncomeResult` 未透传已采租金/消费，`build_run_results` 与对比表把成本显示成缺失）、#205（身份单算时 calculator 用库内全量统计而 reporter `_confidence` 只认 `sufficient`，`salary_stats_used`/`salary_n`/薪资分不一致；抽出共用 `salary_stats_used()`）、#206（`MAX_RETRY=abc`/`SCORE_THRESHOLD=nan` 让顾问模块 import 期直接 `ValueError`；新增 `config.env_int`/`env_float` 告警回落并替换 import 期数值解析）；另登记 #207（`dispatcher.sanitize_plan` 对真实 `Step` 误判假完成）、#208（报告文件同秒同名覆盖）** |
| v2.13.57 | 2026-12-22 | **第 97 轮：对尚未整表走查的「城市择居 · 意图分流与税前反解」（`services/advisor/agents/router.py`、`identity.py`、`decision.py`、`requirement.py`、`api/routes/advisor.py` 测算入口）按 §8 走查，闭环 #201（LLM 返回字段类型异常即抛 `TypeError`/`AttributeError` 打断研究；`_as_text` 兜底）、#202（三城问题在规则兜底路径退化成闲聊问候，枚举写法只取两城静默丢第三城；`_is_multi_city` 前移到 LLM/规则之前统一 reject）、#203（测算入参 `inf` 通过校验后 `required_gross` 取整抛 `OverflowError` 变 500；schema 拒绝非有限数且纯函数兜底记 warning）** |
| v2.13.56 | 2026-12-22 | **第 96 轮：对尚未整表走查的「城市择居 · 多源搜索与本地岗位库工具层」（`services/advisor/tools/search.py`、`tools/jobdb.py`）按 §8 走查，闭环 #198（`SEARCH_QUERY_WORKERS` 非整数让 `multi_search` 抛 `ValueError` 打断整轮研究；解析失败回落 3 并告警）、#199（两城并行首次 `jobdb._connect` 无锁各建一条连接，后写入覆盖全局、另一条泄漏；加 `_connect_lock` 串行化连接/ping 重建）、#200（空城市名让 `city LIKE '%%'` 退化成匹配全国岗位，`query_jobs`/`stats_jobs` 对空规范城市直接返回空且不查库）** |
| v2.13.55 | 2026-12-22 | **第 95 轮：对尚未整表走查的「城市择居 · 计算与引用可信度」（`services/advisor/calc.py`、`provenance.py`、`gates.py`、`confidence.py`、`delivery.py`）按 §8 走查，闭环 #195（数值回验裸子串匹配：`8000` 命中 `18000`、`7-8k` 命中 `17-18k`，虚假 L3 进引用与计算；改为数字边界匹配）、#196（`Whitelist.resolve` 公司反查分支调用不存在的 `_first_url_with` 必抛 `AttributeError` 且摘要未存 URL；补记录 URL 并返回）、#197（`confidence.evaluate` 缺失维度被权重归一化忽略，只传 `salary=1.0` 也评「强」；缺失项按 0 补齐并参与短板封顶）** |
| v2.13.54 | 2026-12-22 | **第 94 轮：收口 #192（合并备份写入在 commit 之后，写失败已删行且无备份；改为先写备份后提交、失败回滚）；并整表走查「城市择居后台任务与报告存储」闭环 #193（`task_manager._run` 前置导入/trace 异常在 try 外导致用户槽位永久泄漏）、#194（`_ensure_summary_column` 失败也置 `_summary_checked` 导致摘要列永不重试且缺并发保护）** |
| v2.13.53 | 2026-12-22 | **第 93 轮：对存量数据对齐与合并恢复（`services/data_alignment.py`、`scripts/backfill_alignment.py`、`scripts/restore_merge_backup.py`）整表走查，闭环 #189（合并删除撞 `match_results`/`user_behaviors` 外键 1451，删前补 `purge_job_references`）、#190（合并/恢复漏迁 `salary_months`/`work_mode`/`job_family`/`district`，13 薪与工作方式静默丢失）、#191（合并删除只清向量未重建 BM25，稀疏召回残留幽灵 id）；登记 #192（备份写入在 commit 之后，写失败已不可逆删行）** |
| v2.13.52 | 2026-12-22 | **第 92 轮：收口第 91 轮登记未实施的 #187（建议数组/片段字段形状未归一，`[null, "补 Python"]` 与对象字段原样进前端模板却标非降级）、#188（`required_skills` 为空时 `required_match_rate` 返回 0.0 而非 None，与「未解析出必备技能」矛盾）。新增 `_coerce_suggestions`/`_coerce_sections` 归一形状，空维度返回 None 且不对缺失权重补分** |
| v2.13.51 | 2026-12-22 | **第 91 轮：对简历分析与按 JD 优化链路（`api/routes/resume_analysis.py`、`services/resume_analyzer_service.py`）整表走查，闭环 #184（优化建议/片段子步骤失败仍标 degraded=False）、#185（`项目经验` 不计入项目数）、#186（上传分析在事件循环内同步解析文件）；登记 #187/#188** |
| v2.13.50 | 2026-12-22 | **第 90 轮：对岗位字段标准化链路（`services/salary_parser.py`、`services/field_normalizer.py`、`services/skill_extractor.py`、`services/crawl_service.py`、`services/job_service.py` 筛选项）整表走查，闭环 #181（经验区间只取首数字，`1-3年→1年以下`、`10年以上` 为 0 条）、#182（`CI/CD` 落库被拆成 `CI;CD`）、#183（筛选项漏 `在校`，库内 81 条实习岗无法按经验筛）** |
| v2.13.49 | 2026-12-21 | **第 89 轮：对尚未整表走查的请求日志/脱敏/追踪链路（`api/middleware/logging.py`、`core/redact.py`、`core/trace.py`、`core/alerting.py`、`core/log_retention.py`、`core/logger.py`）整表走查，闭环 #178（脱敏正则全用 `\b`，中文属于 `\w`，中文紧贴手机号/邮箱/身份证/token 时整段漏脱敏）、#179（`AlertHandler._persist` 把 ERROR 原文写入 `log_entries`，`log_service.add_log` 未在落库前统一脱敏）、#180（`_archive_overnight_log` 重命名失败时 handler.stream 保持 None，后续文件日志全部写不出去）**。① #178：改用 ASCII 字母数字前后断言并补 `token=`/`:` 形式；② #179：`add_log` 唯一出口对 message/error_detail 过 `redact_text`、request_params 过 `redact_dict`；③ #180：归档失败分支重新打开 app.log，打开失败写 stderr。新增 5 项守卫测试 |
| v2.13.48 | 2026-12-21 | **第 88 轮：对尚未整表走查的用户认证与账号管理链路（`auth_service.py`、`routes/auth.py`、`schemas/user.py`、`core/security.py`、`core/deps.py`）整表走查，闭环 #175（单删用户用批量 DELETE 删会话不触发 ORM 级联，有消息时 MySQL 外键 1451 失败、无外键留孤儿消息）、#176（单删与批量删都不清理择居研究报告 `research_reports` 与后台任务 `research_tasks`）、#177（`RegisterRequest.username` 未去空白，`"  "` 可注册且前端登录 trim 后登不进）**。① #175：先按会话 id 批量删 `Message` 再删 `Conversation`；② #176：两处注销路径补清理两张择居表，单删返回新增报告/任务删除计数并写入审计日志；③ #177：注册与登录 schema 增加 username trim 校验器（trim 后 2-50 位）。新增 3 项守卫测试 |
| v2.13.47 | 2026-12-21 | **第 87 轮：收口 #172（Agent 收尾流式 `chat_stream` 未捕获 `ModelCallException`、最终上下文 prompt 未计入 usage），并对岗位查询/统计/导出链路整表走查闭环 #173（`_month_equiv` 未处理越界年发薪月数，与 `months_of` 不一致：60 薪/6 薪在平台均价与看板分桶被放大或腰斩）、#174（`get_platform_comparison` 均价混入 1500-2500 脏值且缺 `salary_max` 只进下限，出现 avg_min > avg_max 倒挂）**。① #172：收尾流式包 try/except 统一给 `AGENT_ERROR_TEXT`，调用前 `_account_usage` 计入完整 prompt；② #173：`_month_equiv` 用 CASE 将 <12 / >24 月数回落 12，与 Python 侧同公式；③ #174：平台均价过滤上下限均非空且 `salary_min >= MIN_SALARY`。新增 4 项守卫测试 |
| v2.13.46 | 2026-12-21 | **第 86 轮：Agent 主链路 `agent_service` 整表走查，闭环 #169（岗位类型分组未按规范名合并，存量「全职/合同工/远程」与「社招/外包」分裂且空类型成组）、#170（工具执行异常原文含 SQL/表名直接回填给 LLM）、#171（`_parse_tool_call` 代码块分支不校验 `tool` 字段，普通 JSON 回答被误判为工具调用）；登记 #172（收尾流式阶段异常未统一捕获为 `AGENT_ERROR_TEXT`，且该次 prompt 未计入 usage）**。① **#169**：`_tool_count_jobs` / `_tool_salary_stats` 的 job_type 分支按 `canonical_job_type` 归并、过滤空值，与仪表盘/筛选口径一致；② **#170**：`_execute_tool` 异常只记日志，回填 LLM 的改为通用文案；③ **#171**：代码块解析仅在 `isinstance(data, dict) and "tool" in data` 时返回。新增 4 项守卫测试 |
| v2.13.45 | 2026-12-21 | **第 85 轮：智能问答主链路 `chat_service` 整表走查，闭环 #166（RAG 检索异常冒泡把整条对话打成 500，未降级无上下文）、#167（推荐问题读历史按 `created_at` 排序，同秒 user/assistant 错序导致追问上下文倒置）、#168（请求指定未开通 `available=false` 模型未校验，直接采用必然 401）**。① **#166**：`build_rag_context` 捕获检索链路异常、warning 日志、回滚 Session 并返回空上下文，`build_messages` 降级 `no_rag` 提示继续对话；② **#167**：`get_recommendations` 历史改按 `Message.id.desc()` 与 `build_messages` 同口径；③ **#168**：`_resolve_model` 的请求模型分支检查 `available`，未开通回落会话模型/默认。新增 6 项守卫测试 |
| v2.13.44 | 2026-12-21 | **第 84 轮：LLM Provider 与 RAG 向量化链路整表走查，闭环 #163（Embedding 响应条数/结构不校验，静默错位或深层异常）、#164（同步流式 `delta: null` 与非流式 `message: null` 打断整条流）、#165（`/api/chat/rag/stats` 异常原文含本机路径返回给普通登录用户）**。① **#163**：新增 `_parse_embedding_rows` 校验 data 列表、条数一致、index 唯一合法、embedding 非空有限数字，不合法抛可读 `RuntimeError`；② **#164**：MiMo/Qwen/DeepSeek 同步与异步流式及非流式统一空值/畸形 choices 判断，流式跳过、非流式返回空串；③ **#165**：`get_chroma_stats` 错误响应固定通用文案，原始异常只记服务端日志。新增 27 项守卫测试 |
| v2.13.43 | 2026-12-21 | **第 83 轮：RAG 检索基础设施整表走查，闭环 #160（BM25 索引写入非原子，写失败截断旧索引致稀疏召回静默归零）、#161（BM25/混合检索/精排入口非正 `top_k` 按负切片返回近全量）、#162（精排畸形 `results` 抛 AttributeError 不走降级）**。① **#160**：临时文件 + `fsync` + `os.replace`，失败清理并保留旧索引；② **#161**：各入口 `top_k <= 0` 统一返回空；③ **#162**：校验结果结构/唯一 index/有限分数，不合法返回 None 降级。新增 3 项守卫测试 |
| v2.13.42 | 2026-12-21 | **第 82 轮：Agent 工具调用链路整表走查，闭环 #157（薪资统计工具未按月等效且未过滤薪资下限）、#158（搜索工具 `limit` 无下限，负数在 SQLite 变不限量）、#159（城市分组未归一合并且输出「全国」）**。① **#157**：`_tool_salary_stats` 改 `_month_equiv` 月等效 + `MIN_SALARY` 过滤；② **#158**：`_tool_search_jobs` limit 限制 1..30、非法回落 10；③ **#159**：`normalize_city` + `is_city_value` 合并过滤后统计。新增 4 项守卫测试 |
| v2.13.41 | 2026-12-21 | **第 81 轮：文件上传链路整表走查，闭环 #154（落库失败未回滚且磁盘遗留孤儿文件）、#155（超长文件名/MIME 超列宽触发严格模式插入失败）、#156（客户端伪造 image/* MIME 把合法附件误判为图片并拒绝）**。① **#154**：提交失败回滚事务并删除已写文件；② **#155**：按模型列宽截断文件名（保留扩展名）与 MIME；③ **#156**：扩展名白名单优先，仅未知后缀用 MIME 兜底。新增 3 项守卫测试 |
| v2.13.40 | 2026-12-21 | **第 80 轮：简历上传链路闭环 #151（内容过少/无法提取被吞成 500 通用文案），日志查询与调试面板筛选口径闭环 #152（非法日期/倒置区间静默返回全量日志，结束日期漏末秒）、#153（操作类型下拉含永不命中的 `crawl` 且缺用户管理审计与采集/日志类型）**。① **#151**：`ResumeContentError` 返 400 并写失败原因，外层保留 `HTTPException`；② **#152**：`query_logs` 日期非法或倒置抛 400，结束日期覆盖到当天最后一微秒；③ **#153**：`Debug.vue` 下拉与真实落库类型对齐，`OP_TYPE_MAP` 补 `log_query` 模块映射。新增 6 项守卫测试 |
| v2.13.39 | 2026-12-21 | **第 79 轮：简历上传与匹配链路整表走查闭环 #148（LLM 返回错误 JSON/非 dict 被误标 parsed 且字段全空）、#149（匹配检索异常直接 500 走不到降级且 `IN` 查询丢失 RAG 顺序）、#150（匹配接口 `top_k` 无上下界）；登记 #151（上传解析阶段 ValueError 被吞成 500 通用文案）**。① **#148**：`parse_resume` 识别错误负载并降级规则解析；② **#149**：捕获检索异常回退最新岗位、按 RAG 顺序映射；③ **#150**：路由 `Query(1..50)` + 服务非正返回空。新增 5 项守卫测试 |
| v2.13.38 | 2026-12-21 | **第 78 轮：收口 #145（推荐接口行为类型/推荐频率/top_k 输入校验），岗位服务链路整表走查闭环 #146（单条删除与 `delete_jobs_batch` 未清引用行，带匹配/行为岗位删除 500）、#147（按城市清理未归一且漏 `北京·…` 存量写法）**。① **#145**：`behavior_type`/`recommendation_frequency` 改 Literal、`top_k` 加 `Query(1..50)`、服务对非正 `top_k` 返回空；② **#146**：两处删除先 `purge_job_references()`；③ **#147**：新增 `_city_clause()` 供筛选用与清理共用。新增 7 项守卫测试 |
| v2.13.37 | 2026-12-21 | **第 77 轮：个性化推荐服务端链路整表走查闭环 #142（技能子串误命中且打分/理由双口径）、#143（显式偏好被行为推断覆盖）、#144（相似岗位 RAG 顺序丢失、异常未降级与失效 id 占位）**。① **#142**：新增 `_matched_skills()` 整词匹配，打分与推荐理由共用；② **#143**：显式画像偏好优先于行为推断，行为只补未设置维度；③ **#144**：捕获 RAG 异常回退同城/同公司、按相似度顺序映射并按 top_k 补齐。新增 7 项守卫；**登记 #145**（行为类型/推荐频率/top_k 未校验） |
| v2.13.36 | 2026-12-21 | **第 76 轮：简历分析与按 JD 优化链路走查闭环 #139（简历优化页离页不中止长请求，提示弹到别的页面）、#140（JD 技能字段为字符串/对象数组时逐字符展示或整次失败）、#141（JD 无技能字段时降级原因为空导致前端误报模型不可用）**。① **#139**：`ResumeOptimizer.vue` 新增 `onUnmounted` 调 `cancelAnalyze`/`cancelOptimize`；② **#140**：`resume_analyzer_service.py` 新增 `_coerce_skill_list` 归一字符串/对象数组/非法项；③ **#141**：无可用技能时标 `degraded` 并写原因。新增 3 项守卫测试 |
| v2.13.35 | 2026-12-21 | **第 75 轮：岗位浏览页走查闭环 #136（回到无参地址后旧筛选与高亮残留），个性化推荐页闭环 #137（画像加载失败仍显示 0 值），筛选选项共享层闭环 #138（强制刷新被在途请求吞掉）**。① **#136**：`JobList.vue::readQuery` 对 URL 中不存在的条件统一置空，无 `highlight` 时清除高亮并自增在途序号；② **#137**：`Recommendation.vue` 错误条接管画像主体（`<template v-if="!profileError">`）；③ **#138**：`useJobOptions.js::load` 强制刷新不再复用旧在途请求，新增 `requestSeq` 丢弃过期响应。新增 3 项守卫测试 |
| v2.13.34 | 2026-12-21 | **第 74 轮：智能问答页走查闭环 #133（发送上传期间切会话串台、旧流清掉新流控制器、离页不中止 SSE）、#134（模型切换响应写错会话且失败不回滚）、#135（向量库同步失败覆盖检测错误并重复提示）**。① **#133**：`Chat.vue::sendMessage` 捕获 `convId`/`pending`，上传后校验会话未变，控制器局部化并按实例清空，`onUnmounted` 中止 SSE；② **#134**：`onModelChange` 捕获 `convId`/`prev` + `modelChangeSeq`，成功写回原会话、失败回滚；③ **#135**：新增 `syncError` 独立提示条与重试同步按钮，失败不再改 `ragError` / 弹 toast。新增 3 项守卫测试 |
| v2.13.33 | 2026-12-21 | **第 73 轮：收口 #130（择居轮询在途 tick 缺代际校验），岗位浏览页走查闭环 #131（按日期清理预览与当前条件可能不一致），采集管理页走查闭环 #132（离页后在途轮询仍写状态与弹完成提示）**。① **#130**：`CityResearch.vue` 新增 `statusPollSeq` 代际号，`stopStatusPolling()` 自增，`tick` 在 `fetchStatus()` 前后校验；② **#131**：`JobList.vue` 新增 `cleanupPreviewSeq`，`resetPreview()`/`openCleanup()` 自增并复位 `loading`，预览成功/失败按序号校验；③ **#132**：`CrawlManager.vue` 新增 `disposed` 卸载闸，`loadTasks` 成功/失败分支写状态前校验。新增 3 项守卫测试 |
| v2.13.32 | 2026-12-21 | **第 72 轮：收口 #127（页头日期跨零点不更新）+ #128（`/resume-optimizer` 路由位于 404 兜底之后），城市择居页二次走查闭环 #129（历史报告载入旧响应覆盖与静默失败仍弹错）**。① **#127**：`App.vue` 新增 30s 定时刷新的 `now` ref 驱动 `today`，`onUnmounted` 清理定时器；② **#128**：`router/index.js` 将 `/resume-optimizer` 移至兜底路由之前；③ **#129**：`CityResearch.vue::loadReport` 加 `reportSeq` 序号、过期响应丢弃，静默路径失败不再弹错。**登记 #130**（择居轮询在途 tick 缺代际校验）。新增 3 项守卫测试 |
| v2.13.31 | 2026-12-20 | **第 71 轮：简历匹配页二次走查闭环 #124（列表刷新被防重入吞掉且旧响应覆盖新列表）+ #125（确认框关闭被误报删除失败），简历优化页闭环 #126（点当前 tab 中止在途分析）**。① **#124**：`ResumeMatch.vue` 去掉 `loadingX` 防重入，改 `resumeListSeq`/`historySeq` 序号校验后才写列表/错误并按序号复位加载态；② **#125**：`deleteResume` catch 同时忽略 `'cancel'` 与 `'close'`；③ **#126**：`ResumeOptimizer.vue` 改 `@tab-change`。**登记 #127**（页头日期跨零点不更新）、**#128**（`/resume-optimizer` 路由位于兜底之后）。新增 3 项守卫测试 |
| v2.13.30 | 2026-12-20 | **第 70 轮：收口 #121（总览刷新不重拉页头用量）+ #122（调试面板同步失败标签误标且三处重复提示），二次走查统计分析页闭环 #123（非薪资链路并发过期响应）**。① **#121**：`loadUsage(seq)` 接入 `loadAll` 并带 `loadSeq` 校验，移除 `onMounted` 单独调用；② **#122**：新增 `syncError` 独立错误行（带「重试同步」），同步失败不改 `ragError`、不弹 toast，并加防重入；③ **#123**：`loadSeq` 校验平台/技能/城市 loader 与 `loadAll` 错误条/加载态，`loadSalaryStats` 在 `nextTick` 后渲染前再校验 `salarySeq`。新增 3 项守卫测试 |
| v2.13.29 | 2026-12-20 | **第 69 轮：数据总览 / 调试面板 / 用户管理二次走查闭环 #118（总览并发加载旧响应覆盖数据与图表）+ #119（调试面板日志/告警旧响应覆盖）+ #120（用户列表旧响应覆盖与加载态提前复位）**。① **#118**：`Dashboard.vue` 新增 `loadSeq`，`loadAll` 传 `seq` 给五个 loader，返回后/`nextTick` 后均校验再写状态与渲染，`finally` 按序号复位；② **#119**：`logsSeq`/`alertSeq` 校验后才写列表与告警概览，成功/失败分支均丢弃过期响应；③ **#120**：`usersSeq` 校验后才写 `users`/`total`/`loadError`，`finally` 按序号复位 `loading`。**登记 #121**（刷新数据不重拉用量）、**#122**（调试面板同步失败标签误标且重复提示）。新增 3 项守卫测试 |
| v2.13.28 | 2026-12-20 | **第 68 轮：统计分析页 / 采集管理页 / 岗位浏览页二次走查闭环 #115（薪资筛选并发过期响应）+ #116（采集轮询重叠乱序）+ #117（岗位搜索旧响应覆盖新列表）**。① **#115**：`salarySeq`/`salaryToken` 序号校验，旧族清单与旧薪资图丢弃，重载与筛选互不覆盖；② **#116**：`tasksSeq`/`tasksInFlight` 轮询重叠跳过、手动刷新抢占序号、过期响应丢弃；③ **#117**：`searchSeq` 校验后才写列表/total/URL，`finally` 按序号复位 loading。新增 3 项守卫测试 |
| v2.13.27 | 2026-12-20 | **第 67 轮：个性化推荐页二次走查闭环 #112（四处加载未 silent 重复弹窗）+ #113（画像未加载成功可编辑覆盖偏好）+ #114（岗位页高亮详情非 silent 与过期覆盖）**。① **#112**：四个加载请求均传 `{ silent: true }`；② **#113**：新增 `profileLoaded`，`editProfile` 先校验并提示，头部按钮 `:disabled`；③ **#114**：`loadHighlight` 传 `{ silent: true }` + `highlightSeq` 过期校验，清空/重置时失效。新增 2 项守卫测试 |
| v2.13.26 | 2026-12-20 | **第 66 轮：智能问答页二次走查闭环 #109（切换会话旧消息响应覆盖当前会话）+ #110（删除当前会话未中止在途流与消息加载）+ #111（推荐问题加载非 silent/过期串台）**。① **#109**：`selectConv` 新增 `selectSeq` 序号，成功/失败/finally 均校验，过期响应丢弃；② **#110**：删除当前会话前 `selectSeq += 1`、中止 `abortController` 并复位流式状态、清空推荐；③ **#111**：`loadRecommendations` 传 `silent: true` 并校验 `currentConvId` 一致。新增 3 项守卫测试 |
| v2.13.25 | 2026-12-20 | **第 65 轮：简历匹配页二次走查闭环 #106（在途匹配切换简历串台）+ #107（上传失败英文裸文案/429 丢窗宽）+ #108（简历优化工龄「未识别 年」）**。① **#106**：`startMatch` 加 `AbortController` + `target.id` 过期校验，`selectResume`/`resetSelection`/删除当前简历前 `cancelMatch()`；② **#107**：`handleUploadError` 超时给中文、429 附窗宽、去掉原始 `error.message` 兜底；③ **#108**：工龄为空只显示「未识别」。新增 3 项守卫测试 |
| v2.13.24 | 2026-12-20 | **第 64 轮：收口 #103（问答 SSE 429 窗宽）+ #104（发送异常 Agent 状态/可读错误）+ #105（调试面板健康检查失败可读可重试）**。① **#103**：`Chat.vue::sendMessage` 非 2xx 解析 `errData.details`，429 带 `window_seconds` 时追加「上限 N 次 / W 秒」；② **#104**：发送 catch 复位 `agentRunning`、`TypeError` 给「请检查网络后重试」并用中文冒号，`selectConv` 中止旧流同步复位 `agentRunning`；③ **#105**：`Debug.vue::checkHealth` 增加 `healthError`/`healthLabel`/`healthTagType`，中文状态（正常/异常/检测中/检查失败）、`!resp.ok` 抛「服务返回 N」、网络失败可读回退、失败原因 +「重试」按钮。新增 3 项守卫测试 |
| v2.13.23 | 2026-12-20 | **第 63 轮：收口 #100/#101 + 用户管理批量删除预览一致性 #102，登记 #103**。① **#100**：`Recommendation.vue::apiErrorText` 补 `ECONNABORTED` →「请求超时，请稍后重试」；② **#101**：`CityResearch.vue::renderSummaryChart` 改走 `chartTheme()`（`t.colors`/`...t.tooltip`/`t.text`/`...t.axis`）与 `initChart()`，删 `themeColor`，接 `useTheme`/`useChartPalette` 并 `watch(theme/palette)` 重绘摘要图；③ **#102**：`UserManage.vue` 批量删除预览后修改筛选条件不清旧 `preview/confirm`，执行却按新条件提交；加 `batchVersion` + `watch` 清 `preview/confirm`、过期预览响应丢弃并提示重新预览、`executeBatch` 补当前预览守卫、条件控件 loading 禁用。**登记 #103**（问答 SSE 429 缺窗宽）。新增 3 项守卫测试 |
| v2.13.22 | 2026-12-20 | **第 62 轮：城市择居页三处细节收口（#97/#98/#99）**。① **#97**：`CityResearch.vue::start` 收到非 TaskBusy 的 429（全局并发上限 `TooManyTasks` / 限流中间件）时，`recoverRunning(true)` 未接回任务却未复位 `running` 与计时器，输入与「开始研究」永久卡在「研究进行中…」；改为带服务端原文调用并检查返回值，无任务可接时复位 `running/syncing` + `stopElapsed()` + 显示「研究未启动：原因」；② **#98**：`exportHtml` 文件名由 `toISOString()`（UTC，东八区 8 点前早一天）改为 `localDateString()`；③ **#99**：`assertOk` 改异步读取 429 响应体 `details`，`httpErrorText(resp, action, data)` 附「上限 N 次 / W 秒」，10 处调用点全部 `await`，新增 `failText()` 统一 catch 出口（去掉动作前缀叠加、网络失败给可行动文案）。**登记 #100**（推荐页 `apiErrorText` 缺 `ECONNABORTED` 超时文案）、**#101**（择居摘要图不随主题/调色板重绘）。新增 3 项守卫测试 |
| v2.13.21 | 2026-12-20 | **第 61 轮：城市择居 SSE 尾帧收口（#96）+ 统计分析页二次走查（无新缺口）**。① **#96**：`CityResearch.vue::subscribeTask` 抽帧解析为 `consumeFrame(frame)`，流结束 `buffer += decoder.decode()` flush 解码器并 `if (buffer.trim()) consumeFrame(buffer)` 处理末尾无空行帧（原先缺分隔符的终态帧走不到 `handleEvent`，只能等回退轮询）；② 二次走查 `Statistics.vue`：loader/空态/错误条均已在第 50 轮收口；候选「给 `loadErrorText` 补 429 窗宽」经核对限流规则（`/api/jobs/stats/*` 不在 `_PATH_RULES`）与既有守卫（`test_statistics_page.py` 明确禁编造等待）判定为误报并撤回。新增 1 项守卫测试 |
| v2.13.20 | 2026-12-20 | **第 60 轮：筛选选项失败口径与重试（#93）+ 城市择居页二次走查（#94/#95，登记 #96）**。① **#93**：订正原登记失实（`JobList.vue` 筛选区底部已有 `options.state.error` 提示）；实际缺陷是 `useJobOptions.load` 非 `silent` 致全局 toast + 页面提示双弹，且错误只取 `message`/英文 `e.message`；改为 `silent: true` + 新增 `optionErrorText()`（超时/`message`/字符串 `detail`/429 窗宽/可读回退），`JobList.vue` 失败提示旁补「重试同步筛选项」按钮；② **#94**：`CityResearch.vue` 裸 fetch 全链路新增 `assertOk(resp, action)`（401 → `clearAuth()` + 跳 `/login`），测算/研究/订阅/停止/导出/改名/删除/历史/报告全走统一校验，`fetchStatus` 与 `loadHealth` 补 401，既有契约测试改锁统一入口；③ **#95**：新增 `renamingId`/`removingId`/`exportingId`/`stopping` 提示框/确认框前占位 + `finally` 复位、`historyBusy` 禁用与按钮 `:loading`，`openHistory` 防重；**登记 #96**：城市择居 SSE 订阅末尾未 flush 解码器/未处理无空行结尾的尾帧。新增 3 项守卫测试 |
| v2.13.19 | 2026-12-20 | **第 59 轮：岗位浏览页走查三项收口（gap-list #90/#91/#92，#93 留待下轮）**。① **#90**：`JobList.vue::exportData` 对 401 改 `clearAuth()` + 跳 `/login`；非 2xx 错误原因兼容 `message`/字符串 `detail`（429 附窗宽），`catch` 不再丢原因（新增本页 `errorText(error, fallback)`）；新增 `exporting` 在途标记与导出按钮 `:loading`/`:disabled` 防重；② **#91**：`searchJobs` 改 `silent: true` 并维护 `searchError`，失败不再只 `console.error`；表格上方显示错误条 +「重试搜索」并说明下方为上次结果，空态按 `searchError` 区分失败与真空；③ **#92**：删除/批量删除/清理新增 `deletingJobId`/`batchDeleting`/`cleanupDeleting`，确认框弹出前占位、按钮 `:loading`/禁用、`finally` 复位，请求 `silent: true` 后自行提示失败原因（取消不提示）；`previewCleanup` 加守卫。新增 3 项守卫测试 |
| v2.13.18 | 2026-12-20 | **第 58 轮：智能问答 SSE 解析鲁棒性（#88）+ SSE 401 会话失效（#89）+ 岗位浏览页整表走查（登记 #90~#93）**。① **#88**：`Chat.vue::sendMessage` 的 SSE 改为行缓冲：`buffer += decoder.decode(value, { stream: true })` 按完整行切分并保留末尾半行，流结束 `buffer += decoder.decode()` flush 并处理末尾事件，分派抽为 `handleSseLine()`；兼容新旧协议与 `done` 挂 `sources` 不变；② **#89**：非 2xx 分支对 401 改走 `clearAuth()` + `window.location.href = '/login'`（与 api.js 同口径），错误提示兼容字符串 `detail`；③ 走查 `JobList.vue`，**登记 #90**（导出裸 fetch：401 不跳登录/错误丢原因/无防重）、**#91**（搜索失败只 console.error，旧结果伪装成功、无重试）、**#92**（删除/清理写操作无在途标记与防重）、**#93**（初次筛选选项加载失败无页面提示）。新增 1 项守卫测试 |
| v2.13.17 | 2026-12-20 | **第 57 轮：上传会话失效（#85）+ 智能问答页整表走查（gap-list #86/#87，登记 #88/#89）**。① **#85**：`ResumeMatch.vue` 的 `el-upload` 改 `:http-request="uploadResume"` 走 `api.post('/resume/upload', FormData, { silent: true, timeout: 130000 })`，401 统一 `clearAuth` + 跳登录，`handleUploadError` 读 axios `response.data`；② **#86**：`Chat.vue` 新增 `errorText()`，`loadModels`/`loadConversations`/`selectConv`/`checkRagStatus`/`syncRag` 改 `silent: true` 并维护 `modelsError`/`conversationsError`/`messagesLoading`+`messagesError`/`ragError`；RAG 检测失败不再显示「向量库为空」，消息加载失败不再落到欢迎页，均有原因与重试；③ **#87**：`uploadPendingImage` 失败抛出，`sendMessage` 中止并保留图片，新增 `uploadingImage` 禁用与防重；`createConv` 重入守卫，`deleteConv(conv)` 加 `deletingConvId` 占位/按钮 loading/禁用与级联删除文案。**登记 #88**（SSE chunk 无行缓冲/跨块截断）、**#89**（Chat SSE fetch 401 不跳登录）。新增 3 项守卫测试 |
| v2.13.16 | 2026-12-20 | **第 56 轮：登录注册密码上限（#82）+ 简历匹配页整表走查（gap-list #83/#84，登记 #85）**。① **#82**：`Login.vue::validate` 增加 `password.length > 100` 拦截并提示「密码最多 100 位」，与后端 `RegisterRequest max_length=100` 对齐；② **#83**：`ResumeMatch.vue` 的 `startMatch` 加 `if (matching.value) return`、`silent: true`、`loadErrorText()` 单次提示与成功后 `await loadHistory()`；`loadResumeList`/`loadHistory` 补防重入与 `silent: true`；`deleteResume(row)` 加 `deletingId` 确认前占位 + 按钮 `:loading`/禁用，确认文案带文件名与影响面，删除后 `Promise.all` 刷新历史简历与最近匹配；`loadErrorText` 补超时/429 窗宽；③ **#84**：匹配结果为空显示 `el-empty` +「去岗位库浏览」`goJobs`。**登记 #85**：上传走 `el-upload` 绕过 `api.js`，会话过期 401 不清理登录态/不跳登录。新增 3 项守卫测试 |
| v2.13.15 | 2026-12-20 | **第 55 轮：收口采集目标数量校验（#79）+ 登录页与路由守卫走查（gap-list #80/#81，登记 #82）**。① **#79**：`createTask` 以 `Number.isFinite` 判 1–1000 区间（空/NaN 不误报），`Number.isInteger` 拦截 `50.5` 提示「目标数量需为整数」；② **#80**：`Login.vue` 新增 `loginErrorText()`，`silent: true` 下补齐 429「上限 N 次 / W 秒」窗宽、`ECONNABORTED` 超时提示，其余取后端 `message`/`detail`；③ **#81**：`main.js::beforeEach` 补 `requireAuth || requireAdmin` 且未登录先跳 `/login`，再判管理员角色跳 `/dashboard`；`/crawl` 补 `requireAuth: true`。**登记 #82**：注册密码 >100 位未在入口拒绝。新增 3 项守卫测试 |
| v2.13.14 | 2026-12-20 | **第 54 轮：采集管理页整表走查（gap-list #76/#77/#78，登记 #79）**。① **#76**：`loadTasks(isPolling)` 改 `silent: true`，5 秒轮询失败不再每轮弹 toast，新增 `tasksError` 失败保留旧列表并显示原因 +「重试加载」，空态区分加载失败/暂无；轮询 `loadTasks(true)`，按钮 `loadTasks()` 避免 MouseEvent 误传；② **#77**：创建加 `if (creating.value) return`，预热登录确认前占位 `logining`，取消/删除新增 `cancellingId`/`deletingId` 在途标记与按钮 loading/禁用，确认框纳入 `finally` 复位；创建/预热/取消/删除/测试连通统一 `silent: true` + `errorText()` 消除双弹 toast；③ **#78**：`options.state.error` 在页顶显示候选加载失败警告条 +「重试同步候选」。**登记 #79**：目标数量非整数未在入口拦截。新增 3 项守卫测试 |
| v2.13.13 | 2026-12-20 | **第 53 轮：调试面板遗留缺口收口（gap-list #75）**。① `clearLogs` 入口加 `if (clearingLogs.value) return`，确认前占位、取消/完成复位，下拉命令连点不再弹多个确认框；删除请求 `silent: true` + `errorText()` 就地提示失败原因；② `loadTasks` 新增 `tasksLoading`/`tasksError` 与 `silent: true`，失败清空旧列表写「采集任务加载失败：原因」，表格加 `v-loading` 与 `#empty` 插槽区分加载中 / 失败+重试 / 暂无任务；③ `checkRag`/`syncRag` 新增 `ragError` 与 `silent: true`，`ragStatus` 初始 `null`，失败不再置 `{count:0}` 冒充空库，显示「检测失败」+原因+重试，同步失败写 `ragError` 并提示。新增 1 项守卫测试 |
| v2.13.12 | 2026-12-20 | **第 52 轮：用户管理页空态与输入长度 + 调试面板整表走查（gap-list #72/#73/#74，登记 #75）**。① **#72**：`UserManage.vue` 表格补 `#empty` 插槽，区分加载失败 / 筛选无结果（`hasFilters` + `clearFilters()` 清空 q/role 重查）/ 还没有账号；② **#73**：搜索框与批量 q 输入 `maxlength="50"`，请求体 `trim().slice(0,50)` 兜底，避免 422 只显示「请求失败」；③ **#74**：`Debug.vue` 日志/告警加载加 `logsError`/`alertError` 与 `errorText()`、`silent: true`，失败不再伪装「暂无日志」或「0 条告警」，刷新与清理日志改走 `refreshLogs()` 同时刷新两者。**登记 #75**：`clearLogs` 无防重、`loadTasks`/`checkRag` 失败仍伪装空/0。新增 3 项守卫测试 |
| v2.13.11 | 2026-12-20 | **第 51 轮：用户管理页整表走查（gap-list #69/#70/#71，登记 #72/#73）**。① **#69**：`UserManage.vue` 的 `loadUsers`/`loadMe` 改 `silent: true`，失败清空列表与 `total` 并显示 `loadError`/`meError` 警告条 + 「重试加载」（`reloadAll`），`apiErrorText()` 给原因；`/auth/me` 失败进入 `meReady=false`，禁用改角色/删除/批量并让 `canSelect` 拒绝勾选，避免 `currentUserId=null` 让自我保护判断失效；② **#70**：改角色/删除加 `roleBusyId`/`deleteBusyId` 在途占位与按钮 `:loading`、禁用，确认取消与 `finally` 复位；重置/批量预览/批量执行补重入守卫；③ **#71**：重置密码先 `trim`，非空且不足 6 位就地警告不请求，空白按留空提交 `null`。新增 3 项守卫测试 |
| v2.13.10 | 2026-12-20 | **第 50 轮：总览页图表空态 + 统计分析页整表走查（gap-list #66/#67/#68）**。① **#66**：`Dashboard.vue` 6 张图表新增 `chartEmpty` 标记与覆盖图区的 `el-empty`（岗位类型/薪资分布/公司招聘/技能组合/平台对比/城市分布）+「去采集岗位」，用绝对定位覆盖层避免 ECharts 在隐藏的 0 尺寸容器上初始化；② **#67**：`Statistics.vue` 5 个 loader 请求加 `silent: true` 并重抛失败，`loadAll` 改 `Promise.allSettled` 汇总基础任务并单独捕获薪资分布，显示「部分数据加载失败（…）：原因」+「重试加载」，筛选 watcher 对族清单/薪资失败分别就地报原因；③ **#68**：统计页平台/技能/城市空态补「去采集岗位」，薪资空态按是否有筛选改用「清空筛选」或「去采集岗位」，新增 `salaryEmptyText` / `clearSalaryFilters`。新增 3 项守卫测试 |
| v2.13.9 | 2026-12-20 | **第 49 轮：简历优化文本边界 + 数据总览页整表走查（gap-list #63/#64/#65，登记 #66）**。① **#63**：`ResumeOptimizer.vue` 的 `.suggestion-content p`、`.example-text` 补 `white-space: pre-wrap` + `overflow-wrap: anywhere` + `word-break: break-word`，保留 LLM 多行换行并防止长英文 token 溢出；② **#64**：`Dashboard.vue::loadUsage` 在 `api.js` 已解包的响应体上再解构 `{ data }` 得到 `undefined`，页头「近 30 天模型调用 / tokens（估算）」永不显示（第 37 轮 gap-list #11 声称已接入实际是死代码，反查纠正），改为直接赋值；③ **#65**：总览页 5 个图表 loader 改为 `silent: true` 并重新抛出失败，`loadAll` 改 `Promise.allSettled` 汇总显示「部分数据加载失败（…）：原因」+「重试加载」，仅全部成功才写「更新于 HH:mm」；概览卡新增 `hasOverview`，未拿到数据时显示「—」而非 0 / 0%。**登记 #66**：图表无数据时缺少空态提示。新增 4 项守卫测试 |
| v2.13.8 | 2026-12-19 | **第 48 轮：简历优化页整表走查（gap-list #60/#61/#62，登记 #63）**。① **错误反馈与统一客户端**：`ResumeOptimizer.vue` 裸 `fetch('/api/resume-analysis/*')` 绕过 `api.js`（无 401 跳登录、429 无窗宽提示、失败只闪 toast 且显示 `Failed to fetch`），改为 `api.post(..., { silent: true, signal })` + `apiErrorText()`（`message`/字符串 `detail`、429 附「上限 N 次 / W 秒」、超时与网络可行动文案）+ 页面错误卡片与「重试分析/重试生成」；`utils/api.js` 拦截器调整顺序：401 处理优先于 `silent`，会话过期始终 `clearAuth()` + 跳 `/login`；② **长请求生命周期**：分析/优化拆为独立 `analyzing`/`optimizing` 与各自 `AbortController`，等待期显示「通常需要数十秒」说明与「停止等待」按钮，按钮 `:loading` 防重入，切换 tab 中止在途请求并清结果/错误（旧响应不再串到当前 tab），取消不判失败；③ **后端异常信息暴露**：`resume_analyzer_service` 两处最外层 `except` 返回固定文案「简历分析失败，请稍后重试」/「简历优化失败，请稍后重试」，`str(e)` 只写 `logger.error(..., exc_info=True)`。新增 5 项守卫测试 |
| v2.13.7 | 2026-12-19 | **第 47 轮：个性化推荐偏好真正生效 + 页头日期口径（gap-list #58/#59）**。① 期望薪资：`recommendation_service.get_content_based_recommendations` 按 `user_profiles.salary_min/max` 过滤，与统计共用 `job_service._month_equiv()` 算月等效（月基薪 × 年发薪月数 ÷ 12），区间重叠即算匹配（19K·13薪=20583 能进 20-25K 区间；20K·13薪=21667 超 21000 上限被排除）；面议（薪资未知）保留不臆断排除，`0`/`None` 表示不限；② 启用推荐：`get_daily_recommendations` 在 `enable_recommendation is False` 时返回空，`DailyRecommendationResponse` 新增 `enabled`，前端关闭态显示「已关闭个性化推荐，开启后才会生成每日推荐」+「编辑偏好并开启」，偏好弹窗补「元/月（月等效）」及「面议不因薪资排除」口径说明；③ 页头日期：去掉 `toISOString()`（UTC，东八区 00:00–08:00 早一天），优先用响应 `date`，缺省用本地时区 `getFullYear/getMonth/getDate` 格式化。新增 7 项守卫（偏好服务 5 + 前端契约 2） |
| v2.13.6 | 2026-12-19 | **第 46 轮：个性化推荐页整表走查（gap-list #55/#56/#57，登记 #58）**。按 §8 细节清单逐项走查「个性化推荐」页，收口三项：① **加载失败静默（B3/A1）**：画像 / 每日推荐 / 偏好分析 / 我的收藏四处 load 以前只 `console.error`，失败后显示 0 次浏览、「暂无推荐」、「还没有收藏岗位」把「没加载到」伪装成「没数据」；现在各自维护 loading + error，失败显示原因与「重试」按钮，空态仅在非错误时出现并补「设置偏好」「去岗位库浏览」行动入口；② **写操作反馈（A1/A2/F1）**：保存偏好 / 收藏 / 取消收藏加在途状态与防重（`saving` / `collectingId` / `removingId` + 按钮 `:loading`），写请求改走 `silent: true` 统一用 `apiErrorText()` 读取后端 `message` 或字符串 `detail`（不再笼统「收藏失败」、不再 `Request failed with status code`、不再全局+本地双弹），`viewJob` 上报行为补 `.catch` 不产生未处理拒绝；③ **期望薪资校验（C3）**：前端拦截下限 > 上限，后端 `PUT /api/recommendation/profile` 同样校验负数与倒置区间，partial update 合并库里已存的另一端再判；**登记 #58（未实施）**：偏好里的「期望薪资」与「启用推荐」只存不读，`recommendation_service` 未消费。新增 6 项守卫测试（前端契约 3 + 路由校验 3） |
| v2.13.5 | 2026-12-19 | **第 45 轮：发布日期采集收口（gap-list #47）**。真实库复核：1192 条里仅 28 条带 `publish_date`（前程无忧 28/28），但实习僧 29 条中 20 条有正文、**20/20 正文头部都带** `岗位名 YYYY-MM-DD HH:MM:SS 刷新`，爬虫却把 `publish_date` 写死为空串、只存了正文。修复：`services/publish_date.py` 新增 `extract_publish_date_from_text()`，只认「日期+时分秒+刷新/发布/更新」和显式日期标签，排除截止日期/随口日期/非法日期（返回 None 不猜）；`crawl_service._sanitize_row()` 在 `publish_date` 为空时从正文提取兜底、已有值不覆盖；新增 `scripts/backfill_publish_date.py`（默认 dry-run、`--apply`、`--platform`，只补空值幂等）。真实库 `--apply` 回填 20 条（全部实习僧），实习僧 0/29 → 20/29（69%），全库 28 → 48 条（4.0%）；其余 5 平台源页面本身无日期，清理继续回退 `created_at` 并披露口径。新增 21 项守卫测试 |
| v2.13.4 | 2026-12-19 | **第 44 轮：城市研究性能 #6 收口 —— 用历史真实日志给出实测耗时并修掉冷启动空等**。从 `backend/logs/app.log.2026-11-02` 取证：当前异步链路两次真实研究 `任务结束 status=succeeded 耗时=105875ms / 102000ms`（均 < 180s 目标），分阶段 router 0.9s / research[job] 16.5s / rent 16.5s / living 26.5s / calc 0.0s / report 41.1s（亮点 16.3s 与详细 41.1s 并行重叠）；但发现首个任务 #84 提交 17:43:09 → 图编译完成 17:43:54 → 首个 router 完成 17:43:59，**50 秒没有任何阶段事件**，原因为 `task_manager._run` 首次懒导入 `services.advisor.graph.builder` 冷导入 langchain/langgraph（本机实测冷 17.05s / 热 4.09s），而热进程的 #85 提交到 router 仅 1s。修复：`main.py` 新增 `_warm_advisor_graph()`，lifespan 启动 daemon 线程 `advisor-graph-warmup` 预先导入装配图（不加载模型、不阻塞端口、失败只告警，任务线程仍保留懒导入兜底）。新增 4 项守卫测试；`SEARCH_PARALLEL_QUERIES` 维持默认关（日志实测有余量，不冒 DDG 限流风险） |
| v2.13.3 | 2026-12-19 | **第 43 轮：清理零引用屎山模块 `rule_parser.py`（gap-list #54）**。文档 `docs/交接文档.md` 明写「可配置化爬虫规则（前端配 CSS 选择器）未实现」，但 `backend/services/crawlers/rule_parser.py`（4 KB：`RuleParser` 类 + `PLATFORM_SELECTORS` 四平台静态选择器）自 v1.0 入库起 `git grep` 零引用，任何爬虫都不读它。按 D27 删除（不做无调用方的接线），同步清理 `docs/文件索引与功能清单.md`、`docs/新手学习指南.md` 文件树与 `docs/交接文档.md` 模块清单（能力仍在路线图，标注「未实现 + 遗留骨架已删」）；新增 1 项文档口径守卫测试防回归 |
| v2.13.2 | 2026-12-19 | **第 42 轮：简历匹配页三处状态与口径缺口（gap-list #50/#51/#52）**。① 历史简历 / 最近匹配加载失败不再只 `console.error` 或静默清空：新增 `resumeListError` / `matchHistoryError`，失败时保留卡片并展示原因 + 重试按钮（`v-if="... || error"` + `v-loading`），修掉「列表凭空消失」；② 上传与解析在同一请求里完成，el-upload 进度到 100% 后服务端还在调模型：新增 `uploading` 状态，上传期间下拉禁用并显示「正在上传并解析简历，AI 解析可能需要数十秒」，成功/失败两条路径都复位；③ 匹配分术语与小数位统一：页面不再出现「匹配度」，摘要「平均匹配分」/ 卡片「匹配分」/ 历史表「匹配分」三处共用 `fmtScore`（`toFixed(1)`），后端推荐语同步改为「整体匹配分较低」。新增 3 项前端源码契约守卫测试；全量 861 项（860 passed / 1 skipped），`npm run build` 通过 |

| v2.14.0 | 2026-12-11 | **采集链路加固：风控守卫 + 预热登录关窗收尾 + 智联/前程无忧改版适配**。① 风控守卫（`crawl_service.py`）：新增 `CRAWL_MAX_CONCURRENT=2` / `CRAWL_PLATFORM_COOLDOWN=300s` / `CRAWL_RISK_KEYWORDS`（15 条），准入改持锁预检（并发满或冷却中直接 429 `rate_limited`）、风控异常**不重试**（普通失败重试能救，风控重试只会加重）、命中即置平台冷却、`processed_count == 0` 的任务标 `failed` 并写 reason 而非静默 `completed`（「采到 0 条」与「确实没有」必须可区分）；② 预热登录关浏览器后请求不结束（一直转到 120 秒超时）—— 根因是判据失效：`login_only` 靠 `page.url` 抛异常判关闭，但 `Page.url` 读本地缓存（`_main_frame.url -> _initializer["url"]`），关窗后仍返回旧 URL、**永不抛异常**，`except` 是死代码；实测硬杀进程 12 秒后 `page.is_closed()` 仍 `False`、`context.pages` 仍 2，本地状态同样不可依赖，唯一可靠的是主动往返（`page.evaluate` 断开后 0.01s 抛 `TargetClosedError`）；改为 `_browser_gone()`（主动往返为主、本地状态为辅）并把检测提到循环最前、覆盖前 20 秒最小等待期，实测关窗 1 秒内收尾；BOSS 侧（DrissionPage）用 `page.states.is_alive`（活着 True / 杀掉后 +1s False），`_wait_for_boss_login` 返回值改三态 `in/timeout/closed`，关窗时跳过 cookie 落盘（浏览器已关会抛 `PageDisconnectedError`，变成无关的 500 盖掉真因）；③ 登录检测改「文案优先 + cookie 票据兜底」（写死 class 选择器换个平台全废）；④ 断点恢复校验 `keywords`/`cities` 一致性（旧断点 `keyword_idx=6` 会让新任务 `range(6,1)` 为空、直接采 0 条）；⑤ 智联适配改版（`/jobs/` + `.job-card` + 重写卡片解析 + DOM 模式滚动）、前程无忧改 `api/job/search-pc` 与首页登录入口；⑥ 新增 5 个测试文件（风控 11 项、登录上报、平台改版 5 项、关窗检测 9 项含真机验证、端到端关窗），`test_crawler_boss_login.py` 补 2 项并改三态断言 || v2.13.1 | 2026-12-08 | **仓库清理（-39 个文件 / -23.8 MB）**。删掉 `wangcai-upgrade/`（33 个无关图片资产，v2.2.0 误入库，全仓零引用）与 6 个一次性脚本（`verify_eventloop_fix.py`、`test_check_skills.py`、`test_providers.py`、`test_crawl_liepin.py`、`backend/scripts/diag_merge.py`、被 v3 覆盖的 `gen_acceptance_ppt.py`）——它们都不在 `pytest.ini` 的 `testpaths` 内、无断言、无维护者；引用处同步改为「pytest 守卫 + `smoke_test_crawlers.py`」（`docs/爬虫交接上下文_v2.2.md` §5.1）。保留 `lagou_crawler.py` / `yingjiesheng_crawler.py`（文档注明「已实现未注册」）与 `rule_parser.py`（三方不一致，登记 gap-list #54 待决）。全量 858 项测试仍通过 |
| v2.13.0 | 2026-12-08 | **第 41 轮：模型并发闸门补上最后一条链路（简历）+ 简历降级可见性 + BOSS 预热登录判据**。① `llm_slot()` 是 `asyncio.Semaphore`，只盖住网页 SSE 与 Agent；简历解析（`run_in_threadpool`）与简历分析（`asyncio.to_thread`）在线程里同步调 `provider.chat`，此前**完全没有闸门** —— 能同时打多少路模型只由 `THREAD_POOL_SIZE`（默认 120）决定，与「同一瞬间模型调用数上限 4」的说法自相矛盾。新增 `llm_slot_sync()`（`threading.BoundedSemaphore`）+ `LLM_SYNC_MAX_CONCURRENCY`（默认 2），排不上槽位抛 429 并由简历链路降级为规则解析、在 `degraded_reason` 里写明（上传仍是 200，不变成 500）；② `parse_resume()` 早就算好了 `parsed_degraded`，上传路由却写死 `resume.status = "parsed"`，库里再也分不出「AI 解析」与「规则兜底」；改为取解析结果，历史列表显示三态 + 简历卡常驻降级提示，`/match` 放行 `parsed_degraded`（否则降级简历点匹配直接 400）；③ 简历页补「更换简历」出口（上传成功即隐藏上传区，原来只能删掉当前简历或刷新页面）；④ BOSS 预热登录从「只认 URL、无最小等待」改为「文案优先（退出登录/我的简历 vs 登录/注册）+ URL 兜底 + 前 20 秒不认成功」，修掉登录页自身跳转造成的假阳性（假阳性会提前关窗，存下未登录 cookie，表现为「有 cookie 却采不到岗位」）；新增 21 项守卫测试（`test_resume_llm_gate.py` 12 项、`test_crawler_boss_login.py` 7 项、前端契约 2 项），全量 858 项通过 |
| v2.12.0 | 2026-11-05 | **技能词表覆盖收口（105 → 111 条规范名 / 别名 32 → 37）**。核对 1153 条 JD 原文发现四类真缺口：AI 编程工具（Cursor / Claude / Codex，各 4–5 次）、英文缩写（ML / RL 只收了中文「机器学习 / 强化学习」，英文进不了库）、工具链（GitHub / Postman）、生成模型（扩散模型 / Stable Diffusion）。同时纠正两处误判：`Transformer` 单数**早已支持**（词表是 `\btransformers?\b`，实测抽出 `Transformers`），SFT **早已收录**（`\bsft\b` 归到「微调」）—— 核对时按旧版词表读的。`Cursor` 与 SQL 游标 `cursor` 同形的误报已写进注释（影响面仅技能词频，不改岗位类型/薪资）。新增 `backend/scripts/rebuild_skills.py`：存量重抽（默认 dry-run，`--apply` 写库、`--sync` 同步索引、`--only-empty` 只补空值），口径与入库一致（`extract_skills(title + description)` + 旧值并集，只增不减），写入用 `COALESCE(skills, '') = :old` 乐观锁防覆盖并发采集；实测 1153 条中 49 条变化（4.2%），向量库增量写入 49、跳过 1143，BM25 重建 1192 篇。顺带修掉 description 的链接噪声：BOSS 采集器此前**主动**把 `job_url` 拼进 description（库内 `www.zhipin.com`/`detail` 各 904 次全部来自这条拼接），v2.12 起不再拼，`test_crawler_job_url.py` 由「描述要带链接」反转为「描述不得含链接」 |
| v2.9.0 | 2026-11-02 | **第 45 轮：城市择居研究异步化（执行与观察解耦）**。根因：研究跑在 `POST /research` 这次 HTTP 响应里，Starlette 0.38 的 `StreamingResponse` 会监听 `http.disconnect`，浏览器刷新/关页/断网即取消任务组，`graph.stream` 停在下个节点边界——两三分钟与二十来次搜索额度白费；SPA 内切页虽未断流，但组件已卸载，事件写进死掉的 ref，完成提示会弹到别的页面。改造：`POST /research` 改为 **202 + `{task_id, status, stream}`** 只开任务，研究在后台线程（daemon，命名 `advisor-task-<id>`）执行；`GET /research/stream?task_id=&since=` 只做订阅，事件帧带 `seq` 游标，断线重连从断点续播（快照/事件环形缓冲 500 帧），空闲 15s 推 `: ping` 注释帧保活；`GET /research/status` 增补 `task_id/status/last_seq/report_id`；新增 `POST /research/{id}/cancel`，取消在**节点边界**生效（`services/advisor/cancel.py` 的 `check_cancelled` 由 `timed_node` 每个节点入口调用，不硬杀线程，避免 httpx/pymysql 连接处于未知状态），并立即回一帧 `cancelling` 防误以为按钮失效；新增 `research_tasks` 表（running/succeeded/failed/cancelled/interrupted）与 `main.py` lifespan 的 `recover_stale()`——重启后残留 running 统一改标 interrupted，页面据此提示「上次被中断」而不是一片空白；并发保护从路由层进程内 set 下沉到任务管理器，单用户 1 个 + 全局 `ADVISOR_MAX_CONCURRENT_TASKS=4`，完成后内存保留 `ADVISOR_TASK_RETENTION_S=600` 秒（报告本身已进 `research_reports`）；前端 `CityResearch.vue` 卸载时主动 `abort()`、回来先问 status 再按 `last_seq` 续播，订阅意外断开回落 3s 轮询，进度卡新增「停止研究」；顺带修掉闲聊分流无终态导致界面卡在「进行中」并误载最新报告。测试：路由守卫重写为 7 项（含「没有订阅者任务照样跑完」「全局并发上限」「取消置位」「异常后可重发」），状态接口 5 项，AC-12/AC-13 适配新契约，`_snapshot` 迁移至 `task_manager` 并同步 `test_advisor_graph` 导入；全量 802 项通过 |
| v2.8.0 | 2026-11-01 | **第 44 轮：采集任务取消失效 + 僵尸任务回收，并做一次全仓文档对账**。查清「接口返回 200、提示是绿的、什么都没发生」这条静默失败链：采集跑在后台线程，**线程生命周期 ≠ 进程生命周期**，重启/热重载后线程没了而 `crawl_tasks.status` 仍停在 `running`，而旧取消实现以「进程内有没有这个线程」为判据 —— 没有就返回「任务未在运行中」且**不改状态**，前端收到 200 刷新后照旧 `running`，按钮永远是「取消」，实测 task #75 卡 5 天、采集 0 条；修复为**以 DB 状态为准的幂等取消**（`cancel_crawl_task` 只发信号，路由侧只要还是 `pending`/`running` 就落库 `cancelled` + `finished_at`，线程不在时写「采集线程已退出（服务重启或异常终止），取消只更新了任务状态」），响应体扩为 `{message, was_running, status}` 让「真的停了」与「只改了状态」可分；新增 `recover_stale_tasks(db)` 在 `main.py` lifespan 启动时回收僵尸任务（DB 说在跑 ∩ 进程内无线程 → `failed` + `finished_at`，跳过活线程与终态，幂等，异常只告警不阻断启动）；前端 `CrawlManager.vue` 取消按钮覆盖 `running` 与 `pending`，提示语改用后端 `message` 不再写死「已取消」；**文档全域对账**：路由 66 → **75**（装饰器计数 auth8/chat13/jobs23/advisor9/recommendation9/resume6/resume_analysis3/upload2/log2）、全量测试 737/739 两处矛盾 → **793 passed**、文档 18/30 → **32 份**、代码规模 3.8 万 → **约 5.1 万行**，并把接口文档/需求说明/文件索引/交接文档/操作手册/部署指南/技术边界/扩展开发/新手指南里长期缺写的简历匹配、个性化推荐、城市择居三类接口与「月等效薪资」「30 族对齐」「取消幂等」「启动回收」四处实现补齐；新增 8 项守卫测试（`test_crawl_task_cancel.py`）；**同机项目端口隔离（11-02 补）**：查清前端 5173 被两个项目各占一个协议族（本项目 `127.0.0.1:5173`、`E:\Phase Three\个人求职投递看板` 的 React 项目占 `[::1]:5173`），浏览器按 `localhost` 打开落到看板、按 `127.0.0.1` 才是本项目，登录态还因 origin 不同互相看不见；前端固定 `port: 5180` + `strictPort: true`，`CORS_ORIGINS` 默认加 5180（5173 保留调试），`e2e/ui_smoke.py` 同步端口并修掉写死的已删除 `.venv` 路径；登录态 localStorage 键加 `zz:` 前缀（`zz:token`/`zz:username`/`zz:role`，与 `zz-theme` 统一命名空间），避免端口统一后与另一个前端的通用键 `token` 互相覆盖；三份叙事文档同步写入本轮内容（新手指南第十五章 292 行、问题记录 19.9 误判时间线、AI 学习记录 §3.8 决策红线与 §6.4 踩坑） |
| v2.7.0 | 2026-10-30 | **第 43 轮：薪资口径收口为「月等效」**。查清「`jobs.salary` 存原文、`salary_min/max` 只存月基薪」导致 13/14/15 薪信息在入库时被丢弃——实测 **301/1192 条（25.3%）原文带 N薪**（13薪 78 / 14薪 83 / 15薪 73 / 16薪 53 / 最高 24 薪），这些岗位此前被系统性低估 8%~25%，而报告第 2 段一直写着「发薪月数已折算为月等效」；新增 `jobs.salary_months`（NULL=未知，读取侧兜 12）+ `parse_salary` 返回四元组（年薪口径固定回 12，避免年包再乘 N/12 重复计算），折算只在 `salary_stats.aggregate` 做一次（月基薪 × months ÷ 12），`avg_min/avg_max` 与分位同口径，新增 `months_adjusted` 披露折算行数；三条链路全部接上（主站统计、顾问 `stats_jobs`、`calculator_node` **回退口径**——只接前两条会让同一份报告给出两个中位数）；SQL 侧另加 `job_service._month_equiv()` 接「看板薪资区间分档」与「平台对比平均薪资」（否则同一页应用里看板未折算、统计页折算，是两个薪资体系；平台对比尤其误导，13 薪 20K 年包 = 12 薪 21.7K），`JobPosting` 补 `pay_months`、`jobdb.query_jobs` 补返回、报告 5.3 表格补「发薪月数」列、统计页副标题与提示披露折算；存量迁移 `scripts/migrate_salary_months.py`（默认 dry-run，`--apply` / `--rebuild` / `--fix-null`）已执行，顺带补回 4 条此前因解析盲区（`6000-8000元·13薪`）**完全进不了统计**的岗位；**踩坑记录**：DDL 写成 `ADD COLUMN salary_months INT NULL DEFAULT 12` 会把 1192 行预填成 12，让回填脚本的 `current is None` 判据失效、301 条 N薪 一条都没回填（外加「原文有 N薪 却 0 行待回填」的显式告警）；实测城市 P50 变化 上海 20000→21500、深圳 20000→22500、杭州 19500→20000；采集页族候选改为「族表全集」（`/api/jobs/filter-options` 新增 `crawl_family_groups`，28 族 + 库内条数），修掉「新族不出现→选不到→永远采不回来」的死循环（筛选下拉仍只用库内出现过的族，避免选 0 条的族筛出空列表）；新增 `llm_infra`（大模型基础设施，16 条）与 `data_label`（AI 数据标注，11 条）两族 + 「AI 语义 + 开发职能」兜底规则（36 条），族表 28 → 30；补 8 组别名后未归类 **120 → 38 条**（统计页「已排除」口径 120 → 31 条），新增 `scripts/backfill_job_family.py` 回填；采集关键词补全：`CRAWL_KEYWORDS_PER_FAMILY` 3 → 6（配置项，1–12 可调）+ 中文写法优先 + 接口新增 `all_keywords`（族内全量写法，如「大模型应用」33 种）+ 采集页「其他写法」单勾组（按原样搜不展开）；环境侧清理仓库根 `.venv`（占用进程 PID 释放后删除），统一 `conda run -n jobai`；新增 17 项守卫测试（含 SQL 侧与 Python 侧月等效口径对拍），全量 737 项通过 |
| v2.6.0 | 2026-10-25 | **第 41 轮：检索索引与岗位链接对账**。数仓对账发现 MySQL 739 条岗位而 ChromaDB 只有 636 条、BM25 索引只有 167 条，**差的 103 条正是新采的且无任何报错**——RAG 只查向量库不查 MySQL，「采了但检索不到」完全静默；新增采集完成后自动同步（向量增量 + BM25 全量重建，开关 `RAG_AUTO_SYNC_AFTER_CRAWL`），`sync_jobs_to_chroma(incremental=True)` 用 metadata `doc_hash` 指纹只处理缺失/文本变化项（实测二次增量写入 0 条、跳过 739 条）；修复 BOSS 643 条（87%）`job_url` 全空——2024+ 接口改用 `encryptJobId` 而代码只读 `jobId`，连带 description 也不带链接，改了 RAG 来源卡片跳转、城市研究「链接可追溯」与导出；实测三方对账 739/739/739，真实链路 `build_rag_context(top_k=10)` 下新岗位命中第 7 位（top_k=8 时会被同质候选挤掉，精排分集中 0.764~0.832，记为效果调优项）；BM25 重建改为「新实例构建后原子替换单例」（采集线程重建时主线程可能正在检索，原地改会读到半构建状态）；新增 `test_data_availability.py` 6 项端到端守卫（接口 total = 库内条数、相邻页不重叠、最新岗位可查、下拉覆盖库内平台、ChromaDB = MySQL、BM25 = MySQL），索引落后会直接让测试红；同步逻辑抽为 `_sync_rag_index_after_crawl()` 并补 7 项接线守卫；顺带修掉对称缺口——**删除岗位后从不重建 BM25**（独立 pickle 不感知 MySQL 删除，稀疏召回会返回幽灵 job_id），四条删除路径补齐且按条件批量只在全部批次后重建一次；新增 36 项守卫测试 |
| v2.5.1 | 2026-10-25 | **第 40 轮：字段级数据完整性收口**。查清 6 平台 `description` 质量差异的真实形状（前程无忧中位 601 / 实习僧 737 / BOSS 63 / 智联猎聘 0 / 牛客 4），修复「猎聘详情页正文被丢弃」——详情页一直在访问（为补技能），正文取出来只喂给 `extract_skills` 就扔了，访问成本早付过而数据没落库；新增 `_extract_detail_text_from_page()` 同次访问内一并落库，不额外发请求、风控面不变；API 拦截降级日志补 `pattern` + 页面地址，智联/牛客的 `description` 全空由此可定位为「拦截未命中 → DOM 兜底（卡片无正文）」而非解析写死；`publish_date` 结论定稿为「无消费方、不追加投入、字段保留」；新增 12 项守卫测试 |
| v2.5.0 | 2026-10-25 | **第 35~39 轮：岗位维度拆分 + 各板块标准补齐**。`job_type` 由 9 值收敛为 5 值（实习/校招/社招/兼职/外包），「远程」拆成独立维度 `jobs.work_mode`（现场/混合/远程），「远程实习」不再二选一；枚举唯一真源收口到 `salary_parser`，前端删掉 4 处各自维护的列表（总览饼图有「外包」而下拉没有的历史问题）；岗位下拉改「按族分组」不合并（合并会让 LIKE 漏 Java/Go）；城市读写两侧统一归一（「北京」与「北京市·朝阳区」合并计数）；导出截断通过 `X-Export-*` 响应头显式告知；薪资统计补中位数与样本量；安全侧修 `/uploads` 简历原件免鉴权下载、`/debug` 缺 admin、上传无限流、注销不删画像与行为记录；删除路径修外键 `NO ACTION` 导致的 1451（新增 `purge_job_references()`）；新增 Token 用量与匹配历史只读接口、`/health/ready`、`publish_date` 解析与清理口径提示。新增 63 项守卫测试 |
| v2.4.6 | 2026-10-24 | **第 34 轮存量数据与岗位时效性**：新增 `scripts/backfill_alignment.py` + `services/data_alignment.py`（默认 dry-run、`--apply` 才写库、合并前把被删整行落 `logs/merge_backup_*.json`、幂等），迁移历史技能归一与同岗位重复行；`DELETE /jobs/batch` 支持按日期 / 日期范围 / N 天前清理，新增 `POST /jobs/batch/preview` 预览，三条铁律（无条件拒绝、日期倒置拒绝、`N 天前` 与范围不可混用）；前端岗位库加「按日期清理」弹窗（仅管理员，先预览后删除）。真实库 dry-run 实测：24 组重复待合并、0 条技能待修 |
| v2.4.5 | 2026-10-24 | **第 33 轮岗位实体对齐**：新增 `services/job_family.py`（28 族 / 约 200 别名，`family_of` + `canonical_title`，长别名优先，级别与技术栈入规范名），并接入四处：入库去重（`Java开发`/`Java开发工程师`/`Java 开发（急招）` 视为同一条，`高级` 不并）、本地库检索（搜「大模型应用开发」能召回「LLM 应用工程师」）、岗位筛选（选「后端开发」同时出 `Java开发`）、相关性（族优先，`产品经理` 不再等于 `产品运营`）；新增 37 项守卫测试 |
| v2.4.4 | 2026-10-24 | **第 32 轮细节加固（安全 + 状态一致性）**：上传类型白名单（`UPLOAD_ALLOWED_FILE_EXTS`，无扩展名一并拒）+ `/uploads` 补 `X-Content-Type-Options: nosniff`，堵住「上传 x.html 即同源可执行页面」的存储型 XSS；登录态改为 `authVersion` ref 依赖（`computed` 无依赖导致登录后头部/管理员菜单必须 F5）；Chat `done` 分支补 `sources`，与「停止生成」路径一致；导出补 BOM + 公式注入转义 + 用 `model_copy` 副本不再改写调用方分页 + 截断留日志；城市择居 5 处裸状态码改为 `httpErrorText()` 人话；新增 16 项守卫测试（含 4 项前端源码契约，前端无测试框架时的替代方案） |
| v2.4.3 | 2026-10-24 | **城市择居契约层 S0 冻结 + 能力层落地**：新增 `services/advisor/contract.py`（6 个核心对象 / 8 条不变式 / 7 条状态迁移 / 阈值唯一定义处，并裁决 3 处跨文档冲突：质量分四维、成本 3 独立域名、预算三上限）；新增 8 个纯函数模块（calc 单位反推与分位与可支配、provenance 五级与数值变体回验、gates 三道闸门、confidence 短板封顶、caliber 口径同源与去重后数量校验、budget 三上限与重做门禁、dispatcher 四优先级与启动断言、delivery 5 Gate 封顶、value_add 概率/区间/翻转阈值、relevance 同义词组否决词）；56 项契约单测 + 10 项报告离线验收；**S1 已接 N10/N11**（8 段报告 + 5 Gate + 结论写回第 8 段，Gate 随 SSE 下发，旧引用标 L1 故 G2 必拦、self_score 封顶 0.5）；可信度收口到 `confidence.evaluate`；自检新增 AC-30/AC-31（与真实实现对拍 + 假数据出 8 段）；**S2 已接采集层**：预算三上限真正记账（搜索/抓取/LLM + 两城并行子线程显式传 Budget + pick 预算优先收尾）、三道闸门接入岗位与成本引用（白名单外剥链接并标估值、摘要数值命中升 L3、`linkcheck` 三态不误杀 403）、G2 可用 4 条 L3 引用通过；N8 计算仍走旧节点（IncomeResult 只有保守/乐观两点，未换新分位）；**可支配口径锁定税前**，删除 `net_salary` 与税率表（报告只声明税前口径，不给扣减比例）；**S3 信源加固**：`SEARCH_APIS` 多源 failover（结果带 engine，未配 Key/未装包的源不扣预算）、`SEARCH_MULTI_SOURCE` 可选合并、招聘站定向扩到 zhipin+zhaopin、报告第 8 段新增「信源构成」（按域名 + L3+ 条数） |
| v2.4.2 | 2026-10-23 | **思考开关真正生效 + LLM 并发闸门**：`QwenProvider` 补 `chat_stream_async` 覆盖（网页 SSE 主链路此前走基类，配额下限与 `QWEN_EXTRA_BODY` 全丢，表现为「网页关不掉 thinking、Agent 同步链路关得掉」）；`.env` 实配 `QWEN_EXTRA_BODY`，实测 vLLM 只认 `chat_template_kwargs`（reasoning_tokens 43→0），顶层写法被静默忽略；视觉模型名收为单一来源 `QWEN_VL_MODEL`（原两个入口发大小写不同的 id）；配置缺失由裸 `ValueError` 改 `ConfigException` 503；Qwen 超时统一 180s；工具判定配额 1024→2048；新增 `services/llm/concurrency.py` 并发闸门（RAG 挂 `call_llm_stream_async`，Agent 在 `use_agent` 分支整段预约）；视觉端点用 `QWEN_VL_ENABLED` 控制可用性（50179 实测 401）；15 项守卫测试 |
| v2.4.1 | 2026-10-21 | **文档口径全面同步（名称 + 定位）**：14 份 `docs/*.md` 统一为「智择 ZhiZe · AI 求职与城市择居决策平台」+ 四段决策链定位（6 份仍在用旧名旧定位）；修 `main.py` 版本号漂回 2.2.0；README/AI学习记录/汇报大纲的 LLM、Rerank、Embedding 事实过期更正；新增文档口径守卫测试（56 项断言：版本四处一致 + 每份文档含规范名称与定位 + 退役名称只允许出现在「曾用名」说明） |
| v2.4.0 | 2026-10-20 | **精排真正生效 + 研究可回看**：rerank 改走 BGE `/v1/rerank`（原为死代码，`HYBRID_SEARCH_ENABLED=True` 时永远走不到），零新增依赖，实测排序从 `[231,232,215,186,57]` 变为 `[186,231,99,215,82]`；研究报告落库 `research_reports` + 历史抽屉；城市名归一化（「杭州」/「杭州市」不再撑出两行）；城市主数据审计脚本；LangGraph 编排 mock 测试 |
| v2.3.0 | 2026-10-20 | **SSE 真异步改造**：聊天流式改用 `AsyncClient`（等待 token 不再占线程）、线程池上限 40→120 可配、落库改独立 Session（Session 不可跨线程）、Agent 用专用线程+队列桥接；新增 10 项异步链路守卫 |
| v2.2.3 | 2026-10-20 | 修复孤儿页面（简历优化页无入口且 fetch 缺 token 导致必然 401）；城市研究加按用户并发保护（防 Tavily 额度被连点烧光）；JWT 改用 timezone-aware 时间 |
| v2.2.2 | 2026-10-20 | 岗位数据回流本地爬虫库：解除 `job_url` 硬过滤（此前导致杭州/郑州整城命中 0 条），链接改为排序优先；新增覆盖度统计与空结果诊断；Tavily 仅用于成本数据 |
| v2.2.1 | 2026-10-20 | 城市研究 LLM 切换 DeepSeek 官方 API：耗时 693s → 189s（-73%），504 重试归零，郑州租金从荒谬的 12240 回到 1600；补 max_tokens/timeout 下限 |
| **v2.2.0** | 2026-10-20 | **系统重定位**：更名「智择 · AI 求职与城市择居决策平台」；城市择居研究并入主系统（新增前端页面 + 导航入口）；新增城市等级先验，拦住「郑州租金 12240」这类荒谬估值 |
| v2.1.18 | 2026-10-20 | 多智能体研究合并重构：jobs/costs/incomes/citations 全部改为显式 reducer（costs 字段级合并）；`jobdb` 加锁 + 连接探活 + 库名改小写；新增 `map_cities` 实现两城并行（耗时减半，可开关）；新增 12 项合并/并发守卫测试 |
| v2.1.17 | 2026-10-20 | 任务5 收口：修复当前用户消息被重复注入（历史未排除本轮消息，RAG 与 Agent 两处）、Agent 模式补齐 sources 推送与落库、sources 序列化兼容 ORM/dict、工具返回补 job_url；新增 2 项守卫测试 |
| v2.1.16 | 2026-10-20 | 接入 DeepSeek 官方 API（`deepseek-flash`）作为第二文本模型：`DeepSeekProvider` 继承 MiMo、URL 自动补全、丢弃推理模型的 `reasoning_content` 并设 max_tokens 下限；前端默认模型改为动态选可用项、未配置模型置灰；新增 3 项守卫测试 |
| v2.1.15 | 2026-10-20 | 聊天来源一致性：`messages.sources` 落库 + 历史消息回放（刷新不再丢参考岗位）；修复 LLM 401（MiMo key 失效 + 默认模型不看可用性）；修复 TokenUsage detached 与 platform 硬编码；新增幂等补列迁移与 4 项守卫测试 |
| v2.1.14 | 2026-10-20 | 混合检索真正落地：BM25 索引 167 条 + jieba 中文分词（稠密 20/稀疏 20 双路）；测试改 OpenAPI 断言（跨 FastAPI 版本稳定）；修 `sync_hybrid_index.py` 失效导入；确认 rerank 为死代码并记录 |
| v2.1.13 | 2026-10-20 | 修复 RAG 从未真正生效的问题：BGE 模型名 `bge-m3`→`bgem3`、chromadb 升 1.5.9（Py3.12 可装）、向量统一走内网 BGE 1024 维中文模型并重建 167 条库；检索从 384 维英文小模型恢复为中文语义准确命中 |
| v2.1.12 | 2026-10-20 | 并入「城市择居决策研究助手」多智能体能力：`services/advisor/` 子模块 + `POST /api/advisor/research`（SSE）+ 配置桥接；修复 base_url 双拼 404 与 GBK 编码崩溃 |
| v2.1.11 | 2026-10-20 | 迭代第 10 轮（交互级走查）：修复简历 Prompt 的 `format` KeyError + Qwen 模型名 404（`qwen3-32b-fp8`→`Qwen3.8-27B-FP8`），**简历 AI 解析首次真正可用**；`get_model_by_name` 改为返回注册表原始名称 |
| v2.1.10 | 2026-10-20 | 迭代第 9 轮：修复薪资「万」被当年薪（1-2万→833/1666 量级错误）+ 混合单位与 15K-25K 格式 + 存量 21 条重算至幂等；简历解析新增 LLM 不可用降级（规则提取 + degraded 标注） |
| v2.1.9 | 2026-10-20 | 迭代第 8 轮：修复简历/推荐「双重取 .data」导致列表恒空（5 处）、RESUME_* 配置项此前不生效、BGE 内网地址兜底残留、登录态键收口到 utils/auth.js（8 文件） |
| v2.1.8 | 2026-10-20 | 迭代第 7 轮：echarts 按需引入（vendor-chart 1034KB→533KB，gzip 343→180KB），经截图人眼核对饼图/柱状/双轴折线均正常渲染 |
| v2.1.7 | 2026-10-19 | 迭代第 6 轮：采集失败重试（`call_crawler_with_retry` 递增退避 + 取消可中断 + 区分 cancelled/failed），6 条 mock 守卫测试，无需真实采集即可验证 |
| v2.1.6 | 2026-10-19 | 迭代第 5 轮：证伪「无浏览器验证手段」的错误结论并落地 e2e/ui_smoke.py（4 页截图+断言）、修 vite 只监听 localhost 导致 e2e 探测失败、改进岗位列表表头布局 |
| v2.1.5 | 2026-10-19 | 迭代第 4 轮：RAG 来源卡片可点击定位岗位（后端补 job_id/job_url）、429 限流给出等待时长并节流、CSV/Excel 导出接口补鉴权 |
| v2.1.4 | 2026-10-19 | 迭代第 3 轮：前端细节走查（detail-checklist A/B/C）——岗位列表空态引导、Chat 停止生成并保留已产出内容、简历上传失败解析真实原因 |
| v2.1.3 | 2026-10-18 | 迭代加固第 1-2 轮：修复 get_provider 导致后端无法 import（P0）+ 恢复可运行环境（.venv）+ 建立 17 项测试 + 修复 resume/recommendation 路由前缀漂移导致的功能整体 404 + lifespan/库名/版本号/异常泄露/依赖清单 5 项配置自洽问题 |
| v2.1.2 | 2026-10-18 | 依赖健康度升级（A 档）：修复 python-multipart 的 CVE-2024-53981 + 后端 7 个补丁级依赖 + 前端 5 个补丁级依赖；修复 vite 缺失 `@` 别名导致 `npm run build` 必然失败的老问题 |
| v2.1.1 | 2026-10-18 | 代码质量与安全加固：修复 2 处阻断性语法错误 + 3 处漏导入 + 移除硬编码凭证与弱 JWT 默认值 + 新增 API 滑动窗口限流 + 简历上传路径穿越/流式限流/PDF·Word 真解析 + 采集每行提交 + 聊天重复检索 + 事件循环泄漏 + 学历长键优先匹配 |
| v2.1.0 | 2026-07-31 | 6 平台爬虫实战修复：牛客管道分隔文本解析(_parse_job_info_items 修复 4 字段缺失) + 实习僧字体反爬(fontTools 98 字符映射) + BOSS 登录态检测(页面元素判定+expiry 兼容) + 预热登录防误判(20s 最小等待+登录标识双重判定) + Windows 线程兼容(ProactorEventLoop) + 验收演示 PPT 生成 |
| v2.0 | 2026-07-30 | Prompt 模板配置化 + 多轮上下文检索 + HyDE 查询重写 + Agent Function Calling(ReAct) + 前端 RAG/Agent 模式开关 |
| v1.2.1 | 2026-07-30 | 前端功能全量验证（8 项通过）+ 修复 3 个 bug（404 兜底路由 / 路由级权限守卫 / 日志按天轮转+隔夜重启归档）+ ChromaDB 维度冲突修复 + zjy 普通用户权限隔离验证 |
| v1.2 | 2026-07-29 | 反爬增强(stealth+行为模拟) + RAG 两阶段检索(rerank) + LLM Provider 抽象层 + 异常工厂 + 字段标准化 + 51job 1 新爬虫 + token_usage 表 + SSE 事件分类协议 + AI 学习记录文档 |
| v1.1 | 2026-07-29 | 模型切换 + 图片/文件上传 + 多模态对话 + 日志系统 + 推荐问题（81 文件 / 38 API） |
| v1.0 | 2026-07-28 | 初始版本：5 平台采集 + 筛选 + 统计 + RAG + 前端 7 页面（73 文件 / 31 API） |

---

## 模块划分

| 模块 | 核心文件 | 功能 | 状态 |
|------|----------|------|------|
| 1. 爬虫采集模块 | `services/crawl_service.py` + `crawlers/*.py` | 6 平台岗位抓取（BOSS/猎聘/牛客/实习僧/智联/前程无忧） | ✅ 完成 |
| 2. 数据处理模块 | `services/salary_parser.py` + `skill_extractor.py` | 薪资解析、技能提取、类型检测、城市归一化 | ✅ 完成 |
| 3. 岗位筛选模块 | `services/job_service.py` | 8 维度筛选 + 分页 + 排序 | ✅ 完成 |
| 4. 统计分析模块 | `services/job_service.py` | 10+ 图表（技能/城市/薪资/平台/组合/公司） | ✅ 完成 |
| 5. RAG 问答模块 | `services/rag/rag_service.py` + `chat_service.py` | ChromaDB 向量检索 + MiMo LLM 流式回答 | ✅ 完成 |
| 6. 拒识+抗幻觉 | `services/chat_service.py` | 三层防护（问题范围检查/约束/后检测） | ✅ 完成 |
| 7. 用户鉴权模块 | `core/security.py` + `core/deps.py` + `services/auth_service.py` | JWT + bcrypt + 角色(user/admin) | ✅ 完成 |
| 8. 数据导出模块 | `services/export_service.py` | CSV / Excel 导出 | ✅ 完成 |
| 9. 反爬策略模块 | `crawlers/anti_crawl.py` | UA 轮换、随机延迟、随机视口 | ✅ 完成 |
| 10. 模型切换模块 | `core/config.py` + `chat_service._resolve_model` | 会话级/消息级模型切换 + 视觉模型自动激活 | ✅ 完成 |
| 11. 文件上传模块 | `services/upload_service.py` + `api/routes/upload.py` | 图片上传 10MB / 文件上传 50MB + UUID 重命名 | ✅ 完成 |
| 12. 多模态对话模块 | `chat_service._build_multimodal_content` | 图片 base64 + message.image_url 格式发给 LLM | ✅ 完成 |
| 13. 日志系统模块 | `api/middleware/logging.py` + `services/log_service.py` | 请求+业务双写（文件 + MySQL log_entries）+ 管理员查询 | ✅ 完成 |
| 14. 推荐问题模块 | `chat_service.get_recommendations` | 空会话 6 预设 / 有历史 AI 生成 3 追问 | ✅ 完成 |
| 15. 前端 Dashboard | `frontend/src/views/Dashboard.vue` | 数据总览首页（6 图表） | ✅ 完成 |
| 16. 前端采集管理 | `frontend/src/views/CrawlManager.vue` | 创建任务、进度监控 | ✅ 完成 |
| 17. 前端岗位浏览 | `frontend/src/views/JobList.vue` | 筛选面板 + 表格 + 导出 | ✅ 完成 |
| 18. 前端智能问答 | `frontend/src/views/Chat.vue` | 模型切换 + 图片上传 + 预览 + 缩略图 + 推荐问题 | ✅ 完成 |
| 19. 调试面板 | `frontend/src/views/Debug.vue` | 系统状态 + 向量库 + 日志 | ✅ 完成 |
| 20. 反爬增强模块 | `crawlers/stealth_helper.py` + `crawlers/human_behavior.py` | playwright-stealth + 4 设备画像 + 贝塞尔曲线鼠标轨迹 + 人类滚动节奏 + Cookie 健康检查 + 断点续爬 | ✅ 完成 |
| 21. LLM Provider 抽象层 | `services/llm/` | BaseLLMProvider/MiMoProvider 抽象层 + get_provider 工厂 + 解耦 chat_service 对 MiMo 硬编码 | ✅ 完成 |
| 22. 字段标准化模块 | `services/field_normalizer.py` | parse_salary/normalize_education/normalize_experience/normalize_company_size/normalize_all | ✅ 完成 |
| 23. 异常处理模块 | `core/exceptions.py` | ExceptionFactory 异常工厂 + 12 业务异常类 + from_exception 第三方异常适配器 + AppException 基类升级 | ✅ 完成 |

---

## 当前 BUG 清单

| # | BUG | 位置 | 状态 |
|---|-----|------|------|
| 1 | ~~crawl_service.py line153 字典缺少逗号语法错误~~ | `services/crawl_service.py` | ✅ 已修复 |
| 2 | ~~models/file.py class 定义多出字符语法错误~~ | `models/file.py` | ✅ 已修复 |
| 3 | ~~牛客采集 0 条数据/字段缺失~~ | `crawlers/nowcoder_crawler.py` | ✅ v2.1.0 已修复（管道分隔文本解析） |
| 4 | ~~实习僧薪资乱码（字体反爬）~~ | `crawlers/shixiseng_crawler.py` | ✅ v2.1.0 已修复（fontTools 98 字符映射） |
| 5 | ~~智联部分公司名缺失~~ | `crawlers/zhilian_crawler.py` | ✅ v2.1.0 已修复（未登录卡片过滤） |
| 6 | 猎聘首次需手动登录 | `crawlers/liepin_crawler.py` | ⚠️ 设计如此，非 BUG |
| 7 | BOSS 采集需手动登录 | `crawlers/boss_crawler.py` | ⚠️ 设计如此，非 BUG |

**BUG 3-5 v2.1.0 修复方案**：牛客新增 `_parse_job_info_items()` 拆分 `.job-info-item` 管道分隔文本（33 城市白名单+学历/经验关键词）；实习僧用 fontTools 解析 woff 字体 cmap 表建立动态映射；智联用 `:not(.joblist-box__item-unlogin)` 排除占位卡片。

---

## v2.1.1 代码质量与安全问题修复清单（2026-10-18）

### P0 阻断性问题（修之前服务根本起不来）

| # | 问题 | 位置 | 修复 |
|---|------|------|------|
| 1 | `models/__init__.py` 的 `__all__` 残留 markdown 反引号与字面 `\n`，import 阶段 SyntaxError | `models/__init__.py:11` | 改回正常列表字面量 |
| 2 | 学历映射字典 `"高职":大专"` 漏左引号，SyntaxError | `services/resume_service.py` | 补齐引号 |
| 3 | 注解用了 `Tuple` 但只导入了 `List/Optional`，def 时 NameError | `services/rag/rag_service.py` | 补齐 `Tuple/Dict/Any` |
| 4 | 同上，`Dict` 未导入 | `api/routes/resume.py` | 补齐 `Dict` |

### P1 安全

| # | 问题 | 修复 |
|---|------|------|
| 5 | `core/config.py` 硬编码真实 64 位 Qwen API Key + 5 个内网地址 | 全部改为 `.env` 注入，源码留空 |
| 6 | `.env.example` 同样明文写了真实 Key | 替换为占位符 |
| 7 | JWT 密钥默认值 `dev-secret-change-in-production`，可被伪造任意用户 token | 未配置时用 `secrets.token_urlsafe(48)` 随机生成并告警 |
| 8 | 简历落盘名直接拼接 `file.filename`，`../../` 可穿越出上传目录 | 存储名改为 `uuid4().hex`，原始名仅用于展示 |
| 9 | 简历上传先 `await file.read()` 再判大小，且文件名为 None 时崩溃 | 改为 `read_upload_with_limit()` 边读边判 + 空名兜底 |
| 10 | 简历分析接口无鉴权，匿名即可消耗 LLM 额度 | 三个接口全部加 `Depends(get_current_user)` |
| 11 | 内部异常 `str(e)` 直接回传客户端 | 改为通用文案，细节只进日志 |
| 12 | 岗位排序 `getattr(Job, sort_by)` 反射 | 改为白名单映射 `_SORTABLE_COLUMNS` |

### P1 正确性与性能

| # | 问题 | 修复 |
|---|------|------|
| 13 | 采集入库用「新增数」判提交，`0 % 100 == 0` 恒成立 → 每条一次事务 | 改用「处理数」计数，每 100 条提交 |
| 14 | 聊天接口检索两次 RAG，且第二次不带历史，前端 sources 与注入上下文可能不一致 | `build_messages` 直接返回本次 `rag_jobs`，删除二次检索 |
| 15 | PDF/Word 简历被 `decode("utf-8", errors="ignore")` 强行解码，送 LLM 的是乱码 | 新增 `extract_text_from_bytes()`，走 pypdf / python-docx 真解析 |
| 16 | 简历解析依赖 PyPDF2/python-docx 但 `requirements.txt` 未声明 | 补 `pypdf==4.3.1` + `python-docx==1.1.0` |
| 17 | `学历 = 博士研究生` 被 `研究生` 抢先命中，误判成硕士 | 匹配改为按 key 长度降序 |
| 18 | 技能提取 `\bcv\b` 把「投递 CV」识别成计算机视觉 | 移除该规则 |
| 19 | 子线程创建的 `ProactorEventLoop` 从不关闭 | `crawl_service` / `preheat_login` 均在 finally 中关闭 |
| 20 | 采集任务外层异常只 `print`，无堆栈 | 改为 `logger.error(..., exc_info=True)` |
| 21 | `chat_service` 链式 `.first().user_id` 空指针 | 先判空再取值 |
| 22 | `async def` 路由里跑同步阻塞 IO（SQLAlchemy / 解析 / LLM） | 纯同步路由改 `def`；重型调用改 `run_in_threadpool` |
| 23 | 同名 `parse_salary` 两份实现且口径不一致（入库折算月薪 vs 展示保留日值） | 展示口径那份改名 `parse_salary_raw` 并注明差异 |
| 24 | 学历标准化 3 份实现 | 简历侧委托 `field_normalizer`，行为统一 |
| 25 | 技能词频统计 3 处逐字复制 | 抽出 `_count_skills` / `_top_skills`，支持附加过滤条件 |

### 新增能力

| # | 内容 |
|---|------|
| 26 | `core/rate_limit.py` 滑动窗口限流器 + `api/middleware/rate_limit.py` 限流中间件 |
| 27 | 限流规则：登录 10/min、注册 5/min、对话 40/min、简历解析/分析 20/min，开关 `RATE_LIMIT_ENABLED` |

### 验证情况

- ✅ `python -m compileall backend` 全部通过（修复前 2 个 SyntaxError）
- ✅ AST 静态检查：注解中未定义名称 0 处（修复前 3 处）
- ✅ 单元级验证：滑动窗口限流（上限拦截 / key 隔离 / 窗口滑动）、学历长键优先匹配 12 个用例、`parse_salary_raw` 展示口径，全部通过
- ⚠️ 未做端到端验证：本机 Python 环境异常（`sys.prefix` 指向项目目录导致 `encodings` 加载失败），
  需在本机 `cd backend && python main.py` 启动一次确认服务可正常 import 并注册路由

---

## v2.1.2 依赖健康度升级（A 档：安全补丁）

> 原则：只升补丁/小版本，不跨大版本；每升一项必须能说清"为什么升、风险在哪"。

### 后端升级清单

| 包 | 旧 | 新 | 原因 |
|---|---|---|---|
| python-multipart | 0.0.9 | **0.0.32** | 修复 DoS 漏洞 **CVE-2024-53981**（0.0.18 起修复） |
| python-dotenv | 1.0.1 | 1.2.4 | 补丁级 |
| pymysql | 1.1.1 | 1.2.3 | 补丁级 |
| pyjwt | 2.9.0 | 2.15.1 | 认证库补丁 |
| DrissionPage | 4.1.0.18 | 4.1.1.4 | 补丁级 |
| fonttools | 4.53.1 | 4.67.0 | 补丁级 |
| beautifulsoup4 | 4.12.3 | 4.15.0 | 补丁级 |

### 前端升级清单

| 包 | 旧 | 新 |
|---|---|---|
| axios | 1.18.1 | 1.20.0 |
| dompurify | 3.4.12 | 3.4.17 |
| element-plus | 2.14.3 | 2.14.7 |
| marked | 18.0.7 | 18.1.1 |
| vue | 3.5.40 | 3.5.44 |

### 顺手修掉的老 bug（本次最大收获）

`frontend/vite.config.js` **从未配置 `@` 路径别名**，而 `ResumeMatch.vue` / `Recommendation.vue` 都用 `@/utils/api` 引用。
dev 模式侥幸能跑，但 `npm run build` 必然报
`Rollup failed to resolve import "@/utils/api"` —— 也就是说**这个项目此前根本打不出生产包**。
已补 `resolve.alias['@'] → ./src`。

### 刻意不升（及原因，避免下次重复纠结）

| 包 | 原因 |
|---|---|
| bcrypt 4.0.1 | passlib 1.7.4 会读 `bcrypt.__about__.__version__`，bcrypt≥4.1 已移除该属性，升了持续告警 |
| ~~playwright-stealth 1.0.6~~ | 已改为 2.0.3：`stealth_helper.py` 用的是 2.x 的 `Stealth` 类，1.0.6 里根本没有该类，import 直接失败降级，等于白装 |
| cryptography 43 | 跨 7 个大版本，当前仅用于 MySQL sha256 认证，单独验证后再升 |
| fastapi / uvicorn / httpx / sqlalchemy | B 档核心库，需全流程回归 |
| chromadb / sentence-transformers / pandas 3 | 大版本跨越，需重建向量库 |
| vite 8 / vue-router 5 / echarts 6 / vue-echarts 8 | 大版本，需重写配置 + 逐页回归 |

### 验证结果

- ✅ `npm run build` 通过（26.23s，EXIT=0）；升级前该命令必然失败
- ✅ 后端临时 venv 实测：fastapi 0.115.0 + python-multipart 0.0.32 的 `File` / `Form` 依赖注册正常
- ✅ `schemas.job` / `models.job` / `models.resume` 导入正常
- ✅ `.env` 迁移生效：JWT 密钥 64 位非默认值、`RATE_LIMIT_ENABLED=True`、`QWEN_BASE_URL` / `BGE_SPARSE_API_URL` 均已读到

### 遗留项

- ✅ 环境阻断已解除（2026-10-26 复核）：`D:\tool\python3128\Lib` 缺失影响的是本机系统 Python；项目实际使用 conda 环境 `jobai`（`conda run -n jobai python ...`），脚本、`main.py` 与 pytest 全量 603 项均可正常执行
- ⚠️ 构建产物中两个 `index-*.js` chunk 超过 1MB，可后续用 `rollupOptions.output.manualChunks` 拆包

---

## v2.1.3 迭代加固（第 1-2 轮，2026-10-18）

> 采用 `iterative-refinement` 迭代框架：取证 → 讨论裁定 → 实施 → 自检四道门 → 对账 → 修正文档。
> 全过程留痕在 `.iteration-refinement/`（差距清单 / 决策记录 / 实证登记 / 讨论纪要 / 明确不做）。

### P0：后端此前根本启动不了

`services/resume_analyzer_service.py` 在模块级实例化单例，`__init__` 里调用 `get_provider()` 漏传必需的 `model_name`，
`import main` 直接抛 `TypeError`。`compileall` 与 AST 静态检查全部通过，**只有真正 import 才暴露**。

修复后：`import main` 成功，注册 **65 个路由**。

### 恢复可运行环境

系统 Python（`D:\tool\python3128`）缺整个标准库 `Lib` 目录，任何脚本都报 `No module named 'encodings'`。
用 uv 自带解释器在项目内建 `.venv`（已被 `.gitignore` 覆盖），装核心依赖后跑通：建表 12 张、11 个接口全部 200。

### 路由前缀漂移（功能级事故）

`resume` / `recommendation` 两个路由前缀漏了 `/api`，而前端 axios `baseURL` 已是 `/api`、又手动多写了一遍：
实际请求变成 `/api/api/resume/list`。vite 只代理 `/api` 与 `/health`，**简历匹配与个性化推荐两整块功能在开发环境也必然 404**。

修复：后端前缀补 `/api`，前端 9 处去掉重复 `/api`（`el-upload` 的 action 是绝对路径，保留）。

### 建立测试基线（17 项）

| 文件 | 覆盖 |
|---|---|
| `backend/tests/test_smoke.py` | import 成功、65 路由、健康检查、12 张表注册、学历长键匹配、薪资口径、文件名穿越、限流器、路由前缀一致性 |
| `backend/tests/test_api_journey.py` | 公开只读接口、5 个受保护接口的匿名拦截、前缀漂移专项 |
| `backend/pytest.ini` | 注册 `integration` marker |
| `backend/requirements-dev.txt` | 分离 pytest，避免污染生产依赖 |

### 配置自洽（自检四道门第 1 道）

| 问题 | 修复 |
|---|---|
| `DB_NAME=AIjob_analysis` vs 实际 `aijob_analysis` | 统一小写（Linux 大小写敏感，不改会连不上库） |
| `@app.on_event("startup")` 已废弃 | 改 `lifespan`，并显式 `import models` 确保 12 张表全建 |
| 全局异常把 `str(exc)` 回传客户端 | 改为通用文案，细节只进日志 |
| `FastAPI(version="1.1.0")` vs 实际 v2.1.2 | 改为 2.1.2 |
| `cryptography==43.0.0` vs 实测 50.0.2 | 清单与实测对齐 |

### 性能：部分达成

`vite.config.js` 增加 `manualChunks`，拆出 vendor-vue(110KB) / vendor-ui(1089KB) / vendor-chart(1034KB) / vendor-markdown(78KB)。
**仅完成缓存分离，未降低总体积**——根因是 `app.use(ElementPlus)` 全量注册与 `import * as echarts` 全量引入，
按需改造需逐页视觉回归，已登记为「明确不做」并说明原因。
（后续订正：echarts 部分第 7 轮已按需引入落地；Element Plus 于第 24 轮从「明确不做」改为「暂缓待排期」，
转 gap-list 工程水准 #17 以 ⬜ 跟踪。）

### 未闭环项

> 下面是 v2.1.3 时的快照，保留原样便于追溯，**当前剩余项以 gap-list 为准**。
> 截至第 24 轮只剩两项：城市研究性能差 9 秒（功能级 #6）、Element Plus 按需引入（工程水准 #17）。

详见 [.iteration-refinement/gap-list.md](file:///E:/job-analysis-system/.iteration-refinement/gap-list.md)：
RAG 回答定位跳转、采集失败自动重试、前端加载态/空态/取消生成走查、按需引入、用户删除级联。

---

## 已实现功能清单

### 数据总览
- [x] Dashboard 仪表盘（6 图表：类型分布、薪资区间、热门公司、技能组合、平台对比）
- [x] 数字卡片（总岗位数、今日新增、平台数、实习占比）

### 用户系统
- [x] 注册/登录（JWT，7 天有效期）
- [x] 角色管理（user/admin，首个注册自动管理员）
- [x] 管理员：用户列表、修改角色
- [x] 前端菜单权限控制（admin 才能看到采集管理）

### 岗位采集（6 平台）
- [x] BOSS 直聘（DrissionPage 监听 joblist 接口 + 页面元素登录态检测）
- [x] 猎聘（Playwright + 手动登录 + Cookie 持久化）
- [x] 牛客（Playwright DOM 解析 + v2.1.0 管道分隔文本智能解析）
- [x] 实习僧（Playwright DOM 解析 + v2.1.0 fontTools 字体反爬破解）
- [x] 智联（Playwright DOM 解析 + 未登录卡片过滤）
- [x] 前程无忧（Playwright + API 拦截 api/job/search）
- [x] 采集任务管理（创建/取消/进度监控/后台线程）
- [x] 反爬策略（UA 轮换/随机延迟/随机视口/Cookie 持久化）
- [x] Upsert 防重复（platform+title+company 查重）
- [x] 27 个城市编码

### 数据处理
- [x] 薪资解析（200/天、15-25K/月、30-50万/年 → 统一月薪）
- [x] 岗位类型检测（实习/校招/社招）
- [x] 经验标准化（应届/1年以下/1-3年/3-5年/5-10年）
- [x] 城市归一化（"北京·海淀区" → 城市+区域）
- [x] 技能提取（50+ AI/大模型技能词正则匹配）
- [x] 去重（Upsert 机制）

### 岗位筛选
- [x] 8 维度筛选（平台/城市/类型/经验/学历/技能/关键词/月薪）
- [x] 分页（20/50/100 条每页）
- [x] 排序（采集时间/薪资）
- [x] 筛选下拉选项动态提取
- [x] 数据导出 CSV / Excel

### 统计分析
- [x] 技能词频统计 Top N
- [x] 城市岗位分布
- [x] 各城市平均薪资
- [x] 各平台数量统计
- [x] 技能组合分析（哪些技能经常一起出现）
- [x] 平台对比分析（岗位数+薪资+热门技能）
- [x] 热门公司排名
- [x] 仪表盘汇总

### RAG 智能问答
- [x] ChromaDB 向量检索
- [x] RAG 上下文构建（检索 Top-K 岗位 → 拼接 System Prompt）
- [x] MiMo LLM 流式调用（SSE）
- [x] 会话管理（创建/列出/删除）
- [x] 历史消息
- [x] 推荐问题生成（空会话 6 预设 / 有历史 AI 生成 3 追问）
- [x] 向量库同步（MySQL → ChromaDB）
- [x] 问题范围检查（拒识无关问题）
- [x] System Prompt 约束（抗幻觉 6 条规则）
- [x] 回答后检测（编造统计数字/未引用结论 → 追加 ⚠️ 警告）
- [x] 模型列表接口（GET /api/chat/models）
- [x] 会话级 / 消息级模型切换（mimo-v2.5 / mimo-v2.5-pro）
- [x] 视觉模型自动选择（有图片 → 强制 pro，忽略用户选择）
- [x] 多模态消息格式（base64 image_url 类型 → MiMo Chat Completions）

### 文件上传
- [x] 图片上传（jpg/jpeg/png/gif/webp，最大 10MB）
- [x] 普通文件上传（最大 50MB）
- [x] UUID 重命名防路径穿越
- [x] 扩展名 + MIME 双校验
- [x] 流式大小限制（max_bytes 计数）
- [x] 文件记录 DB（uploaded_files 表：user_id / file_path / file_url）
- [x] 归属 user_id 隔离（聊天引用时校验 owner）
- [x] 静态目录 /uploads 挂载（FastAPI StaticFiles）

### 日志系统
- [x] 请求日志中间件（自动所有请求：method / path / status / duration / user_id / ip / ua）
- [x] 文件日志（RotatingFileHandler，10MB × 5 备份，文本格式）
- [x] 数据库日志（log_entries 表结构化：operation_type / operation_detail / result_code / user_id / ip / user_agent / duration_ms）
- [x] 关键业务单独记录（create_conv / chat / rag_sync / delete_conv）
- [x] Token 解析 user_id / username 写入日志
- [x] 日志级别自动划分（2xx→info / 4xx→warn / 5xx→error）
- [x] 日志查询接口（8 条件：operation_type / user_id / result_code / start_date / end_date / keyword / page / page_size，仅管理员）

### 前端 Chat.vue
- [x] 输入框旁边图片上传按钮
- [x] 选择图片后预览缩略图（可删除）
- [x] 消息列表图片展示（max-width 300px，可点击放大预览）
- [x] 模型切换下拉（会话创建时选择 + 会话顶部实时切换）
- [x] 空会话 6 个预设问题按钮
- [x] 有对话后输入框上方 3 个推荐追问按钮

### 系统
- [x] 请求日志中间件
- [x] 统一日志系统（core/logger.py）
- [x] 全局异常处理
- [x] CORS 跨域配置
- [x] 调试面板（系统状态/向量库/任务/日志）
- [x] 上传静态目录挂载

### v1.2 新增功能

#### 反爬增强
- [x] playwright-stealth 集成（JS 注入式指纹伪装）
- [x] 4 设备画像（Win/Mac/iOS/Android UA + 视口 + 时区 + 语言匹配）
- [x] 贝塞尔曲线鼠标轨迹（3 控制点平滑移动，模拟真人操作）
- [x] 人类滚动节奏（随机停顿 + 不均匀步长，区别于匀速滚动）
- [x] Cookie 健康检查（采集前验证登录态，失效自动暂停）
- [x] 断点续爬（任务中断后从上次位置继续，不重复已采集页）

#### RAG 检索增强
- [x] 字段加权 embedding（职位名×3 + 技能×2 + 描述×1 + 公司城市×1）
- [x] 两阶段检索（召回 Top-K×2 → BGE `/v1/rerank` 精排 Top-K；改用 HTTP 后不再加载本地 CrossEncoder）
- [x] 精排降级兼容（开关关闭 / 端点不通 / 条数不符 → 降级为召回顺序）

#### LLM Provider 抽象层
- [x] BaseLLMProvider/MiMoProvider 抽象层定义
- [x] get_provider 工厂方法（按模型名路由）
- [x] 解耦 chat_service 对 MiMo 的硬编码（未来接入 DeepSeek/Ollama 仅需新增 Provider）

#### SSE 事件分类协议
- [x] 事件类型分类（type=token/sources/done/error）
- [x] sse_event / sse_token / sse_rag_context 辅助函数
- [x] 前端 RAG 检索来源卡片渲染（展示引用岗位标题/公司/平台）

#### 异常治理
- [x] ExceptionFactory 异常工厂（25+ 静态方法，覆盖业务全场景）
- [x] 12 个业务异常类（认证/权限/资源/参数/采集/RAG/LLM/上传 等）
- [x] from_exception 第三方异常适配器（httpx/playwright/sqlalchemy/chromadb）
- [x] AppException 基类升级（error_code / trace_id / details / to_dict）
- [x] 全局异常处理器升级（新增 RequestValidationError handler + 兜底 from_exception）

#### 字段标准化
- [x] parse_salary（支持 15-25K/月·14薪、200-300元/天、10000-20000元/月、面议）
- [x] normalize_education（学历统一归类）
- [x] normalize_experience（经验统一归类）
- [x] normalize_company_size（公司规模统一归类）
- [x] normalize_all（一键标准化全字段）

#### 数据处理增强
- [x] detect_job_type 增强（日薪判实习、应届判校招、在校单独归类）
- [x] normalize_experience 修复"在校"误归类（不再把在校归到应届）

#### 新平台采集
- [x] 前程无忧（51job）API 拦截（Playwright 监听接口拿 JSON）

#### 监控
- [x] token_usages 表（记录 prompt/completion tokens、耗时、模型、调用类型）

---

## 待开发功能

| 优先级 | 功能 | 难度 | 说明 |
|--------|------|------|------|
| ~~P0~~ | ~~修复牛客/实习僧/智联 DOM 选择器~~ | 低 | ✅ v2.1.0 已完成（牛客管道解析+实习僧字体反爬+智联卡片过滤） |
| P1 | 学历-薪资交叉分析 | 低 | 纯后端统计，前端加图表 |
| P1 | 经验-薪资交叉分析 | 低 | 同上 |
| P1 | 定时采集（APScheduler） | 中 | Cron 表达式调度 |
| P2 | WebSocket 实时进度推送 | 中 | 替代前端轮询 |
| P2 | 可配置化爬虫规则 | 高 | 前端配置 CSS 选择器 |
| P2 | 岗位收藏功能 | 低 | 用户表+收藏表 |
| P2 | 提示词模板管理 | 中 | 前端配置 System Prompt |
| P2 | 日志前端可视化页面 | 低 | 基于已有接口，新增 Vue 页面 |
| P2 | Mask 系统（多 prompt 模板） | 中 | 多场景模板切换 + 动态变量插值 |
| P2 | Function Calling 触发检索 | 高 | LLM 工具调用 → 主动触发 RAG 检索 |
| P2 | Token 用量配额管理 | 中 | 基于 token_usages 表做配额/计费/告警 |
| P3 | ~~更多平台（前程无忧）~~ | 中 | ✅ v1.2 已完成（51job API 拦截） |
| P3 | CloakBrowser/Camoufox 强反爬备选 | 高 | playwright-stealth 失效时的备选方案 |
| P3 | 用户行为分析（热门搜索词） | 中 | 记录搜索日志 |
| P3 | 更多模型接入（DeepSeek、Ollama 本地） | 中 | 扩展 AVAILABLE_MODELS，改 call_llm_stream 路由层 |

---

## 历史对话关键结论

### 技术决策

| 决策 | 原因 |
|------|------|
| 不用 LangChain | 自己实现 RAG 更简洁可控（180 行），答辩时能讲清每一步 |
| 不用 numpy | ChromaDB 内部处理向量运算，不需要手动操作 |
| 薪资统一为月薪（元/月） | 日薪不合理（200/天 → 月薪 4350 更直观） |
| ChromaDB 而非 FAISS | 更轻量，本地部署，Python 原生支持 |
| Playwright 而非 requests | 招聘平台都有反爬，纯 requests 拿不到数据 |
| DrissionPage 监听接口比解析 DOM 更稳定 | BOSS 直聘的 API 返回结构化 JSON，比解析 HTML 可靠 |
| 第一个注册用户自动管理员 | 简化部署，不需要手动初始化管理员 |
| Upsert 而非 Insert | 重复采集时不产生重复数据 |
| 图片存磁盘 + DB 存路径/URL | 不把二进制 blob 塞数据库，性能好、备份方便、浏览器直接访问 |
| 上传用 UUID 重命名 + 双校验扩展名/MIME | 防路径穿越；双重防伪装恶意文件 |
| 有图片 → 强制视觉模型（mimo-v2.5-pro） | 普通模型不理解图片，自动选择比让用户判断更省心 |
| 日志文件+DB 双写 | 文件用于 debug 排错，DB 用于结构化查询过滤分页 |

### 架构决策

| 决策 | 原因 |
|------|------|
| MySQL 而非 SQLite | 支持复杂查询，生产环境更稳定 |
| 前后端分离 | 前端 Vue 3 + 后端 FastAPI，独立开发部署 |
| 采集器独立文件 | 新增平台只需新增一个 crawler 文件 + 注册 |
| 服务层解耦 | salary_parser / skill_extractor / crawl_service 各司其职 |
| 后台线程执行采集 | 不阻塞 API 请求，前端轮询进度 |
| 上传服务独立（upload_service + upload.py） | 未来新增 OCR / 解析 / 下载功能不污染 chat / jobs 路由 |
| 日志查询单独路由 log.py + 仅管理员 | 涉及用户操作数据，权限收敛；未来可加审计页面 |

### v1.2 新增答辩重点（反爬 + RAG 精度 + 解耦 + 异常治理 + 标准化）
1. **反爬深度（stealth+行为模拟+断点续爬）**：playwright-stealth 指纹伪装 + 4 设备画像 + 贝塞尔曲线鼠标轨迹 + 人类滚动节奏 + Cookie 健康检查 + 断点续爬，全方位模拟真人访问
2. **RAG 精度（两阶段检索+字段加权 embedding）**：召回 Top-K×2 → 内网 BGE `/v1/rerank` 精排 Top-K；字段加权（职位名×3+技能×2+描述×1+公司城市×1）提升关键信息权重；精排走 HTTP、本地零模型加载，且开关关闭/端点不通/条数不符时降级到召回顺序
3. **架构解耦（LLM Provider 抽象层）**：BaseLLMProvider/MiMoProvider 抽象层 + get_provider 工厂，chat_service 不再硬编码 MiMo，未来接入 DeepSeek/Ollama 仅需新增 Provider
4. **异常治理（ExceptionFactory 统一错误响应）**：25+ 静态方法 + 12 业务异常类 + from_exception 第三方异常适配器（httpx/playwright/sqlalchemy/chromadb），统一错误码+trace_id+details 响应格式
5. **字段标准化（field_normalizer 统一异构表达）**：parse_salary 支持 15-25K/月·14薪、200-300元/天、10000-20000元/月、面议 等多种表达；normalize_education/experience/company_size 统一归类

### v1.1 新增答辩重点（模型切换 + 多模态 + 日志）
1. **模型解耦（AVAILABLE_MODELS）**：配置驱动，想换模型改 config 不改核心逻辑
2. **视觉模型自动激活**：用户选择被图片覆盖，不报错、不浪费 token、保证可用性
3. **多模态消息构建**：base64 + image_url 类型，兼容 MiMo/OpenAI 格式，换模型不用改前端
4. **上传安全设计**：UUID 重命名、扩展+MIME 双校验、流式大小限制、归属隔离
5. **日志系统双写（文件+DB）**：中间件自动 + 业务显式、用户可追溯、管理可审计

### 通用答辩重点
1. **Dashboard 一进来就展示全局数据**（视觉冲击力）
2. **5 平台采集**（覆盖主流招聘网站）
3. **RAG + 抗幻觉三层防护**（技术深度）
4. **技能组合分析**（不只是单技能统计，还有共现关系）
5. **平台对比**（同一方向在不同平台的差异）
6. **自己实现 RAG 全链路**（不是调用 LangChain 黑盒）

---

## 启动命令

```bash
# 建库（注意 v1.2 新增 token_usages 表，最好重建；v1.1 已有 uploaded_files / log_entries）
mysql -u root -p -e "DROP DATABASE IF EXISTS aijob_analysis;"
mysql -u root -p -e "CREATE DATABASE aijob_analysis DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

# 后端：本项目专用 conda 环境 jobai（Python 3.12），先激活再执行
conda activate jobai
cd backend
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m database.init_db
python main.py --reload      # 开发；不带 --reload 是生产形态

# 前端
cd frontend
npm install
npm run dev

# 访问
# 前端: http://localhost:5180
# API文档: http://localhost:8000/docs
```

**v1.2 必看**：
- 依赖清单以 [`backend/requirements.txt`](file:///E:/job-analysis-system/backend/requirements.txt) 为准，安装时**在 `backend/` 目录下**执行（`-r requirements.txt` 写相对路径，站在仓库根目录会找不到文件）。其中 `playwright-stealth` 已由 1.0.6 改为 2.0.3（`stealth_helper.py` 用的是 2.x 的 `Stealth` API）
- ~~`FlagEmbedding`（reranker）~~ **已不再需要**：本地 CrossEncoder 方案作废，精排改走内网 BGE 的 `/v1/rerank`，本地不加载任何模型，也不用装 `sentence-transformers` / `torch`
- 新增表：`token_usages`（记录 prompt/completion tokens、耗时、模型、调用类型），最好重建数据库
- RAG 两阶段检索：默认开启 rerank，精排是一次 HTTP 调用（无模型加载延迟）；`RERANK_ENABLED=false`、端点不通、返回条数不符时一律降级为纯向量召回
- LLM Provider：`services/llm/` 抽象层，新增模型只需实现 BaseLLMProvider 并在 get_provider 注册
- 异常处理：所有错误响应统一格式 `{code, message, error_code, trace_id, details}`，第三方异常自动经 from_exception 适配

**v1.1 必看**：
- 上传目录：`backend/uploads/` 首次运行会自动创建，如需改路径见 `core/config.py` → UPLOAD_*
- 模型切换：创建会话时可选 `mimo-v2.5`（标准）或 `mimo-v2.5-pro`（视觉），有图片时自动用 pro
- 日志：请求日志自动写文件 + DB，管理员工具栏新增「日志查询」接口 `GET /api/logs`

---

## 参考项目

| 项目 | 地址 | 学到的 |
|------|------|--------|
| job-crawler | github.com/tengx7/job-crawler | 反爬策略、Upsert、城市归一化、日志系统、数据导出、可配置选择器 |
| boss_jobs_spider | github.com/LiShui666/boss_jobs_spider | 最新 BOSS 接口、DrissionPage 监听 |
| AI-Recruitment-Intelligence-System | github.com/PKQHA | RAG 招聘场景应用、工作流模式(V2Agent)、文本分段 |
| rag-resume-analyzer | github.com/Akshitaasinha | ChromaDB + FastAPI + RAG 实现 |
| Scrapling | github.com/D4Vinci/Scrapling | 自适应选择器、断点续爬、统一 Session |
| playwright-stealth | github.com/Matthrews/playwright-stealth | JS 注入式指纹伪装 |
| boss-zhipin-scraper | github.com/ApolloZhu/boss-zhipin-scraper | Cookie 池 + 行为模拟 |
| 51job-spider | github.com/chenjiandongx/51job-spider | 字段标准化解析 |
| QAnything | github.com/netease-youdao/QAnything | 两阶段检索（Embedding + Rerank） |
| Vercel ai-chatbot | github.com/vercel/ai-chatbot | SSE 事件分类 + Token 用量追踪 |
| LobeChat | github.com/lobehub/lobe-chat | 多模型 Provider 抽象 |
| Auto-JobHunter | github.com/jolie-z/Auto-JobHunter | 51job API 拦截 + JS 注入翻页 |

---

## v1.2.1 联调验证与修复记录（2026-07-30）

### 验证范围
8 项前端功能全量验证，全部通过：登录、岗位浏览、统计图表、智能问答 RAG、采集管理、日志查询、用户管理、退出。

### 修复的 3 个 bug

1. **404 兜底路由**（[frontend/src/router/index.js](file:///e:/job-analysis-system/frontend/src/router/index.js)）
   - 现象：访问 /foobar 等不存在路径页面空白
   - 修复：路由表末尾加 `{ path: '/:pathMatch(.*)*', redirect: '/dashboard' }`
   - 详细记录：[问题记录与面试要点.md 9.2](file:///e:/job-analysis-system/docs/问题记录与面试要点.md)

2. **路由级权限守卫**（[frontend/src/router/index.js](file:///e:/job-analysis-system/frontend/src/router/index.js) + [frontend/src/main.js](file:///e:/job-analysis-system/frontend/src/main.js)）
   - 现象：普通用户直接输 /crawl 能进采集管理页
   - 修复：路由 meta 加 requireAdmin + main.js 加 router.beforeEach 全局守卫
   - 形成三层防御：菜单级 v-if + 路由级 beforeEach + 接口级 get_admin_user
   - 详细记录：[问题记录与面试要点.md 9.3](file:///e:/job-analysis-system/docs/问题记录与面试要点.md)

3. **日志按天轮转 + 隔夜重启归档**（[backend/core/logger.py](file:///e:/job-analysis-system/backend/core/logger.py)）
   - 现象：单文件 app.log 永久追加不便归档
   - 修复：用 TimedRotatingFileHandler(when=midnight, backupCount=0)，永不自动删除
   - 隐藏问题：几天没运行后重启，日志混档（标准库不补历史空档）
   - 补修复：_archive_overnight_log 启动时检测 app.log 的 mtime，跨天则归档为 app.log.YYYY-MM-DD
   - 详细记录：[问题记录与面试要点.md 9.4-9.5](file:///e:/job-analysis-system/docs/问题记录与面试要点.md)

### 其他工作

- **ChromaDB 维度冲突修复**：原 384 维（all-MiniLM-L6-v2）→ 768 维（bge-base-zh），用 clean_vector_db.py 模式 1 删除重建
- **zjy 普通用户账号验证权限隔离**：菜单隐藏 / URL 拦截 / 接口 403 三层防御全部生效
- **造 40 条测试数据**：6 平台 / 10 城市 / 3 类型 / 10 技能，覆盖所有筛选维度

### 文档同步更新（本次）
- [docs/问题记录与面试要点.md](file:///e:/job-analysis-system/docs/问题记录与面试要点.md) - 新增第九节（8 个修复点五段式记录）
- [docs/新手学习指南.md](file:///e:/job-analysis-system/docs/新手学习指南.md) - 新增第十三章（初学者语言重写）
- [docs/技术设计与边界.md](file:///e:/job-analysis-system/docs/技术设计与边界.md) - 更新技术边界/错误处理/安全约束表
- [docs/AI学习记录.md](file:///e:/job-analysis-system/docs/AI学习记录.md) - 第 6.3 节同步本次验证
- [docs/交接文档.md](file:///e:/job-analysis-system/docs/交接文档.md) - 同步已知问题与下次合作建议
- [docs/文件索引与功能清单.md](file:///e:/job-analysis-system/docs/文件索引与功能清单.md) - 同步功能数与文件变更
- [docs/操作手册.md](file:///e:/job-analysis-system/docs/操作手册.md) - 补日志查询与权限说明
- [docs/部署指南.md](file:///e:/job-analysis-system/docs/部署指南.md) - 补日志轮转说明
- [PROGRESS.md](file:///e:/job-analysis-system/PROGRESS.md) - 本节
- [AGENTS.md](file:///e:/job-analysis-system/AGENTS.md) - 补本次新增知识点

---

## 项目路径

```
E:\job-analysis-system\          ← 项目根目录
├── backend\                     ← Python 后端
│   ├── main.py                  ← 入口
│   ├── .env                     ← 环境变量
│   ├── core\                    ← 核心配置
│   ├── models\                  ← ORM 模型
│   ├── schemas\                 ← Pydantic 校验
│   ├── services\                ← 业务逻辑
│   │   ├── crawlers\            ← 采集器
│   │   └── rag\                 ← RAG 服务
│   └── api\routes\              ← 接口路由
├── frontend\                    ← Vue 3 前端
│   └── src\views\               ← 7 个页面
├── docs\                        ← 12 份文档
└── PROGRESS.md                  ← 本文件
```
