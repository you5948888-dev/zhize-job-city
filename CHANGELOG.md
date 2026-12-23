# 更新日志

本文件记录项目所有重要变更，格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。


## [2.13.61] - 2026-12-22

> 第 101 轮：闭环第 100 轮登记的 #213（`ensure_costs` 城市归一兜底）。本轮为单件收口，
> 未新增功能走查；随后按用户要求暂停并彻底删除了每小时自动触发的 IDE 定时任务。

### 修复

- **#213 `ensure_costs` 未按规范城市名匹配（F1/G1）**：原实现以原始 `c.city` 建 dict，
  `model_construct` / 反序列化绕过 validator 留下的「杭州市」匹配不到「杭州」，
  被换成全新空 CityCost，已采租金、样本数、来源链接静默丢失（下游 `calculator_node`
  按 rent=0 减法）。改为先过 `merge_costs([], costs)` 做规范名归并与字段级合并，
  再以 `normalize()` 索引 city_a / city_b，与 reducer 的兜底口径一致。

### 测试

- `backend/tests/test_advisor_city_normalize.py` 追加 1 项守卫
  （`test_ensure_costs_normalizes_bypassed_city_and_keeps_fields`）。
- 定向 pytest 128 passed；全量 pytest 1119 passed / 0 skipped / 0 failed（69.32s）；
  `npm run build` 通过（15.10s）。

## [2.13.60] - 2026-12-22

> 第 100 轮：对尚未整表走查的「城市择居 · 成本采集链路」
> （`services/advisor/agents/cost_researcher.py`）按 §8 走查，闭环 #210 / #211 / #212，
> 并登记 #213。

### 修复

- **#210 非有限候选值让整轮成本采集归零（B3/F1）**：`_extract_value` 从 LLM 候选
  `value` 取 `int(float(...))` 只捕获 `TypeError`/`ValueError`，候选为 `"inf"`/`"1e309"`
  时抛 `OverflowError`，经 `_safe` 吞掉后单城返回 `None`，`collect_cost` 返回 `([], [])`，
  有效候选与城市先验兜底一起丢失。改为捕获 `OverflowError` 并告警跳过该条，
  其余合法候选照常取中位数。
- **#211 来源编号失真与重复回引刷高样本数（F1/G2）**：实测三个候选同引
  `source_index=1` 时样本数记 3、引用标题写「3 个来源取中位」，实际只有一个 URL；
  `source_index=99`/缺失时回退 `results[0].url`，引用被挂到并不包含该数值的首条结果链接。
  改为有检索结果时 `source_index` 必须解析出有效 URL（无效候选按无法溯源丢弃并告警），
  并按 URL 去重（同一来源只算 1 条）；无效候选全部丢弃时走城市先验估值。
- **#212 单城采集异常从成本状态消失（B3/F2）**：`map_cities._safe` 捕获单城异常返回
  `None`，`collect_cost` 直接 `continue` 跳过该城；后续 `ensure_costs` 才补出空对象，
  `calculator_node` 按默认 `rent=0` 做减法，可支配收入被算高。改为异常城走
  `_prior_fallback` 落城市先验（`estimated=True`、`samples=0`、空 URL 估值说明行），
  并抽出 `_store_result` 让真实路径与兜底路径共用字段写回与引用标题。

### 登记

- **#213 `ensure_costs` 未按规范城市名匹配（⬜）**：以原始 `c.city` 建 dict，
  `model_construct` 绕过校验的「杭州市」不会命中「杭州」，返回全新空对象导致已有字段丢失；
  与 `merge_costs` 自带 normalize 兜底口径不一致，下轮处理。

### 测试

- `backend/tests/test_advisor_cost_trust.py` 追加 4 项守卫
  （非有限候选跳过、重复来源只算 1、无效编号不挂首条链接、单城异常落先验不丢城）。
- 全量 pytest 1118 passed / 0 skipped / 0 failed（89.66s）；`npm run build` 通过（22.43s）。

## [2.13.59] - 2026-12-22

> 第 99 轮：收口第 98 轮登记的 #207/#208，并修复全量回归中暴露的日志守卫随机采样
> 偶发红 #209。

### 修复

- **#207 调度器假完成检测对真实 `Step` 误判（B3/G1）**：`dispatcher._has_res`
  兼容旧状态只认 `role`，真实 `Step` 用 `target` 且无 `role`，实测
  `sanitize_plan([Step(status="done")])` 被判「结果为空」重置为 `pending`。
  `_has_res` 改为同时识别 `role` 或 `target`，真实 `done` 步骤保持完成；
  无角色无结果的 dict 仍会被重置为 `pending`。
- **#208 报告文件名同秒冲突覆盖（C2/F2）**：`reporter_node` 文件名时间戳只精确到秒，
  同城同对的并发任务同一秒完成会生成同一路径、后写覆盖先写。抽出
  `nodes._write_report()`，用独占创建（`open(..., "x")`），冲突时追加序号
  `report_{pair}_{seq}_{stamp}.md`，两份报告均保留且时间戳仍位于文件名末尾。
- **#209 日志守卫依赖随机采样偶发红（测试可靠性）**：全量回归实测
  `test_request_traffic_is_not_persisted_by_default` 因默认 `LOG_SAMPLE_RATE=0.01`
  约 1% 概率失败；用例内 `monkeypatch` 固定 `LOG_SAMPLE_RATE=0.0`，断言变确定性。

### 测试

- `backend/tests/test_advisor_pipeline_guards.py` 追加 2 项守卫（真实 `Step` 假完成
  误判、同秒报告文件不覆盖）；`test_logging_system.py` 固定采样率。
- 全量 pytest 1114 passed / 0 skipped / 0 failed。

## [2.13.58] - 2026-12-22

> 第 98 轮：对尚未整表走查的「城市择居 · 图编排、调度与质量评分」
> （`services/advisor/graph/nodes.py`、`edges.py`、`builder.py`、`state.py`、
> `agents/scorer.py`、`dispatcher.py`、`agents/reporter.py` 的统计判据与 `config.py`）按 §8 走查，
> 闭环 #204/#205/#206，登记 #207/#208。

### 修复

- **#204 无岗位城市丢失已采成本（B3/F1/F2）**：`calculator_node` 在「某城无岗位」分支
  构造 `IncomeResult` 时未带 `rent`/`living`，实测郑州成本已采（rent=1600、living=1800、
  可信度成本维度 1.0）却经 `build_run_results` 变成 `None`，报告对比表/摘要显示「—」。
  改为透传 `rent=cost.rent, living=cost.living`，薪资缺失时中位可支配仍为缺失。
- **#205 身份单算时可信度与计算器口径不一致（G1/F1）**：calculator 在身份非空时即使
  `sufficient=False` 也用库内同身份全量（n=8），reporter `_confidence` 只认 `sufficient`，
  实测写 `salary_stats_used=False`/`salary_n=1`/薪资分 0.4 且 note 称「真实岗位 1 条」。
  抽出共用 `reporter.salary_stats_used()`，calculator 与 reporter 同判。
- **#206 顾问数值配置非法值导致 import 崩溃（C3/A1）**：`MAX_RETRY=abc`/`SCORE_THRESHOLD=nan`
  时 `graph.nodes`/`graph.edges` import 直接 `ValueError`。新增 `config.env_int`/`env_float`
  （非法或 nan/inf 告警回落默认值），替换顾问模块 import 期 `int/float(get_env())`
  （`graph/nodes`、`graph/edges`、`task_manager`、`job_researcher`、`tools/crawl`、
  `tools/jobdb`、`tools/search`）。

### 登记未闭环

- **#207 `dispatcher.sanitize_plan` 对真实 `Step` 误判假完成（B3/G1）**：`_has_res` 只认旧状态的
  `role`，真实 `Step` 用 `target` 且无 `role`，实测 `done` 步骤被重置为 `pending`；
  该模块尚未接入主链路，登记待后续。
- **#208 报告落盘文件名同秒冲突（C2/F2）**：`reporter_node` 文件名只到秒，同城同对并发任务
  同秒完成会生成同一路径、后写覆盖先写；登记待后续。

### 测试

- 新增 `backend/tests/test_advisor_pipeline_guards.py` 4 项守卫（无岗位城市成本保留、
  身份单算全量统计判据同源、数值配置容错、graph.edges 坏 env 子进程 import）；
  全量 pytest 1112 passed / 0 skipped / 0 failed。

## [2.13.57] - 2026-12-22

> 第 97 轮：对尚未整表走查的「城市择居 · 意图分流与税前反解」
> （`services/advisor/agents/router.py`、`identity.py`、`decision.py`、
> `requirement.py`、`api/routes/advisor.py` 测算入口）按 §8 走查，闭环 #201/#202/#203。

### 修复

- **#201 Router 对 LLM 字段类型无防护（B3/C3）**：LLM 返回 `job: ["后端开发"]` 时
  `_clean` 调 `re.sub` 抛 `TypeError: expected string or bytes-like object`，`reply: 123`
  时 `.strip()` 抛 `AttributeError`，整轮研究中断。新增 `_as_text`，非字符串字段按空串处理，
  研究字段为空时走规则兜底。
- **#202 三城问题在规则兜底路径漏判（AC-02/G1）**：`去杭州还是郑州还是南京` 在没有 LLM 时
  被规则兜底当闲聊返回问候（多城检查排在兜底返回之后）；`去杭州、郑州还是南京` 被判为研究，
  只比较杭州/南京并静默丢掉郑州。新增 `_is_multi_city` 前移到 LLM/规则之前，覆盖重复「还是」
  与左右并列枚举；城市 token 排除「去/到/在/回」，不误伤「老家在郑州，去杭州还是南京」。
- **#203 测算入参 inf 触发 500（C3/B3）**：`EstimateRequest(rent=1e400)` 解析为 `inf` 并通过
  `ge=0`，`required_gross` 在 `int(round(inf))` 抛 `OverflowError`。schema 增加有限数校验
  （422），纯函数侧对非有限输入按 0 计并写入 warning。

### 测试

- 新增 `backend/tests/test_advisor_router_guards.py` 5 项守卫（字段形状、三城三写法/两城放行、
  有限数校验与纯函数兜底）；全量 pytest 1108 passed / 0 skipped / 0 failed。

## [2.13.56] - 2026-12-22

> 第 96 轮：对尚未整表走查的「城市择居 · 多源搜索与本地岗位库工具层」
> （`services/advisor/tools/search.py`、`tools/jobdb.py`）按 §8 走查，闭环 #198/#199/#200。

### 修复

- **#198 搜索并发度 env 非法直接抛错（C3/A1）**：`multi_search` 并发分支用
  `int(get_env("SEARCH_QUERY_WORKERS", "3"))`，写成 `abc`/`3.5`/带注释值时抛 `ValueError`
  打断整轮研究。新增 `_query_workers()` 解析失败告警并回落 3。
- **#199 jobdb 首次连接并发重复建连（C2）**：两城并行时两个线程同时看到 `_conn is None`
  会各自 `pymysql.connect`，后写入覆盖全局、另一条连接泄漏。新增 `_connect_lock` 串行化
  首次连接与 ping 重建，`_drop` 清全局引用也在锁内。
- **#200 空城市名匹配全国岗位（B4/C3）**：`query_jobs`/`stats_jobs` 归一后 city 为空时
  `city LIKE '%%'` 等价于不过滤，会把全国岗位当成本城样本。归一后为空直接返回空结果且不查库。

### 测试

- 新增 `backend/tests/test_advisor_tool_guards.py` 3 项守卫（并发度回落、并发连接串行、空城市不查库）；
  全量 pytest 1103 passed / 0 skipped / 0 failed。

## [2.13.55] - 2026-12-22

> 第 95 轮：对尚未整表走查的「城市择居 · 计算与引用可信度」
> （`services/advisor/calc.py`、`provenance.py`、`gates.py`、`confidence.py`、
> `delivery.py`）按 §8 走查，闭环 #195/#196/#197。

### 修复

- **#195 数值回验裸子串误命中（F3/G1）**：`value_in_source` / `pair_in_source` 用裸
  `v in t` 比对，`8000` 会在 `18000` 里命中、`8k` 会在 `18k` 里命中，
  `pair_in_source(7000, 8000, "薪资 17000-18000")` 直接判命中，错误抬高到 L3/L4 进入
  引用与计算。抽出 `_variant_hit` 按数字边界匹配（前后不是数字、小数/千分位或万/k/千/百单位），
  合法变体写法保持命中。
- **#196 白名单公司反查分支必崩（B3/D3）**：`Whitelist.resolve(url, company)` 在公司名
  命中摘要时调用不存在的 `_first_url_with` 抛 `AttributeError`，且 `_snippets` 根本没保存
  URL。摘要记录改存 `(url, title, text)`，命中后返回记录里的白名单 URL 并标注
  `unbound:url_rebound_by_company`，未命中返回 `unbound:company_core_not_found`。
- **#197 可信度缺失维度按忽略处理（F1/G2）**：`confidence.evaluate({"salary": 1.0})`
  因 `total_w` 只累加已传入维度而返回 `level=strong`、总分 1.00，与「缺失维度按 0 计」相反。
  改为先按 `CONFIDENCE_WEIGHTS` 给缺失维度补 0 再归一，缺失项参与短板封顶；三维齐全时口径不变。

### 测试

- 新增 `backend/tests/test_advisor_trust_guards.py` 3 项守卫（数值边界、公司反查、缺失维度），
  全量 pytest 1100 passed / 0 skipped / 0 failed。

## [2.13.54] - 2026-12-22

> 第 94 轮：收口第 93 轮登记的 #192（合并备份写盘时序），并对尚未整表走查的
> 「城市择居后台任务与报告存储」（`services/advisor/task_manager.py`、
> `services/advisor/report_store.py`）按 §8 走查，闭环 #193/#194。

### 修复

- **#192 合并备份写入晚于提交（C2/B3）**：`apply_merge_plans` 先 `db.commit()` 再写 JSON
  备份，`backup_path` 不可写时抛 `FileNotFoundError` 但岗位已删且无备份可恢复。改为写入
  备份成功后才提交，任务包在 `try/except` 内，失败 `db.rollback()` 并抛出。
- **#193 择居任务前置步骤异常泄漏用户槽位（C2）**：`task_manager._run` 的懒导入与
  `set_trace_id` 位于 `try` 之外，抛错时线程退出但不调用 `_finish`，`_user_running`
  永久占位、该用户后续研究全被 `TaskBusy` 拒绝。初始化移入 `try` 内统一收尾为 failed。
- **#194 摘要列补齐失败后永不重试（C2/B3）**：`_ensure_summary_column` 一开始就置
  `_summary_checked=True`，首次数据库抖动失败后本进程内摘要保存/展示永久关闭且无锁并发建列。
  改为加锁双检，成功后才置位，失败保留重试机会。

### 测试

- `backend/tests/test_data_alignment.py` 追加 1 项（备份写失败回滚）；
  `backend/tests/test_advisor_research_status.py` 追加 1 项（前置异常释放槽位）；
  `backend/tests/test_advisor_report_store.py` 追加 1 项（摘要列失败可重试）。

## [2.13.53] - 2026-12-22

> 第 93 轮：gap-list 仅剩 #17（暂缓）/ #53（按 D26 不改），对尚未整表走查的
> 「存量数据对齐与合并恢复」（`services/data_alignment.py`、`scripts/backfill_alignment.py`、
> `scripts/restore_merge_backup.py`）按 §8 走查，闭环 #189/#190/#191，登记 #192。

### 修复

- **#189 合并删除撞引用外键（C2）**：`apply_merge_plans` 直接 `db.delete(other)`，被合并行
  一旦有 `match_results` / `user_behaviors` 引用，外键 NO ACTION 让整次合并抛
  `IntegrityError 1451`。删前改调 `purge_job_references(db, [other.id])`，返回新增
  `references_purged` 计数。
- **#190 合并/恢复丢新增维度字段（F3/G1）**：`_absorb` 空则补未覆盖 `work_mode` / `job_family`，
  且完全漏了 `salary_months`（13 薪行并入后成 NULL、月等效被低估）；`restore_merge_backup.py`
  的恢复白名单漏 `district` / `salary_months` / `work_mode` / `job_family`，备份里有也落空。
  合并补齐字段，恢复脚本白名单与 `Job.to_dict()` 对齐。
- **#191 合并后未重建 BM25（C2）**：合并删除只清 ChromaDB 向量，独立 BM25 pickle 仍保留
  已删岗位 id（幽灵召回）。按实际删除 id 清向量后调用 `_rebuild_bm25_after_delete(db)`。

### 测试

- `backend/tests/test_data_alignment.py` 追加 4 项守卫（外键引用清理、合并字段补齐、备份恢复
  新字段、BM25 重建），并在 fixture 打桩 `_rebuild_bm25_after_delete` 防止内存库覆盖真实索引。

## [2.13.52] - 2026-12-22

> 第 92 轮：收口第 91 轮登记未实施的 #187/#188（`services/resume_analyzer_service.py`
> 建议/片段形状归一与缺失技能维度匹配率语义）。

### 修复

- **#187 建议数组与片段字段形状未归一（A1/F3）**：`_generate_jd_based_optimization` /
  `_generate_optimized_sections` 只判 `list` / `dict`，实测 `[None, "补 Python"]` 原样下发、
  片段对象/`None` 原样透出且 `degraded=False`。新增 `_clean_text` / `_coerce_suggestions` /
  `_coerce_sections`：过滤非对象项、容器/布尔字段收为空串、数值转文本、缺「优化点」补中性标题；
  片段仅保留 `skills_description` / `project_description`，两字段均无可用文本按不可解析降级。
- **#188 无必备技能时匹配率为 0.0（F1/G2）**：`_match_resume_with_jd` 用
  `max(len(required_skills), 1)` 兜底，JD 未写必备技能却返回 `0.0%`（与加分技能为空返回 `None`
  不对称，前端显示 0.0% 与「未解析出必备技能」矛盾）。空维度改为 `None`，仅一侧有要求时
  总分只按该侧权重累计（只写必备最高 70 / 只写加分最高 30），两维皆空返回不可用结果。

### 测试

- `backend/tests/test_resume_analyzer_guards.py` 追加 4 项（#187 两项、#187 片段一项、#188 一项）。

## [2.13.51] - 2026-12-22

> 第 91 轮：对尚未整表走查的「简历分析与按 JD 优化链路」
> （`api/routes/resume_analysis.py`、`services/resume_analyzer_service.py`）整表走查，
> 闭环 #184（优化子步骤失败仍标非降级）、#185（`项目经验` 不计入项目数）、
> #186（上传分析在事件循环内同步解析 PDF/Word）；另登记 #187/#188。

### 修复

- **#184 优化子步骤降级不透明（B1/F1）**：JD 解析成功后，若「优化建议」或
  「优化片段」模型调用失败，原实现只记 warning 并回退通用建议或空串，响应仍为
  `degraded=False`、`degraded_reason=None`。两个子步骤改为返回降级原因，
  任一失败即 `degraded=True` 并合并原因。
- **#185 `项目经验` 漏计数（F1/G2）**：`_analyze_experience` 只匹配
  `项目经历|项目描述`，实测标题写 `项目经验` 时 `project_count=0`（少加 10 分并
  误提示补项目）。改为匹配 `项目(?:经历|经验|描述)`。
- **#186 上传分析阻塞事件循环（D1/G1）**：`/upload-and-analyze` 在 async 路由内
  同步调用 `extract_text_from_bytes`（pypdf/docx 解析可能耗时数秒）。改为
  `await run_in_threadpool(extract_text_from_bytes, content, file_ext)`；
  守卫测试实测解析发生在工作线程而非主线程。

### 测试

- 新增 `backend/tests/test_resume_analyzer_guards.py` 4 项。

## [2.13.50] - 2026-12-22

> 第 90 轮：对尚未整表走查的「岗位字段标准化链路」（`services/salary_parser.py`、
> `services/field_normalizer.py`、`services/skill_extractor.py`、`services/crawl_service.py`、
> `services/job_service.py` 筛选项）按 §8 走查，闭环 #181（经验区间只取首数字，整条分布下移一档）、
> #182（`CI/CD` 落库被拆成 `CI;CD`）、#183（筛选项漏 `在校`，库内实习岗无法按经验筛）。

### 修复

- **#181 经验区间分桶被首数字整体下移（B1/F1）**：`salary_parser.normalize_experience`
  只取第一个数字，实测 `1-3年→1年以下`、`3-5年→1-3年`、`5-10年→3-5年`、
  `10年以上→5-10年`，真实库中 `10年以上` 为 0 条。改为区间取上界、`N年以上` 按门槛落桶；
  `salary_parser` 空值仍返回 `""`，非空统一委托 `field_normalizer` 同一实现。
- **#182 `CI/CD` 被斜杠分隔规则拆成两个生词（F1/G2）**：`skill_extractor._SPLIT_RE` 含 `/`，
  实测 `normalize_skills("CI/CD;Python") == "CI;CD;Python"`。拆分前保护词表内含斜杠的规范名
  （兼容 `CI / CD` 写法），拆分后还原；`SKILL_ALIASES` 补 `ci / cd`，列表输入也能归一。
- **#183 经验筛选项漏 `在校`（D1/F2）**：`job_service.get_filter_options` 写死 6 个经验枚举，
  真实库存量 `在校` 81 条却不在下拉中（前端经验筛选取该接口）。补入 `在校` 置首，
  同步 `schemas/job.py` 描述与接口/需求/操作文档示例。

### 测试

- 新增 `backend/tests/test_normalize_guards.py` 15 项。

## [2.13.49] - 2026-12-21

> 第 89 轮：对尚未整表走查的「请求日志/脱敏/追踪链路」（`api/middleware/logging.py`、
> `core/redact.py`、`core/trace.py`、`core/alerting.py`、`core/log_retention.py`、
> `core/logger.py`）按 §8 走查，闭环 #178（脱敏正则 `\b` 在中文紧贴 PII 时漏命中）、
> #179（`add_log` 落库出口未统一脱敏，告警原文直接入库）、
> #180（隔夜日志归档失败后 handler 文件流未恢复，后续文件日志全部丢失）。

### 修复

- **#178 中文紧贴 PII 时脱敏正则漏命中（F1/G2）**：`core/redact.py` 的 `_PATTERNS`
  全部用 `\b` 词边界，而 Python 正则中中文属于 `\w`，实测
  `手机号13800138000请查收`、`邮箱zhangsan@example.com已注册`、
  `身份证11010519491231002X丢失`、`用户token=...结束` 均原样返回未脱敏。
  手机号/身份证改用 ASCII 字母数字前后断言，邮箱局部部分仅认 ASCII 字符，
  Bearer/token 补 `token=...` / `token: ...` 写法。
- **#179 日志落库前未在唯一出口统一脱敏（F2/G2）**：`AlertHandler._persist`
  把原始 ERROR 文本（实测 `绑定手机13800138000失败`）直接写入
  `log_entries.message` 与 `error_detail`；`log_service.add_log` 本身也未脱敏，
  依赖各调用方自行处理。改为 `add_log` 统一对 `message` / `error_detail` 过
  `redact_text(max_len=1000)`、`request_params` 过 `redact_dict` 后再序列化，
  文件日志同步使用脱敏后的 message；告警聚合与所有路由审计共同受保护。
- **#180 隔夜归档失败后文件日志静默丢失（F3/G2）**：`core/logger._archive_overnight_log`
  先 `handler.stream.close(); handler.stream = None`，`os.rename` 失败时直接
  return；实测 `PermissionError` 后 `handler.stream` 为 `None`，之后所有文件
  日志 `emit` 报错并丢失。改为失败分支重新以追加模式打开 `app.log`，打开也失败时
  向 stderr 输出原因。

### 测试

- 新增 `tests/test_logging_chain_guards.py` 5 项（中文相邻 PII 脱敏、
  `add_log` 三类字段落库脱敏、告警落库脱敏、归档失败重开流、归档成功对照）。

## [2.13.48] - 2026-12-21

> 第 88 轮：对尚未整表走查的「用户认证与账号管理链路」（`services/auth_service.py`、
> `api/routes/auth.py`、`schemas/user.py`、`core/security.py`、`core/deps.py`）按 §8 走查，
> 闭环 #175（单删用户批量删会话不触发 ORM 级联，有消息时外键 1451 / 无外键留孤儿）、
> #176（注销不清理择居研究报告与后台任务）、#177（用户名未 trim，纯空白账号可注册）。

### 修复

- **#175 注销用户有消息时删除失败/留下孤儿消息（F3/G2）**：`delete_user` 用
  `db.query(Conversation).delete()` 批量删除会话，注释误以为会触发 ORM 的
  `delete-orphan` 级联；实测开启外键（MySQL NO ACTION）时因 `messages.conversation_id`
  引用抛 `FOREIGN KEY constraint failed`（MySQL 1451），关闭外键时留下孤儿消息，
  带 `image_id` 的消息还会挡住上传文件记录删除。改为先按会话 id 批量删 `Message`，
  再删 `Conversation`，与 `_purge_users` 的清理顺序一致。
