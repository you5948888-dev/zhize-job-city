# AGENTS.md

> AI 助手（Cursor / Claude Code / Trae / GitHub Copilot 等）协作指南
> 当你打开这个仓库时，请先读这份文件 + [docs/AI学习记录.md](file:///E:/job-analysis-system/docs/AI学习记录.md)，能大幅提高你的工作效率。

## 1. 项目一句话简介

**智择 ZhiZe · AI 求职与城市择居决策平台**（当前版本见 [PROGRESS.md](PROGRESS.md)）——覆盖求职决策的完整链条：

1. **岗位洞察**：6 平台爬虫 + 结构化落库 + 技能/薪资/城市统计
2. **简历匹配**：PDF/Word 解析 + 岗位匹配打分 + 按 JD 优化
3. **智能问答**：混合检索（1024 维中文向量 + BM25 + RRF）+ Agent Function Calling + HyDE 重写，回答附带可追溯的参考岗位
4. **城市择居**：LangGraph 多智能体研究，采集两城岗位/租金/消费，算可支配收入并出对比报告

> 早期定位是「岗位采集与分析」，现已扩展为决策支持平台。涉及城市研究的代码在 `services/advisor/`，
> 它是一个独立的 LangGraph 子图，通过 `/api/advisor/research`（SSE）对外服务。

## 2. 技术栈速查

| 层 | 技术 |
|---|---|
| 后端 | Python 3.12（conda env `jobai`）, FastAPI, SQLAlchemy 2.0, Pydantic v2 |
| 数据库 | MySQL 8.0 |
| 向量库 | ChromaDB (本地持久化, cosine 距离) |
| LLM | MiMo-v2.5 / MiMo-v2.5-pro（通过 `services/llm/` Provider 抽象层） |
| Rerank | BGE 服务 `/v1/rerank`（`RERANK_ENABLED` 开关，失败自动降级；**不引入** sentence-transformers + torch） |
| 爬虫 | Playwright + playwright-stealth + DrissionPage |
| 前端 | Vue 3, Vite, Element Plus, ECharts |
| 部署 | Uvicorn + (前端静态托管) |

## 3. 目录结构（必须熟悉）

```
job-analysis-system/
├── backend/                       # Python 后端
│   ├── main.py                    # FastAPI 入口 + 全局异常处理器
│   ├── core/
│   │   ├── config.py              # ★ 所有配置项（看 .env 字段名）
│   │   ├── deps.py                # FastAPI Depends（鉴权、DB session）
│   │   ├── security.py            # JWT + bcrypt
│   │   └── exceptions.py          # ★ v1.2 异常工厂 + 12 业务异常类
│   ├── api/
│   │   ├── routes/                # 路由：auth / chat / jobs / upload / log
│   │   └── middleware/logging.py  # 请求日志中间件
│   ├── models/                    # SQLAlchemy ORM (含 token_usage v1.2)
│   ├── schemas/                   # Pydantic 校验
│   ├── services/
│   │   ├── chat_service.py        # ★ RAG 问答 + SSE 事件分类（v1.2 改造）
│   │   ├── agent_service.py       # ★ v2.0 Agent Function Calling
│   │   ├── llm/                   # ★ v1.2 LLM Provider 抽象层
│   │   ├── rag/                   # ★ v1.2 RAG 两阶段检索 + 字段加权 embedding + v2.0 HyDE/多轮上下文
│   │   ├── crawlers/              # 6 平台爬虫 + 反检测四层策略
│   │   ├── field_normalizer.py    # ★ v1.2 字段标准化（薪资/学历/经验/规模）
│   │   ├── salary_parser.py       # 岗位类型检测（v1.2 增强）
│   │   └── ...                    # 其他业务服务
│   ├── database/                  # init_db / session
│   └── .env.example               # 环境变量模板
├── frontend/                      # Vue 3 前端
│   └── src/views/                 # 页面：Chat / JobList / Statistics / CrawlManager ...
├── docs/                          # 中文文档（择居需求/设计只留《城市择居_需求分析与实现》）
├── AGENTS.md                      # AI 协作指南（本文件）
├── CHANGELOG.md                   # 版本变更记录
└── PROGRESS.md                    # 进度记录
```

## 4. 给 AI 的关键提示

### 4.1 修改 LLM 相关代码（v1.2 变化大）
- ✅ **模型名全小写**：`mimo-v2.5` / `mimo-v2.5-pro`（不是 `MiMo-v2.5`）
- ✅ **API URL**：`https://token-plan-cn.xiaomimimo.com/v1/chat/completions`
- ✅ **流式响应可能含空 choices chunk**（推理阶段），解析时务必先判空
- ✅ **v1.2 起走 Provider 抽象层**：不要在 `chat_service.py` 直接 `import httpx` 调用 MiMo，改用 `from services.llm.provider import get_provider`
- ✅ **新增模型只需**：在 `services/llm/` 新增 provider 文件 + 在 `_PROVIDERS` 注册表注册一行
- ✅ **覆盖 `chat_stream_async` 时请求体必须走 `_build_payload`**：基类那份自己拼 payload，
  既没有配额下限也没有额外字段，而**网页 SSE 主链路走的正是异步路径** ——
  Qwen 曾因此出现「网页关不掉 thinking、Agent 的同步链路关得掉」
- ✅ **Qwen 关思考用 `QWEN_EXTRA_BODY`**：vLLM 只认 `{"chat_template_kwargs": {"enable_thinking": false}}`，
  顶层 `enable_thinking` 会被**静默忽略**（实测 reasoning_tokens 43 → 0 才算生效）。
  视觉端用独立的 `QWEN_VL_EXTRA_BODY`（默认空）—— 该参数进 Qwen2.5-VL 的 chat template 可能 400
- ✅ **Agent 工具判定配额必须严格大于 provider 下限**：两者都是 1024 时「保险」等于没加

### 4.2 修改数据库
- ✅ 项目用 **MySQL**（不是 SQLite），连接信息在 `core/config.py`
- ✅ 修改 `models/` 后必须 `python -m database.init_db` 重建表
- ✅ 表名是**复数**：`users` / `conversations` / `messages` / `jobs` / `token_usages` / `research_reports`
- ✅ **v1.2 新增 token_usages 表**，重建数据库时注意
- ✅ **采集关键词展开数是配置项**：`CRAWL_KEYWORDS_PER_FAMILY`（默认 6，范围 1–12）。调大覆盖更多长尾写法，但请求数近似 ×N，反爬风险同比上升；族内**全部**写法由 `family_search_aliases()` 给出，采集页「其他写法」组里可单勾（按原样搜、不展开）。**不要靠往别名表塞词来解决覆盖问题** —— 那会让预览与实际请求脱节
- ✅ **采集页的族候选与筛选下拉故意不同源**：采集页用 `crawl_family_groups`（族表**全集**，含库里 0 条的族），筛选下拉用 `job_family_groups`（仅库内出现过的族）。别把两者合并成一份 —— 筛选给 0 条的族会筛出空列表（像 bug），而采集不给 0 条的族就形成死循环：新族不出现 → 选不到 → 永远采不回来
- ✅ **族表 30 个，分族按「技能栈能否互换」而不是「名字像不像」**：`llm_infra`（推理/部署/算子/网关）与 `llm_app`（RAG/Agent 应用）刻意分开，`data_label`（标注/评测/训练师，5–12K）单独成族 —— 并进去就是用异质样本污染主力族的中位数
- ✅ **AI 开发岗有兜底规则**（`_ai_dev_fallback`）：别名全落空后，「AI 语义 + 开发职能」→ `llm_app`，并排除「市场/销售/商务/售前/采购/渠道/AE」。新增别名时注意它排在别名之后，不会抢走 `AI课程研发`（教育）和 `AI应用产品经理`（ai_pm）
- ✅ **改了 `job_family` 规则必须回填存量**：`scripts/backfill_job_family.py`（默认 dry-run，`--apply` 只补 NULL 不覆盖，`--rebuild` 才重算已有值）。`jobs.job_family` 是入库时算一次存下的（统计要在 SQL 里 GROUP BY），规则一改，旧行的族就停在旧规则上；NULL 行会被「大类 × 城市」统计**直接排除**，只留一句「已排除 N 条」，用户看不出少了什么
- ✅ **v2.4.0 新增 research_reports 表**（城市研究历史），`init_db` 已改为 `import models` 走唯一注册表，加新模型只需改 `models/__init__.py`

### 4.2.1 薪资口径：月基薪 → 月等效（v2.7.0）

- ✅ **三列各管一件事**：`jobs.salary` 是逐字原文（`'30-50K·13薪'`）、`salary_min/max` 是**月基薪**（元/月）、`salary_months` 是**年发薪月数**
- ✅ **折算只在 `services/salary_stats.aggregate` 做一次**：月等效 = 月基薪 × `salary_months` ÷ 12。调用方（`job_service.get_salary_stats` / `advisor/tools/jobdb.stats_jobs`）只负责把 `salary_months` 传进去，**不要自己先乘一遍**（会乘两次）
- ✅ **`salary_months` 为 NULL = 未知**，读取侧兜 12（`Job.to_dict` / `salary_stats.months_of`）。12 是「没有年终奖信息」，不是 0
- ❌ **加列时不要写 `DEFAULT 12`**：实测踩过——`ADD COLUMN ... DEFAULT 12` 把 1192 行一次性预填成 12，回填脚本的 `current is None` 判据当场失效，301 条带 N薪 的岗位一条都没回填，看起来「已折算」实际等于没做。未知就留 NULL
- ✅ **存量迁移脚本**：`scripts/migrate_salary_months.py`（默认 dry-run）
  - `--apply` 加列 + 回填；`--rebuild` 已有月数也重算（DDL 带过 DEFAULT 的库必须用它）；`--fix-null` 顺带补 `salary_min/max` 为空的行（`6000-8000元·13薪` 这类解析盲区，此前整条岗位进不了任何统计）
  - 收尾会打印原文月数分布与「带 N薪 占比」，`named > 0 但待回填 = 0` 时明确告警
- ✅ **回填后必须跑一次解析一致性审计**：`scripts/audit_salary_parse.py`（只读）用原文重算并与落库的 min/max/unit/months 比对，分类 `unparsed`（有数字却解析不出）、`stored_null`、`value_mismatch`（>1%）、`unit_mismatch`、`months_marker_missed`（原文有 N薪、库里仍 12）、`months_mismatch`、`drift`（≤1% 噪声）。迁移脚本**只补 NULL，不验证已有数值对不对** —— 不跑审计就不知道库里那批「已解析」的数值是不是假的。`--strict` 时有高严重度问题退出 1
- ✅ **年薪口径固定回 12**：`salary_unit == "年"` 的年包总额已是全年实发，再乘 N/12 是重复计算（`parse_salary` 已按此处理）
- ✅ **三条链路都要折**：主站统计图、顾问全量统计、顾问**回退口径**（`calculator_node` 里 `calc.monthly_equiv(j.salary_min, j.pay_months)`）。只折前两条时，同一份报告里会给出两个中位数，而第 2 段写着「发薪月数已折算为月等效」
- ✅ **SQL 侧也要折**：分组/分桶/求均值在数据库里做，用 `job_service._month_equiv(column)`（`column × coalesce(salary_months, 12) ÷ 12`）。已接看板「薪资区间分布」分档与「平台对比」平均薪资 —— 否则同一页应用里看板（未折算）和统计页（折算）是两个薪资体系。**Python 侧 `aggregate` 与 SQL 侧 `_month_equiv` 必须同一个公式**，测试 `test_salary_sql_caliber.py` 锁两边一致
- ❌ **不要按月基薪给平台排名**：13 薪的 20K 年包 = 12 薪的 21.7K，按月基薪平均会把「13 薪多」的平台读成给得更少，结论直接读反
- ✅ **实测规模**：1192 条中 301 条（25.3%）带 N薪（13薪 78 / 14薪 83 / 15薪 73 / 16薪 53 / 12 薪以外最大 24 薪）；城市 P50 影响 上海 20000→21500、深圳 20000→22500、杭州 19500→20000、北京不变
- ✅ **披露义务**：`SalaryStat.months_adjusted`（折算行数）随接口下发，统计页副标题写明「已按年发薪月数折算」；报告 5.3 岗位明细表多一列「发薪月数」，否则读者拿月基薪对中位数永远差 8%~25%

### 4.3 修改爬虫（最难部分，必看 [docs/AI学习记录.md](file:///E:/job-analysis-system/docs/AI学习记录.md) 第 5 章）

**反检测四层策略**（绕过目标网站 bot 检测，缺一不可）：
- ✅ **第 1 层 - 持久化 Context**：`launch_persistent_context(user_data_dir)` 保持 Cookies/localStorage/IndexedDB 跨次复用，避免每次新指纹触发风控
- ✅ **第 2 层 - Stealth 反检测**：`stealth_helper.py` 集成 playwright-stealth，覆盖 `navigator.webdriver`、`chrome.runtime` 等几十个检测点；提供 4 套真实设备画像（UA + viewport + 语言 + 时区 + WebGL 一致对齐）
- ✅ **第 3 层 - 行为模拟**：`human_behavior.py` 贝塞尔曲线鼠标轨迹（15-30 步插值）+ 人类滚动节奏（小步多次 + 偶尔大步 + 随机停顿）+ 随机键盘敲击间隔 + 采集间隔随机动作批次
- ✅ **第 4 层 - 采集节奏控制**：`anti_crawl.py` UA 轮换 + 随机视口 + `random_delay()` + `CRAWL_PAGE_INTERVAL` 翻页间隔 + Cookie 池健康检查 + 断点续爬 checkpoint

**限流限速现状**：
- ✅ **接口级滑动窗口限流已上线**：`api/middleware/rate_limit.py` + `core/rate_limit.py`（进程内 deque，60s 窗口，按客户端 IP 计数）；
  `main.py:240` 挂在日志中间件内层，被拦的 429 也会进日志。**规则清单、豁免路径与红线见 §4.10**，此处不再重复维护
- ✅ **爬虫层面有限速**：`CRAWL_PAGE_INTERVAL=2.0`（翻页间隔）+ `random_delay(2, 5)` + `human_sleep(1, 3)` + 采集间隔随机动作

**新爬虫规范**：
- ✅ 父类是 [services/crawlers/playwright_base.py](file:///E:/job-analysis-system/backend/services/crawlers/playwright_base.py)，新平台爬虫必须继承它
- ✅ 采集的数据会进 `services/crawl_service.py` 统一入库
- ✅ **新爬虫入口函数签名**：`crawl_xxx(keywords, cities, target_count, cancel_event, task_id)`
- ✅ **注册步骤**：`crawlers/__init__.py` 导出 → `crawl_service._get_crawler()` 映射 → `schemas/job.py` 描述 → `CrawlManager.vue` 选项 → `JobList.vue` 标签颜色
- ✅ **爬虫无法在沙盒验证**：必须本机启动后端实际跑一次，看终端日志

**6 平台定制化采集策略（v2.1.0 实战修复）**：
- ✅ **BOSS 直聘**：DrissionPage 监听 joblist 接口；`_boss_login_signal()` 文案优先（退出登录/我的简历 vs 登录/注册）+ URL 兜底判定登录态；无条件加载 Cookie；`expiry`/`expires` 字段名兼容；只保留 `zhipin.com` 域名 Cookie
  - ❌ **别只读 `jobId`**：BOSS 2024+ 的 joblist 接口改用加密串 `encryptJobId`，只读 `jobId` 会让 `job_url` **100% 为空**（实测 643 条全空、占全库 87%），连带 description 也不带链接。必须多候选键兜底
  - ❌ **别忽略「采集了但没链接」**：下游三处依赖它（RAG 来源卡片跳转、城市择居 `jobdb` 升 L3、导出原链接），空值完全静默。`crawl_boss` 收尾会打印无链接条数，别当噪声
- ✅ **牛客网**：DOM 模式 + `_parse_job_info_items()` 管道分隔文本解析（`.job-info-item` 按 `|` 拆分，33 城市白名单 + 学历/经验关键词匹配，修复 4 字段缺失）
- ✅ **实习僧**：DOM 模式 + fontTools 字体反爬破解（解析 woff cmap 表建立 98 字符动态映射）；详情页深度采集时重建字体映射
- ✅ **智联招聘**：DOM 模式 + `:not(.joblist-box__item-unlogin)` 过滤未登录占位卡片
- ✅ **前程无忧**：API 拦截 `api/job/search` 接口拿结构化 JSON
- ✅ **猎聘**：DOM 模式 + 手动登录后 Cookie 持久化；详情页**同时**取技能与 JD 正文（`_extract_detail_text_from_page()`）
- ✅ **预热登录防误判**：`login_only` 增加 20 秒最小等待（`BOSS_LOGIN_MIN_WAIT` / 基类同理），记录稳定初始 URL，基于登录标识（页面文案「退出登录 / 我的简历」）+ URL 真实变化双重判定
  - ❌ **别只认 URL**：BOSS 登录页 `/web/user/?ka=header-login` 是前端路由，页面自己会跳走，「URL 变了且不含 login/user」在用户还没登录时就成立 → 提前关窗 → 存下未登录 cookie，采集端表现为「有 cookie 却一条也采不到」，而终端还打印「登录态已保存」（v2.13.0 修复）
  - ❌ **别在登录页刚打开的 20 秒内判成功**：跳转类信号在那段时间里不可信，时间逻辑用 `sleep` / `clock` 参数注入才测得了（`test_crawler_boss_login.py`）

**description 字段的真实形状（v2.5.1 实测，别按「都该是长 JD」来假设）**：

| 平台 | 条数 | description 中位 | 来源 |
|---|---|---|---|
| 实习僧 | 29 | 737 字符 | 详情页正文 |
| 前程无忧 | 28 | 601 字符 | API `jobDescribe` |
| BOSS直聘 | 643 | 63 字符 | 列表卡片亮点（v2.12 起不再拼 job_url；历史 904 条链接残留不回填） |
| 牛客 | 9 | 4 字符 | DOM 兜底，几乎空 |
| 智联 / 猎聘 | 30 | 0 字符 | 智联 DOM 兜底；猎聘曾丢正文 |

- ❌ **不要把 DOM 卡片信息拼进 description 充数**：那会让「字段有值」掩盖「没采到正文」，后续再也分不清哪些是真 JD
- ✅ **详情页已打开就必须把正文取回**：为补技能而访问的页面，正文是白捡的。历史教训——猎聘一直在访问详情页，正文只喂给 `extract_skills` 就扔了，白跑一整轮
- ❌ **不要为补正文扩大详情页触发条件**：猎聘的触发条件仍是「技能不足 2 条」，改成「正文为空」会让访问量翻几倍，风控面直接扩大
- ✅ **`data_mode="api"` 的平台要盯降级日志**：智联/牛客都配了带 `jobDesc` 的解析函数，但实际数据全来自 DOM 兜底（说明拦截没命中）。`playwright_base` 现在会打印 `pattern` + 页面地址，先看这条再怀疑解析代码

### 4.4 修改前端
- ✅ API 基础地址在 `frontend/src/utils/api.js`
- ✅ 路由在 `frontend/src/router/index.js`
- ✅ **不要动后端路由名**，前端按后端契约调用
- ✅ **v1.2 SSE 事件分类协议**：Chat.vue 兼容新旧两种协议（`type=token` 和旧版 `data.token`）
- ✅ **dev 端口固定 5180 + `strictPort: true`**（`vite.config.js`）：本机还有另一个前端项目
  （`E:\Phase Three\个人求职投递看板`，React，跑 vite 默认 5173 并绑 `::1`）。本项目绑 `127.0.0.1`，
  两个进程曾同时「启动成功」—— 浏览器按 `localhost` 落到看板、按 `127.0.0.1` 落到本项目，
  登录态还因 origin 不同互相看不见。**不要图省事改回 5173，也不要关掉 `strictPort`**
  （端口被占时必须报错，静默换号正是那次混淆的成因）
- ✅ **localStorage 键一律带 `zz:` 前缀**（`auth.js` 的 `zz:token`/`zz:username`/`zz:role`、
  `useTheme.js` 的 `zz-theme`）：localStorage 按 origin 隔离，只要两边端口撞上，
  `token` 这种通用名就会互相覆盖，表现为「莫名掉登录」
- ✅ **CORS 默认放行 5180**（`core/config.py` 的 `CORS_ORIGINS`，5173 保留作临时调试）

### 4.5 RAG 工作流（v1.2 重构 + v2.0 增强）
1. 用户提问 → [chat_service.py](file:///E:/job-analysis-system/backend/services/chat_service.py) `build_rag_context()` 返回 (context, jobs)
2. **v2.0 增强查询**：[enhancements.py](file:///E:/job-analysis-system/backend/services/rag/enhancements.py) `build_enhanced_query()` 先多轮上下文拼接 → 再 HyDE 重写（可选，失败逐级降级）
3. 检索 [services/rag/rag_service.py](file:///E:/job-analysis-system/backend/services/rag/rag_service.py) `search_relevant_jobs()`：召回（混合检索 RRF / 纯稠密）→ **精排**（`/v1/rerank`）→ Top-K。两条召回路径都会过精排，候选取 `top_k*2` 给重排留余量
4. embedding 用 `build_weighted_document()` 字段加权（职位名×3 + 技能×2 + 描述×1 + 公司城市×1）
5. 拼成 system prompt → 走 Provider 层调 LLM
6. **强约束**：AI 只能基于检索数据回答，禁止编造
7. **精排降级兼容**：`RERANK_ENABLED=false`、BGE 端点不可用、返回条数不符时，一律降级到召回顺序 —— 精排是效果增强，不能变成问答链路的故障点
8. **不要用本地 CrossEncoder**：`sentence-transformers + torch` 约 2GB，而内网 BGE 已暴露 `/v1/rerank`。历史教训：本项目 rerank 曾长期是死代码（混合检索成功即 return），而 docstring 一直写着「两阶段」
9. **采集后必须同步检索索引**：RAG **只查 ChromaDB 不查 MySQL**，不同步就是「采了但检索不到」，而且完全静默。
   - 自动路径：`crawl_service` 入库后调 `sync_jobs_to_chroma(incremental=True)` + `build_bm25_index_from_db()`，开关 `RAG_AUTO_SYNC_AFTER_CRAWL`
   - 手动路径：管理员 `POST /api/chat/rag/sync`、脚本 `sync_hybrid_index.py` / `rebuild_vector_db.py`
   - ❌ **两套索引都要管**：向量库和 BM25 是独立的。实测只补向量库时 BM25 仍停在 167 篇（MySQL 739），稀疏召回等于废掉
   - ✅ **增量靠 `metadata.doc_hash`**：md5 文档文本，缺失或变化才重算。老数据没有 `doc_hash`，首次增量会被判为「变了」重算一次（≈全量），之后才是真增量
   - ✅ **同步失败不能判任务失败**：采集结果已落库，向量服务不通只是「暂时检索不到」，`logger.warning` 即可
10. **top_k 截断是效果问题不是缺陷**：新岗位能进召回（实测稠密前 20 的第 9/17 位），
    真实链路 `build_rag_context(top_k=10)` 下 **id 771 命中第 7 位**，即索引修复已达成目标。
    剩余的「同名岗位挤不进来」是同质化问题（精排分集中 0.764~0.832，差 0.02），
    要提升应调 top_k / 扩候选池 / 引入 MMR，**不要怀疑索引没同步**
11. **索引一致性已由测试兜底**：`tests/test_data_availability.py` 会断言
    `ChromaDB == MySQL`、`BM25 == MySQL`、接口 total == 库内条数、相邻页不重叠。
    看到这几条红就先跑 `python sync_hybrid_index.py`，别去怀疑检索算法
12. **写入和删除都必须管索引，两边对称**：
    - 采集 → `_sync_rag_index_after_crawl()`（向量增量 + BM25 重建）
    - 删除 → `_rebuild_bm25_after_delete()`（四条删除路径都已接）
    - ❌ **`delete_jobs_from_chroma` 只清向量库**：BM25 是独立 pickle，不会感知 MySQL 的删除。
      不重建就会让稀疏召回返回已删岗位，幽灵 id 进 RRF 融合后下游查不到，**静默劣化**
    - ❌ **批量删除不要每批都重建**：只在全部批次结束后重建一次，否则整份索引被重算 N 遍
    - ⚠️ **删除类测试必须打桩 `_rebuild_bm25_after_delete`**：否则测试用的 SQLite 内存库
      （只有两三条假岗位）会把真实的 `sparse_index/bm25_index.pkl` 覆盖成 2 篇，
      表现为「跑完测试后稀疏召回只剩两条」，且往往在下一条用例才炸 —— 极难归因

### 4.6 异常处理（v1.2 新规范）
- ✅ **统一用 ExceptionFactory**：`raise ExceptionFactory.not_found("会话", conv_id)`
- ✅ **不要直接 raise Exception**：用具体业务异常类（AuthException/CrawlException/ModelCallException 等）
- ✅ **第三方异常适配**：`ExceptionFactory.from_exception(original_exc)` 自动识别 httpx/playwright/sqlalchemy/chromadb
- ✅ **API 错误响应格式**：`{code, error_code, message, trace_id, details, timestamp}`

### 4.7 修改前端路由与权限（v1.2.1 新规范）
- ✅ **新增管理员路由**：必须加 `meta: { requireAuth: true, requireAdmin: true }`，main.js 的 `beforeEach` 会自动拦截非 admin
- ✅ **不要只靠菜单 v-if 隐藏**：用户可直接输 URL 绕过，必须三层防御（菜单+路由+接口）
- ✅ **404 兜底**：路由表末尾已有 `{ path: '/:pathMatch(.*)*', redirect: '/dashboard' }`，新增路由必须放在它前面
- ✅ **改完权限必须回归测试**：用 admin + 普通用户两个账号都测一遍

### 4.8 修改日志系统（v2.11.0 规范，先读 [docs/日志规范.md](docs/日志规范.md)）

**不要凭直觉改这一块，先读规范。** 几个最容易踩的点：

- ✅ **trace_id 是链路主键**：入口 `core/trace.adopt_or_new()` 领取 → `TraceIdFilter` 自动补进日志 →
  回填响应头 `X-Trace-Id` → 异常响应体 → `log_entries.trace_id`。五处必须是同一个值。
  **不要在业务代码里自己 `uuid4()` 造 trace**（异常构造函数里的那个也会被 `_bind_request_trace` 覆盖）
- ✅ **中间件刻意不复位 trace**：SSE 响应体在 dispatch 返回后才流出，提前 `reset` 会让订阅链路丢 trace
- ✅ **跨线程必须显式设 trace**：contextvar 不跨线程。采集线程用 `crawl{task_id}`、研究线程用 `adv{task_id}`
- ✅ **`request` 类不逐条入库**：只留 4xx/5xx/慢请求(≥`LOG_SLOW_REQUEST_MS`)/采样。
  改这条规则必须同步 `_should_persist` 的测试，否则会出现「审计被流水埋掉」的老问题
- ✅ **落库前必须脱敏**：`core/redact.py`（键名命中 + 正则）。**禁止**记录完整 POST body
- ✅ **加日志用 `struct_log`**：`事件 key=value`，事件名用「域.动作」（`crawl.retry` / `rag.sync`）
- ✅ **`except: pass` 一律禁止**：关闭/清理路径至少 `logger.debug(..., exc_info=True)`，
  业务失败路径用 `warning`。批量工具：`backend/scripts/fix_silent_except.py`（默认 dry-run）
- ✅ **ERROR 会自动进告警桶**：`core/alerting.py` 按窗口聚合成 `operation_type='alert'`；
  `log_service` / `core.alerting` 的 ERROR 被排除，避免「告警触发告警」
- ✅ **保留期**：文件 14 天 / 500 MB（只删 `app.log.*`，绝不碰正在写的 `app.log`）；
  库表 `request` 30 天、审计 180 天。别把 `backupCount` 当清理机制（它的语义是「永不删除」）
- ✅ **隔夜重启归档**：`_archive_overnight_log()` 启动时检测 app.log 跨天，主动归档为 `app.log.<mtime日期>`
- ✅ **不要每个子 logger 都加 FileHandler**：handler 挂根 logger，子 logger 通过 propagate 冒泡，否则跨午夜轮转竞争
- ✅ **Windows 重命名文件前必须先 close stream**：否则 PermissionError WinError 32

### 4.9 v2.0 RAG 增强与 Agent 模式（新规范）
- ✅ **Prompt 模板配置化**：所有 system prompt 在 `core/config.py` 的 `PROMPT_TEMPLATES` 字典，用 `settings.get_prompt("rag", rag_context=...)` 获取，不要在 `chat_service.py` 硬编码
- ✅ **多轮上下文检索**：`services/rag/enhancements.py` 的 `multi_turn_query()` 把最近 N 轮历史拼接到 query（`RAG_MULTI_TURN_HISTORY` 控制，0=关闭）
- ✅ **HyDE 查询重写**：`hyde_rewrite()` 让 LLM 生成假设性文档用于 embedding（`RAG_HYDE_ENABLED` 开关，默认 false，开启会多调一次 LLM）
- ✅ **Agent 模式**：`services/agent_service.py` 通过 Function Calling 让 LLM 调用 `search_jobs/count_jobs/salary_stats` 工具
- ✅ **Agent 工具注册**：在 `TOOLS` 字典加 `{description, parameters, func}`，自动暴露到 `/api/chat/agent/tools`
- ✅ **Agent 迭代上限**：`AGENT_MAX_ITERATIONS=5` 防死循环，达到上限强制让 LLM 给最终答案
- ✅ **Agent 降级**：LLM 不按 JSON 格式输出时，直接把响应当最终答案返回
- ✅ **前端 Agent 开关**：Chat.vue 顶部 `el-switch` 切换 RAG/Agent 模式，SSE 新增 `agent_start` 事件
- ✅ **新增 API**：`GET /api/chat/agent/tools`（工具列表）、`GET /api/chat/rag/enhancements`（增强配置状态）
- ✅ **v2.4.0 新增 API**：`GET /api/advisor/reports`（历史研究列表）、`GET /api/advisor/reports/{id}`（详情，仅本人可见；他人报告按「不存在」处理）
- ✅ **Agent 模式 `max_tokens` 要给足**：推理模型的思考过程也计入配额，工具判定传 800 时
  可能整段烧在思考上、`content` 返回空串。`MiMoProvider.MIN_MAX_TOKENS` 兜底，
  `agent_service.TOOL_DECISION_MAX_TOKENS` 是第二道保险 —— 两道都别删
- ✅ **空响应必须跳过，不能当答案**：空串以前被判成「无工具调用」直接 `yield`，
  界面上是空白回复、落库也是空消息。现在 `continue` 重试，用尽后给兜底文案
- ✅ **工具调用 JSON 不得流给用户**：`_TOOL_JSON_HEAD` 拦截「解析失败」与「收尾仍在调工具」两种情况，
  只检查开头 64 字符，避免正文里提到 `{"tool": ...}` 被误伤
- ✅ **中间非流式调用要回填 `usage`**：`agent_chat_stream(usage=...)` 累计 `prompt_chars/completion_chars`，
  再由 `_persist_reply` 并入 TokenUsage —— 否则 agent 模式成本只算最后一段流式，差好几倍
- ❌ **不要把内部异常 `str(e)` yield 给用户**：Agent 失败统一 `AGENT_ERROR_TEXT`，详情只进日志

### 4.10 限流限速设计现状

**已实现**：
- ✅ **异常类**：`RateLimitException`（429）+ `ExceptionFactory.rate_limited()` + `ExceptionFactory.model_rate_limited()`
- ✅ **爬虫层面限速**：`CRAWL_PAGE_INTERVAL=2.0`（翻页间隔）+ `random_delay(2, 5)` + `human_sleep(1, 3)` + 采集间隔随机动作
- ✅ **v2.1.1 API 限流中间件**：`api/middleware/rate_limit.py` + `core/rate_limit.py`，IP 级滑动窗口（60s）
  - 规则按前缀**顺序匹配第一条**，每条规则独立计数（`_PATH_RULES` 可配）：
    登录 10/min、注册 5/min、对话 40/min、上传 10/min、简历解析/分析 20/min、
    择居 `research/status` 120/min、`research/stream` 30/min、`advisor/health` 30/min、`advisor/reports` 60/min、择居其余 10/min
  - ⚠️ **具体路径必须排在 `/api/advisor` 之前**：写成 `/api/advisor/research` 会把 `POST /research` 一起放宽到 30；
    status 之所以给 120，是因为前端断流兜底每 3 秒轮询一次，20/min 会 429 连片、连 `POST /research` 与 `/health` 一起锁死
  - 豁免：`/health`、`/docs`、`/redoc`、`/openapi.json`、`/uploads`、`/static`
  - 开关：`RATE_LIMIT_ENABLED`（默认 true）
  - 注册顺序有讲究：先注册 `RateLimitMiddleware` 再注册 `LoggingMiddleware`，
    使日志中间件位于外层，被拦截的 429 也能被记录（否则成为监控盲区）
  - 中间件里**直接返回 JSONResponse(429)**，不能抛异常——
    中间件抛出的异常不经过 FastAPI 的 `exception_handler`，只会变成 500
  - 刻意不解析 `X-Forwarded-For`（可伪造，等于给限流开后门）

**已实现**：
- ✅ **LLM 并发闸门**（`services/llm/concurrency.py`）：`asyncio.Semaphore` 限制**同一瞬间**在跑的模型调用数
  - 开关 `LLM_MAX_CONCURRENCY`（默认 4，0 = 关闭）+ 排队上限 `LLM_QUEUE_TIMEOUT`（默认 15s）
  - 与 IP 限流不是一回事：限流管「每分钟多少次」，闸门管「同一瞬间几个在跑」
  - 超时抛 `RateLimitException`(429)，由 `chat.py` 的 SSE `except` 分支透传 `e.message`
  - 信号量惰性创建 + 事件循环变化时重建（否则测试里 `asyncio.run` 连跑会抛
    "bound to a different event loop"）
  - 覆盖范围两处：RAG 链路在 `call_llm_stream_async` 里、**Agent 在 `chat.py` 的
    `use_agent` 分支最外层**整段预约（Agent 内部 2~N 次模型调用，按「一次请求一个槽」算）
  - ❌ Agent 线程里**不能** acquire 这个 async 信号量（跨线程 + `get_running_loop()`
    在线程里拿不到循环），必须在事件循环里预约再进线程
  - ✅ **同步链路走 `llm_slot_sync()`**（`threading.BoundedSemaphore`，阈值
    `LLM_SYNC_MAX_CONCURRENCY` 默认 2）：简历解析 `parse_resume_with_llm` 与简历分析
    `_llm_text` 都在**工作线程**里同步调 `provider.chat`，拿不到 asyncio 原语。
    此前这条链路完全没有闸门，并发上限只等于 `THREAD_POOL_SIZE`（默认 120）。
    模型侧总并发 ≈ `LLM_MAX_CONCURRENCY + LLM_SYNC_MAX_CONCURRENCY`
  - ❌ 排不上槽位抛 429：简历链路会**降级为规则解析**并在 `degraded_reason` 里写明，
    上传接口仍是 200 —— 不要为了「纯 429」把它改成 500
  - ❌ 未覆盖：追问生成 `call_llm`（同样在线程里，但量级小，暂未接）

**未实现**：
- ❌ **用户级限流**：当前按 IP 限流，没有按 user_id 限流

**扩展建议**（面试可答）：
- 多实例部署：把 `SlidingWindowLimiter` 换成 Redis ZSET 实现，
  命令语义（`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD`）与现有一致，调用方无需改动
- 用户级限流：key 换成 `user:{id}`，可从 JWT 里取 user_id
- 同步链路（追问生成 / 简历解析）若要限并发，得用 `threading.Semaphore`，
  或在「进入线程之前」按请求预约 —— 不要在线程内 acquire asyncio 那份
- 视觉端点未开通前 `QWEN_VL_ENABLED=false`：`available` 不能只看 `QWEN_API_KEY`，
  50179 拿这把 key 也是 401，前端标成可用会让用户「选了就炸」

### 4.11 城市择居（services/advisor）约定

**先读文档（2026-11-04 并档）**：择居的需求与设计**只有一份** —— `docs/城市择居_需求分析与实现.md`，
其中 **§5 是需求基线**（D1–D12 需求决策 / I·D·C·F·L 边界清单 / 非功能需求 / AC-01~AC-31 验收标准）。
原先 10 份（设计总纲 / 四系统融合方案 / 流程与架构 / 合并需求分析 / 点位设计定稿 / 细节审查表 等）已删除，
需要追溯时 `git log --diff-filter=D --name-only -- docs/`。**不要凭记忆去找那些旧文件名**，它们不存在了。

**契约与能力层（v2.4.3，S0 冻结）**：
- ✅ **阈值只写一处**：`services/advisor/contract.py`（达标线 3 / 独立域名 3 / 预算 50·240s·32·16·20 / 可信度 0.50-0.25-0.25 / 分档 0.90-0.60 / Gate 封顶 0.5）
- ✅ **纯函数模块职责**：`calc`（单位反推→月等效→分位→可支配，**税前口径**）、`provenance`（L0–L4 + 数值变体回验 + 每步白名单 + 公司名三级匹配）、`gates`（三道闸门）、`confidence`（短板封顶）、`caliber`（口径同源 + 去重后数量校验）、`budget`（三上限 + `retry_blocked_budget`）、`dispatcher`（四优先级 + 启动断言）、`delivery`（5 Gate）、`value_add`（概率/区间/翻转阈值）、`relevance`（质量分与 G4 共用）
- ❌ **不做税后 / 五险一金计算**：口径锁定税前，报告只声明「不折算五险一金与个税，实际到手因人因城差异较大」，**不写具体扣减比例**。不要加回 `net_salary` / 税率表 —— 缴纳基数与比例差异大，套统一系数只会制造假精度
- ❌ **不要在节点里另算阈值 / 另写一套可信度**：历史上 calculator 用 2、报告用 3，同一份数据两个相反结论
- ❌ **数量校验必须在去重之后**：去重前数到 3、去重后剩 1，错误方向偏乐观
- ❌ **白名单必须每步新建实例**：全局单例会让上一步的链接留在记录里，白名单形同虚设
- ✅ **N10/N11 已接入**：`reporter_node` 出 8 段报告（`report_sections.py`）→ 跑 5 Gate → 结论写回第 8 段；`graph/bridge.py` 负责旧状态 → `RunResult`（把 `0` 还原成 `None`）
- ✅ **S2 已接采集层预算**：`tools/search`（32）/`crawl`（20）/`llm`（16）在调用前 `charge`；`map_cities` 必须把同一个 `Budget` 传进子线程 —— `ThreadPoolExecutor` **不继承**线程本地作用域；`pick_step_node` 预算优先，触顶直接收尾并在报告第 2 段写明原因
- ✅ **引用必须先过三道闸门**：白名单外**剥链接 + 标估值**；数值在源文本命中才升 L3；`linkcheck` 的 403/405/5xx 是「无法判断」（传 `None`），不要压成 `False` 判死 —— 否则大量本机 IP 被 403 的站点会被误判
- ✅ **搜索源用 `SEARCH_APIS` 多源 failover**（逗号分隔，按序尝试）；只配一个源时它一限流，整条链路就降级成估值。`SEARCH_MULTI_SOURCE=true` 才合并多源结果（更费配额）。没 Key / 没装包的源在记账前就被跳过，不扣预算
- ✅ **招聘站定向至少两站**（zhipin + zhaopin）：单押一家，站内改版或反爬一收紧就整条断供
- ✅ **报告第 8 段必须写「信源构成」**（按域名 + L3+ 条数）：读者要能回答「这些数是从哪几个站读到的」
- ✅ **N8 已按定稿迁移**：`IncomeResult` 输出 `p25/p50/p75/median`，分位取「每条岗位月等效中点」的分布；样本 <3 只出 P50，保守/乐观退化为 P50 并在报告说明
- ❌ **不要用「下限中位数 / 上限中位数」拼可支配**：两个中位数拼出来的人并不存在，分位才有分布含义

**明确不做（v2.4.3 决策，别再加回来）**：
- ❌ **类型化 HITL**：命令行 `[ACCEPT]/[EDIT]` 够演示，改成表单要动 SSE + 前端，讲不出新东西
- ❌ **通勤粗估**：没有住址 / 公司距离，估出来是假精度 —— 写进「未计入项」比假装算过更稳
- ❌ **回流家庭补贴建模**：无法量化；定稿只要求「不可比 + 必列补贴清单」，已实现
- ❌ **同城 P2（租金+通勤两步）**：依赖通勤数据，拒答已满足 P0
- ❌ **三城以上多轮 clarify**：多轮要改会话状态机；已给一次性文案「先比哪两个」
- ❌ **公司量级分层判据**：库里没有员工规模字段，靠 LLM 猜会污染可比性 —— 只判「区间重叠 + 样本量 + 房源类型」三条

### 4.12 岗位的两个正交维度：job_type ≠ work_mode（v2.5 新规范）

**这是 v2.5 最容易改错的地方，动手前先读完本节。**

| 维度 | 回答什么 | 取值 | 真源 |
|---|---|---|---|
| `job_type` | 什么身份 | 实习 / 校招 / 社招 / 兼职 / 外包 | `salary_parser.JOB_TYPES` |
| `work_mode` | 在哪上班 | 现场 / 混合 / 远程 | `salary_parser.WORK_MODES` |

- ❌ **不要再把「远程」塞回 `job_type`**。历史上 9 值枚举把「远程 / 合同工 / 劳务派遣」混进了
  身份字段，结果「远程实习」只能二选一。工作方式在 schema.org 里是 `jobLocationType`，
  本来就是独立属性
- ❌ **不要在 `job_service` / 前端再写一份枚举**。历史上四处各写各的（后端 9 值、筛选项 3 值、
  前端 2 处各 3-5 值），导致总览饼图有「外包」而下拉里没有，选了必定 0 条。
  前端只保留断网兜底，真源永远从 `/api/jobs/filter-options` 取
- ✅ **读写旧值都要归一**：`canonical_job_type()` 做 `全职→社招`、`合同工/劳务派遣→外包`；
  筛选要用 `job_type_aliases()` 扩成 `IN (...)`，否则下拉写「外包」、存量写「合同工」就查不到
- ✅ **新增库必须先跑** `python scripts/migrate_job_dimensions.py --apply`：`create_all` 只补表，
  **不会给已有表加列**，缺 `work_mode` 列时后端所有查询直接报 Unknown column。脚本默认 dry-run
- ✅ **岗位下拉是「按族分组」不是「按族合并」**（`job_family_groups` + `el-option-group`）。
  合并成族名会让 `LIKE` 漏掉 `Java开发`（`family_aliases` 主动排除英文别名，`%go%` 会命中 django）
- ✅ **城市读侧必须归一**：`normalize_city()` + `is_city_value()`。「全国/不限/远程」保留在库里，
  但不进城市统计与下拉；统计的 `limit` 要放在归并**之后**
- ✅ **删岗位前先 `purge_job_references()`**：`match_results.job_id` / `user_behaviors.job_id`
  的外键是 `NO ACTION`（等于 RESTRICT），不清引用行就 `DELETE FROM jobs` 会抛 1451
- ✅ **导出截断要显式告知**：`X-Export-Total/Rows/Truncated` 三个响应头 + CORS `expose_headers`，
  前端据 `truncated` 改文案。只记日志等于让用户以为拿到了全量
- ✅ **简历原件不在静态托管里**：`/uploads` 只挂 `images/` 与 `files/`，`uploads/resumes/` 不可
  HTTP 访问（UUID 文件名是「猜不到」，不是访问控制）
- ✅ **TokenUsage / MatchResult 有读侧了**：`GET /api/chat/usage/summary`（`scope=all` 仅 admin）、
  `GET /api/resume/match-history`。**不返回金额**——`estimated_cost` 从未赋值，单价表要运维配，
  硬编码单价是假精度
- ⬜ **`publish_date` 覆盖率只有 4.4%**：解析器已就绪（`services/publish_date.py`），但多数岗位
  没采到这个字段，清理仍按 `created_at`。清理预览会下发 `date_basis` 说明口径，别改成按发布日删
- ❌ **账本 / `recompute()` 导出**：报告第 6 段 breakdown 已能手算，导出属锦上添花
- ❌ **同层把 jobs 步骤降级为「岗位供给密度」**：采集动作一样，只是措辞；改计划集的风险大于收益
- ⬜ `caliber.py` 的 `dedup_*` / `check_counts` 与 `value_add.cross_table` **保留但未接入**（采集层已有 `_merge_unique`），不要误以为已生效
- ❌ **不要因为 G2 未过就去改判引用等级**：L3 要求数值命中；本地库岗位没有页面正文可比对，最高 L1/L2 是诚实结果，`self_score` 封顶 0.5 不是回归
- ✅ 改完跑 `conda run -n jobai python -m pytest tests/test_advisor_contract.py -q` 与 `python scripts/selfcheck.py --level A,B`

**城市名必须归一**（v2.4.0）：
- ✅ 统一走 `services/advisor/data/cities.py` 的 `normalize()`：空白/全角/行政区划后缀/别名
- ✅ 合并器（`merge_jobs` / `merge_costs` / `merge_incomes`）用规范名做 key，**并把模型里的 `city` 同步成规范名** —— 只改 key 不改字段，前端 `cost.city === income.city` 照样失配
- ✅ 模型层有 `field_validator`，构造即归一；reducer 里再归一一次兜底（`model_construct` 会绕过校验）
- ❌ 不要做前缀匹配：「南京路」不该并进南京。长尾脏值交给审计脚本

**未收录城市**：
- ✅ 照常研究，成本按「其他」档估值并在报告标注。39 城是常用样本，**不是白名单**（嘉兴、绍兴都不在表里）
- ❌ 不要因为 `is_known()` 返回 False 就拒绝服务

**审计**：`cd backend && python -m services.advisor.data.audit`，输出四类——非城市脏值 / 未收录城市 / 写法不一致 / 有先验无岗位

**「全国」这类取值**：真实岗位但没有单一城市归属，由 `is_city_value()` 从城市维度统计中排除，**不要删数据**

**报告落库**：`save_report()` 内部吞异常 —— 报告已生成，不能因为存库失败让用户白等 3 分钟。多用户隔离靠查询带 `user_id`，不能只靠前端过滤

**报告可信度评分**（`agents/reporter.py`，报告里「数据可信度与样本说明」小节）：
- ✅ 阈值只有一处定义：`graph/state.py` 的 `MIN_REAL_JOBS` / `MIN_COST_SAMPLES`，**calculator 与 reporter 共用**
- ✅ 总分 = 0.50×薪资 + 0.25×租金 + 0.25×消费 → `_grade()` 分档（0.90 强 / 0.60 中）
- ✅ **短板封顶**：等级取「总分等级」与「最弱项等级」的较低者 —— 可支配收入是减法，任何一项靠猜都会污染结果
- ✅ `_cap_level()` 必须复用 `_grade()` 的分档线，**不要另设阈值**（曾用 0.60 允许「强」，导致「租金孤证」被判强却写着「多源交叉」）
- ❌ 不要让 LLM 自己评估可信度：它数不清几条真实几条估值，只会写「数据仅供参考」
- ✅ **可信度只有一个实现**：`reporter.confidence_payload()` 经 `_snapshot()` 下发，前端只展示。
  ❌ 不要在前端另算一套（曾自算「N 源交叉/单一来源」，只看成本不看薪资，与报告等级打架）

**研究耗时可观测**（`graph/nodes.py` / `services/advisor/llm.py` / `tools/search.py`）：
- ✅ 节点级：`@timed_node` 装饰器，日志 `[timing] research[job] 78.3s`，并写入 `logs` 供前端上屏
- ✅ LLM 级：`chat_json/chat_text` 的 `finally` 记 `[llm] <tag> 耗时 X.Xs`，tag 已覆盖 router/jobs/estimate/skills/rent/living/report
- ✅ 搜索级：`multi_search` 记 query 数与总耗时；技能补全单独记 `[job] 技能补全搜索 N 条共 Xs`
- ✅ 报告「核心要点 / 详细分析」两次 LLM **并行**（`ThreadPoolExecutor`），别改回串行 ——
  推理模型单次调用是耗时大头，串行等于白等一整次思考
- ⬜ 同一城市的 query 并发默认**关闭**（`SEARCH_PARALLEL_QUERIES=false`）：DuckDuckGo 会限流，
  换 Tavily 或实测不限流后再开；`SEARCH_QUERY_WORKERS` 默认 3
- ❌ 不要不看 `[timing]` 日志就调性能：189 秒的分布此前全靠推断

### 4.13 后台线程任务的取消与回收（v2.8.0）

采集任务跑在 `threading.Thread` 里（`crawl_service._run_crawl_task`），**线程生命周期 ≠ 进程生命周期**：
进程重启 / 热重载 / 崩溃后线程一定没了，但 `crawl_tasks.status` 还停在 `running`。

- ✅ **取消以数据库状态为准（幂等）**：`POST /api/jobs/crawl/tasks/{id}/cancel` 先尽力发停止信号
  （`cancel_crawl_task` 只 set Event），**只要 DB 还是 `pending`/`running` 就落库 `cancelled` + `finished_at`**。
  线程不在时补 `error_message`：「采集线程已退出（服务重启或异常终止），取消只更新了任务状态」
- ❌ **不要以「进程内有没有这个任务」判定能否取消**：重启后 `_running_tasks` 是空的，
  旧实现直接返回「任务未在运行中」且**不改状态**，前端收到 200 后刷新仍是 `running`
  → 按钮永远显示「取消」、点了等于没点（实测 task #75 卡 5 天、采集 0 条）
- ✅ **返回值必须暴露「部分成功」**：`{message, was_running, status}`。`was_running=False` 表示
  「只改了状态」，前端按 `message` 原样提示，**不要写死「已取消」**
- ✅ **启动时必须回收僵尸任务**：`main.py` lifespan 调 `crawl_service.recover_stale_tasks(db)`，
  把「DB 说在跑、进程里没有」的差集标成 `failed` + `finished_at` + 中断说明；
  有活线程的不动、终态的不动，可重复执行。异常只 `logger.warning`，不能阻断启动
- ✅ **前端按钮条件**：`pending` 也给取消（排队中同样该能停），其余状态给删除
  （见 `CrawlManager.vue`）
- ⚠️ **多 worker 会破坏这套语义**：`_running_tasks` 在进程内，取消请求可能投到别的 worker。
  `main.py` 的启动参数检查已拦 `--workers>1`（Windows 直接退出），Linux 部署建议 workers=1
- 🧪 守卫测试：`tests/test_crawl_task_cancel.py`（8 项，SQLite 内存库 + 假线程注册表，
  不联网、不启动浏览器）

## 5. 常见开发任务速查

| 任务 | 关键文件 |
|---|---|
| 加新接口 | `api/routes/*.py` + `services/*.py` + `schemas/*.py` |
| 加新表 | `models/*.py` + `database/init_db.py` 重新初始化 |
| 加新爬虫 | `services/crawlers/xxx_crawler.py` 继承 `PlaywrightCrawler`（详见 AI学习记录.md 5.3） |
| 加新 LLM | `services/llm/xxx_provider.py` + `_PROVIDERS` 注册（详见 AI学习记录.md 3.1） |
| 改 AI Prompt | `core/config.py` 的 `PROMPT_TEMPLATES` 字典（v2.0 改为配置化，不要在 chat_service 硬编码） |
| 加 Agent 工具 | `services/agent_service.py` 的 `TOOLS` 字典加 `{description, parameters, func}` |
| 调 RAG 增强 | `core/config.py` 的 `RAG_HYDE_ENABLED` / `RAG_MULTI_TURN_HISTORY` / `AGENT_ENABLED` |
| 调精排 rerank | `core/config.py` 的 `RERANK_ENABLED`；实现见 `rag_service.rerank_documents()`（走 BGE `/v1/rerank`） |
| 加新城市到择居 | `services/advisor/data/city_tiers.py` 的 `_CITIES`，改完跑 `python -m services.advisor.data.audit` 对账 |
| 改前端页面 | `frontend/src/views/*.vue` |
| 加新异常 | `core/exceptions.py` 新增异常类 + ExceptionFactory 加静态方法 |
| 调日志级别 | `core/logger.py` |

## 6. 跑通项目（30 秒）

> **环境约定（重要）**：本项目固定使用 **conda 环境 `jobai`（Python 3.12）**。人工终端用 `conda activate jobai`；
> **AI 自己执行命令时一律用 `conda run -n jobai --no-capture-output python ...`** —— 非交互 shell 不加载 profile，
> `activate` 不生效，裸 `python` 会落到系统 3.12 并因注入的 `PYTHONPATH` 报 `init_fs_encoding` 崩溃。
> 本机 conda 里有 6 个环境（base / academic / agentflow / ai_dev / deepresearch / rag-multi），
> 用错环境就是本项目踩过的两次事故：`No module named 'tavily'`（搜索全降级、报告全是估值）、
> `No module named 'pymysql'`（根库起不来）。
> **"测试通过"只有 `python -c "import sys; print(sys.prefix)"` 输出指向 `envs\jobai` 时才作数。**

> **启动命令约定（v2.7.0）**：`python main.py` 是**生产形态**（单进程、不热重载）；
> 开发必须显式加 `--reload`。历史写法 `reload=settings.DEBUG` 而 `DEBUG` 默认 true ——
> 把开发机 `.env` 带到服务器，生产就带着 watch 进程跑。`--workers > 1` 在 Windows 直接拒绝启动，
> Linux 上也会提示「jobdb 全局连接 / BM25 单例 / IP 限流滑动窗口都在进程内」。
> 生产入口仍是 `uvicorn main:app --host 0.0.0.0 --port 8000 --workers N`（见 `docs/部署指南.md` 3.1/3.4）。

```bash
# 本项目专用 conda 环境 jobai（Python 3.12）
# ⚠ AI/脚本场景必须用 `conda run`：IDE 里的 shell 是临时非交互进程，不加载 profile，
#   `conda activate` 不生效 —— 裸 `python` 会落到系统 3.12，且 PYTHONPATH 被注入插件 shim，
#   表现为 `Fatal Python error: init_fs_encoding` / `No module named 'encodings'`（实测踩过）
# 人工开的 PowerShell 窗口里 `conda activate jobai` 是正常可用的

cd backend
conda run -n jobai --no-capture-output python -m pip install -r requirements.txt
# 装完必须验一遍：延迟 import 会掩盖缺失（第 30 轮就是 pypdf/python-docx 没装，
# 启动和 200+ 测试全绿，只有真上传简历才炸）
conda run -n jobai python -c "import fastapi,pymysql,chromadb,tavily,pypdf,docx,jieba,bs4,pandas; print('deps OK')"
conda run -n jobai python -m playwright install chromium
cp .env.example .env                              # 填入 MIMO_API_KEY、MySQL 密码、TAVILY_API_KEY
conda run -n jobai python -m database.init_db
conda run -n jobai --no-capture-output python main.py --reload    # 启动后端（开发；生产形态去掉 --reload）
conda run -n jobai --no-capture-output python -m pytest tests -q   # 跑测试

# 前端
cd ../frontend
npm install
npm run dev                             # 启动前端
```

## 7. 写代码时的红线

❌ 不要把 `.env` 提交（已在 `.gitignore`）
❌ 不要把 `chroma_data/` 提交（向量库很大）
❌ 不要把 `uploads/` `logs/` `data/` 提交（已在 `.gitignore`）
❌ 不要在 `models/` 里写死数据库连接
❌ 不要在 `services/chat_service.py` 用 `print()` 调试，用 `logger`
❌ 不要忘了新依赖加到 `requirements.txt`
❌ **v1.2 新增**：不要在 `chat_service.py` 直接 `import httpx` 调 MiMo，走 `services/llm/provider.py`
❌ **v1.2 新增**：不要直接 `raise Exception("xxx")`，用 `ExceptionFactory.xxx()`
❌ **v1.2 新增**：不要重复调研已学习过的开源项目（见 AI学习记录.md 第 4 章）
❌ **v2.0 新增**：不要在 `chat_service.py` 硬编码 system prompt，用 `settings.get_prompt("rag", ...)`
❌ **v2.0 新增**：不要手动拼 JSON 调 LLM 工具，用 `agent_service.TOOLS` 注册表
❌ **v2.1.1 新增**：不要把 API Key / JWT 密钥 / 内网地址写进 `core/config.py` 当默认值，一律走 `.env`
❌ **v2.1.1 新增**：不要用原始文件名拼落盘路径，存储名用 `uuid4().hex` 生成（`resume_service.save_uploaded_file`）
❌ **v2.1.1 新增**：不要 `await file.read()` 后才发现超大，用 `read_upload_with_limit()` 边读边判
❌ **v2.1.1 新增**：不要用 `content.decode("utf-8", errors="ignore")` 处理 PDF/Word，
   会得到乱码还送进 LLM，用 `resume_service.extract_text_from_bytes()`
❌ **v2.1.1 新增**：`async def` 路由里不要直接跑同步阻塞 IO（SQLAlchemy / 解析 / LLM），
   纯同步路由写成 `def`，含阻塞调用的用 `run_in_threadpool`
❌ **v2.1.1 新增**：不要把内部异常 `str(e)` 直接塞进 HTTPException detail，会泄露路径与内部信息
❌ **v2.4.0 新增**：不要在健康检查 / 启动路径里加载模型（`get_chroma_stats` 曾调用 `_load_reranker()`，
   一次探活要加载 600MB，依赖没装则每次抛异常）；只读配置，别触发副作用
❌ **v2.4.0 新增**：不要把 `city` 当自由字符串直接比较，先过 `normalize()`
❌ **v2.4.0 新增**：不要让「存库 / 埋点 / 审计」类操作阻断主流程 —— 报告已生成就该返回

## 8. 提问模板

当你（AI）不确定时，可以这样向用户提问：

```
我在 [文件路径] 发现 [问题描述]，
我看过的代码包括 [相关文件]。
建议方案 A: ...
建议方案 B: ...
请确认。
```

## 9. 相关文档

- **★ AI 接手必读**：[docs/AI学习记录.md](file:///E:/job-analysis-system/docs/AI学习记录.md)（v1.2 架构 + 学习过的开源项目 + 爬虫接手指南 + 调试经验）
- 新人入门：[docs/新手学习指南.md](file:///E:/job-analysis-system/docs/新手学习指南.md)（含 v2.0 第十四章）
- 接口列表：[docs/接口文档.md](file:///E:/job-analysis-system/docs/接口文档.md)
- 架构设计：[docs/技术设计与边界.md](file:///E:/job-analysis-system/docs/技术设计与边界.md)
- 操作手册：[docs/操作手册.md](file:///E:/job-analysis-system/docs/操作手册.md)
- 交接文档：[docs/交接文档.md](file:///E:/job-analysis-system/docs/交接文档.md)
- 功能清单：[docs/文件索引与功能清单.md](file:///E:/job-analysis-system/docs/文件索引与功能清单.md)
- 问题记录：[docs/问题记录与面试要点.md](file:///E:/job-analysis-system/docs/问题记录与面试要点.md)（含 v2.0 第十三章）
- 需求说明：[docs/需求说明.md](file:///E:/job-analysis-system/docs/需求说明.md)（含 v2.0 功能模块）
- 城市择居需求与设计：[docs/城市择居_需求分析与实现.md](file:///E:/job-analysis-system/docs/城市择居_需求分析与实现.md)（§5 为需求基线）
- 进度：[PROGRESS.md](file:///E:/job-analysis-system/PROGRESS.md)