- **#176 注销用户残留城市择居报告与后台任务（F2/G2）**：`delete_user` 与
  `_purge_users` 都未清理 `research_reports` / `research_tasks`（两表无 `user_id`
  外键，漏清不报错只会静默残留用户问题与报告正文）。两处注销路径均补上清理，
  单删返回值新增 `research_reports_deleted` / `research_tasks_deleted`，审计日志同步记录。
- **#177 用户名未去空白导致空白账号可注册（A2/G1）**：`RegisterRequest.username`
  未 trim；实测 `username="  "` 通过校验入库，而前端登录会 trim 用户名，导致该账号
  在界面既搜不到也登不进。注册与登录 schema 均增加 trim 校验器（trim 后仍需 2-50 位），
  与前端提交口径一致。

### 测试

- 新增 `tests/test_auth_service_guards.py` 3 项（带消息与图片引用的注销、单删/批量删
  清理择居报告与任务、用户名空白归一与空白拒绝）。

## [2.13.47] - 2026-12-21

> 第 87 轮：收口 #172（Agent 收尾流式异常统一捕获 + 最终上下文 prompt 计入 usage），
> 并对「岗位查询/统计/导出链路」整表走查，闭环 #173（SQL 侧月数越界未与 Python 同口径回落 12）、
> #174（平台对比平均薪资未过滤 3000 以下脏值、未要求上下限齐全导致 avg_min > avg_max）。

### 修复

- **#172 Agent 收尾流式异常与用量（B3/F1/F3）**：`agent_chat_stream` 收尾
  `provider.chat_stream(messages, temperature=0.5, max_tokens=2048)` 包入
  `try/except ModelCallException`，失败记 error 日志并 yield `AGENT_ERROR_TEXT` 后返回；
  调用前先 `_account_usage(usage, messages, "")` 把最终完整上下文 prompt 计入
  `usage["prompt_chars"]` / `llm_calls`，与工具判定非流式调用共用同一计数口径。
- **#173 SQL 月等效未处理越界月数（F3/G1）**：`job_service._month_equiv` 只做
  `coalesce(salary_months, 12)`，与 Python 侧 `salary_stats.months_of` 的
  「<12 或 >24 回落 12」不一致；实测插入 60 薪/6 薪各一条（月基薪 12000）时，
  平台对比 SQL 均价 27500、看板分桶 60 薪落「40K+」/6 薪落「5K-10K」，
  而统计页中位数为 12000。改为 CASE 表达式将越界月数回落 12，与 Python 同公式。
- **#174 平台对比平均薪资口径不一致（F3/G2）**：`get_platform_comparison` 平均薪资
  只判 `salary_min.isnot(None)`，实测 20000-30000、1500-2500、50000-None 三条时
  `avg_salary_min=23833`、`avg_salary_max=16250` 出现下限高于上限倒挂（脏值拉低下限、
  缺上限行只进下限不进上限）；同库统计页只计 1 条得 25000。改为过滤上下限均非空
  且 `salary_min >= MIN_SALARY`。

### 测试

- `tests/test_agent_service_guards.py` 追加 2 项（收尾流式失败返回 `AGENT_ERROR_TEXT`、
  最终上下文 prompt 计入 usage）。
- `tests/test_salary_sql_caliber.py` 追加 2 项（越界月数 SQL/Python 同回落 12、
  平台均价排除脏值与缺上限行）。

## [2.13.46] - 2026-12-21

> 第 86 轮：Agent 主链路 `agent_service` 整表走查，关闭 #169（岗位类型分组未归一）、
> #170（工具异常原文回填 LLM）、#171（普通 JSON 代码块误判为工具调用）；
> 登记 #172（收尾流式阶段异常未统一捕获、prompt 未计入 usage）。

### 修复

- **#169 岗位类型分组未按规范名合并（G1/F3）**：`_tool_count_jobs`、`_tool_salary_stats`
  的 `job_type` 分组按库内原始值分组，实测 SQLite 中「全职/社招/远程」「合同工/外包」
  「空字符串」被拆成 6 组，与仪表盘（`canonical_job_type` 合并）及筛选
  （`job_type_aliases`）口径不一致。计数分支先取原始分组再按规范名合并并跳过空值；
  薪资分支取原始行的月等效后按规范名合并计算均值（仍过滤 `MIN_SALARY`）。
- **#170 工具异常原文回填给 LLM（A2）**：`_execute_tool` 捕获异常后把 `str(e)` 拼进
  `error` 返回给 LLM，实测可包含 `no such column: jobs.secret_token; SQL=SELECT ...`。
  改为只写 warning 日志，回填 `{"error": "工具执行失败，请检查参数后重试", "tool": ...}`。
- **#171 普通 JSON 代码块误判为工具调用（B3/G1）**：`_parse_tool_call` 的代码块分支
  直接 `return json.loads(...)`，实测 ```` ```json {"name": "张三"} ``` ```` 被返回为
  工具调用，随后执行未知工具并把原回答丢掉。改为仅在 `isinstance(data, dict) and
  "tool" in data` 时返回，与另外两条解析路径同口径。
- 登记未实施 **#172**：Agent 收尾流式 `provider.chat_stream` 未捕获 `ModelCallException`，
  实测冒泡到路由变成通用「AI 回复失败」而非 `AGENT_ERROR_TEXT`；该次调用 prompt
  也未计入 `usage["prompt_chars"]`。

### 测试

- 新增 `tests/test_agent_service_guards.py` 4 项守卫（#169 2 项、#170 1 项、#171 1 项）。
  全量 1055 项（1055 passed / 0 skipped）。

## [2.13.45] - 2026-12-21

> 第 85 轮：智能问答主链路 `chat_service` 整表走查，闭环 #166（RAG 检索异常
> 冒泡致整条对话 500）、#167（推荐问题历史同秒 `created_at` 乱序）、#168（请求
> 指定未开通模型未校验 `available`）。

### 修复

- **#166 RAG 检索失败未降级（B3/C1）**：`build_rag_context` 直接调用增强查询、
  `search_relevant_jobs` 与查库且无捕获，实测 `search_relevant_jobs` 抛
  `RuntimeError("BGE down")` 时异常冒泡到 `send_message` 路由体（SSE 生成前，无 try），
  整条请求返回 500。改为捕获检索链路异常、记录 warning、回滚 Session 后返回
  `("", [])`，`build_messages` 按无 RAG 继续用 `no_rag` 提示回答。
- **#167 推荐问题历史同秒乱序（G1/B3）**：`get_recommendations` 取历史用
  `Message.created_at.desc()`，而 `build_messages` 已因同秒不稳定改为按 id。
  实测 SQLite 同秒插入 user/assistant，`created_at DESC` 返回 `[user, assistant]`，
  反转后 context 中 assistant 排在 user 前面。改为 `Message.id.desc()`。
- **#168 未开通模型由请求强行指定（C3/G2）**：`_resolve_model` 的请求模型分支只按
  名称匹配就返回，实测 `pick_effective_model(conv, "Qwen2.5-VL-32B-Instruct", None)`
  返回该 `available=False` 模型（必然 401），而会话模型分支已检查 `available`。
  请求模型分支同样检查 `available`，不可用则回落会话模型/默认模型。

### 测试

- 新增 `tests/test_chat_service_guards.py` 6 项守卫（#166 2 项、#167 2 项、#168 2 项）。
  全量 1051 项（1051 passed / 0 skipped）。

## [2.13.44] - 2026-12-21

> 第 84 轮：LLM Provider 与 RAG 向量化链路整表走查，闭环 #163（Embedding 响应
> 条数/结构不校验导致静默错位）、#164（同步流式 `delta: null` / 非流式 `message: null`
> 打断整条流）、#165（RAG 状态接口异常原文泄露本机路径）。

### 修复

- **#163 Embedding 响应校验（B3/C2）**：`rag_service.embed_texts` 直接按 index 排序取
  `data` 里每项的 `embedding`，服务端少返回/多返回、缺 `embedding`、NaN/bool 值、
  重复或越界 index 时静默接受或深处抛 `AttributeError`/`KeyError`；调用方按位置
  把 id/文档/向量写入 Chroma，错位后检索会命中错误岗位。新增 `_parse_embedding_rows`
  校验 `data` 为列表、条数与输入一致、index 唯一且在范围内、embedding 非空有限数字，
  不合法抛可读 `RuntimeError`；缺 index 时保持原顺序。
- **#164 推理期空值健壮性（B3/F1）**：MiMo / Qwen 同步 `chat_stream` 用
  `choices[0].get("delta", {})`，服务端返回 `delta: null` 时得到 None，触发
  `NoneType.get` 被外层包成 `ModelCallException` 中断整条流（异步路径与 DeepSeek
  已写 `or {}`）；非流式 `message: null` 在 MiMo / Qwen / DeepSeek 同样抛错。
  统一改为 `or []` / `or {}` + dict 判断：流式跳过空/畸形 chunk，非流式返回空串。
- **#165 RAG 状态接口异常信息泄露（A2/F3）**：`GET /api/chat/rag/stats` 只需登录，
  `get_chroma_stats` 失败时把 `str(e)` 原样放进 `message`，会带出持久化目录等
  本机路径。改为固定文案「向量库状态获取失败，请查看服务端日志」，原始异常只写
  warning 日志；`status/count/reranker_enabled` 结构不变。

### 测试

- 新增 `tests/test_rag_embedding_guards.py` 17 项、`tests/test_llm_sync_stream.py`
  追加 10 项，共 27 项守卫（#163/#164/#165）。
  全量 1045 项（1044 passed / 1 skipped）。

## [2.13.43] - 2026-12-21

> 第 83 轮：RAG 检索基础设施整表走查，闭环 #160（BM25 索引写入非原子会毁掉旧索引）、
> #161（各检索层非正 `top_k` 按负切片返回近全量）、#162（精排畸形 `results` 抛异常导致不降级）。

### 修复

- **#160 BM25 索引保存非原子（C2）**：`save_index` 直接 `open(path, "wb")` 先截断旧文件，
  写入中途磁盘满/异常后留下半截 pickle，下次加载失败、稀疏召回静默归零。改为写同目录
  临时文件 + `flush/fsync` + `os.replace`，失败清理临时文件并保留原有索引。
- **#161 非正 `top_k` 负切片（C3/B4）**：`BM25Retriever.search`、`hybrid_search`、
  `rag_service._apply_rerank`、`search_relevant_jobs`、`search_relevant_jobs_dense` 对
  `top_k <= 0` 未拦截，`[:top_k]` 返回「除最后 N 条外全部」。各入口统一返回空。
- **#162 精排畸形响应未降级（B3/C1）**：`rerank_documents` 仅把 HTTP 调用包进 try，
  之后直接 `row.get`；返回非 dict 项/重复或越界 index/非数字或 NaN 分数会抛异常打断
  整个检索。新增结构与数值校验，不合法一律返回 None 由调用方降级到召回顺序。

### 测试

- 新增 `tests/test_rag_retrieval_guards.py` 3 项守卫（#160/#161/#162）。
  全量 1018 项（1017 passed / 1 skipped）。

## [2.13.42] - 2026-12-21

> 第 82 轮：Agent 工具调用链路整表走查，闭环 #157（薪资统计未按月等效且未过滤薪资下限）、
> #158（搜索工具 `limit` 无下限，负数在 SQLite 变不限量）、#159（城市分组未归一合并且输出「全国」）。

### 修复

- **#157 Agent 薪资统计口径不一致（F3/G1）**：`_tool_salary_stats` 直接用月基薪
  `avg(salary_min/max)`，13/24 薪岗位被低估，还混入小于 `MIN_SALARY` 的异常值。
  改为与主站/顾问一致的 `_month_equiv` 月等效并过滤 `salary_min >= MIN_SALARY`，
  城市与岗位类型两个分支统一。
- **#158 Agent 搜索工具 `limit` 无下限（C3/B4）**：只限制上限 30，`limit=-1` 在 SQLite
  变成不限量、返回全表；`None` / 非数字直接让工具抛错。改为限制 1..30，非法或缺省回落 10。
- **#159 Agent 城市分组未归一（F3/G2）**：`_tool_count_jobs(city)` 把 `北京` 与
  `北京·朝阳区` 拆成两组并输出 `全国`；`_tool_salary_stats(city)` 也按原始城市分别聚合。
  改为先 `normalize_city` + `is_city_value` 合并/过滤，再进行计数或加权平均。

### 测试

- 新增 `tests/test_agent_tools.py` 4 项守卫（#157/#158/#159）。
  全量 1015 项（1014 passed / 1 skipped）。

## [2.13.41] - 2026-12-21

> 第 81 轮：文件上传链路整表走查，闭环 #154（落库失败留孤儿文件）、
> #155（超长文件名/MIME 超列宽）、#156（伪造 `image/*` MIME 把合法附件误判成图片拒收）。

### 修复

- **#154 上传落库失败遗留磁盘孤儿文件（C2）**：`save_uploaded_file` 写盘后直接
  `db.commit()`，数据库异常时既未回滚也不删除刚写入的文件。现在提交失败时回滚事务并
  删除已写文件，清理失败记 warning，避免个人文件无主残留。
- **#155 超长文件名 / MIME 超出列宽（B4/C3）**：`original_name`（VARCHAR 255）与
  `mime_type`（VARCHAR 100）原样入库，MySQL 严格模式下超长会插入失败返回 500 并留下
  孤儿文件。改为按模型列宽截断（文件名尽量保留扩展名，MIME 截断到列宽）。
- **#156 附件扩展名被 `image/*` MIME 改判（C3/G2）**：`_detect_type` 先用 MIME 判断，
  客户端给合法 `.pdf` 带 `Content-Type: image/png` 就会被判为图片并 400「不支持的图片
  格式：pdf」。改为图片/附件两套扩展名白名单优先，仅未知后缀时由 MIME 兜底。

### 测试

- `tests/test_upload_whitelist.py` 新增 3 项守卫（#154/#155/#156）。
  全量 1011 项（1010 passed / 1 skipped）。

## [2.13.40] - 2026-12-21

> 第 80 轮：简历上传链路闭环 #151，日志查询与调试面板筛选口径闭环 #152、#153。

### 修复

- **#151 简历内容问题被统一吞成 500（A3/F1）**：`parse_resume` 对「内容过少或无法提取文本」
  抛出 `ResumeContentError`，`upload_resume` 内层单独捕获并返回 400 与可读原因、把
  `resume.status="failed"` 与 `parse_error` 落库；外层补 `except HTTPException: raise`，
  防止内层已构造的 400/500 被外层 `except Exception` 改写成通用「简历上传失败」。
  未知异常仍返回 500 通用文案，不泄露内部细节。
- **#152 日志日期筛选非法值静默忽略（C3/A1）**：`query_logs` 以前解析 `start_date` /
  `end_date` 失败只记 debug 后忽略，`/api/logs?start_date=2026-13-99` 返回 200 与全量日志；
  结束日期只取到 `23:59:59.000000` 会漏掉当天末秒记录，也未校验区间倒置。现在非法格式与
  倒置区间统一抛 `BadRequestException`（400 可读文案），结束日期取到当天最后一微秒。
- **#153 调试面板操作类型筛选与真实口径漂移（G2/F1）**：`Debug.vue` 的操作类型下拉含
  永不存在的 `crawl`，又缺少 `register` / `user_role` / `user_reset_password` / `user_delete` /
  `delete_conv` / `upload_image` / `crawl_start` / `crawl_cancel` / `job_list` / `log_query`，
  用户管理高风险审计无法按类型筛出。下拉改为与后端实际落库类型一致；`OP_TYPE_MAP` 补
  `"log": {"log_query"}`，避免日志查询审计行的 module 落成 `other`。

### 测试

- 新增 `tests/test_resume_upload_errors.py` 3 项（#151）；
  `tests/test_logging_system.py` 新增 2 项（#152）；
  `tests/test_debug_page.py` 新增 1 项（#153）。
  全量 1008 项（1007 passed / 1 skipped）。

## [2.13.39] - 2026-12-21

> 第 79 轮：简历上传与匹配链路整表走查，闭环 #148（LLM 错误 JSON 被误标为正常解析）、
> #149（匹配检索异常未降级且丢失 RAG 顺序）、#150（匹配接口 `top_k` 无上下界）；登记 #151。

### 修复

- **#148 LLM 返回错误负载被误标为解析成功（A3/F1）**：`parse_resume_with_llm` 在无 JSON /
  JSON 解析失败时返回 `{"error": ...}`，`parse_resume` 未识别该负载，仍置 `degraded=False`、
  `status="parsed"`，字段却全空；返回非 dict 时还会在后续 `.get` 抛 `AttributeError`。
  现在错误负载或非 dict 一律降级为规则解析，写 `degraded=True` / `parsed_degraded` 与原因。
- **#149 匹配检索异常直接 500（B3/C1）**：`matching_service.find_matching_jobs` 调用
  `search_relevant_jobs` 未捕获异常，向量库异常时 `POST /api/resume/{id}/match` 直接 500，
  原有「无结果降级最新岗位」路径走不到；`Job.id.in_(job_ids)` 查库也不按 RAG 顺序返回。
  现在捕获异常后降级最新岗位，并按 RAG 返回顺序映射库内岗位（同分稳定排序保持相似度序）。
- **#150 匹配接口 `top_k` 无边界（C3）**：`POST /api/resume/{resume_id}/match` 的 `top_k`
  为裸 `int`，非正数会落到负 LIMIT / 空候选，过大值会放大检索与打分成本。现路由加
  `Query(10, ge=1, le=50)`，`find_matching_jobs` 对 `top_k <= 0` 返回空。

### 测试

- `tests/test_resume_degraded.py` 新增 2 项（#148）；
  `tests/test_resume_match_guards.py` 新增 3 项（#149/#150）。
  全量 1002 项（1001 passed / 1 skipped）。

## [2.13.38] - 2026-12-21

> 第 78 轮：收口 #145（推荐接口输入校验），岗位服务链路整表走查闭环
> #146（单条/批量服务删除未清引用行）、#147（按城市清理未归一且漏 `北京·…` 存量写法）。

### 修复

- **#145 推荐接口输入校验（C3）**：`BehaviorRecord.behavior_type` 收紧为
  `Literal["view", "apply", "collect", "search"]`，非法值 422 不再入库并假报成功；
  `UserProfileUpdate.recommendation_frequency` 限制为 `daily/weekly/manual`；
  `/api/recommendation/daily` 与 `/api/recommendation/similar/{job_id}` 的 `top_k`
  加 `Query(ge=1, le=50)`；`get_content_based_recommendations` 对 `top_k <= 0` 返回空。
- **#146 单条删除与 `delete_jobs_batch` 未清引用行（B3/A3）**：`match_results.job_id` 与
  `user_behaviors.job_id` 外键为 NO ACTION，`DELETE /api/jobs/{job_id}` 走 `delete_job()`
  直接删行，带匹配结果或用户行为的岗位会抛 IntegrityError（MySQL 1451 → 500）；
  `delete_jobs_batch()` 同样漏清。现两条路径都在删岗位前调用 `purge_job_references()`。
- **#147 按城市批量清理与岗位筛选口径不一致（G1/D2）**：`build_delete_query` 对 `city`
  用精确等值，而筛选 `query_jobs` 会归一城市名并覆盖 `北京·朝阳区` 存量写法，
  导致清理预览/执行漏掉分隔符后缀行、输入「北京市」也查不到。现抽取 `_city_clause()`
  供筛选与清理共用。

### 测试

- 新增 `tests/test_recommendation_input_validation.py` 4 项（#145）；
  `tests/test_delete_references.py` 新增 2 项（#146）；
  `tests/test_job_batch_delete.py` 新增 1 项（#147）。
  全量 997 项（996 passed / 1 skipped）。

## [2.13.37] - 2026-12-21

> 第 77 轮：个性化推荐服务端链路整表走查闭环 #142（技能子串误命中且打分/理由双口径）、
> #143（显式偏好被行为推断覆盖）、#144（相似岗位 RAG 顺序丢失与异常未降级）；登记 #145。

### 修复

- **#142 推荐技能匹配子串误命中（F1/G1）**：`recommendation_service.get_content_based_recommendations`
  把岗位技能拼成空格字符串做 `in` 判断、推荐理由又直接对原始 `job.skills` 做子串比较，
  偏好技能 `Go` 会命中只有 `Django` 的岗位并加 5 分，`Java` 命中 `JavaScript`。
  现新增 `_matched_skills()`：按 `split_skills` 拆分后做整词、不区分大小写的交集，
  打分与推荐理由共用同一口径。
- **#143 显式偏好被行为推断覆盖（D3/G1）**：有浏览记录时 `analyze_user_preferences`
  返回行为推断出的城市/技能/类型，`get_content_based_recommendations` 直接使用它，
  用户手工设置的偏好城市只留在画像里不被推荐过滤采用，出现画像卡片写北京、
  偏好分析与每日推荐按杭州过滤的矛盾。现在在分析前捕获画像显式偏好，
  按维度优先使用显式值，行为推断只填补未设置的维度。
- **#144 相似岗位保序与降级（B3/C1）**：`get_similar_job_recommendations` 直接用
  `Job.id.in_(similar_ids)` 查库，返回按主键排序而非 RAG 相似度顺序；检索抛异常时
  未捕获直接冒泡 500，已有同城/同公司降级路径只处理空结果走不到；向量库残留的失效 id
  会占掉名额。现捕获检索异常并记录 warning 后走降级，按 RAG 返回顺序映射库内岗位，
  不足 `top_k` 时用同城/同公司补齐（仅在当前岗位有城市或公司时过滤，避免 `== None` 匹配全表）。

### 测试

- 新增 `tests/test_recommendation_service.py` 7 项守卫（#142 2 项、#143 2 项、#144 3 项）。
  全量 990 项（989 passed / 1 skipped）。

## [2.13.36] - 2026-12-21

> 第 76 轮：简历分析与按 JD 优化链路走查闭环 #139（离页不中止长请求）、
> #140（JD 技能字段形状异常时逐字符展示或整次失败）、#141（JD 无技能字段时降级原因为空）。

### 修复

- **#139 简历优化页离页不中止在途请求（C1/A1）**：`ResumeOptimizer.vue` 只有 tab 切换与
  「停止等待」会中止 `analyzeController`/`optimizeController`，页面没有 `onUnmounted`；
  模型调用通常数十秒，用户离开页面后请求继续跑，成功时 `ElMessage.success('分析完成')` /
  `'优化建议生成完成'` 会弹到已切到的其他页面。现新增 `onUnmounted` 调 `cancelAnalyze()` 与
  `cancelOptimize()` 中止在途请求。
- **#140 JD 技能字段未归一（A1/F3）**：`resume_analyzer_service._analyze_jd_requirements`
  只校验 JSON 是 dict，直接把 `required_skills`/`preferred_skills` 交给匹配逻辑。模型若返回
  `"Python, Go"` 字符串，前端会逐字符渲染成标签且匹配率按字符算；返回 `[{"name": "Python"}]`
  或 `null` 会在 `re.escape` 抛 TypeError，整次优化直接返回「简历优化失败」。现新增
  `_coerce_skill_list()` 归一字符串（按中英文分隔符拆分）、对象数组（取 name/skill）、过滤
  非字符串项并去重。
- **#141 JD 无技能字段时降级原因为空（A3/F1）**：模型返回合法 JSON 但缺少技能字段时，
  `optimize_resume_for_job` 得到 `degraded=True` 但 `degraded_reason=None`，前端回退显示
  「模型服务不可用，仅给出规则层面的结论」，把「没提取到技能」误报成模型故障。现
  `_analyze_jd_requirements` 在归一后无可用技能时显式置 `degraded=True` 并写入
  「模型未从岗位描述中提取到技能要求」。

### 测试

- `tests/test_resume_optimizer_page.py` 新增 1 项（#139），`tests/test_resume_analyzer.py`
  新增 2 项（#140/#141）。全量 983 项（982 passed / 1 skipped）。

## [2.13.35] - 2026-12-21

> 第 75 轮：岗位浏览页走查闭环 #136（回到无参 /jobs 后旧筛选与高亮残留）、
> 个性化推荐页 #137（画像加载失败仍显示 0 值）、筛选选项共享层 #138（强制刷新被在途请求吞掉）。

### 修复

- **#136 URL 条件回退不清空筛选与高亮（C1/C2）**：`JobList.vue::readQuery` 只把非空 query 值写入
  `filters`，URL 中已不存在的条件从不清空；从 `/jobs?city=杭州` 点侧栏回 `/jobs`（或浏览器前进
  后退到无参地址）时，地址栏已无筛选而列表、chip 仍按旧条件过滤，刷新后才恢复；无 `highlight`
  时也保留旧高亮横幅。现对每个 `QUERY_KEYS` 计算 `next`（缺省为空串）并比较写入，`highlight`
  缺省时自增高亮序号并清空 `highlightId`/`highlightJob`。
- **#137 画像加载失败仍展示 0 值（A3/F1）**：`Recommendation.vue` 画像卡片在 `profileError` 提示条
  下方仍无条件渲染统计与偏好，首次加载失败时显示 0 次浏览 / 投递 / 暂无设置，像是「没有数据」。
  现用 `<template v-if="!profileError">` 包裹画像主体，失败时由错误条与「重试」接管展示。
- **#138 强制刷新被在途请求吞掉（C1/A1）**：`useJobOptions.js::load(force)` 先判 `if (inflight) return inflight`，
  采集完成后 `options.refresh()` 会复用在操作前发出的旧请求；旧候选被写入后还盖上新的
  `updatedAt`，60 秒内不再重拉，新岗位名/城市看不到。现普通调用仍共享在途请求，`force` 强制
  发新请求；新增 `requestSeq`，成功/失败/finally 均丢弃过期响应与复位。

### 测试

- `tests/test_job_list_page.py` 新增 2 项（#136/#138），`tests/test_frontend_contracts.py` 新增 1 项（#137）。
  全量 980 项（979 passed / 1 skipped）。

## [2.13.34] - 2026-12-21

> 第 74 轮：智能问答页走查闭环 #133（发送上传期间切会话串台 / 旧流清掉新流控制器 / 离页不中止 SSE）、
> #134（模型切换响应写错会话 / 失败不回滚）、#135（向量库同步失败覆盖检测错误并重复提示）。

### 修复

- **#133 发送与会话切换竞态（C1/A1）**：`Chat.vue::sendMessage` 在 `await uploadPendingImage()` 后才读
  `currentConvId.value`，上传期间切换/删除会话会把旧草稿推入新会话甚至请求 `/conversations/null/messages`；
  `uploadPendingImage` 写 `pendingImage.value.id` 在期间被置空时抛 TypeError；`finally` 无条件
  `abortController = null` 会清掉新流的控制器；页面缺少 `onUnmounted` 导致离页后 SSE 继续读流。
  现入口捕获 `convId`/`pending`，上传后校验会话未变，上传只写本地对象；控制器局部化并仅当
  `abortController === controller` 时清空；`onUnmounted` 中止在途流。
- **#134 模型切换串台与失败不回滚（A3/G1）**：`Chat.vue::onModelChange` 返回后按 `currentConvId.value`
  查找会话，切换会话期间会把旧会话模型名写到新会话；连续切换乱序可覆盖最后一次；失败只弹 toast
  不回滚下拉。现捕获 `convId`/`prev` 并加 `modelChangeSeq` 序号，成功写回原会话、失败且仍在原会话时
  回滚 `currentModel`。
- **#135 向量库同步失败反馈（A1/A3）**：`Chat.vue::syncRag` 失败写 `ragError` 并 `ElMessage.error`，
  覆盖检测错误、与 toast 重复，提示条按钮仍是「重试检测向量库」。现新增 `syncError` 独立提示条
  （带「重试同步向量库」），失败只写 `syncError`，不改 `ragError`、不弹 toast。

### 测试

- `tests/test_chat_page.py` 新增 3 项（#133/#134/#135）。全量 977 项（976 passed / 1 skipped）。

## [2.13.33] - 2026-12-21

> 第 73 轮：收口 #130（择居轮询在途 tick 缺代际校验）；岗位浏览页走查闭环 #131（按日期清理的预览与当前条件可能不一致）、
> 采集管理页走查闭环 #132（离页后在途轮询仍写状态并把「采集完成」提示弹到别的页面）。

### 修复

- **#130 轮询在途 tick 缺代际校验（C1/A1）**：`CityResearch.vue::startStatusPolling` 的 `tick` 在 `await fetchStatus()`
  后只判 `disposed`；`stopStatusPolling()` 清不掉已发出的请求，旧 tick 返回后仍可能 `applyProgress(cur)` 并重设
  `statusTimer`（旧轮询复活），或在终态分支把新一轮任务的 `running` 误置 false 并载入报告。现新增 `statusPollSeq`
  代际号（`stopStatusPolling` 自增），`tick` 在 `fetchStatus()` 前后均校验 `disposed || seq !== statusPollSeq`。
- **#131 清理预览与当前条件不一致（A1/C1）**：`JobList.vue::previewCleanup` 无序号，预览在途时修改条件只清空
  `preview`，旧响应晚到仍写回旧条数与 `condition`，而 `confirmCleanup` 按当前表单 `buildCleanupPayload()` 删除，
  确认框文案与实际范围不一致。现新增 `cleanupPreviewSeq`：`resetPreview()`/`openCleanup()` 自增并复位 `loading`，
  成功/失败按序号校验，`finally` 按序号复位加载态。
- **#132 离页后在途轮询仍写状态与弹提示（C1/A1）**：`CrawlManager.vue` 的 `onUnmounted` 只清 `refreshTimer`，
  在途 `loadTasks` 返回后仍写 `tasks`/`tasksError` 并调用 `detectTaskFinished()`，任务完成时在别的页面弹
  「采集完成，筛选候选已同步」。现新增 `disposed` 卸载闸（挂载复位、卸载置位），`loadTasks` 成功与失败分支
  在写状态前 `if (disposed) return`。

### 测试

- `tests/test_city_research_page.py` 新增 1 项（#130）、`tests/test_job_list_page.py` 新增 1 项（#131）、
  `tests/test_crawl_manager_page.py` 新增 1 项（#132）。全量 974 项（973 passed / 1 skipped）。

## [2.13.32] - 2026-12-21

> 第 72 轮：收口 #127（页头日期跨零点不更新）、#128（`/resume-optimizer` 路由位于 404 兜底之后）；
> 城市择居页二次走查发现并闭环 #129（历史报告载入旧响应覆盖与静默失败仍弹错）；
> 登记 #130（择居轮询在途 tick 缺代际校验）。

### 修复

- **#127 页头日期跨零点不更新（F3/C2）**：`App.vue` 的 `today` 是 `computed(() => new Date().toLocaleDateString(...))`，
  没有任何响应式依赖，`computed` 首次求值后永久缓存，页面停留过零点仍显示昨天。现新增 `now = ref(new Date())`
  与 30 秒定时刷新（`onUnmounted` 清理），`today` 改为读取 `now.value`。
- **#128 `/resume-optimizer` 路由顺序违反约定（G2/D1）**：`router/index.js` 中该路由定义在 `/:pathMatch(.*)*`
  兜底之后，违反 AGENTS §4.7「新增路由必须放在兜底之前」。现移至兜底路由之前。
- **#129 历史报告载入竞态与静默失败仍弹错（A1/B3/F1）**：`CityResearch.vue::loadReport(id, silent)` 无序号，
  历史表快速连点两行时先点的旧报告响应晚到会 `reset()` 并覆盖后点报告；且 `silent = true` 只跳过成功 toast，
  失败仍 `ElMessage.error`，与 `loadLatestReport`「静默」注释矛盾。现加 `reportSeq` 序号：成功分支在 `reset()`
  前校验 `seq !== reportSeq || disposed` 即丢弃，catch 丢弃过期请求并仅在非静默时弹错。

### 测试

- `tests/test_frontend_contracts.py` 新增 2 项（#127/#128）、`tests/test_city_research_page.py`
  新增 1 项（#129）。全量 971 项（970 passed / 1 skipped）。

## [2.13.31] - 2026-12-20

> 第 71 轮：简历匹配页二次走查闭环 #124（必要刷新被防重入吞掉且旧响应可覆盖新列表）、
> #125（确认框关闭被误报为删除失败）；简历优化页二次走查闭环 #126（点当前 tab 也会中止在途分析）；
> 登记 #127（页头日期跨零点不更新）、#128（`/resume-optimizer` 路由位于兜底路由之后）。

### 修复

- **#124 简历匹配列表刷新被防重入吞掉（C1/C2）**：`ResumeMatch.vue` 的 `loadResumeList`/`loadHistory`
  开头 `if (loadingX.value) return`，在途加载期间上传成功后的 `loadResumeList()`、匹配完成后的
  `await loadHistory()`、删除后的 `Promise.all([...])` 都会被吞掉，新简历/新匹配不出现、已删记录
  留在列表，旧在途响应晚到还会覆盖新列表。现改为 `resumeListSeq`/`historySeq` 序号：允许新请求
  发出，成功/失败分支校验序号后才写列表与错误，`finally` 仅在序号最新时复位加载态。
- **#125 删除确认框关闭被当作删除失败（A3/F1）**：`deleteResume` 的 catch 只忽略 `'cancel'`，
  Element Plus MessageBox 右上角关闭/ESC 以 `'close'` reject，被误报「删除失败：请检查网络后重试」。
  现同时忽略 `'cancel'` 与 `'close'`。
- **#126 点当前 tab 中止在途分析（A1/C1）**：`ResumeOptimizer.vue` 绑定 `@tab-click="handleTabChange"`，
  而 Element Plus 的 `tab-click` 点击已激活 tab 同样触发，`handleTabChange` 会中止在途请求并清空
  结果与错误。现改为 `@tab-change="handleTabChange"`，仅在真正切换 tab 时触发。

### 测试

- `tests/test_resume_match_page.py` 新增 2 项（#124/#125）、`tests/test_resume_optimizer_page.py`
  新增 1 项（#126）。全量 968 项（967 passed / 1 skipped）。

## [2.13.30] - 2026-12-20

> 第 70 轮：收口 #121（总览「刷新数据」不重拉页头用量）、#122（调试面板同步失败标签误标且三处重复提示）；
> 二次走查统计分析页发现并闭环 #123（非薪资 loader 并发过期响应与加载态提前复位）。

### 修复

- **#121 总览刷新不重拉用量（A1/D3）**：`Dashboard.vue::loadUsage` 原先只在 `onMounted` 调用，
  「刷新数据」、重试、切主题/换色板只走 `loadAll`，聊天或采集后页头用量提示停在旧值。现将
  `loadUsage(seq)` 接入 `loadAll`（不 await，失败不打断总览）并带 `loadSeq` 序号校验，移除
  `onMounted` 单独调用。
- **#122 调试面板同步失败误标与重复提示（F1/A3）**：`Debug.vue::syncRag` 失败时改写 `ragError` 并
  `ElMessage.error`，模板又把 `ragError` 显示为「检测失败」标签，导致原检测状态被覆盖且 toast +
  行内 + 标签三处重复。现新增 `syncError` 独立错误行（带「重试同步」按钮），同步失败不再改
  `ragError`、不再弹 toast，并补 `if (syncingRag.value) return` 防重入。
- **#123 统计分析页非薪资链路并发过期响应（C1/C2）**：`Statistics.vue::loadAll` 无整页序号，
  `loadPlatformStats`/`loadSkillStats`/`loadCityStats` 请求返回与 `nextTick` 后直接写空态并挂载
  图表，切主题/换色板/刷新/重试并发时旧响应会覆盖新图；`finally` 无校验会提前复位 `loading`，
  `loadSalaryStats` 在 `nextTick` 后也缺二次校验。现新增 `loadSeq`：`loadAll` 捕获 `seq` 传给
  三个 loader 与薪资族任务，`allSettled` 后与薪资图后均校验才写错误条，`finally` 按序号复位；
  三个 loader 请求返回与 `nextTick` 后校验再写空态/挂载；薪资图渲染前再校验 `salarySeq`。

### 测试

- `tests/test_dashboard_page.py`、`tests/test_debug_page.py`、`tests/test_statistics_page.py`
  各新增/扩展守卫（#121/#122/#123）。全量 965 项（964 passed / 1 skipped）。

## [2.13.29] - 2026-12-20

> 第 69 轮：数据总览、调试面板、用户管理三页二次走查闭环 #118（总览并发加载旧响应覆盖数据与图表）、
> #119（调试面板日志/告警旧响应覆盖）、#120（用户列表旧响应覆盖与加载态提前复位）；
> 登记 #121（总览「刷新数据」不刷新页头用量）、#122（调试面板同步失败标签误标且三处重复提示）。

### 修复

- **#118 数据总览并发加载过期响应（C1/C2）**：`Dashboard.vue::loadAll` 可被 `onMounted`、刷新按钮、
  重试按钮、`watch(theme)`、`watch(palette)` 并发触发，五个 loader 直接写 `overview`/`chartEmpty`/
  图表且无序号，旧响应后到会覆盖新结果，`finally` 无校验会提前把 `loading` 置 false。现新增
  `loadSeq`：`loadAll` 捕获 `seq` 并传给五个 loader，`Promise.allSettled` 后校验才写错误/更新时间；
  各 loader 在请求返回与 `nextTick` 后均校验序号再写状态/渲染图表；`finally` 仅在序号仍最新时
  复位 `loading`。
- **#119 调试面板日志与告警并发过期响应（C1/C2）**：`Debug.vue::loadLogs` 与 `loadAlertSummary` 无
  序号，分页、查询、trace 过滤、清理后刷新可并发触发，旧响应覆盖 `logs`/`logTotal`/`alertInfo`
  并提前结束 `loadingLogs`。现新增 `logsSeq`/`alertSeq`，成功与失败分支均校验后才写状态，
  `loadingLogs` 仅在序号最新时复位。
- **#120 用户管理列表并发过期响应（C1/C2）**：`UserManage.vue::loadUsers` 无序号，在第二页改角色时
  `reload()` 把页码置回 1 与分页事件可能同时触发请求，旧响应覆盖 `users`/`total`/`loadError`
  并提前复位 `loading`。现新增 `usersSeq`，请求返回后校验才写列表/错误，`finally` 按序号复位。

### 测试

- `tests/test_dashboard_page.py`、`tests/test_debug_page.py`、`tests/test_user_manage_page.py`
  各新增 1 项（#118/#119/#120）。全量 962 项（961 passed / 1 skipped）。

## [2.13.28] - 2026-12-20

> 第 68 轮：统计分析页、采集管理页、岗位浏览页二次走查，闭环 #115（薪资筛选/重载并发过期响应）、
> #116（采集任务 5 秒轮询重叠乱序）、#117（岗位搜索旧响应覆盖新列表与加载态）。

### 修复

- **#115 统计分析页薪资并发过期响应（C1/C2）**：`salaryFamilies`、`salaryFamiliesForType` 与薪资图
  在筛选 `watch` 与 `loadAll` 间共用且无序言校验，快速切换用工身份/大类或切主题重载时，旧族清单
  与旧薪资图会覆盖新筛选下的页面（说明数字与图表对不上）。现新增 `salarySeq`，`loadAll` 取
  `salaryToken` 并传给两个薪资 loader，筛选 watcher 取 `seq`，成功/失败与 `finally` 前均校验；
  `loadSalaryFamilies`/`loadSalaryStats` 过期响应直接丢弃，重载期间筛选已变时不再发薪资图请求。
- **#116 采集管理页轮询重叠乱序（C1）**：`CrawlManager.vue::loadTasks` 的 5 秒轮询没有在途保护，
  请求慢于 5 秒时并发轮询，旧快照晚到会把任务状态写回更早值并重复触发「采集完成」提示与候选刷新。
  现新增 `tasksSeq`/`tasksInFlight`：轮询在上一次请求未返回时跳过；手动刷新可抢占序号；成功/
  失败分支按序号丢弃过期响应，`finally` 仅在序号仍最新时清在位标记。
- **#117 岗位搜索旧响应覆盖新结果（C1/C2）**：`JobList.vue::searchJobs` 无序号校验，连续改筛选/
  翻页时先发后至的响应会覆盖当前列表与 `total`、用旧结果回写 URL，且其 `finally` 会提前结束
  新搜索的 `loading`。现新增 `searchSeq`，请求返回后校验序号再写列表/错误、`syncQuery()` 仅由
  最新响应触发，`finally` 仅在序号匹配时复位加载态。

### 测试

- `tests/test_statistics_page.py`、`tests/test_crawl_manager_page.py`、`tests/test_job_list_page.py`
  各新增 1 项（#115/#116/#117）。全量 959 项（958 passed / 1 skipped）。

## [2.13.27] - 2026-12-20

> 第 67 轮：个性化推荐页二次走查闭环 #112（四处加载未 silent 导致全局 toast 与页面错误重复）、
> #113（画像未加载成功仍可编辑并保存默认值覆盖已有偏好）；岗位页闭环 #114（「查看详情」高亮岗位
> 加载非 silent 且过期响应覆盖当前横幅）。

### 修复

- **#112 推荐页加载错误重复弹窗（A3/F1/G1）**：`Recommendation.vue` 的 `loadProfile`、
  `loadRecommendations`、`loadPreferences`、`loadCollections` 四个 `api.get` 未传 `silent: true`，
  失败时全局拦截器弹「请求失败」或后端原文，同时页面错误横幅再显示带原因的文案（与 #93 同型）。
  现四处均传 `{ silent: true }`，原因只由页面错误横幅就地展示。
- **#113 推荐页画像未加载成功可覆盖偏好（C2/C3）**：画像加载失败或仍在途时点击「编辑偏好」，
  会以空默认表单打开并保存，把服务端已有的偏好城市/类型清空、把启用推荐改回 true。
  现新增 `profileLoaded`，加载失败置 false、成功置 true；`editProfile` 先校验并提示
  「画像尚未加载成功，请先重试加载后再编辑偏好」，画像卡片头部按钮同步 `:disabled`。
- **#114 岗位页高亮详情非 silent 与过期覆盖（A3/C1）**：`JobList.vue::loadHighlight` 拉取
  `/jobs/{id}` 未传 `silent` 且不校验响应序号，已删除岗位会弹 toast 而 catch 又静默忽略；
  快速切换高亮时旧响应会覆盖当前横幅标题。现传 `{ silent: true }`，新增 `highlightSeq`，
  成功/失败分支校验并在清空高亮、重置筛选时自增失效。

### 测试

- `tests/test_frontend_contracts.py` 新增 1 项（#112/#113）；`tests/test_job_list_page.py` 新增 1 项
  （#114）。全量 956 项（955 passed / 1 skipped）。

## [2.13.26] - 2026-12-20

> 第 66 轮：智能问答页二次走查，闭环 #109（快速切换会话时旧消息响应覆盖当前会话）、
> #110（删除当前会话未中止在途流式回复与消息加载）、#111（推荐问题加载非 silent 且过期响应串台）。

### 修复

- **#109 会话切换消息响应串台（C1/C2）**：`Chat.vue::selectConv` 无请求序号，快速从会话 A 切到 B 时，
  A 的慢响应回来会覆盖 B 的消息区，A 的失败会写进 B 的错误态，A 的 `finally` 会提前结束 B 的
  `messagesLoading`。现新增 `selectSeq`，每次切换自增并捕获，成功/失败分支与 `finally` 都按序号校验。
- **#110 删除当前会话未失效在途请求（C1/C2）**：`deleteConv` 删除当前会话时只清空状态，未中止
  `abortController`、未使在途消息加载失效；旧 SSE 流继续产出并把助手消息写回已删会话，旧消息响应
  也会写回空白页。现删除当前会话前 `selectSeq += 1`、复位 `messagesLoading`、中止流并复位
  `streaming`/`agentRunning`/`streamingContent`，清空 `recommendations`。
- **#111 推荐问题加载静默与过期校验（A3/G1）**：`loadRecommendations` 未传 `silent: true`，失败时
  全局拦截器弹出与页面无关的 toast（函数内 catch 又选择忽略）；且未校验会话，切换后旧响应会把
  旧推荐写到新会话下。现传 `silent: true`，捕获 `convId` 并在写入前校验 `currentConvId` 一致。

### 测试

- `tests/test_chat_page.py` 新增 3 项（#109/#110/#111）。全量 954 项（953 passed / 1 skipped）。

## [2.13.25] - 2026-12-20

> 第 65 轮：简历匹配页二次走查闭环 #106（在途匹配切换简历后串台）、#107（上传失败
> 暴露 axios 英文文案、429 丢等待窗宽）；简历优化页闭环 #108（工龄未识别显示「未识别 年」）。

### 修复

- **#106 简历匹配在途请求串台（C1/C2）**：`ResumeMatch.vue::startMatch` 发出 `/resume/:id/match`
  后若用户「更换简历」、在历史列表选另一份简历或删除当前简历，响应回来仍把上一份简历的匹配结果
  写到页面，与顶部「简历信息」不是同一份；删除当前简历时还会在删除后回填结果并刷新历史。
  现新增 `matchController` + `isCanceled()`，请求挂 `signal`，`selectResume`/`resetSelection`/
  删除当前简历前调用 `cancelMatch()` 中止并复位 `matching`，响应前校验 `target.id` 丢弃过期结果。
- **#107 简历上传失败文案（A3/F1）**：`handleUploadError` 在无 `response.data` 时把
  `error.message` 原样当原因，130 秒超时显示英文 `timeout of 130000ms exceeded`，断网显示
  `Network Error`；429 响应也未附等待窗宽。现超时给「请求超时，请稍后重试」，429 附
  「（上限 N 次 / W 秒，请稍后再试）」，其余无具体原因统一中文兜底「请检查文件格式与大小后重试」。
- **#108 简历优化工龄文案（F1/G2）**：`years_of_experience` 为空时模板拼成「未识别 年」；
  现按真值判断，有年限才带「年」，否则只显示「未识别」。

### 测试

- `tests/test_resume_match_page.py` 新增 2 项（#106/#107）；
  `tests/test_resume_optimizer_page.py` 新增 1 项（#108）。全量 951 项（950 passed / 1 skipped）。

## [2.13.24] - 2026-12-20

> 第 64 轮：收口 #103（问答 SSE 429 缺等待窗宽），并修同一发送链路的 #104
> （发送异常未复位 Agent 状态 / 英文网络错误）；走查调试面板闭环 #105
> （健康检查失败只显示英文 error、无原因与就地重试）。

### 修复

- **#103 智能问答 SSE 429 窗宽（A3/F1）**：`Chat.vue::sendMessage` 非 2xx 分支出错只取
  `errData.message`，未读 `errData.details.limit/window_seconds`；现 429 时在文案后追加
  「（上限 N 次 / W 秒，请稍后再试）」，与 `api.js`/城市择居同口径。
- **#104 智能问答发送异常状态复位（C1/B3/F1）**：`sendMessage` 的 catch 未复位
  `agentRunning`，Agent 工具调用阶段连接中断后残留，下一轮发送会先误显工具调用提示；
  `selectConv` 中止旧流同样未复位。网络异常原先直接提示 `发送失败: Failed to fetch`。
  现 catch 中复位 `agentRunning`、`TypeError` 给「请检查网络后重试」并用中文冒号；
  `selectConv` 中止分支补 `agentRunning.value = false`。
- **#105 调试面板健康检查失败可读且可重试（A3/B3/F1）**：`Debug.vue::checkHealth` 捕获后写
  `health = { status: 'error' }`，界面直接渲染英文 `ok`/`error`，未检查 `resp.ok`，失败原因丢失。
  现新增 `healthError`/`healthLabel`/`healthTagType`：正常/异常/检测中/检查失败中文展示，
  `!resp.ok` 抛「服务返回 N」，网络异常回退「请检查网络连接后重试」，失败显示原因 +「重试」按钮。

### 测试

- `tests/test_chat_page.py` 新增 2 项（#103/#104）；`tests/test_debug_page.py` 新增 1 项（#105）。
  全量 948 项（947 passed / 1 skipped）。

## [2.13.23] - 2026-12-20

> 第 63 轮：收口 #100（推荐页错误函数缺超时文案）、#101（择居摘要图不随主题/调色板重绘）；
> 走查用户管理页批量删除发现并修复 #102（改筛选条件后旧预览仍可执行）；登记 #103（问答 SSE
> 429 缺等待窗宽）。

### 修复

- **#100 个性化推荐超时文案（A3/F1）**：`Recommendation.vue::apiErrorText` 补
  `error?.code === 'ECONNABORTED'` → 「请求超时，请稍后重试」，不再落回通用网络回退。
- **#101 城市择居摘要图主题/调色板一致（F3/G1）**：`renderSummaryChart` 改走 `chartTheme()`
  （系列色 `t.colors`、`...t.tooltip`、`t.text`、`...t.axis`），改用 `initChart()`，删除只读一次
  CSS 变量的 `themeColor`；引入 `useTheme`/`useChartPalette` 并 `watch(theme/palette)` 后
  `nextTick` 重绘，与 Dashboard/Statistics 同口径。
- **#102 用户管理批量删除预览一致性（C1/E2/F2）**：预览后修改范围/关键词/角色/注册日期/
  仅空账号不会清掉旧 `batch.preview` 与已输入的 `batch.confirm='DELETE'`，点「执行删除」会按
  新 `batchPayload()` 提交，实际删除范围与屏幕摘要不符。改为 `batchVersion` + `watch` 条件变化
  即清 `preview`/`confirm` 并自增版本；`previewBatch` 请求前捕获版本、过期响应丢弃并提示
  「条件已变化，请重新预览影响」；`executeBatch` 补 `!batch.preview || !preview.deletable`
  守卫；条件控件在 `batch.loading` 时禁用。

### 登记（未实施）

- **#103** `Chat.vue::sendMessage` 裸 `fetch` 命中 `/api/chat/conversations` 40 次/分钟限流返回
  429 时只取 `message`，未读 `errData.details.limit/window_seconds`。

### 测试

- `tests/test_frontend_contracts.py` 新增 1 项（#100）；`tests/test_city_research_page.py`
  新增 1 项（#101）；`tests/test_user_manage_page.py` 新增 1 项（#102）。
  全量 945 项（944 passed / 1 skipped）。

## [2.13.22] - 2026-12-20

> 第 62 轮：城市择居页二次走查收口三项（#97 研究入口 429 状态卡死、#98 导出 HTML 文件名 UTC 日期、
> #99 裸 fetch 429 无等待窗宽与错误前缀叠加）；登记后续项 #100（推荐页错误函数缺超时专门文案）、
> #101（择居摘要图不随主题/调色板重绘）。

### 修复

- **#97 城市择居研究入口 429 状态复位（C1/B3）**：`CityResearch.vue::start` 把任意 429 都当成
  「本人已有任务在跑」，交给 `recoverRunning(true)` 后忽略返回值 —— 但全局并发上限
  （`TooManyTasks`）与限流中间件同样返回 429，此时没有可接回的任务，`running` 与计时器不复位，
  输入框与「开始研究」按钮永远停在「研究进行中…」，再点无反应且计时器空转。改为先读取服务端
  `message` / `details` 原文，`recoverRunning(true)` 返回 `false` 时复位 `running/syncing`、
  `stopElapsed()` 并显示「研究未启动：原因」。
- **#98 导出 HTML 文件名取本地日期（F3/G1）**：`exportHtml` 原本用
  `new Date().toISOString().slice(0, 10)` 取 UTC 日期，东八区 00:00–08:00 导出文件名会比本地
  早一天。新增 `localDateString()`（`getFullYear/getMonth/getDate`），与推荐页日期口径一致。
- **#99 裸 fetch 错误文案统一（A3/F1）**：`assertOk` 改为异步，429 时读取响应体
  `details.limit / window_seconds`，经 `httpErrorText(resp, action, data)` 输出
  「上限 N 次 / W 秒，请稍后再试」；10 处调用点全部 `await`；新增 `failText(e, action)` 统一
  catch 出口 —— 响应类错误直接用已翻译文案（不再出现「改名失败：改名失败：…」），网络失败
  给「请检查网络后重试」而非 `Failed to fetch`。

### 登记（未实施）

- **#100** `Recommendation.vue::apiErrorText` 缺 `ECONNABORTED` 超时专门文案。
- **#101** `CityResearch.vue::renderSummaryChart` 未接 `chartTheme()`、不监听主题与调色板切换，
  仅轴线与柱色在首次渲染时读取 CSS 变量。

### 测试

- `tests/test_city_research_page.py` 更新统一校验断言并新增 3 项（429 无任务复位、错误文案 429/
  网络/去前缀、导出文件名本地日期）；`tests/test_frontend_contracts.py` 适配异步 `assertOk`。
  全量 942 项（941 passed / 1 skipped）。

## [2.13.21] - 2026-12-20

> 第 61 轮：收口城市择居页 SSE 订阅末尾未 flush/无尾部空行末帧（#96）；
> 对「统计分析」页做二次 §8 走查，核对后未登记新缺口（候选「补 429 窗宽」被既有守卫否决）。

### 修复

- **#96 城市择居 SSE 末尾 flush 与尾帧处理（F4）**：`CityResearch.vue::subscribeTask` 原先把
  `decoder.decode(value, { stream: true })` 按 `\n\n` 切帧后，流结束未 flush 解码器残留多字节，
  也未处理 `buffer` 中最后一个没有空行分隔符的帧 —— 若 `done/error/cancelled` 终态帧缺分隔符，
  会走不到 `handleEvent`，只能等回退轮询补救。改为把帧解析抽成 `consumeFrame(frame)`，读取循环结束后
  `buffer += decoder.decode()` 再 `if (buffer.trim()) consumeFrame(buffer)`；心跳/非 JSON 帧跳过与
  解析失败告警不变。

### 核查（未改）

- 二次走查 `Statistics.vue`：5 个 loader 已 `silent: true` + `Promise.allSettled` 汇总失败、空态带
  行动入口、筛选失败就地提示（第 50 轮已收口）。曾拟以「`loadErrorText` 补 429 窗宽」登记缺口，
  核对限流规则后发现 `/api/jobs/stats/*` 等接口不在 `_PATH_RULES` 内，且 `test_statistics_page.py`
  已有守卫明确禁止在这种页面上编造等待窗宽 —— 按反查规则判定为误报，改动与临时测试已撤回。

### 测试

- `tests/test_city_research_page.py` 新增 1 项（`test_city_research_sse_flushes_tail_frame_on_stream_end`）。
  全量 939 项（938 passed / 1 skipped）。

## [2.13.20] - 2026-12-20

> 第 60 轮：收口岗位浏览筛选选项失败的口径与重试（#93，并订正原登记中「无页面提示」的失实描述）；
> 对「城市择居」页（`CityResearch.vue`）做二次 §8 走查（异步改造后），收口裸 fetch 401 不跳登录（#94）
> 与写操作无在途标记/防重（#95）；登记 #96（SSE 订阅末尾未 flush）。

### 修复

- **#93 筛选选项失败口径与就地重试（A3/B3）**：核实 `JobList.vue` 筛选区底部此前已有
  `options.state.error` 提示（原登记「无页面提示」失实，已订正）。实际缺陷是 `useJobOptions.load`
  请求非 `silent`：失败时全局拦截器弹 toast 与页面提示重复；错误原因只取 `message`/`e.message`
  （网络失败显示英文 `Network Error`），不认字符串 `detail` 与 429 窗宽。改为 `api.get(..., { silent: true })`
  + 新增 `optionErrorText()`（超时/后端 `message`/字符串 `detail`/429「上限 N 次 / W 秒」/可读回退），
  `JobList.vue` 提示旁补「重试同步筛选项」`reloadOptions` 按钮（`:loading`）。
- **#94 城市择居裸 fetch 401 清理登录态（A3/G2）**：`CityResearch.vue` 全页走裸 `fetch`（导出取 blob、
  SSE 读流），401 原先只在页面飘「登录已过期，请重新登录」，不 `clearAuth()`、不回登录页。新增统一
  `assertOk(resp, action)`（401 → `clearAuth()` + `window.location.href='/login'`；其余非 2xx 抛
  `httpErrorText` 翻译原因），测算/研究/SSE 订阅/停止/导出/改名/删除/历史/报告载入/最新报告全部改走；
  `fetchStatus` 状态轮询与 `loadHealth` 也补 401 处理（否则轮询会 3 秒一次空转到天荒地老）；
  既有契约测试改为锁统一校验入口（仍保证五处以上走翻译函数）。
- **#95 城市择居写操作防重与在途（A1/A2/C1）**：新增 `renamingId`/`removingId`/`exportingId`/`stopping`
  在提示框/确认框弹出**之前**占位、`finally` 复位；新增 `historyBusy` 禁用历史操作按钮，按钮
  `:loading`；「停止研究」按钮 `:loading="stopping"` + 禁用；`openHistory` 补入口防重与按钮 loading。

### 测试

- `tests/test_job_list_page.py` 新增 1 项（#93）；新增 `tests/test_city_research_page.py` 2 项（#94/#95）；
  `tests/test_frontend_contracts.py` 的 `test_city_research_translates_http_errors` 适配统一校验入口。
  全量 938 项（937 passed / 1 skipped）。

## [2.13.19] - 2026-12-20

> 第 59 轮：收口第 58 轮走查登记的岗位浏览页三项缺口 —— 导出会话失效与错误口径（#90）、
> 搜索失败静默伪装成功（#91）、删除/清理写操作无在途标记（#92）；#93 留待下轮。

### 修复

- **#90 岗位导出走统一会话与错误口径（A3/G2/F2）**：`JobList.vue::exportData` 对 401 改为
  `clearAuth()` + `window.location.href = '/login'`；非 2xx 错误原因兼容后端 `message` 与字符串
  `detail`（429 附「上限 N 次 / W 秒」），`catch` 不再一律「导出失败」而丢失原因（新增本页
  `errorText(error, fallback)`）；新增 `exporting` 在途标记，导出按钮 `:loading` / `:disabled`，
  连点不再重复请求与重复下载。
- **#91 岗位搜索失败可见可重试（A3/B3/F2）**：`searchJobs` 改 `silent: true` 并维护 `searchError`，
  失败时不再只 `console.error`；表格上方显示错误条「岗位搜索失败：原因」+「重试搜索」，并说明
  「下方仍为上一次成功加载的结果」；空态按 `searchError` 区分失败与真空（失败显示原因 + 重试，
  不再显示「没有符合条件的岗位」）。
- **#92 删除/批量删除/清理写操作防重（A1/A2/C1）**：新增 `deletingJobId` / `batchDeleting` /
  `cleanupDeleting`，三处均在 `ElMessageBox.confirm` 弹出**之前**占位，`finally` 复位；
  行删除按钮 `:loading` / `:disabled`，批量删除与清理删除按钮 `:loading` + 禁用；请求改 `silent: true`
  后自行提示失败原因（取消不提示）；`previewCleanup` 入口加 `cleanup.loading` 守卫。

### 测试

- 新增 `tests/test_job_list_page.py` 3 项（#90/#91/#92），全量 935 项（934 passed / 1 skipped）。

## [2.13.18] - 2026-12-20

> 第 58 轮：收口第 57 轮登记的两项智能问答遗留（#88 SSE 跨 chunk 截断、#89 SSE 401 不跳登录），
> 并对「岗位浏览」页（`JobList.vue`）做 §8 整表走查，登记 #90~#93。

### 修复

- **#88 SSE 按行缓冲解析（F4/流式解析鲁棒性）**：`Chat.vue::sendMessage` 原先把每个网络 chunk
  直接 `decoder.decode(value)` + `split('\n')` 后逐行 `JSON.parse`，`decode` 未传 `{ stream: true }`，
  跨 chunk 的 JSON 行与中文多字节字符会被截断，`JSON.parse` 失败又被空 catch 吞掉 → 回答缺字或丢
  `done/error/sources` 事件。改为 `buffer += decoder.decode(value, { stream: true })` 按完整行切分，
  把最后一段无换行符的半行留到下次 chunk；流结束时 `buffer += decoder.decode()` flush 解码器并处理末尾
  无换行事件；SSE 分派抽为 `handleSseLine()`，协议兼容（`type=token` 与旧 `data.token`）与 `done`
  分支挂 `sources: ragSources.value.slice()` 保持不变。
- **#89 SSE 401 清理登录态并回登录页（A3/G2）**：非 2xx 分支对 401 不再只弹「请求失败 (401)」，
  改为 `clearAuth()` + `window.location.href = '/login'`（与 `api.js` 拦截器同口径），失败提示
  兼容后端字符串 `detail`（`message || detail || 默认文案`）；非 401 分支也复位 `agentRunning`。

### 登记（未实施）

- **#90 岗位导出走裸 `fetch`**（`JobList.vue::exportData`）：401 不清登录态/不跳登录、错误只读
  `message` 且 catch 丢原因、无在途防重（连点导出会重复下载）。
- **#91 岗位搜索失败静默**（`JobList.vue::searchJobs`）：失败只 `console.error`，旧列表与旧
  `total` 留在页面上，空态仍显示「没有符合条件的岗位」，无错误原因与重试入口。
- **#92 岗位删除/清理写操作无在途标记**：`deleteJob` / `batchDelete` / `confirmCleanup` 连点可弹多个
  确认框并发请求，按钮无 loading/禁用。
- **#93 岗位页筛选选项失败无提示**：`onMounted` 调 `options.load()` 不 await 也不展示
  `options.state.error`，初次加载失败时下拉静默退化为兜底候选。

### 测试

- `tests/test_chat_page.py` 新增 1 项（`test_chat_sse_buffers_lines_and_handles_401`），
  断言行缓冲、`{ stream: true }`、flush 末尾事件、401 `clearAuth` + 跳登录与 `done` 仍挂 sources。

## [2.13.17] - 2026-12-20

> 第 57 轮：收口上传会话失效（#85），并对「智能问答」页（`Chat.vue`）做 §8 整表走查，
> 收口加载/状态失败伪装空（#86）与发送链路图片失败丢图/操作防重（#87），登记 #88/#89。

### 修复

- **#85 简历上传走 `api.js`（A3/G2）**：`ResumeMatch.vue` 的 `<el-upload>` 不再用自带 XHR，新增
  `:http-request="uploadResume"`，以 `FormData('file')` + `api.post('/resume/upload', formData, { silent: true, timeout: 130000 })`
  上传；token 失效时 401 经统一拦截器 `clearAuth()` + 跳 `/login`。`handleUploadError` 改从 axios
  `error.response.data` 读取 `message`/字符串 `detail`，兼容原有 JSON message 解析。
- **#86 问答页加载与 RAG 状态失败不伪装（A3/B3/F2）**：新增 `errorText()`（超时/429 窗宽/`message`/字符串 `detail`）；
  `loadModels`/`loadConversations`/`selectConv`（消息）/`checkRagStatus`/`syncRag` 改 `silent: true` 并维护
  `modelsError`/`conversationsError`/`messagesLoading`+`messagesError`/`ragError`；`checkRagStatus` 失败不再以
  `count=0` 显示「向量库为空」，改为警告条 +「重试检测向量库」；消息加载失败在消息区显示错误 +「重试加载」，
  不再落到欢迎页；侧栏展示会话/模型加载失败与重试；`createConv`/`syncRag`/`onModelChange` 错误本地提示不双弹。
- **#87 发送链路图片上传失败不丢图 + 操作防重（A1/A2/A3/C1/F1）**：
  - `uploadPendingImage` 不再吞异常返回 null，改 `silent: true` 并抛出（缺 `id` 也抛）；`sendMessage` 捕获后
    提示「图片上传失败：原因」并 `return` 中止发送，保留待发送图片；新增 `uploadingImage` 禁用上传/输入/发送并防重；
  - `createConv` 加 `if (creating.value) return`；`deleteConv(conv)` 新增 `deletingConvId` 确认前占位、按钮
    `:loading`/禁用、确认文案带会话标题与「消息记录一并删除且不可恢复」、`finally` 复位。

### 测试

- `tests/test_resume_match_page.py` 新增 1 项（#85）；新增 `tests/test_chat_page.py` 2 项（#86/#87）。

## [2.13.16] - 2026-12-20

> 第 56 轮：收口登录注册密码长度上限（#82），并对「简历匹配」页做 §8 整表走查，
> 收口写操作防重/错误口径/历史刷新（#83）与匹配空态（#84），登记 #85。

### 修复

- **#82 注册密码长度上限（C3）**：`Login.vue::validate` 增加 `password.length > 100` 拒绝并提示「密码最多 100 位」，
  与后端 `RegisterRequest.password max_length=100` 一致，不再发请求换回通用 422 文案。
- **#83 简历匹配写操作防重、错误提示与历史刷新（A1/A2/A3/C1/F1/F2）**：
  - `startMatch` 加 `if (matching.value) return`，请求 `silent: true`，失败走 `loadErrorText()` 单次提示，
    成功后 `await loadHistory()` 刷新最近匹配（后端 `save_match_results` 已覆盖快照）；
  - `loadResumeList` / `loadHistory` 补重入守卫与 `silent: true`，错误只留在页面错误条；
  - `deleteResume(row)` 新增 `deletingId` 在途标记（确认前占位、`finally` 复位），按钮 `:loading`/禁用，
    确认文案带文件名并说明解析结果与匹配记录一并删除；删除后 `Promise.all([loadResumeList(), loadHistory()])`；
  - `loadErrorText()` 补超时与 429 窗宽提示，`message`/字符串 `detail` 优先。
- **#84 匹配结果空态（B2）**：`matchResults.matches` 为空时显示 `el-empty`
  「没有找到匹配的岗位…」+「去岗位库浏览」`goJobs()`（路由跳 `/jobs`）。

### 测试

- `tests/test_login_page.py` 新增 1 项；新增 `tests/test_resume_match_page.py` 2 项。

## [2.13.15] - 2026-12-20

> 第 55 轮：收口采集管理遗留校验（#79），并对「登录/注册」页及路由守卫做 §8 走查，
> 修 #80（429 窗宽/超时文案）与 #81（`requireAuth` 未生效），登记 #82。

### 修复

- **#79 采集目标数量非整数校验（C3）**：`CrawlManager.vue::createTask` 先以 `Number.isFinite(target)`
  做 1–1000 区间提示（空输入/NaN 不误报为小数），再加 `Number.isInteger(target)` 拒绝 `50.5` 这类小数，
  提示「目标数量需为整数」，不再落到后端 422。
- **#80 登录页错误提示口径（A3/F2/G1）**：`Login.vue` 新增 `loginErrorText()`，`silent: true` 下自行补齐
  429「上限 N 次 / W 秒」窗宽提示（此前 silent 跳过 api.js 的 429 提示块，用户只看到「请求过于频繁」），
  `ECONNABORTED` 返回「请求超时，请稍后重试」，其余优先取后端 `message` / 字符串 `detail`，网络失败回退可读文案。
- **#81 路由守卫 `requireAuth` 生效（D3/G2）**：`main.js::beforeEach` 此前只检查 `requireAdmin`，
  `requireAuth` 元数据无人读取，未登录可直接渲染受保护页面（仅靠首个 API 401 才跳转）。现在
  `requireAuth || requireAdmin` 且 `!isLoggedIn()` 一律先跳 `/login`，再判 admin 角色跳 `/dashboard`；
  `/crawl` 路由元数据补齐 `requireAuth: true`。

### 测试

- `tests/test_crawl_manager_page.py` 新增 1 项（`test_crawl_target_count_rejects_non_integer_before_request`）；
- 新增 `tests/test_login_page.py` 2 项（`test_login_errors_include_429_window_and_timeout_texts`、`test_route_guard_enforces_require_auth_and_admin`）。

## [2.13.14] - 2026-12-20

> 第 54 轮：对「采集管理」页（`CrawlManager.vue`）做 §8 整表走查，收口
> 任务加载失败/轮询弹窗、写操作防重与双弹 toast、候选加载失败提示（gap-list #76/#77/#78），登记 #79。

### 修复

- **#76 任务加载失败与轮询噪声（A3/B2/B3/F2）**：`loadTasks(isPolling)` 请求改 `silent: true`，轮询失败不再由拦截器每 5 秒弹一次 toast；新增 `tasksError`，失败保留旧列表并在任务卡片顶部显示「采集任务加载失败：<原因>」+「重试加载」；空态区分「加载失败，请点击上方重试」与「暂无采集任务」；轮询调用 `loadTasks(true)`，刷新/重试按钮改 `loadTasks()` 避免把 MouseEvent 当 `isPolling`。
- **#77 写操作防重与错误只提示一次（A1/A2/A3/C1/F1）**：`createTask` 加 `if (creating.value) return`；`preheatLogin` 确认框弹出前先占位 `logining`、`finally` 复位，不再连弹多个确认框；`cancelTask`/`deleteTask` 新增 `cancellingId`/`deletingId` 在途标记与按钮 `:loading`/禁用，删除确认框纳入 `finally` 复位；创建/预热登录/取消/删除/测试连通统一 `silent: true` + `errorText()`，消除拦截器与本地 catch 双弹，并保留 408/超时专门文案。
- **#78 初次候选加载失败提示（A3/B3）**：`options.state.error` 在页面顶部显示警告条「采集候选加载失败：<原因>（下拉暂用常用词与默认城市）」+「重试同步候选」`reloadOptions`，不再只有手动点「同步候选」后才提示；新增 `.load-error` / `.tasks-error` 样式。

### 测试

- 新增 `tests/test_crawl_manager_page.py` 3 项（任务失败与轮询、写操作防重与错误提示、候选初次加载失败可见）。

## [2.13.13] - 2026-12-20

> 第 53 轮：收口调试面板遗留缺口（gap-list #75）——写操作防重、采集任务与向量库失败态不再伪装空/0。

### 修复

- **#75 调试面板操作防重与失败状态（A1/A3/B3）**：
  - `clearLogs` 入口新增 `if (clearingLogs.value) return`，确认框弹出前即占位并在取消/完成时复位，
    下拉命令连点不再弹出多个确认框并并发 DELETE；删除请求改 `silent: true`，失败经 `errorText(e)`
    就地提示「清理日志失败：<原因>」。
  - `loadTasks` 新增 `tasksLoading`/`tasksError`，请求 `silent: true`，失败清空旧列表并写
    「采集任务加载失败：<原因>」；表格加 `v-loading` 与 `#empty` 插槽，区分加载中 / 失败（含「重试」）/ 暂无采集任务。
  - `checkRag` 新增 `ragError`，`ragStatus` 初始改为 `null`；请求 `silent: true`，失败不再置 `{ count: 0 }`，
    而是显示「检测失败」标签 + 具体原因 +「重试」；`syncRag` 改 `silent: true`，失败写 `ragError` 并提示
    「向量库同步失败：<原因>」。

### 测试

- `tests/test_debug_page.py` 新增 1 项（`test_debug_actions_guard_and_task_rag_failures_explicit`）。

## [2.13.12] - 2026-12-20

> 第 52 轮：收口用户管理页空态与输入长度（gap-list #72/#73），并对「调试面板」做 §8 走查，
> 修掉日志/告警加载失败伪装成空数据与清理后告警计数不刷新（#74），登记 #75。

### 修复

- **#72 用户管理表格空态（B2）**：`UserManage.vue` 的 `<el-table>` 补 `#empty` 插槽，按状态区分
  「加载失败，请使用上方重试加载」/「没有符合当前筛选条件的账号」+「清空筛选」/「还没有账号」；
  新增 `hasFilters` 计算属性与 `clearFilters()`（清空 q/role 并重查），并加 `.table-empty` 样式。
- **#73 搜索输入长度（C3）**：用户搜索框与批量条件 q 输入加 `maxlength="50"`，请求体侧 `trim().slice(0, 50)`
  兜底，避免超长触发后端 422 只显示「请求失败」；空白搜索按空串处理。
- **#74 调试面板日志/告警失败与刷新（A3/B3/F2）**：`Debug.vue` 新增 `logsError` / `alertError` 与 `errorText()`；
  `loadLogs` / `loadAlertSummary` 改 `silent: true`，失败写明确原因（日志错误条 + 「重试」、告警概览
  「加载失败（可能有未展示的告警）」），不再显示成「暂无日志」或「0 条告警」；刷新按钮改走 `refreshLogs()`
  同时刷新日志与告警概览；清理日志后也调用 `refreshLogs()`，顶部告警条数量不再停在旧值。

### 测试

- 新增 `tests/test_debug_page.py` 1 项；`tests/test_user_manage_page.py` 新增 2 项（空态与清空筛选、q 长度与 trim）。
- 全量 918 项（917 passed / 1 skipped / 0 failed），`npm run build` 通过。

## [2.13.11] - 2026-12-20

> 第 51 轮：对「用户管理」页做 §8 细节清单整表走查，收掉加载失败无反馈与身份未知时保护失效
> （gap-list #69）、写操作防重（#70）、重置密码前端校验（#71），并登记 #72/#73。

### 修复

- **#69 加载失败可见与自我保护（A3/B3/F2/G2）**：`UserManage.vue` 的 `loadUsers` / `loadMe` 请求改
  `silent: true`；失败时清空列表与 `total`（不再保留旧列表冒充当前筛选结果），写入 `loadError` / `meError`
  并在页面显示警告 + 「重试加载」（`reloadAll` 同时重拉身份与列表）；新增 `apiErrorText()`；`meReady`
  为假（`/auth/me` 失败）时禁用改角色、删除、批量清理按钮，`canSelect` 要求 `meReady`，防止
  `currentUserId=null` 让行内自我保护判断失效。
- **#70 写操作在途与防重（A1/A2/C1）**：改角色 / 删除新增 `roleBusyId` / `deleteBusyId` 在途标记，
  确认框弹出前占位、取消与 `finally` 复位，行按钮绑定 `:loading` 与禁用；`submitReset` / `previewBatch` /
  `executeBatch` 补重入守卫；成功删除/改角色后 `await loadUsers()`。
- **#71 重置密码输入校验（C3）**：`submitReset` 先 `trim`，非空且不足 6 位时就地提示「新密码至少 6 位；
  留空将自动生成临时密码」并不发请求；空白密码按「留空」提交 `null` 由后端生成临时密码。
- **登记未实施**：#72 用户表格无 `#empty` 空态与「清空筛选」入口；#73 搜索框未限 50 字（超长会触发后端 422）。

### 测试

- 新增 `tests/test_user_manage_page.py` 3 项（加载失败与身份保护、写操作防重、重置密码校验）。
- 全量 915 项（914 passed / 1 skipped / 0 failed），`npm run build` 通过。

## [2.13.10] - 2026-12-20

> 第 50 轮：收口数据总览页图表空态（gap-list #66），并对「统计分析」页做 §8 整表走查，
> 修掉加载失败无可见反馈（#67）与空态无行动入口（#68）。

### 修复

- **#66 总览页图表空态（B2）**：`Dashboard.vue` 6 张图表新增 `chartEmpty` 标记与覆盖图区的 `el-empty`
  （岗位类型/薪资分布/公司招聘/技能组合/平台对比/城市分布），每张给「去采集岗位」入口；空态用绝对定位
  覆盖层而非卸载图表容器，避免 ECharts 在 `display:none`（0 尺寸）容器上初始化；各 loader 按返回是否为空设置标记。
- **#67 统计分析页加载失败无反馈（A3/B3/F2）**：5 个 loader（平台/技能/城市/薪资族清单/薪资分布）请求加
  `silent: true` 并将失败重新抛出；`loadAll` 改 `Promise.allSettled` 汇总基础任务并单独捕获
  `loadSalaryStats`，失败显示「部分数据加载失败（…）：原因」+「重试加载」；筛选 watcher 对
  `loadSalaryFamilies` / `loadSalaryStats` 失败分别就地给出原因。
- **#68 统计分析页空态无行动入口（B2）**：平台/技能/城市空态补「去采集岗位」；薪资空态按是否有筛选
  区分文案，有筛选时给「清空筛选」（`clearSalaryFilters` 清空大类与用工身份并触发重载），无筛选时给
  「去采集岗位」。

### 测试

- 新增 `tests/test_statistics_page.py` 2 项（失败可见可重试、空态行动入口）；
- `tests/test_dashboard_page.py` 新增 1 项（6 张图空态覆盖与行动入口）。
- 全量 912 项（911 passed / 1 skipped / 0 failed），`npm run build` 通过。

## [2.13.9] - 2026-12-20

> 第 49 轮：收口简历优化页多行结果文本边界（gap-list #63），并对「数据总览」页做 §8 整表走查，
> 修掉页头用量摘要永不显示（#64）与加载失败假成功（#65），登记图表空态 #66。

### 修复

- **#63 结果文本换行与长 token（B4）**：`ResumeOptimizer.vue` 的 `.suggestion-content p`、`.example-text`
  补 `white-space: pre-wrap` + `overflow-wrap: anywhere` + `word-break: break-word`，LLM 多行文本保留换行，
  长英文 token 不再撑破卡片。
- **#64 总览页用量摘要永不显示（D3/A1）**：`api.js` 拦截器已把 `response.data` 解包成响应体，
  `Dashboard.vue::loadUsage` 又写 `const { data } = await api.get('/chat/usage/summary')` 拿到 `undefined`；
  改为直接赋值 `usage.value = await api.get(...)`，页头「近 30 天模型调用 / tokens（估算）」恢复显示。
- **#65 总览页加载失败假成功（A3/B3/F2）**：5 个图表 loader 改为 `silent: true` 并把失败重新抛出，
  `loadAll` 改用 `Promise.allSettled` 汇总失败项，页面显示「部分数据加载失败（…）：原因」+「重试加载」；
  只有全部成功才写「更新于 HH:mm」；概览卡新增 `hasOverview`，未拿到接口数据（首次加载/失败）时
  岗位总数、今日新增、采集平台、实习占比显示「—」，不再显示成真实的 0 / 0%。
- **登记未实施 #66**：总览页 6 张图表在库内无数据时只有空白卡片，没有「暂无数据」空态提示。

### 测试

- 新增 `tests/test_dashboard_page.py` 3 项（用量解包、部分失败可见且时间戳不更新、未加载显示占位符）；
- `tests/test_resume_optimizer_page.py` 新增 1 项（多行文本 `pre-wrap` / 断词样式与字段渲染）。
- 全量 909 项（908 passed / 1 skipped / 0 failed），`npm run build` 通过。

## [2.13.8] - 2026-12-19

> 第 48 轮：对「简历优化」页做 §8 细节清单整表走查，收掉请求错误反馈 / 长请求生命周期 /
> 后端异常信息暴露三处缺口（gap-list #60/#61/#62），并登记结果文本换行缺口 #63。

### 修复

- **#60 请求错误反馈（A3/F1/G1）**：
  - `ResumeOptimizer.vue` 不再裸 `fetch('/api/resume-analysis/*')`，改用 `api.post(..., { silent: true, signal })`，
    恢复与全站一致的 401 跳登录 / 429 等待提示；新增 `apiErrorText()` 读取后端 `message` 或字符串 `detail`，
    429 附「（上限 N 次 / W 秒，请稍后再试）」，超时与网络失败给可行动文案，不再显示 `Failed to fetch` / `请求失败: ...`；
  - 请求失败不再只闪一条 toast：`analysisError` / `optimizeError` 渲染为页面错误卡片 + 「重试分析 / 重试生成」；
  - `utils/api.js` 调整响应拦截器顺序：先处理 401 再判断 `silent`，会话过期即使调用方传了 `silent`
    也会清登录态并跳 `/login`（登录/注册 401 在 silent 下仍不重复弹窗）。
- **#61 长请求生命周期（A2/C1/G1）**：两个操作拆为独立 `analyzing` / `optimizing` 与 `AbortController`；
  等待期间显示「通常需要数十秒」说明与「停止等待」按钮；切换 tab 时中止旧请求并清错，旧响应回来不再写到
  当前 tab 下方（取消被识别为正常中止，不判失败）；重复点击有防重入。
- **#62 后端异常信息暴露（安全性）**：`services/resume_analyzer_service.py` 分析/优化两处最外层 `except`
  改为 `logger.error(..., exc_info=True)` 记录 `类型 + 详情 + 堆栈`，返回给用户的 `error` 固定为
  「简历分析失败，请稍后重试」/「简历优化失败，请稍后重试」，不再回传 `str(e)`（可能带内部路径/地址/密钥）。
- **登记未实施 #63**：`ResumeOptimizer.vue` 的 `.example-text`、`.suggestion-content p` 用 `<p>` 渲染多行
  LLM 文本却没 `white-space: pre-wrap` / 断词，换行被 HTML 折叠、长英文 token 可能溢出（B4）。

### 测试

- 新增 `tests/test_resume_optimizer_page.py` 5 项：前端契约（api.post+错误原因+重试/持久错误态、独立 loading+
  AbortController+切 tab 中止+等待说明、api.js silent 不绕过 401）、后端异常脱敏（分析/优化抛带密钥异常
  只返回通用文案，且两处源码不再回传 `str(e)` 并带 `exc_info=True`）。

## [2.13.7] - 2026-12-19

> 第 47 轮：收口个性化推荐页走查登记的 #58（偏好只存不读）与 #59（页头用 UTC 日期）。

### 修复

- **#58 期望薪资与启用推荐真正生效**：
  - `services/recommendation_service.py` `get_content_based_recommendations()` 按 `user_profiles.salary_min/max`
    过滤：与统计/看板共用 `job_service._month_equiv()`（月基薪 × 年发薪月数 ÷ 12）计算岗位月等效区间，
    条件为区间有重叠（岗位月等效上限 ≥ 期望下限，下限 ≤ 期望上限）；薪资未知（面议）保留不臆断排除；
    `0` 或 `None` 表示不限。
  - `get_daily_recommendations()` 在 `enable_recommendation is False` 时返回空列表；
    `DailyRecommendationResponse` 新增 `enabled` 字段，路由按画像下发，前端据此区分「已关闭」与「暂无推荐」，
    关闭态提示「已关闭个性化推荐，开启后才会生成每日推荐」并给「编辑偏好并开启」入口。
  - 偏好弹窗补口径说明：「元/月（月等效，年发薪月数已折算）」「填 0 或不填表示不限，面议岗位不因薪资被排除」；
    启用推荐开关旁注明「关闭后不再生成每日推荐」。
- **#59 推荐页头日期口径**：去掉 `new Date().toISOString().split('T')[0]`（UTC 日期在东八区 00:00–08:00
  比服务端 `datetime.now()` 早一天）；改为优先消费接口返回的 `date`，缺省时用本地时区
  `getFullYear/getMonth/getDate` 格式化。

### 测试

- 新增 `tests/test_recommendation_preferences.py` 5 项：月等效下限/上限过滤（19K·13薪=20583 进 20-25K 区间、
  20K·13薪=21667 超 21000 上限被排除）、面议保留、`0` 表示不限、关闭开关返回空且接口 `enabled=False`、
  开启时 `enabled=True`；`tests/test_frontend_contracts.py` 新增 2 项（偏好状态生效 UI + 日期口径）。

## [2.13.6] - 2026-12-19

> 第 46 轮：对「个性化推荐」页做 §8 细节清单整表走查，收掉状态完备 / 操作反馈 /
> 输入校验三处缺口（gap-list #55/#56/#57），并登记尚未实现的偏好生效缺口 #58。

### 修复

- **#55 四处加载错误静默（B3/A1）**：画像 / 每日推荐 / 偏好分析 / 我的收藏的 load 以前只
  `console.error`，失败后页面显示 0 次浏览、「暂无推荐」、「还没有收藏岗位」——把「没加载到」
  伪装成「没数据」。现在各自维护 loading + error，失败显示错误原因与「重试」按钮；
  空态只在非错误时出现，并补「设置偏好」「去岗位库浏览」行动入口。
- **#56 写操作反馈与错误原因（A1/A2/F1）**：
  - 保存偏好 / 收藏 / 取消收藏加在途状态（`saving` / `collectingId` / `removingId`）并防重，
    按钮 `:loading`，取消收藏与收藏不再能连点重复提交；
  - 三个写请求走 `silent: true` 并统一用 `apiErrorText()` 读取后端 `message` 或字符串 `detail`，
    失败文案带具体原因（以前收藏失败一律「收藏失败」，保存失败可能显示 `Request failed with status code`，
    且全局拦截器 + 本地提示重复弹两遍）；
  - `viewJob` 上报浏览行为补 `.catch`，失败只记日志不阻挡跳转，也不产生未处理 Promise 拒绝。
- **#57 期望薪资校验（C3）**：前端保存前拦「下限 > 上限」；后端 `PUT /api/recommendation/profile`
  同样校验（负数拒绝、`new_min > new_max` 拒绝），partial update 先与库里已存的另一端合并再判，
  直接调接口也不能写入不存在或负数的薪资区间。
- **登记未实施 #58**：偏好表单的「期望薪资」与「启用推荐」写入 `user_profiles` 后，
  `services/recommendation_service.py` 从未读取它们（`get_content_based_recommendations` 不按薪资过滤，
  `enable_recommendation=false` 仍返回推荐），属于「有入口无能力」悬空，留给下一轮裁定实现口径。

### 测试

- `tests/test_frontend_contracts.py` 新增 3 项（加载错误可见可重试、写操作防重与原因、前后端薪资校验）；
  `tests/test_recommendation_profile.py` 新增 3 项（上下限倒置 400、负数 400、partial update 合并旧值校验）。

## [2.13.5] - 2026-12-19

> 第 45 轮：收口 gap-list #47 发布日期采集 —— 详情页正文里明明有「刷新时间」却没映射到
> `publish_date`，补上提取、入库兜底与存量回填。

### 数据完整性

- **问题取证（真实库）**：1192 条岗位中仅 28 条带 `publish_date`（前程无忧 API 28/28）；
  实习僧 29 条里 20 条有正文，**20/20 正文头部都带** `岗位名 YYYY-MM-DD HH:MM:SS 刷新`，
  但爬虫 `_parse_job_card` 把 `publish_date` 写死为空串，`extract_detail_skills` 只把正文
  存进 `description` —— 日期白扔了。BOSS / 智联 / 猎聘 / 牛客 的采集结果里确实没有日期，
  不做猜测。
- **正文提取器**：`services/publish_date.py` 新增 `extract_publish_date_from_text()`，
  只认两类明确信号：`日期 + 时分(秒) + 刷新/发布/更新`（后面须是空白/行尾/标点），
  以及 `发布于/发布时间/发布日期/更新于/更新时间/更新日期/刷新时间` 标签；
  `截止日期：2026-09-30`、正文里随口提到的日期、非法日历日期一律返回 `None`（不猜）。
- **入库兜底**：`crawl_service._sanitize_row()` 在 `publish_date` 为空时从 `description`
  提取，已有值绝不覆盖 —— 爬虫正式字段优先，提取只是兜底。
- **存量回填**：新增 `backend/scripts/backfill_publish_date.py`（默认 dry-run，`--apply` 写库，
  `--platform` 限定平台；只补空值、带空值条件更新，重复执行幂等）。
  真实库 `--apply` 实测：扫描 1125 条空日期且有正文的行，回填 **20 条**（全部来自实习僧），
  实习僧覆盖率 **0/29 → 20/29（69%）**，全库 **28 → 48 条（4.0%）**。
- **口径不变**：其余 5 个平台源页面本身不提供发布日期，清理仍回退 `created_at`，
  由 `publish_date_coverage` / 清理预览下发 `date_basis` 说明；不靠猜补覆盖率。

### 测试

- `tests/test_publish_date.py` 新增 21 项：正文提取正例（实习僧头部 / 带秒 / 不带秒 /
  多种标签写法）、反例（截止日期、时间段、无关键字日期、非法日期、占位文案）、
  `_sanitize_row` 只补空不覆盖、回填脚本 dry-run 不写库 + apply 只补空 + 幂等 + 平台过滤。

## [2.13.4] - 2026-12-19

> 第 44 轮：收口 gap-list #6 城市研究性能 —— 用真实运行日志给出耗时结论，并修掉首个任务
> 点下按钮后数十秒无任何阶段反馈的冷启动空等。

### 性能

- **实测结论（历史真实日志 `backend/logs/app.log.2026-11-02`，当前异步链路）**：
  任务 #84 / #85 均 `status=succeeded`，总耗时 **105.875s / 102.000s**，低于 180s 目标；
  分段：`router 0.9s` / `research[job] 16.5s` / `research[rent] 16.5s` /
  `research[living] 26.5s` / `calc 0.0s` / `report 41.1s`（`report-highlights 16.3s` 与
  `report-analysis 41.1s` 并行重叠，不再白等一次完整生成）。`SEARCH_PARALLEL_QUERIES` 维持默认关
  （余量约 75s，无需冒搜索源限流风险）。
- **冷启动空等**：任务 #84 提交 17:43:09 → `[graph] 多智能体图编译完成` 17:43:54 → 首个
  `router` 17:43:59，**50 秒内页面收不到任何阶段事件**；紧随其后的 #85（图已在内存）提交到
  `router` 只隔 1 秒。根因是 `task_manager._run()` 在任务线程里首次
  `from services.advisor.graph.builder import graph`，承担 langchain/langgraph 冷导入与图装配
  （本机实测冷导入 **17.05s**，热缓存 4.09s）。
- **修复**：`main.py` 新增 `_warm_advisor_graph()`，在 `lifespan` 启动阶段拉起 daemon 线程
  `advisor-graph-warmup` 预先导入并编译图。只装配图、不创建模型/不发网络、不阻塞端口就绪；
  预热失败只告警；`_run` 里的懒导入保留作兜底（预热还没跑完或失败时首个任务仍能自行导入）。

### 测试

- 新增 `tests/test_advisor_warmup.py` 4 项：预热导入的是图模块、导入异常被吞并返回 False、
  lifespan 在 yield 前启动 daemon 预热线程、任务线程懒导入兜底不得删除。

## [2.13.3] - 2026-12-19

> 第 43 轮：收掉 gap-list #54 —— 文档说「未实现」、仓库里却躺着一份零引用实现的三方不一致。

### 清理

- **删除 `backend/services/crawlers/rule_parser.py`**（`RuleParser` 类 + `PLATFORM_SELECTORS`
  四平台静态选择器，共 4 KB）：自 v1.0 入库起无任何 import/调用方，6 个注册爬虫全部自带选择器与解析逻辑。
  文档 `docs/交接文档.md` 已明确「可配置化爬虫规则（前端配 CSS 选择器）未实现（改动太大）」——
  保留一个没人调用、也不具备前端配置能力的类，只会让读代码的人误判能力边界。按 D27 删除，不做无调用方的接线。
- **同步文档**：`docs/文件索引与功能清单.md`、`docs/新手学习指南.md` 去除该文件；
  `docs/交接文档.md` 模块清单移除 `rule_parser`，未实现说明行注明「v1.0 遗留零引用骨架已于 v2.13.3 删除，
  能力仍留在路线图」；可配置化规则能力本身仍在扩展路线图中（未新增/未实现）。

### 测试

- `tests/test_docs_consistency.py` 新增 1 项守卫：`rule_parser.py` 不得回归、文件树不得再列出，
  交接文档只能在「未实现 + 已删除」说明里提及它。

## [2.13.2] - 2026-12-19

> 第 42 轮：简历匹配页（`ResumeMatch.vue`）三处细节缺口 —— 加载失败无提示、解析等待无反馈、
> 匹配分术语与小数位不一致（gap-list #50 / #51 / #52）。

### 修复

- **列表加载失败可恢复（B3）**：`loadResumeList()` 失败以前只 `console.error`，
  `loadHistory()` 失败静默清空 —— 用户看到历史简历 / 最近匹配卡片凭空消失或变空，没有任何提示。
  改为各自的错误状态 `resumeListError` / `matchHistoryError`：失败时保留卡片（`v-if="... || error"`），
  展示原因与「重试」按钮，并补 `v-loading` 加载态；重试成功后错误清空。
- **上传后的解析等待有反馈（A2）**：上传与 AI 解析在同一个请求里完成，`el-upload` 进度条到 100%
  后服务端还在调模型，界面停在「上传成功」态像卡死。新增 `uploading` 状态：校验通过进上传即置位，
  上传区禁用并显示「正在上传并解析简历，AI 解析可能需要数十秒，请耐心等待…」，
  `handleUploadSuccess` / `handleUploadError` 两条路径都复位。
- **匹配分口径统一（G2 / F3）**：页面去掉「匹配度」说法（摘要原来写「平均匹配度: X分」，
  卡片与历史表写「匹配分」且卡片直接输出原始数值 85 vs 历史表 85.0）。
  新增 `fmtScore`（`toFixed(1)`），摘要「平均匹配分：X」、卡片标签「匹配分 X」、
  历史表「匹配分」三处共用；后端推荐语「整体匹配度较低」同步改为「整体匹配分较低」。

### 测试

- `tests/test_frontend_contracts.py` 新增 3 项：加载失败可见且可重试、上传解析中提示与两条复位路径、
  术语与格式化唯一实现。

> 以下 v2.14.0 条目来自私有仓库分支的爬虫修复（2026-12-11），已合并入本主线；本主线版本按本地 101 轮迭代记为 v2.13.61。

## [2.14.0] - 2026-12-11

> 采集链路加固：把「高频采集触发风控」与「预热登录关掉浏览器后请求不结束」两件事收口，
> 并适配智联、前程无忧的页面改版。

### 新增

- **采集风控守卫**（`services/crawl_service.py`）：新增三个配置项
  `CRAWL_MAX_CONCURRENT`（默认 2）、`CRAWL_PLATFORM_COOLDOWN`（默认 300 秒）、
  `CRAWL_RISK_KEYWORDS`（15 条：安全验证 / 验证码 / 滑块 / 访问频繁 / 429 / captcha …）。
  - 准入改为**持锁预检**：并发已满、或该平台仍在冷却期，`POST /jobs/crawl` 直接返回
    429（`rate_limited`），不再「接口 200、界面什么都没发生」
  - `call_crawler_with_retry` 识别到风控异常后**不重试**：普通失败重试能救回来，
    风控重试只会加重（此前两类失败走同一条重试路径）
  - 命中风控即给该平台置冷却，冷却期内同平台任务一律拒绝
  - `processed_count == 0` 的任务标 `failed` 并写入 `error_message`，不再静默
    `completed` —— 「采到 0 条」与「采完了确实没有」在库里必须能区分
- **预热登录失败如实上报**：`login_only()` 检测不到登录时抛
  `LoginNotDetectedException`（400 / `LOGIN_001`），路由层原样透传。
  此前无论成功与否都 `return True`，接口回「登录态已保存」，用户以为登录成功、
  采集却全量 0 条 —— 静默失败里最难排查的一类。

### 修复

- **预热登录：手动关掉浏览器后请求不结束（一直转到 120 秒超时）**。
  根因是判据本身失效：`login_only` 靠 `page.url` 抛异常判关闭，而 Playwright 的
  `Page.url` 读本地缓存（`_main_frame.url -> _initializer["url"]`），浏览器关掉后
  仍返回最后已知 URL、**永远不抛异常**，那段 `except` 从未执行过。
  实测（Playwright 1.45 / Chromium 1124）：硬杀进程后 12 秒，`page.is_closed()`
  仍是 `False`、`context.pages` 仍是 2 —— 本地状态靠 CDP 事件更新，同样不可依赖；
  唯一可靠的是主动往返，`page.evaluate` 在断开后 0.01 秒抛 `TargetClosedError`。
  改为 `_browser_gone()`（主动往返为主判据、本地状态作零成本辅助），并把检测提到
  循环最前面、覆盖前 20 秒最小等待期 —— 实测关窗后 1 秒内收尾。
  BOSS 侧（DrissionPage）另用 `page.states.is_alive`（活着 `True`、杀掉后 +1 秒
  变 `False`），`_wait_for_boss_login` 返回值由 `bool` 改为三态
  `in / timeout / closed`：关窗与超时给不同提示；关窗时跳过 cookie 落盘
  （浏览器已关，取 cookie 会抛 `PageDisconnectedError`，变成一个与「没登录成功」
  无关的 500，把真实原因盖掉）。
- **登录检测只认编写死的 class 选择器**：改为「页面文案优先 + cookie 票据兜底」
  （`_login_signal`），选择器换个平台就全废，而「退出登录 / 我的简历」这类文案
  每个平台都有。
- **断点跨任务复用导致采 0 条**：`_save_checkpoint` 写入 `keywords` / `cities`，
  恢复时校验与本次任务完全一致，不一致则忽略并清除旧断点。
  此前上一个任务留下的 `keyword_idx=6` 会让新任务 `range(6, 1)` 为空，直接采 0 条。

### 变更

- **智联适配改版**：搜索入口改为 `www.zhaopin.com/jobs/`，页面就绪选择器
  `.job-card`，`_parse_job_card` 按新结构重写（`job-card__title-main` / `salary` /
  `company-name` / `location` / `skill-tag`），DOM 模式滚动 5 次加载，`data_mode="dom"`，
  登录文案标记补「消息」。旧 API 响应与旧选择器同时失效时，表现是
  「预热成功、采集 0 条」，与登录态无关。
- **前程无忧适配**：拦截模式改为 `api/job/search-pc`，登录页由 `/pc/login`
  （跳转后空白页）改为首页 `https://www.51job.com/`，登录文案标记补「在线简历」。

### 测试

- 新增 5 个测试文件：`test_crawl_risk_guard.py`（11 项）、
  `test_login_result_reporting.py`、`test_crawler_platform_revision.py`（5 项，
  含断点跨任务不匹配）、`test_preheat_close_detection.py`（9 项，含真机杀进程
  验证判据翻转、并钉住「page.url 关闭后不抛错」这一事实）、
  `test_preheat_close_e2e.py`（真跑 `login_only`，中途杀浏览器，断言 <8 秒返回且
  提示语含「浏览器已关闭」）。
- `test_crawler_boss_login.py` 补 2 项关窗用例，两处断言改三态返回值。

## [2.13.1] - 2026-12-08

> 仓库清理：删掉 39 个「仓库里有、代码里没人用」的文件，其中 23.8 MB 是与本项目无关的图片资产。

### 清理

- **删除 `wangcai-upgrade/`（33 个文件 / 23.8 MB）**：webp、png、`pet.json`、`qa/*.json`，
  在 v2.2.0 提交时误入库；`git grep -i wangcai` 全仓零引用，占仓库体积的主要部分
- **删除一次性验证/调试脚本**（都不在 `pytest.ini` 的 `testpaths` 内，无断言、无维护者）：
  - `backend/verify_eventloop_fix.py`（事件循环修复的最小复现）
  - `backend/test_check_skills.py` / `backend/test_providers.py`（技能词、Provider 的手工脚本）
  - `backend/test_crawl_liepin.py`（猎聘手工采集脚本 → 职责并入 `smoke_test_crawlers.py --platforms liepin`）
  - `backend/scripts/diag_merge.py`（合并去重期的一次性诊断 → 正式入口是 `backfill_alignment.py` / `restore_merge_backup.py`）
  - `scripts/gen_acceptance_ppt.py`（被 `gen_acceptance_ppt_v3.py` 覆盖的旧版，两份文件头都写 v3）
- **同步引用**：`docs/爬虫交接上下文_v2.2.md` §5.1 的测试命令改为「pytest 守卫 + `smoke_test_crawlers.py`」；
  `docs/问题记录与面试要点.md` 的复现片段标注脚本已删除（历史叙述保留）

### 保留

- `services/crawlers/lagou_crawler.py` / `yingjiesheng_crawler.py`：文档已注明「已实现未注册」，
  是候选平台，删掉要重写，故保留
- `services/crawlers/rule_parser.py`：**三方不一致**（文档写「未实现」、仓库里有实现、代码零引用），
  本轮不删，登记为待决项（见 gap-list #54）

## [2.13.0] - 2026-12-08

> 第 41 轮：把「模型并发上限」这句承诺落实到最后一条链路（简历），补齐简历的降级可见性与换简历出口，
> 并把 BOSS 预热登录从「只认 URL」改成「文案优先 + 20 秒最小等待」。

### 新增

- **同步版 LLM 并发闸门 `llm_slot_sync()`**（`services/llm/concurrency.py`）：
  此前 `llm_slot()` 是 `asyncio.Semaphore`，只覆盖网页 SSE 与 Agent 两条**异步**链路；
  简历解析（`run_in_threadpool` → `parse_resume_with_llm`）与简历分析
  （`asyncio.to_thread` → `_llm_text`）在线程里同步调 `provider.chat`，拿不到 asyncio 原语，
  **整条简历链路没有闸门** —— 能同时打多少路模型只由 `THREAD_POOL_SIZE`（默认 120）决定，
  而配置注释写的是「同时进行中的模型调用数上限 `LLM_MAX_CONCURRENCY=4`」。
  新增 `LLM_SYNC_MAX_CONCURRENCY`（默认 2，0 = 关闭），两条闸门共用 `LLM_QUEUE_TIMEOUT`
  （默认 15s，等不到抛 429）。模型侧总并发 ≈ `LLM_MAX_CONCURRENCY + LLM_SYNC_MAX_CONCURRENCY`。
- **简历降级状态可追溯**：`parse_resume()` 本来就区分 `parsed` / `parsed_degraded`，
  但上传路由写死 `resume.status = "parsed"`，库里永远看不出这份简历的字段是模型读出来的
  还是正则猜出来的（上传时只有一次性 toast）。改为取解析结果，并在前端历史列表显示三态
  （已解析 / 规则解析 / 解析失败）+ 简历信息卡内的常驻降级提示；
  `POST /resume/{id}/match` 的放行条件同步放宽为 `parsed` 或 `parsed_degraded`
  （否则降级简历点「开始匹配」直接 400）。
- **简历页「更换简历」出口**：上传区由 `v-if="!currentResume"` 控制，上传成功后永久消失 ——
  想换一份简历只能先把当前这份删掉（数据丢失）或刷新页面。补 `resetSelection()`
  （只清当前选中，历史记录与文件都保留）。

### 变更

- **BOSS 预热登录判定改为文案优先 + 20 秒最小等待**（`services/crawlers/boss_crawler.py`）：
  旧实现只认 URL（「URL 变了且不含 login/signin/user」即成功，且无最小等待）。BOSS 登录页是
  前端路由（`/web/user/?ka=header-login`），页面自己会跳转，跳转瞬间就判「已登录」并关窗，
  存下来的 cookie 是未登录态 —— 采集端表现是「cookie 有、岗位一条也采不到」，终端还打印
  「登录态已保存」。现在 `_boss_login_signal()` 先看页面文案（退出登录 / 我的简历 vs
  登录/注册），读不出文案才回落 URL；`_wait_for_boss_login()` 前 20 秒不认「in」
  （`sleep` / `clock` 可注入，时间逻辑因此可测）。

### 验证

- 全量 `pytest`：**858 passed**（68.82s，含本轮新增 21 项守卫）
- `npm run build` 通过（26.99s）
- 真实库核对：简历链路闸门为纯代码约束，未改任何数据；BOSS 登录判定需本机实跑一次确认
  （沙盒内无浏览器与登录态，只能验证到「判定函数行为」这一层）

## [2.12.0] - 2026-11-05

> 技能词表覆盖收口：补 6 条规范名 / 5 条别名，纠正两处「词表漏词」误判，并停止把岗位链接写进 description。

### 新增

- **技能词表 105 → 111 条规范名**（别名 32 → 37）：
  - AI 编程工具 `Cursor` / `Claude` / `Codex`（2026 JD 高频，各自独立成条；`claude code` 归一 `Claude`）
  - 工具链 `GitHub` / `Postman`（不并进 `Git`：分支管理与协作平台是两件事）
  - `扩散模型`（`\bdiffusion\b` 一并覆盖 Stable Diffusion；别名 `diffusion` / `stable diffusion`）
  - `机器学习` 追加 `\bml\b`、`强化学习` 追加 `\brl\b`，并把 `ml` / `rl` 加进别名表 ——
    不新增词条，避免「ML」与「机器学习」在词频榜各占一行、Top N 拆票
- **`backend/scripts/rebuild_skills.py`**：存量重抽（默认 dry-run，`--apply` 写库，`--sync` 同步检索索引，
  `--only-empty` 只补空值）。口径与入库一致（`extract_skills(title + description)` + 旧值并集，只增不减），
  写入用 `COALESCE(skills, '') = :old` 乐观锁，不覆盖预演后被采集任务改过的行

### 变更

- **BOSS `description` 不再拼 `job_url`**：链接已有独立字段；实测库内 `www.zhipin.com` / `detail`
  各出现 904 次，全部来自这条拼接，对字段加权 embedding 与 BM25 文档文本是纯噪声。
  守卫测试 `test_crawler_job_url.py` 由「描述要带链接」反转为「描述不得含链接」——
  别再被人当作「清洗漏了一步」去补

### 验证

- 存量重抽：1153 条有描述的岗位中 49 条变化（4.2%）；新增词次 Top：大模型 15 / 推荐系统 9 / 强化学习 8 /
  Agent 5 / 扩散模型 5 / GitHub 4 / Claude 3 / Cursor 2 / Codex 2
- 索引同步：向量库增量写入 49、跳过 1143；BM25 重建 1192 篇
- `test_skill_extractor.py` +3 项、`test_crawler_job_url.py` 改 1 项
- 全量 `pytest`：**821 passed**（57.76s，含新增守卫）

## [2.11.1] - 2026-11-04

> 文档并档：择居的需求与设计从 11 份收敛为 **1 份**。

### 变更

- **`docs/城市择居_需求分析与实现.md` 成为择居唯一的需求+设计文档**：新增 **§5 需求基线**，
  由《城市择居系统_合并需求分析》v2.0 迁入 —— 12 条需求决策（D1–D12）、五类边界清单
  （I/D/C/F/L，可直接转测试用例）、非功能需求（时延/成本/并发/合规）、**AC-01~AC-31 共 33 条验收标准**。
  编号一律保持不变：`scripts/selfcheck.py` 与测试报告都按这些编号引用。
- **删除 10 份已被取代的文档**：设计总纲、四系统融合方案、流程与架构、合并需求分析 v2.0、
  点位设计定稿、细节审查表、质疑与增强清单、下一代设计头脑风暴、合并策略与决策方法、
  v2.4.1 需求分析与技术实现。均可从 git 历史取回。
- `docs/README.md` 重写为「权威声明 + 4 份交付文档 + 阅读路径 + 术语表 + 变更规则」，不再指向已删文件。
- 引用同步：`scripts/selfcheck.py`（`DELIVERY_DOCS` 只列现存文档，否则 DOC-01 永远报缺失）、
  `services/advisor/contract.py`（契约来源改为「本文 §5 + 代码为数据契约唯一真相」）、
  `docs/交接文档.md`、`docs/文件索引与功能清单.md`、`docs/城市择居_测试与自检报告.md`、`AGENTS.md` 4.11。

### 验证

- `python scripts/selfcheck.py --level A,B`：DOC-01 PASS，合计 31 项、FAIL 0
- 全量 `pytest`：818 passed（文档类参数化用例随文件数减少，其余全绿）

## [2.11.0] - 2026-11-04

> 把 `docs/日志规范.md` 第 11 节挂着的四项待办全部落地。

### 新增

- **ERROR 告警通道**（`core/alerting.py`）：根 logger 上的 `AlertHandler` 只接 ERROR+，同一
  `(logger, 消息前 120 字)` 在 `ALERT_WINDOW_S`（默认 300s）内聚合成一条并带 `count`，
  后台线程每 30 秒落库为 `log_entries.operation_type='alert'`。此前 ERROR 只写文件，没人翻就等于不存在。
  三条自我约束：`log_service`/`core.alerting` 自己的 ERROR 不进告警（防递归）、`emit()` 只计数（防阻塞）、
  窗口内同类只落一条（防刷屏）。
- **`LOG_FORMAT=json`**：输出一行一个 JSON 对象（`ts`/`level`/`logger`/`trace_id`/`msg`/`exc`），
  对齐 OpenTelemetry 常用语义；接 Loki/ELK 只改配置，不改代码。默认仍是 `text`。
- **`trace_id` 检索**：`GET /api/logs?trace_id=`（前缀匹配，用户可能只截到前几位）；
  调试面板加输入框、日志行内 trace 可点（点一下按该 id 过滤）、新增「只看告警」快捷与告警条。
- `GET /api/logs/alerts/summary?hours=24`：近 N 小时告警数 + 最近几条（仅管理员）。

### 变更

- **62 处 `except ...: pass` 全部改造**（此前统计 58 处，含注释后 `pass` 与内联写法）：
  关闭/清理/可选增强路径 → `logger.debug(..., exc_info=True)`；业务失败路径手工提级为 `warning` ——
  包括 playwright-stealth 失效、删除上传/简历文件失败（磁盘残留含个人信息）、PDF 解析库缺失。
  工具：`backend/scripts/fix_silent_except.py`（默认 dry-run，`--apply` 才写）。
- `.env.example` 补齐日志与告警配置项。

### 测试

- `tests/test_alerting.py`：聚合 / 防递归 / 防阻塞 / 窗口未到期不落库（6 条）
- `tests/test_logging_system.py` 增补：`trace_id` 前缀过滤、`alert_summary`、JSON Formatter 可解析
- 全量 847 passed；前端 `npm run build` 通过

## [2.10.0] - 2026-11-04

> 这一轮改的是**日志本身**：以前「每请求一行全入库」，审计被流水埋掉，出事还串不起来。

### 新增

- **`docs/日志规范.md`**：把「三个用途 / 两条链路 / 存什么不存什么 / 脱敏口径 / 保留期」
  写成可执行的规范，评审时按反面清单对照。
- **trace_id 贯穿全链路**（`core/trace.py`）：入口领取（可复用请求头 `X-Trace-Id`）→ 注入日志上下文
  （`TraceIdFilter` 自动补字段）→ 回填响应头 → 异常响应体 → `log_entries.trace_id`，**五处同一个值**。
  此前异常自己 `uuid4()` 现造一个，用户报上来的 id 在日志里根本搜不到。
- **日志保留与清理**（`core/log_retention.py`）：daemon 线程每 24 小时跑一次。文件 **14 天 / 500 MB**
  先到先删（只删轮转文件，绝不碰正在写的 `app.log`）；`log_entries` 按类型分档 —— `request` 30 天、
  审计类 180 天。此前 `backupCount=0` 的语义是「永不删除」，`logs/` 已 21 个文件 / 19.3 MB 且只增不减。
- **日志脱敏**（`core/redact.py`）：键名命中 + 正则掩码（手机号/邮箱/身份证/Bearer）。此前「密码没进日志」
  是碰巧（只记 GET query），不是设计。
- **结构化单行**（`core/logger.struct_log`）：`事件 key=value`，为将来接采集端留结构；不现在上 JSON
  （没有采集端时 JSON 只会更难读）。

### 变更

- **请求流水不再逐条入库**：`request` 类只留 5xx / 4xx / 慢请求（≥1s）/ 1% 采样；审计类全留。
  实测改造前 16294/20400（79.9%）都是 `request` 行，同时每个请求多跑两条 SQL —— 日志在拖业务的响应时间。
- `log_entries` 新增 `trace_id` 列与索引（`_ensure_schema` 幂等补列，不需要手工跑 SQL）。
- 中间件的 `username` 只在真的写库时才查（少一次 `users` 表查询/请求）。
- 采集线程 / 城市研究线程在入口显式设置 trace（`crawl{task_id}` / `adv{task_id}`）—— contextvar 不跨线程。

### 测试

- `tests/test_logging_system.py`：trace 三处一致、入库口径、脱敏、保留清理（17 条）

## [2.9.1] - 2026-11-04

> 两个「卡住」：预热登录卡 5 分钟不动，择居异步被自己的轮询打满限流。

### 修复

- **智联预热登录卡满 5 分钟**：登录态判据原本是一组写死的 class 选择器（只对 BOSS / 猎聘的 DOM 成立）。
  智联首页是**站内弹窗登录** —— URL 不会变成 `/login`、DOM 也对不上，实测两次预热登录都只走到
  「已到等待时限」。改为**页面可见文案 + cookie 票据兜底**（登录后「退出登录 / 我的简历」，
  未登录「登录/注册」），与平台无关；最长等待 `300s → 120s`；用户手动关掉浏览器**立即收尾**
  （此前异常被 `except pass` 吞掉，循环会一直空转到超时）。前端 axios 超时同步改为 130s（原 300s）。
- **城市择居「异步接不回来」**：切页时 `abortStream()` 让 `subscribeTask` 返回 `false`，调用方那句
  「没收到终态就回落到轮询」于是在**已卸载的组件**上重建了定时器 —— 没人能停，每 3 秒打一次
  `/research/status`；而 `/api/advisor` 全前缀只有 10 次/分钟，429 连成一片，连带把 `/health`、
  `/reports`、甚至 `POST /research` 一起锁死。修三处：卸载闸 `disposed`；轮询改 `setTimeout` 链并在
  429 时退避（3→6→12→30 秒）；卸载后的事件一律丢弃（不再往别的页面弹「研究已完成」）。

### 变更

- **限流口径按成本拆分**（`api/middleware/rate_limit.py`）：`/research/status` 120 次/分钟、
  `/research/stream` 30、`/advisor/health` 30、`/advisor/reports` 60，其余 `/api/advisor`
  （发起研究、反解测算）仍是 10 次/分钟。status 是只读探针，不调 LLM、不花搜索额度，
  不该和「一次二十多次搜索」共享同一个额度。

### 测试

- `tests/test_crawler_login_detect.py`：文案判定 / cookie 只在无结论时兜底 / 关窗必须立刻收尾
- `tests/test_rate_limit_advisor.py`：拆分结果 + 回归「别把 `POST /research` 一起放宽到 30」
- `tests/test_frontend_contracts.py`：择居轮询必须有卸载闸与 429 退避

## [2.9.0] - 2026-11-02

> 这一轮改的是**研究的生命周期**：以前研究跑在一次 HTTP 响应里，浏览器一刷新就前功尽弃。

### 新增
- **研究任务与请求解耦**：`POST /api/advisor/research` 立刻返回 `202 {task_id}`，研究在后台线程执行；
  新增 `GET /research/stream?task_id=&since=` 订阅进度（事件带 `seq` 游标，断线重连续播不丢帧）、
  `POST /research/{id}/cancel` 取消（**节点边界**停止，不硬杀线程）
- **`research_tasks` 表**：记录 `running / succeeded / failed / cancelled / interrupted`，
  启动时把重启遗留的 `running` 统一改标 `interrupted`，用户回来能看到「上次被中断」而不是一片空白
- **页面「停止研究」入口**：任务脱离页面之后，用户需要一个止损按钮（一次研究烧 20 多次搜索）
- **岗位库支持按岗位族直选筛选**：筛选区新增「岗位族」下拉（选项来自 `job_family_groups`，
  带库内条数）；「岗位」树里的族节点也从「只能展开」改为**可直接选中**，选中即按族过滤。
  两者走同一个条件 `JobFilter.job_family`（后端按 `jobs.job_family` 列精确匹配，
  接受 key / 展示名 / 标题原文三种写法），族与具体岗位互斥，避免交集为空筛出 0 条

### 变更
- `GET /research/status` 改由任务管理器提供，新增 `task_id / status / last_seq / report_id`；
  页面回来先问 status、再按 `last_seq` 订阅续播
- 并发保护从路由层进程内 `set` 下沉到任务管理器，并新增全局上限
  `ADVISOR_MAX_CONCURRENT_TASKS=4`；完成后事件缓冲保留 `ADVISOR_TASK_RETENTION_S=600` 秒
- `CityResearch.vue`：组件卸载时主动 `abort()` 订阅，回来重连；订阅意外断开时回落 3 秒轮询兜底

### 修复
- **切页 / 刷新 / 断网导致研究中断**：Starlette 在 `http.disconnect` 时取消流式任务，
  `graph.stream` 停在下个节点边界，整轮白跑；现在连接只是观察窗口
- **卸载后的组件仍在收事件**：研究完成时 `ElMessage` 会弹到别的页面上
- 闲聊分流没有终态事件，界面会卡在「进行中」并误载最新报告

## [2.8.0] - 2026-11-01

> 这一轮的缺陷特征是：**接口返回 200、提示是绿的，但什么都没发生**。
> 采集任务停在 `running` 5 天，点「取消」前端提示「已取消」，刷新后按钮照样是「取消」——
> 因为旧实现以「进程内有没有这个线程」为客户判据，而线程随进程退出早已消失。

### 修复
- **采集任务取消失效（幂等化）**：`POST /api/jobs/crawl/tasks/{id}/cancel` 改为**以数据库状态为准**。
  先尽力发停止信号（`cancel_crawl_task` 只 set Event），只要 `crawl_tasks.status` 仍是 `pending`/`running`
  就落库 `cancelled` + `finished_at`；线程已不在时写入 `error_message`「采集线程已退出（服务重启或异常终止），取消只更新了任务状态」。
  响应体扩为 `{message, was_running, status}`，让调用方能区分「真的停下了」与「只改了状态」
- **僵尸任务永不收敛**：`services/crawl_service.py` 新增 `recover_stale_tasks(db)`，
  `main.py` lifespan 启动时调用，把「DB 说在跑、进程内无对应线程」的差集标成 `failed` + `finished_at` + 中断说明。
  幂等（只碰 `pending`/`running`）、跳过有活线程的、异常只 `logger.warning` 不阻断启动
- **前端取消入口与提示**：`CrawlManager.vue` 取消按钮覆盖 `running` 与 `pending`（排队中也该能停），
  其余状态给删除；提示语改用后端返回的 `message`，不再统一写死「已取消」
- **开发端口与同机项目互相抢占**：本机另一前端项目（`E:\Phase Three\个人求职投递看板`，React）
  跑 vite 默认 5173 并绑 `::1`，本项目绑 `127.0.0.1`，两个进程会**同时启动成功**——
  浏览器按 `localhost` 打开是看板、按 `127.0.0.1` 打开才是本项目，登录态还因 origin 不同互相看不见。
  现固定 `port: 5180` + **`strictPort: true`**（端口被占直接报错，不再静默换号）；
  `CORS_ORIGINS` 默认加 5180（5173 保留）；`e2e/ui_smoke.py` 同步端口，并修掉它写死的
  已删除路径 `.venv\Scripts\python.exe`（改用当前解释器）
- **登录态 localStorage 键加 `zz:` 前缀**：`token`/`username`/`role` → `zz:token`/`zz:username`/`zz:role`。
  当前两者 origin 不同所以侥幸没撞键，但只要端口统一，通用名就会被另一个项目覆盖，
  表现为「莫名掉登录」。与主题键 `zz-theme` 统一命名空间（**老 token 不再被识别，需重新登录一次**）
- **前端文案与配置脱钩**：采集页原写死「选岗位族会自动展开成 3 种写法」，而
  `CRAWL_KEYWORDS_PER_FAMILY` 默认已是 6。改为不写死数字（「按配置，见下方预览」），
  实际个数仍取接口 `crawl_keywords` —— 修掉写死数字与配置不一致的过时提示
- **文档同步**：三份叙事型文档补齐本轮内容 —— 新手学习指南新增**第十五章**（后台任务状态治理，
  含代码走读 / 状态机 / 动手实验 / 自测 6 题），问题记录新增**第十九节**（含 19.9「为什么拖了 5 天」误判时间线），
  AI 学习记录新增 **§3.8 决策红线** 与 **§6.4 踩坑记录**

### 变更
- **登录页图形化 + 固定浅色**：左侧不再出现成段文字
  - 删除能力说明段落、`6 平台直采 / 30 岗位族归一 / 2 双城并算` 指标行与四个文字 pill，改为
    **四个图标**（`Briefcase` / `Document` / `ChatDotRound` / `Location`，名称走 `title` 与 `aria-label`，不占版面）
  - SVG 内的城市名（京 / 杭 / 深）与图注文字一并删除，城市改用**楼群剪影**画在基线下方（压在柱体上会被读成柱上的方块）
  - **登录页固定浅色**：就地覆盖 `--zz-*` / `--el-*` 变量（含易漏的 `--zz-input-bg`，漏了深色系统下输入框会变黑），
    深色主题用户打开登录页也是白底；随之移除主题切换按钮
  - 品牌面由 `#0d0e11` 黑底改为 `#f7faff` 浅蓝底，网格与图纸全部换成蓝线，印章改蓝底白字
- **登录页文案重写**：左侧主张由「把岗位、简历与城市成本放到同一张桌上 / 先看清数据，再做决定 —— 而不是先投一百份简历，再猜哪里值得去」改为
  四字三行 **「岗位有价 / 城市有账 / 决定有据」**（与产品三段一一对应），配一句可核对的能力说明；
  指标改为动作化口径 **6 平台直采 / 30 岗位族归一 / 2 双城并算**；四段能力收成 pill；
  **移除页脚「本机部署 · 数据不出内网」与经纬度装饰**（信息空洞、像自证清白），版面改为上重下轻
- **登录页视觉重做（左侧品牌区与整页背景）**：`views/Login.vue`
  - 左侧从「空面板 + 标语」改成一张**决策图纸**：内联 SVG 画岗位密度柱群（22 根，固定相位生成，刷新不变）、
    穿越柱顶的薪资分位折线、京/杭/深三个采样点（虚线投影 + 城市标注），配坐标轴刻度、图纸网格、四角准星与 `FIG.01` 图注
  - 载入动效：柱子逐根上浮（`transform-box: fill-box` + stagger）、折线 `stroke-dashoffset` 描线、采样点延迟淡入；
    `prefers-reduced-motion: reduce` 时全部静态
  - 整页背景三层：两处极淡光晕定氛围 + 全页 72px 图纸网格（径向遮罩，几乎看不见但有纸感）+ SVG `feTurbulence` 噪点（消除大面积纯色的塑料感）
  - 文案层级：四段功能从 2×2 文字块收成单行 pill（说明放 `title`），并新增 `6 平台 / 30 岗位族 / 2 城对比` 指标行；
    标题高亮由「半透明色块」改成 3px 实线下划线；页脚补坐标与图注，左侧加刻度线
  - 适配：矮屏（`max-height: 820px`）图纸再收一档、手机端直接收起图形只留网格纹理（品牌条仅 260px，塞图必压标题）
- **登录页重做（可用性 / 无障碍 / 适配）**：`views/Login.vue`
  - 字段从「只有 placeholder」改为可见 `<label for>`（失焦后仍知道填什么，读屏也有名字）；
    `autocomplete` 补齐 `username` / `current-password` / `new-password`
  - **就地校验 + 就地报错**：空值/长度先在本地挡掉，服务端错误显示为表单内红色提示条（`role="alert"`），
    不再只靠会飘走的 toast；`api.js` 拦截器新增 `{ silent: true }`，避免同一句话「弹一次 + 表单再写一次」
  - **记住用户名**（`localStorage.zz:login-name`，只存名字不存密码）+ 进页面自动聚焦；CapsLock 开启时给提示
  - Element `el-tabs` 换成自定义分段控件（原下划线横穿整张卡片），补充 `role="tablist"`、`:focus-visible` 焦点环
  - 新增主题切换按钮（登录页不在主布局内，原先只能跟系统偏好）；窄屏时按钮落在深色品牌条上并换成浅色系
  - 响应式：`clamp()` 收缩品牌标题、`max-height: 780px` 矮屏优先保住表单、`≤900px` 品牌区收成抬头避免「先滚一屏才见到输入框」
  - 视觉修正：品牌眼眉/页脚/表单提示原先用等宽字体写中文（会落到宋体、10px 糊成一片），改常规字体并提对比度；
    深色主题下品牌面与背景同为 `#161616` 导致左右无面差，品牌面再压深一档
- **版本号 2.7.0 → 2.8.0**（与原计划的 2.7.1 错开，避免与相邻项目撞号）
- **文档全域同步到当前实现**，本轮统一了几处长期各写各的计数口径：
  - 路由 **66 → 75**（`api/routes/*.py` 装饰器计数：auth 8 / chat 13 / jobs 23 / advisor 9 / recommendation 9 / resume 6 / resume_analysis 3 / upload 2 / log 2）
  - 全量测试 **737、739（两处自相矛盾）→ 793 passed**（`cd backend && python -m pytest tests -o addopts= -q`；`pytest.ini` 的 `addopts=-q` 叠加 `-q` 会吞掉汇总行，故需覆盖）
  - 文档 **18 / 30 份 → 32 份**（`docs/*.md` 实测；另有根目录 5 份）
  - 代码规模 **约 3.8 万行 → 约 5.1 万行**（Python 4.0 万 / Vue+JS 1.1 万，含 tests，排除 `__pycache__`/`node_modules`/`dist`）

### 测试
- 新增 `backend/tests/test_crawl_task_cancel.py` 8 项：孤儿行取消落库、`pending` 可取消、活线程收信号、
  终态 no-op、不存在抛 404、启动回收孤儿、有活线程不回收、终态不动 + 幂等
- 全量 `pytest tests` = **793 passed / 0 failed**（35s）

### 踩过的坑（务必别复现）
- ❌ **用进程内字典判事实**：`_running_tasks` 只是「有谁能被通知」的缓存，真相源是 `crawl_tasks.status`。
  拿缓存判事实的后果是「重启后的任务永远取消不掉，而且接口还返回成功」
- ❌ **不要只改状态不发信号**：真在跑的任务必须同时 `Event.set()`，否则界面显示已取消、后台还在开浏览器
- ❌ **回收逻辑不能碰终态与活线程**：状态机不允许回退，误伤会把正在跑的采集判成中断

## [2.7.0] - 2026-10-30

> 把「薪资」从一个数拆成三个各管一件事的列，并把统计口径统一到**月等效**。
> 起因：`jobs.salary` 存的是逐字原文（`'30-50K·13薪'`），而 `salary_min/max` 只保留了月基薪 ——
> 13/14/15 薪在入库那一刻就被丢掉了，实测 **301/1192 条（25.3%）受影响**，
> 而这些岗位的城市中位数被系统性低估 8%~25%，报告第 2 段却一直写着「发薪月数已折算为月等效」。

### 新增
- **`jobs.salary_months`（年发薪月数）**：NULL = 未知，读取侧兜 12。12 是「没有年终奖信息」，不是 0
- **`parse_salary()` 返回四元组** `(min, max, unit, months)`：`·13薪` / `·20薪` 一并解析。年薪口径（`unit == "年"`）固定回 12 —— 年包总额已是全年实发，再乘 N/12 是重复计算
- **`salary_stats.aggregate()` 做月等效折算**：入池前统一乘 `months/12`，`avg_min/avg_max` 与分位同口径；新增 `months_adjusted`（折算行数）用于披露
- **口径常量 `MONTHS_MIN/MONTHS_MAX = 12/24`**：与 `advisor/contract.PAY_MONTHS_MIN/MAX` 由测试锁死相等；越界一律按 12（12 以下不是「发薪月数」，24 以上基本是正则误吃）
- **存量迁移脚本 `scripts/migrate_salary_months.py`**：默认 dry-run；`--apply` 加列 + 回填；`--rebuild` 已有月数也重算；`--fix-null` 顺带补 `salary_min/max` 为空的行
- **新增两个岗位族（族表 28 → 30）**：
  - `llm_infra`「大模型基础设施」：推理引擎/推理框架/部署/算子/网关/工程化/算力/模型压缩。与 `llm_app` 刻意分族 —— 技能栈（CUDA/vLLM/算子优化）与薪资带都不同，并进去就是把两种口径放进同一个中位数。实测回填 16 条
  - `data_label`「AI 数据标注」：数据标注/标注员/训练师/评测专员/出题/数据质检。薪资多为 5–12K，并进 828 条的 `llm_app` 会把主力族 P50 往下拽。实测回填 11 条
- **AI 开发岗兜底规则**：别名全落空后，若标题同时有「AI 语义（ai/llm/aigc/agent/rag/大模型/智能体/人工智能/生成式）」和「开发职能（开发/研发/工程师/架构）」，归 `llm_app`。补的是「一条条补别名永远补不完」的长尾（实测 36 条）。兜底排在别名之后，且排除「市场/销售/商务/售前/采购/渠道/AE」，所以「AI课程研发」仍归教育、「AI应用产品经理」仍归 AI 产品、「终端AI处理器芯片市场及应用开发AE工程师」不会被吞
- **采集关键词补全（修「按族采集关键词不全」）**：①`CRAWL_KEYWORDS_PER_FAMILY` 从写死的 3 改为配置项（默认 **6**，范围 1–12，env 可调）；②`crawl_keywords` 改为「中文写法优先」取前 N 个（原来按别名表原序，会把小写 `llm应用` 排在 `智能体开发` 前面）；③新增 `family_search_aliases()` 返回族内**全部**可搜写法，`crawl_family_groups` 带上 `all_keywords`（实测「大模型应用」33 种写法 vs 展开 6 个）；④采集页新增「岗位族的其他写法（单勾，按原样搜，不展开）」选项组 + 预览显示「共 N 个」，让长尾写法可见、可按需补，而不是偷偷把请求数翻几倍
- **采集页族候选改为「族表全集」`crawl_family_groups`**：`/api/jobs/filter-options` 新增该字段（30 个族 + 库内条数，按条数降序），采集页改用它、筛选下拉仍用 `job_family_groups`（库内出现过的族）。修的是死循环：新族在库里 0 条 → 不出现在采集候选 → 永远选不到 → 永远采不回来，用户只能手输关键词，而手输的词不会展开（展开只认恰为族名的词）。条数按标题现算（与分组视图同口径），不查 `job_family` 列 —— 列上历史行可能是 NULL，会把「采过 100 条的族」显示成 0 条
- **岗位大类回填脚本 `scripts/backfill_job_family.py`**：默认 dry-run，`--apply` 只补 `job_family IS NULL`（条件重校验，不覆盖采集任务刚写入的值），`--rebuild` 才重算已有值；并补 8 组族别名（`人工智能应用/开发/研发`→llm_app、`鸿蒙`/`ios研发`/`android研发`→mobile、`rtos`/`iot开发`/`智能座舱`/`应用层软件`/`vcu`→embedded、`web应用开发`→frontend、`课程研发`/`课程经理`→education、`人工智能算法`/`算法实习`→algorithm）。实测未归类 **120 → 38 条**（族规则 + 兜底规则一起生效后）；统计页「已排除」口径（要求有薪资样本）**120 → 31 条**
- **解析一致性审计脚本 `scripts/audit_salary_parse.py`（只读）**：用 `jobs.salary` 原文重算，与落库的 `salary_min/max/unit/months` 逐条比对，分类 `unparsed / stored_null / value_mismatch / unit_mismatch / months_marker_missed / months_mismatch / drift`，按平台汇总 + 打印示例，`--strict` 有高严重度问题时退出 1。**迁移只补 NULL，不验证已有数值对不对** —— 不跑这一步就不知道库里「已解析」的值是不是假的
- **`JobPosting.pay_months` + `jobdb.query_jobs()` 返回 `salary_months`**：顾问线回退口径也要折月等效
- **`SalaryStat.months_adjusted`** 随接口下发；统计页副标题与提示、报告 5.3 岗位明细表（新增「发薪月数」列）都披露折算

### 变更
- **启动入口不再由 `DEBUG` 隐式决定热重载**：`python main.py` = 生产形态（单进程、不 reload），开发用 `python main.py --reload`；新增 `--host / --port / --workers`。理由：`DEBUG` 默认 `true`，开发机 `.env` 原样带到服务器就等于生产带 watch 进程跑（内存翻倍、重启窗口内出现半初始化进程接请求），这类事故不报错、只是偶发 5xx
- **无效组合启动前就退出**：`--reload` + `--workers > 1`（reload 只盯得住一个进程）、Windows 上的 `--workers > 1`（uvicorn 多进程依赖 fork）；Linux 多 worker 会打印「jobdb 全局连接 / BM25 单例 / IP 限流滑动窗口都在进程内，N 个 worker = N 份内存 + N 倍限流额度」
- 文档同步：README、`docs/部署指南.md`、`docs/测试记录.md`、`docs/新手学习指南.md`、`docs/AI学习记录.md`、`docs/交接文档.md`、`docs/爬虫交接上下文_v2.2.md` 与 `AGENTS.md` 的启动命令统一为「开发加 `--reload`，生产用 uvicorn」

### 修复
- **13/14/15 薪岗位被按 12 薪统计**：主站统计图、顾问全量统计、顾问回退口径三条链路现在都折月等效。只接前两条的话，同一份报告里「全量统计」（已折算）与「回退混合口径」（未折算）会给出两个中位数
- **看板与平台对比仍在用月基薪**：分组/分桶统计在数据库里做，新增 `job_service._month_equiv()`（`column × coalesce(salary_months, 12) ÷ 12`）接入两处 —— 看板「薪资区间分布」分档、平台对比平均薪资。否则同一页应用里看板（未折算）和统计页（折算）是两个薪资体系；平台对比尤其误导：13 薪的 20K 年包 = 12 薪的 21.7K，按月基薪平均会把「13 薪多」的平台读成给得更少
- **`6000-8000元·13薪` 这类解析盲区**：`salary_min/max` 为 NULL 意味着整条岗位进不了任何薪资统计（不是误差，是消失）。补上「纯数字区间 + 元」分支，`--fix-null` 补回 4 条存量
- **`.venv` 与 conda `jobai` 双环境并存**：仓库根 `.venv` 已删除，统一 `conda run -n jobai`

### 踩过的坑（务必别复现）
- ❌ **`ALTER TABLE ... ADD COLUMN salary_months INT NULL DEFAULT 12` 会把存量行一次性预填成 12**，于是回填脚本的 `current is None` 判据当场失效：dry-run 报「待回填 1192」，加列后 `--apply` 却报「待回填 0」，301 条 N薪 一条都没写进去，看起来「已折算」实际等于没做。未知就留 NULL；已有 `DEFAULT 12` 的库必须用 `--rebuild`
- ✅ 脚本现在会在「原文有 N薪 却 0 行待回填」时明确告警，并在本次新建列时隐式 `--rebuild`

### 测试
- 新增 `test_salary_parser.py::test_salary_months_extraction` 8 项（12/13/20/24 薪、日薪、越界回 12、年薪口径、面议）
- 新增 `test_salary_stats.py`：月等效折算、`months_of` 兜底、月数区间与 `advisor/contract` 相等
- 新增 `test_advisor_graph.py::test_calculator_folds_pay_months_in_fallback`：回退口径必须折月等效（否则 P50 停在 20000）
- 新增 `test_advisor_jobdb_stats.py`：`_summarize_rows` 6 列映射折算、`_from_db` 透传 `pay_months`
- 新增 `test_salary_sql_caliber.py` 3 项：平台均值折月等效、看板分桶折月等效、**SQL 侧与 Python 侧口径对拍**（防两处公式漂移）
- 新增 `test_salary_parser.py::test_audit_classify_flags_inconsistent_rows`：审计分类规则本身（一致 / 0.5% 噪声 / 落库为空 / 数值偏差 / 单位错 / N薪漏填 / 面议）
- 新增 `test_smoke.py` 2 项：`--reload` 只能显式开启（不因 `DEBUG=true` 自动开）、`--reload` + 多 worker 必须启动失败
- `test_advisor_jobdb.py::test_query_jobs_smoke` 补断言：`salary_months ∈ [12, 24]`
- 全量 `pytest tests -q` 739 项通过

### 实测
- 原文月数分布：12薪 891 / 13薪 78 / 14薪 83 / 15薪 73 / 16薪 53 / 17薪 2 / 18薪 5 / 20薪 6 / 24薪 1 —— 带 N薪 共 301 条（25.3%）
- 城市 P50 变化：上海 20000 → 21500、深圳 20000 → 22500、杭州 19500 → 20000、北京 20000 → 20000（带 N薪 80 条但落在中位数两侧）
- 看板分档迁移（月基薪 → 月等效）：10K-15K 257→248、15K-25K 337→329、25K-40K 149→141，差额上移到 40K+ 127 条；即 N 薪岗位整体向上一档，主流薪资带不再被低估
- 平台对比（月等效）：BOSS直聘 1096 条均值 20153–31618；实习僧 29 条 5529–7589（日薪口径，月数 12 不折算）
- `--fix-null` 补回 4 条：`#98/#99 6000-8000元·13薪`、`#104 8000-16000元`、`#204 9000-14000元`
- 一致性审计：1191 条有薪资原文的岗位中 **1190 条与原文完全一致**，`unparsed` / `stored_null` / `unit_mismatch` / `months_marker_missed` 均为 0；唯一不一致是 `#105`（智联原文 `8000-16000元`，库里为 15000~23000，属历史手工行，待确认后修正）

## [2.6.0] - 2026-10-25

> 把「采集完就该能检索到」这条链路补上，并修掉 BOSS 岗位链接全空。
> 起因是一次数仓对账：MySQL 739 条岗位，ChromaDB 只有 636 条，BM25 索引只有 167 条 ——
> **差的 103 条正是新采的，而且没有任何报错**。

### 新增
- **采集完成后自动同步检索索引**：`crawl_service` 入库提交后，增量同步向量库、全量重建 BM25。开关 `RAG_AUTO_SYNC_AFTER_CRAWL`（默认 true）。失败只告警不改任务状态——采集结果已落库，不该因为向量服务不通把任务判成失败
- **向量库增量同步** `sync_jobs_to_chroma(db, incremental=True)`：metadata 写入 `doc_hash`（文档文本 md5），只处理「缺失」或「文本变了」的岗位。739 条全量 embed 要几十秒且绝大多数没变；管理员手动重建仍走全量
- BM25 重建走全量而非增量：纯本地计算无网络，739 条是秒级，而增量维护倒排表容易和 pickle 里的 `doc_ids` 错位

### 修复
- **BOSS 直聘 643 条 `job_url` 全为空（占全库 87%）**：`_boss_job_to_row()` 只读 `job.get("jobId")`，而 BOSS 2024+ 接口已改用加密串 `encryptJobId`，于是 ID 恒空、链接恒空、description 也不带链接。改为多候选键（`encryptJobId` / `encryptJobIdStr` / `jobId`）。影响面：RAG 来源卡片无链接可跳、城市择居 `jobdb` 引用升不到 L3、导出表 87% 的行没有原链接。存量无法回填（加密 ID 不可推导），下次采集 upsert 时自动补齐
- **采集行无 `job_url` 时静默**：`crawl_boss` 收尾打印无链接条数并写 warn 日志，接口再改名也能立刻发现
- **删除岗位后不重建 BM25，稀疏召回返回已删岗位**：`delete_jobs_from_chroma` 只清向量库，而 BM25 是独立 pickle 文件、不会感知 MySQL 的删除。幽灵 job_id 会进入 RRF 融合结果，下游按 id 查 MySQL 查不到 —— 检索质量下降但没有任何报错。四条删除路径（单条 / 勾选批量 / 按条件批量 / 删采集任务级联）现均会重建；**按条件批量只在全部批次结束后重建一次**，不是每批一次（否则等于把整份索引重算 N 遍）

### 变更
- 向量库 `metadatas` 新增 `doc_hash` 字段（老数据首次增量会被判为「变了」重算一次，之后是真增量）
- `crawl_service` 采集完成后多两步（向量 + BM25），失败均不影响任务状态

### 测试
- 新增 `tests/test_crawler_job_url.py` 8 项：加密 ID 优先、老 `jobId` 兼容、两者共存取加密、空串跳过、全缺失如实返回空、description 带链接、其他字段不受影响
- 新增 `tests/test_rag_incremental_sync.py` 9 项：全量不跳过、增量跳过未变化、只补缺失、文本变化重算、老数据无指纹重算、读失败退化全量、空库返回 0、**BM25 重建换新实例**（并发安全）、空库不动单例

### 实测
- 同步前 ChromaDB 636 / MySQL 739 → 首次增量写入 739（老数据无指纹全量重算）→ 二次增量写入 0、跳过 739（幂等）
- BM25 索引 167 篇 → 739 篇（2959 词汇）
- 检索验证：新岗位（id 761/848）进入稠密召回前 20 的第 9、17 位；混合检索 RRF 后位于 16 条候选的第 12 位。**top_k=8 时进不了最终结果**，但真实链路 `build_rag_context` 用 top_k=10 时 **id 771 命中第 7 位**（「北京有哪些大模型应用开发岗位」）。即：索引修复已达成目标，剩余的排序问题是候选同质化（精排分集中在 0.764~0.832）导致的效果调优项，不是缺陷
- 新增 `tests/test_data_availability.py` 6 项端到端守卫：接口 total = 库内条数、相邻页不重叠、最新岗位可查、筛选下拉覆盖库内平台、ChromaDB = MySQL、BM25 = MySQL。**索引落后会直接让测试红**，把「记得同步」变成一条失败的断言
- 匹配链路随索引一起恢复：简历 #6 重跑 `find_matching_jobs` 得 10 条（70.0~88.2），其中新采岗位 **847（AI应用开发实习生-可远程办公）以 77.5 分排第 4**。此前它根本不在候选池里（索引只有 636 条）
- 新增 `tests/test_crawl_rag_sync.py` 7 项**接线**守卫：开关关闭不同步、任务取消不同步、正常路径先增量向量再重建 BM25、混合检索关闭时跳过 BM25、向量失败不阻塞 BM25、BM25 失败不影响已完成的向量同步、两个都失败静默返回。同步逻辑从 `run_crawl_task` 抽成 `_sync_rag_index_after_crawl()` —— 内联时这几个分支无法测，也容易在后续改动中被误删
- 城市择居 `jobdb.coverage()` 实测不受 `job_url` 影响（口径只要求社招/校招 + 薪资达标）：北京 223 / 杭州 158 / 郑州 111 / 上海 79 / 广州 1

## [2.5.1] - 2026-10-25

> 数据完整性修补：查清「各平台 `description` 质量差异」的真实成因，并把一处
> **已经付过访问成本、却把结果丢掉**的浪费修掉。无破坏性变更，无需迁移。

### 修复
- **猎聘详情页正文被丢弃**：`extract_detail_skills()` 一直在访问详情页（为补技能），但正文取出来只喂给 `extract_skills()` 就扔了，导致库里 10 条猎聘岗位 `description` 全为空。新增 `_extract_detail_text_from_page()` 只取「岗位描述区」正文，在同一次访问里落进 `description`。**不额外发请求，风控面不变**
- **正文补充不覆盖已有内容**：仅在原 `description` 为空时写入，列表页已采到的内容保持原样

### 新增
- **API 拦截失败的可诊断日志**：`playwright_base._collect_page_rows()` 降级到 DOM 时打印 `api_url_pattern` 与当前页面地址；拦截到响应但解析出 0 行时单独告警（多半是响应结构变了）。此前只有一句「降级到 DOM 解析」，看不出是接口改了还是没触发

### 变更
- 猎聘详情页日志口径由「技能提取完成」改为「技能补充 N 条、正文补充 M 条」，两个产出分别可见

### 测试
- 新增 `tests/test_crawler_detail_text.py` 12 项：正文只取描述区不取技能标签区、多选择器取最长、短文本回退 `main`、取不到返回空串不崩、单选择器异常不影响其余、技能与正文同次访问一起落、已有描述不被覆盖、技能充足不进详情页、单次访问数不超过 `MAX_DETAIL_PER_RUN`、异常 URL 三种形态

### 已知未闭环（需本机实跑，沙盒不可验证）
- **智联 / 牛客的 API 拦截未命中**：两者都配了 `data_mode="api"` 且解析函数里带了 `jobDesc` / `publishTime`，但库里 20 条智联 `description` 全空、9 条牛客仅 4 字符 —— 说明实际数据全部来自 DOM 兜底，而 DOM 卡片本身不含 JD 正文。定位方法：本机跑一次，看是否打印新增的「API 拦截失败」告警并核对 `pattern` 是否与当前接口一致
- **BOSS 直聘 `description` 中位 63 字符**：列表接口只给岗位亮点，要 JD 必须上详情页。643 条占全库 87%，风控收益比最差，**决定不开**
- **实习僧 `publish_date` 全空**：JD 正文已有（中位 737 字符），发布日期 DOM 里有但未接解析器，留待后续

## [2.5.0] - 2026-10-25

> **破坏性变更**：`job_type` 取值范围由 9 个收敛为 5 个，「远程/合同工/劳务派遣」不再属于该字段。
> 升级必须执行 `python scripts/migrate_job_dimensions.py --apply`（默认 dry-run），
> 它会给 `jobs` 表补 `work_mode` 列并回填——`create_all` 只补表、不会给已有表加列。

### 新增
- **岗位「工作方式」维度** `jobs.work_mode`：现场 / 混合 / 远程。与用工身份正交，`detect_work_mode()` 判定；「远程实习」现在能同时表达为「实习 + 远程」，不再二选一（对标 schema.org `jobLocationType: TELECOMMUTE`）
- **岗位下拉按族分组** `job_family_groups`：`Java开发` / `Java开发工程师` / `服务端开发` 归到「后端开发」组，组内保留原写法。**只分组不合并**——合并成族名会让 `LIKE` 漏掉 Java/Go 岗位（族名只用中文别名，`%go%` 会命中 django）
- **Token 用量与匹配历史**：`GET /api/chat/usage/summary`（总量 + 按模型 + 按天 + 按调用类型；`scope=all` 仅管理员）、`GET /api/resume/match-history`（按「简历 × 岗位」去重）；前端入口在数据总览页头部与简历匹配页
- **发布日期解析** `services/publish_date.py`：ISO / 中文年月日 / 月日补年（跨年归上一年）/ 今天昨天 / N 天前；认不出返回 `None`，**不猜**「上个月」。清理预览下发 `date_basis` 说明「仅 4.4% 岗位可解析，当前按入库时间判断」
- **就绪探针** `GET /health/ready`：探测数据库，不可用返回 503；`/health` 保持纯存活语义（加 `version`）
- 薪资统计新增 `median`（按「月等效中点」取中位数）

### 变更
- **`job_type` 收敛为 5 值**：实习 / 校招 / 社招 / 兼职 / 外包。`全职→社招`、`合同工/劳务派遣→外包`；枚举唯一真源是 `salary_parser.JOB_TYPES`，后端筛选项与前端下拉统一从 `/api/jobs/filter-options` 取
- **城市读侧归一**：筛选项、城市统计、薪资统计统一走 `normalize_city()`，「北京」与「北京市·朝阳区」合并计数；`limit` 移到归并之后；「全国/不限/远程」保留数据但不进城市维度
- **导出截断显式告知**：响应头 `X-Export-Total` / `X-Export-Rows` / `X-Export-Truncated` + CORS `expose_headers`，前端提示「已导出前 N 条（共 M 条）」；导出新增「工作方式」列
- 数据总览薪资分布由 6 条 `COUNT(*)` 合并为 1 条 `CASE WHEN` 分组

### 修复
- **批量删除岗位/删除采集任务会 500**：`match_results.job_id`、`user_behaviors.job_id` 外键为 `NO ACTION`，清理时未先删引用行，抛 `IntegrityError 1451`。新增 `purge_job_references()` 统一处理
- **注销用户失败**：未清理 `user_profiles` / `user_behaviors`，有行为记录时 `db.delete(user)` 报错
- **删除简历留孤儿匹配记录**：先删 `match_results` 再删简历
- **翻页重复/漏行**：`order_by` 补 `Job.id` 作为唯一键兜底（`created_at` 同批采集大量重复）
- **深分页**：`page` 加上界 1000
- **Excel 公式注入防护污染数据**：xlsx 改为把公式类单元格「声明为文本类型」，不再往值里塞前导单引号（CSV 仍用单引号，那是无单元格类型时唯一手段）
- **岗位族漏归**：`family_of` 改三级候选（原样 → 去噪 → 整段删括号），真实库未归族从 139 行降到 78 行，「大模型应用」族从 368 条增至 435 条
- `save_match_results` 改为按 `(resume_id, job_id)` 覆盖，同一份简历反复匹配不再翻倍

### 安全
- `/uploads` 不再整体静态挂载，`uploads/resumes/` 不可匿名 HTTP 访问（简历原件含手机号/邮箱）；只挂 `images/` 与 `files/`
- `/debug` 前端路由与菜单补 `requireAdmin`
- `/api/upload` 加限流 10 次/分（单次 50MB 且无删除入口）
- 简历上传异常不再回传 `str(e)`
- CORS 配 `*` 时自动关闭 `allow_credentials`（规范不允许两者共存）

### 测试
- 新增 `tests/test_job_dimensions.py` 15 项、`test_filter_options_family.py` 7 项、`test_api_standards.py` 6 项、`test_usage_history.py` 7 项、`test_publish_date.py` 23 项、`test_delete_references.py` 5 项（含反向用例：不清理直接删必须抛 `IntegrityError`，证明 SQLite 的 `PRAGMA foreign_keys=ON` 真生效）
- `test_job_family.py` 增 4 项（词序插入、括号噪声、不抢 AI 产品岗、方向不明仍为 None）

## [2.4.6] - 2026-10-24

### 新增
- **存量数据对齐脚本** `scripts/backfill_alignment.py` + `services/data_alignment.py`：把历史行迁移到当前口径（技能归一 + 同岗位合并）。默认 dry-run，`--apply` 才写库；合并保留最新入库的一行、其余行 skills 取并集 / JD 取最长 / 缺失薪资与链接补齐，并把被合并掉的整行先落 `logs/merge_backup_<时间>.json`；可重复执行（幂等）
- **按日期批量删除岗位**：`DELETE /api/jobs/batch` 扩展为支持 `created_from` / `created_to`（单日与日期范围）、`older_than_days`（N 天前清理），可叠加平台/城市/关键词；新增 `POST /api/jobs/batch/preview` 先看命中条数与样例。三条铁律：无条件拒绝（防清库）、日期倒置拒绝、`N 天前` 与日期范围不可混用；删除分批 commit 并同步清理 ChromaDB 向量
- **前端「按日期清理」入口**（岗位库，仅管理员）：指定某天 / 日期范围 / N 天前三选一 + 平台城市限定，必须先预览再删除，确认框显示命中条数与条件

### 修复
- 前端 `JobList` 批量删除按钮在无勾选时禁用（原来可点，服务端 400 后弹错误）
- `api/routes/jobs.py` 删除未使用的 `BaseModel` / `BadRequestException` 导入

### 测试
- 新增 `tests/test_data_alignment.py` 6 项（归一不虚构技能、合并取并集与最长 JD、备份文件、级别/平台不合并、dry-run 不写库）
- 新增 `tests/test_job_batch_delete.py` 8 项（单日、范围、N 天前、无条件拒绝、倒置拒绝、混用拒绝、平台叠加、勾选优先）

## [2.4.5] - 2026-10-24

### 新增
- **岗位实体对齐**（`services/job_family.py`）：28 个岗位族、约 200 条别名，统一回答「名字不一样但其实是同一个岗位」。提供 `family_of` / `same_family` / `canonical_title`（级别 + 族名 + 技术栈，如 `高级后端开发·Java`）/ `level_of` / `specialty_of` / `family_aliases`。匹配用「全局按别名长度降序」，所以 `AI 产品经理` 不会被 `产品经理` 抢走、`大模型算法` 不会被 `大模型` 抢走
- 接入四处下游：入库去重（`crawl_service`）、本地库检索（`advisor/tools/jobdb`）、岗位筛选（`job_service`）、相关性判定（`advisor/relevance`）

### 修复
- **同一岗位重复入库**：去重键从「平台 + 公司 + 标题精确相等」改为「平台 + 公司 + 规范标题」——`Java开发` / `Java开发工程师` / `Java 开发（急招）` 现在算同一条；级别不同（`高级Java开发`）仍分开
- **本地库静默 0 命中**：搜「大模型应用开发」时，库里写成「LLM 应用工程师」「AIGC 应用开发」的岗位此前查不到，链路静默降级成联网搜索；现在按族内前 3 个中文别名扩展 LIKE
- **岗位筛选漏同义岗位**：选「后端开发」不再只出标题含「后端开发」的行，`Java开发`/`服务端开发` 同族岗位一并出现
- **相关性误判**：`产品经理` vs `产品运营`、`后端开发` vs `后端销售` 判为同类。改为岗位族优先（同族直接相关；一方属销售/运营/客服/行政族时直接不相关；技术族之间保留词组逻辑，避免「大模型应用开发」召回算法岗时被误杀）

### 测试
- 新增 `tests/test_job_family.py` 37 项：跨写法同族（后端各语言/大模型应用/算法各方向/AI 产品）、必须分开的 5 对、级别不合并、噪声与城市括号合并、外语标签不外溢（`Java讲师` 不打 Java 标签）、未知族兜底、筛选条件扩展、入库去重（含高级岗不被吞）

## [2.4.4] - 2026-10-24

### 安全
- **上传类型白名单**（第 32 轮）：`POST /api/upload/file` 此前只校验大小、不校验类型，落盘名沿用原扩展名；而 `backend/uploads` 由 `StaticFiles` 挂到同源 `/uploads` —— 上传一个 `x.html` 即得到一个同源可执行页面（存储型 XSS）。现按「图片 / 附件」两套白名单校验（新增配置 `UPLOAD_ALLOWED_FILE_EXTS`，默认 pdf/doc/docx/xls/xlsx/ppt/pptx/txt/md/csv/zip），无扩展名一律拒绝；`/uploads` 响应补 `X-Content-Type-Options: nosniff`

### 修复
- **登录态不刷新**：`App.vue` 的 `computed(() => checkIsLoggedIn())` 没有任何响应式依赖，登录成功后头部仍显示「登录」、管理员「采集管理」菜单不出现，必须 F5。改为 `utils/auth.js` 暴露 `authVersion` ref，`saveAuth/clearAuth` 自增，组件 computed 读取它建立依赖
- **回答完成后参考岗位卡片消失**：`Chat.vue` 的 `done` 分支未挂 `sources`（`stopStreaming()` 挂了），正常完成丢卡片、刷新后又出现；现两条路径一致
- **城市择居错误文案**：5 处 `服务返回 500` 改为 `httpErrorText()` 翻译（400/401/403/404/5xx 各给原因与下一步），对应 gap-list 细节级 #33 挂账清零

- **导出可用性与注入**：CSV 补 UTF-8 BOM（中文 Excel 不再乱码）；所有单元格经 `_safe_cell()` 转义 `=`/`+`/`-`/`@` 开头的内容（CSV 与 xlsx 均防公式注入）；导出改用 `model_copy` 副本，不再就地改写调用方 `page/page_size`；超过 10000 条时写 `warning` 日志

### 测试
- 新增 3 个守卫测试文件共 16 项：`test_upload_whitelist.py`（危险扩展名/无扩展名拒绝、白名单放行）、`test_export_safety.py`（BOM、公式转义、入参不被改写、截断留痕、xlsx 单元格回读）、`test_frontend_contracts.py`（登录态依赖、authVersion 自增、done 分支 sources、错误文案人话）

## [2.4.3] - 2026-10-24

### 新增
- **城市择居契约层（S0 契约冻结）**：`services/advisor/contract.py` —— 6 个核心对象（Money / Provenance / JobSample / CostSample / RunResult / Report）、8 条不变式、7 条状态迁移，以及全部阈值的**唯一定义处**（达标线 3、独立域名 3、预算 50/240s/32·16·20、可信度 0.50/0.25/0.25、分档 0.90/0.60、封顶 0.5）
  - 同时裁决 3 处跨文档冲突：质量分取四维 `0.40/0.30/0.20/0.10`（非旧版五维）、成本多源取 **3** 个独立域名（非 2）、预算取**三上限**（非双上限）
- **能力层 8 个纯函数模块**（零 IO / 零 LLM，同输入两次逐位一致）：
  - `calc.py` 单位反推五步 + 月等效 + P25/P50/P75 + 租金分组 + 消费篮子 + 总额扣居住项 + 可支配 + 差额恒等式
  - `provenance.py` 五级 L0–L4 + 数值回验变体表（`7-8k` / `7,000-8,000` / `30-36万`）+ 每步独立白名单 + 公司名三级匹配
  - `gates.py` 三道闸门（白名单 → 链接存活三态 → 数值回验，含补爬一次）
  - `confidence.py` 短板封顶（等级取总分与最弱维度的较低者，复用同一分档线）
  - `caliber.py` 口径字符串与校验规则**同源** + 合并去重 + 冲突裁决 + **去重之后**的数量校验
  - `budget.py` 节点/墙钟/调用三上限 + 重做三条件门禁（`retry_blocked_budget`）
  - `dispatcher.py` 四优先级路由 + 启动断言（全 pending 不得出报告）+ 假完成检测
  - `delivery.py` 5 道 Gate + `min(score, 0.5)` 二元门槛；`value_add.py` bootstrap 概率 / 区间 / 翻转阈值 / 分位交叉表；`relevance.py` 同义词组 + 一票否决词（质量分与 G4 共用）
- **56 项守卫测试**（`tests/test_advisor_contract.py`）：8 条不变式、7 条状态迁移、10 条自检断言的期望值、三道闸门三类反例、Gate 封顶、预算门禁
- **自检新增 AC-30**：参考实现与 backend 真实实现逐条对拍，防止「自检永远 PASS、线上永远算错」

### 新增（S1 主链路）
- **报告 8 段**（`report_sections.py`）：只有第 4、7 段由 LLM 写，其余 6 段的数字与表格全部代码生成；第 3 段（可信度）强制排在第 5 段（对比表）之前
- **旧状态 → 新契约桥**（`graph/bridge.py`）：每城映射成 `RunResult`（含 `breakdown`），旧模型的 `0` 还原为 `None`（缺失不是 0）
- **N11 交付自检**：`reporter_node` 出报告 → 跑 5 道 Gate → 把结论写回第 8 段；Gate 结论随 SSE / status 下发（`gate_result` / `self_score`）
- **可信度收口**：`reporter._confidence` 的等级判定与短板封顶改由 `confidence.evaluate` 决定，分档线只在 `contract` 定义；删除 `SCORE_STRONG` / `SCORE_MEDIUM` / `_LEVEL_RANK` 等重复常量与 3 个被取代的旧表格函数
- **10 项离线验收**（`tests/test_advisor_report_sections.py`）：假数据出 8 段、数字可复算、G2 拦下未回验引用并封顶 0.5、租金缺失不按 0

### 新增（S2 采集层溯源与预算）
- **预算三上限真正生效**：`tools/search`（32）、`tools/crawl`（20）、`llm.chat_json/chat_text`（16）在调用前记账；`map_cities` 显式把同一个 `Budget` 传进两城并行子线程 —— `ThreadPoolExecutor` **不继承**线程本地作用域，不传就等于并行那段完全不记账
- **调度预算优先**：`pick_step_node` 触顶直接返回 `current_step=-1` 收尾，并在报告第 2 段写明「因超出预算（哪一项上限）提前结束」
- **三道闸门接入采集**：岗位与成本引用改为带 `verify_level`（L0–L4）。白名单外的链接**剥链接 + 标估值**；数值在搜索摘要/候选区间命中 → L3/L4，未命中 → L1/L2。成本侧顺带把候选区间传给回验（摘要常写「1800-2200」而非「2000」）
- **新增 `tools/linkcheck.py`**：三态判定（404/410/451 判死，403/405/401/429 与 5xx 为**无法判断**，不误杀）、TTL 缓存、单次最多校验 16 个新链接、`LINK_CHECK_ENABLED=false` 可整体关闭
- **引用计数口径**：估值说明行（无 url）不计入 G2，报告第 8 段单列「另有 N 项为估值/无来源」；`verify_level ≥ 3` 才允许计入有效引用
- **测试**：五级矩阵 7 种组合、链接校验总降级、编造链接剥离并标估值、4 条 L3 让 G2 通过

### 新增（S3 信源加固）
- **多搜索源**：`SEARCH_APIS=tavily,duckduckgo` 逗号分隔、按序 **failover**（前一个返回空就切下一个），每条结果带 `engine` 字段。单源的真实风险不是慢，而是「一个源限流 → 整条链路降级成估值，报告照出但数字全是猜的」
- **可选合并**：`SEARCH_MULTI_SOURCE=true` 时合并所有可用源的结果（召回更全，按次消耗配额）
- **不浪费预算**：先判可用性（没 Key 的付费源 / 没装包的依赖）再记账，跳过的源不扣调用次数
- **招聘站定向扩到两站**：`site:zhipin.com` + `site:zhaopin.com`，不再单押一家（一家改版或反爬收紧就整条断供）
- **报告第 8 段新增「8.2 信源构成」**：按域名列出引用条数与其中 L3+ 条数，回答「数据来自哪里」；后续小节顺延为 8.3 失效说明 / 8.4 交付自检 / 8.5 执行记录
- **可观测**：健康检查与启动日志显示完整搜索源列表；`.env.example`、部署指南同步配置说明

### 变更
- **可支配收入口径锁定税前，删除税后实现**：移除 `calc.net_salary` 与整套税率表 / 社保 / 公积金参数。税后依赖社保基数、公积金比例与专项附加扣除，城市 / 公司 / 个人差异极大，一刀切近似只会给出「精确到元」的假结论。报告只声明「口径为税前，不折算五险一金与个税」，**不给具体扣减比例**（差异因人因城而异，写死一个百分比同样是假精度）；`breakdown` 键名由 `net_p25/50/75` 改为 `salary_p25/50/75`，`disposable()` 参数同步改名

### 说明
- **S1 已完成 N10/N11**（报告与交付自检）。**N5 调度与 N8 计算仍走旧节点**：`graph/state.py` 的 `is_estimated`、两态 `status`、`current_step=-1` 语义未替换 —— 按「先契约后节点」推进；采集层不动则预算计数无处记账，强接 `dispatcher` 会得到一个永远不触顶的假开关
- 旧引用一律标 L1（无回验），因此 **G2 必然未通过、`self_score` 封顶 0.5** —— 这是诚实结果，不是回归
- 自检现状：`PASS 12 / FAIL 0 / NOT RUN 19`（31 项；19 条需接入系统才能跑，与《测试与自检报告》D5 的诚实清单一致）

## [2.4.2] - 2026-10-23

### 修复
- **网页聊天的思考开关一直关不掉**：`_build_payload`（配额下限 + `QWEN_EXTRA_BODY`）只被同步的 `chat` / `chat_stream` 调用，而**网页 SSE 主链路走的是基类 `chat_stream_async`** —— 结果是「网页关不掉 thinking、Agent 的同步链路反而关得掉」，同一 provider 两条路径行为不同。`QwenProvider` 补上异步覆盖，三条路径共用同一份请求体
- **`QWEN_EXTRA_BODY` 只留了口子没插钥匙**：`.env` 从未配置，`_extra_body()` 永远返回 `{}`。实测（50178 vLLM + Qwen3.8-27B-FP8）只有 `chat_template_kwargs.enable_thinking` 生效（reasoning_tokens 43 → 0），顶层 `enable_thinking` 被**静默忽略**，故按前者落地
- **视觉模型名两个入口各说各话**：`AVAILABLE_MODELS` 写死小写 `qwen2.5-vl-32b-instruct`，`get_model_config("qwen_vl")` 却用 `.env` 的大写名，同一台 vLLM 收到两个不同 id（大小写敏感会 404）。改为单一来源 `QWEN_VL_MODEL`
- **配置缺失抛裸 `ValueError` 变 500**：`get_model_by_name` 的兜底改 `ExceptionFactory.config_missing()`（`ConfigException` 503），用户看到「没有任何可用的 LLM 凭证」而不是「服务器内部错误」
- **Qwen 同步超时 120s / 异步 180s 不一致**：统一为 `TIMEOUT=180`，推理模型不再「换个入口就超时」
- **Agent 工具判定配额与下限相等（假保护）**：`TOOL_DECISION_MAX_TOKENS` 与 `MIN_MAX_TOKENS` 都是 1024，兜底后仍是同一配额；提高到 2048

### 新增
- **LLM 并发闸门**（`services/llm/concurrency.py`）：`asyncio.Semaphore` 限制**同一瞬间**在跑的模型调用数，`LLM_MAX_CONCURRENCY`（默认 4，0 = 关闭）+ `LLM_QUEUE_TIMEOUT`（默认 15s，超时返回 429）。IP 限流管「每分钟多少次」，闸门管「同一瞬间几个在跑」
  - RAG 链路挂在 `call_llm_stream_async`；**Agent 不走它**（整段在专用线程跑同步调用，一次请求 2~N 次模型调用），在 `chat.py` 的 `use_agent` 分支最外层整段预约
  - 槽位必须在**事件循环里**持有：Agent 线程内 `get_running_loop()` 不可用，跨线程 acquire 会直接炸
  - SSE 的 `except` 分支改为透传 `AppException.message`，429 不再被压成「AI 回复失败」
- **`QWEN_VL_ENABLED`**（默认 false）：50179 实测带 key / 不带鉴权头**都返回 401**（网关层未开通），`available` 不再只看 `QWEN_API_KEY`，前端不会再把视觉模型显示成可选
- **`QWEN_VL_EXTRA_BODY`**：视觉端独立的额外字段，避免文本端的思考开关注入 Qwen2.5-VL 的 chat template（该模板不认，可能 400）
- **15 项守卫测试**：异步/同步 payload 一致、SSE `data:{…}` 无空格帧、VL 不继承文本端开关、视觉模型名单一来源、闸门限流/排队超时/异常释放/换循环重建、Agent 分支预约、配置异常 503

### 变更
- `AVAILABLE_MODELS` 的视觉项名称改为跟随 `.env`（`QWEN_VL_MODEL`），`VISION_MODEL` 同源
- 前端禁用模型的标签由「（未配置）」改为「（暂不可用）」—— 视觉模型是凭证可用、网关未开通，说成没配置是错的

## [2.4.1] - 2026-10-21

### 变更
- **文档全面同步「名称 + 定位」**：项目已更名「智择 ZhiZe · AI 求职与城市择居决策平台」，但 14 份 `docs/*.md` 里有 6 份仍在用旧名旧定位（「学生实习岗位采集与分析系统」「AI 岗位智能分析系统」只说采集与问答）。统一为规范名称 + 四段决策链定位（岗位洞察 → 简历匹配 → 智能问答 → 城市择居），历史说明保留并显式标注「曾用名」

### 修复
- **`main.py` 版本号漂回 2.2.0**：实际已到 v2.4.0（同类问题第 1 轮修过一次）。README badge、AGENTS.md 简介同步到当前版本
- **文档技术事实过期**：README / AI学习记录 / 汇报大纲里的 LLM 仍写「仅 MiMo」、Rerank 仍写「sentence-transformers + bge-reranker-base」、Embedding 仍写 `bge-base-zh-v1.5` —— 实际已切 DeepSeek 默认、精排走 BGE `/v1/rerank`、向量为 `BAAI/bgem3`（1024 维）

### 新增
- **文档口径守卫测试**（`tests/test_docs_consistency.py`，56 项参数化断言）：`main.app.version` = CHANGELOG 最新 = PROGRESS 当前版本 = README badge；每份文档必须出现规范名称与四段定位；退役名称只允许出现在「曾用名」说明行

## [2.4.0] - 2026-10-20

### 修复
- **RAG 精排（rerank）长期是死代码**：`HYBRID_SEARCH_ENABLED=True` 时混合检索成功即 `return`，rerank 分支永远走不到，而 docstring 一直写着「两阶段检索」。改为调用 BGE 服务的 `/v1/rerank` 端点（实测可用），**不引入 sentence-transformers + torch（约 2GB）**；两条召回路径最终都过精排，候选多取一倍留重排余量；新增 `RERANK_ENABLED` 开关，失败自动降级
- **健康检查会加载 600MB 模型**：`get_chroma_stats` 原先调用 `_load_reranker()`，一次探活可能把服务卡几十秒，改为只读配置
- **城市名多写法撑出重复行**：新增 `services/advisor/data/cities.py` 做归一化（空白/全角/行政区划后缀/别名），三个 reducer 改用规范名做 key 并同步模型字段；修复「杭州」与「杭州市」在对比表里占两行、其中一行字段为 0
- **`init_db` 漏建表**：原先逐个 `from models.xxx import`，漏了 `token_usages` / `resumes` / `user_profiles` 等；改为 `import models` 走唯一注册表

### 新增
- **研究历史落库**：`research_reports` 表（结构化 incomes/costs/jobs/citations 单独存 JSON）+ `GET /api/advisor/reports`、`GET /api/advisor/reports/{id}`；前端择居页新增「历史报告」抽屉，可回看与载入。存库失败不阻断报告返回
- **城市主数据审计**：`python -m services.advisor.data.audit` 输出非城市脏值、未收录城市、写法不一致、有先验无岗位四类问题；首次运行发现「全国」6 条与 34 城零岗位
- **非城市取值排除**：`cities.NON_CITY` + `is_city_value()`，「全国」这类真实岗位不再污染城市维度统计
- **LangGraph 编排 mock 测试**：分流、4 步调度、低分重做上限、缺数据兜底，无需联网与付费搜索
- **UI 冒烟补 city-research**：新增页面渲染 + 历史抽屉交互断言

## [2.3.0] - 2026-10-20

### 变更
- **SSE 真异步**：聊天流式改 `AsyncClient`，等待 token 不再占线程；线程池上限可配；落库改独立 Session；Agent 用专用线程 + 队列桥接（详见 PROGRESS.md 迭代第 23 轮）

## [2.2.0] - 2026-10-20

### 新增
- **系统重定位**：更名「智择 ZhiZe · AI 求职与城市择居决策平台」
- **城市择居研究并入**：`services/advisor/` 多智能体子模块 + `POST /api/advisor/research`（SSE）+ 前端页面与导航入口
- **城市等级成本先验**：拦住「郑州租金 12240 元」这类荒谬 LLM 估值

> 2.2.x 系列（岗位数据回流本地库、DeepSeek 接入、鉴权与并发保护等）详见 `PROGRESS.md` 的版本更新记录。

## [2.1.0] - 2026-07-31

### 修复
- **牛客网爬虫字段缺失**：新增 `_parse_job_info_items()` 拆分 `.job-info-item` 管道分隔文本（按 "|" 分割），33 城市白名单 + 学历/经验关键词匹配，修复公司/城市/学历/经验/技能 5 个字段缺失（F12 5 卡片验证：拼多多/联想/蚂蚁/京东/小米）
- **实习僧字体反爬**：fontTools 解析 woff 字体 cmap 表建立动态映射（98 字符），还原薪资/经验/规模加密字段；详情页深度采集时重建字体映射
- **BOSS 登录态误判**：改用页面元素检测（用户头像/登录按钮）替代 URL 判定；无条件加载 Cookie 文件；修复 `expiry`/`expires` 字段名兼容；只保留 `zhipin.com` 域名 Cookie
- **预热登录误判**：`login_only` 增加 20 秒最小等待时间，记录稳定初始 URL，基于登录标识（头像/用户菜单）+ URL 真实变化双重判定，避免首页弹窗登录立即误判成功
- **Windows 线程兼容**：`asyncio.WindowsProactorEventLoopPolicy()` 解决子线程中 Playwright `NotImplementedError`（SelectorEventLoop 不支持子进程）

### 新增
- **验收演示 PPT 生成器**：`scripts/gen_acceptance_ppt_v3.py`，30 页，含牛客网管道解析详情页（真实 DOM 数据流 + 修复前后对比）

## [2.0.0] - 2025-07-30

### 新增
- **Prompt 模板配置化**：所有 system prompt 集中到 `PROMPT_TEMPLATES` 字典，`get_prompt()` 支持变量填充
- **多轮上下文检索**：`multi_turn_query()` 将最近 N 轮历史拼接到检索 query
- **HyDE 查询重写**：LLM 生成假设性文档用于 embedding 检索（`RAG_HYDE_ENABLED` 开关）
- **Agent Function Calling**：ReAct 模式，支持 `search_jobs`、`count_jobs`、`salary_stats` 工具
- **Agent 模式开关**：前端 `el-switch` 切换 RAG / Agent 模式
- **新增 API**：`GET /api/chat/agent/tools`、`GET /api/chat/rag/enhancements`

### 修复
- `salary_parser`："18000-38000K" 被解析为 18,000,000（数字 >= 1000 时不再 ×1000）
- `agent_service._parse_tool_call`：嵌套 JSON 解析失败（改用贪婪匹配 + 从后往前收缩）
- `enhancements.multi_turn_query`：单条历史消息不拼接（只要有历史就拼接）
- `config.get_prompt`：变量缺失时 `{rag_context}` 占位符泄漏给 LLM（改为 re.sub 清理）

## [1.2.1] - 2025-07-28

### 修复
- 404 兜底路由重定向到 /dashboard
- 路由级权限守卫（`meta.requireAdmin`）
- 日志按天轮转（`TimedRotatingFileHandler`，midnight，backupCount=0）
- 隔夜重启归档（跨天日志文件主动归档）
- ChromaDB 向量维度冲突（384 vs 768）

## [1.2.0] - 2025-07-20

### 新增
- **反检测增强**：`playwright-stealth` + 4 套设备画像 + 贝塞尔曲线鼠标轨迹
- **两阶段 RAG**：向量召回 Top-20 + bge-reranker-base 精排 Top-K
- **字段加权 Embedding**：职位名×3 + 技能×2 + 描述×1 + 公司/城市×1
- **LLM Provider 抽象层**：`BaseLLMProvider` + `MiMoProvider` + 工厂模式
- **异常工厂**：25+ 语义化静态方法 + 12 个业务异常类
- **Token 用量监控**：`token_usages` 表记录 prompt/completion tokens
- **SSE 事件协议**：typed events（token/sources/done/error）+ 前端渲染
- **多模态**：图片上传 + base64 视觉模型支持
- **字段标准化**：薪资/学历/经验/公司规模统一规范化
- **断点续爬**：爬虫 checkpoint 持久化 + Cookie 健康检查

## [1.1.0] - 2025-07-10

### 新增
- 模型切换（mimo-v2.5 / mimo-v2.5-pro）
- 文件和图片上传
- 多模态对话
- 日志系统（文件 + 数据库双写）
- 推荐问题（空会话 6 个 / 有历史 3 个）

## [1.0.0] - 2025-07-01

### 新增
- 初始版本发布
- 6 平台爬虫（BOSS、猎聘、牛客、实习僧、智联、前程无忧）
- RAG 智能问答（ChromaDB 向量检索）
- 仪表盘 6 图表
- 用户认证（JWT + bcrypt）
- 岗位筛选（8 维度）+ 数据导出
