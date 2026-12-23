# 智择 ZhiZe · AI 求职与城市择居决策平台

> 从「找岗位」到「选城市」，一站完成求职决策链：岗位洞察 → 简历匹配 → 智能问答 → 城市择居。

## 定位

早期版本只回答「有哪些岗位」，现在覆盖完整决策链上的四个问题：

1. **有什么岗位** —— 多平台采集 + 结构化落库 + 技能/薪资/城市统计
2. **我够不够格** —— 简历解析、岗位匹配打分、按 JD 优化
3. **这个岗位实际怎么样** —— RAG 问答，回答附带可点击、可追溯的参考岗位
4. **该去哪个城市** —— 多智能体研究：采集两城岗位 / 租金 / 消费，算出可支配收入并出对比报告


![version](https://img.shields.io/badge/version-2.13.61-blue)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![vue](https://img.shields.io/badge/vue-3-brightgreen)
![status](https://img.shields.io/badge/status-active-success)

## 核心功能

| 模块 | 说明 |
|------|------|
| **多平台采集** | BOSS 直聘 / 猎聘 / 牛客 / 实习僧 / 智联 / 前程无忧（Playwright + DrissionPage + 反检测） |
| **采集任务治理** | 取消以数据库状态为准（幂等，如实回报 `was_running`）；服务启动时自动回收「僵尸任务」，重启后状态必然收敛 |
| **RAG 智能问答** | 混合检索（ChromaDB 稠密 1024 维中文向量 + BM25 稀疏 + RRF 融合），回答带 sources 且落库可回放 |
| **简历匹配** | PDF/Word 真解析（pypdf / python-docx）、岗位匹配打分、按 JD 优化 |
| **城市择居研究** | LangGraph 多智能体：规划 → 采集（岗位/租金/消费）→ 质量把关 → 算可支配收入 → 出报告 |
| **Agent 模式** | Function Calling 调用 `search_jobs` / `count_jobs` / `salary_stats` 工具（ReAct 模式） |
| **HyDE 查询重写** | LLM 生成假设性文档用于 embedding 检索 |
| **多轮上下文** | 最近 N 轮历史拼接到检索 query，解决指代消解 |
| **数据可视化** | 仪表盘全部图表（技能词云、薪资分布、城市分布） |
| **用户体系** | JWT 认证、角色权限（管理员/普通用户）、多会话管理 |
| **LLM 抽象层** | Provider 工厂模式，支持 DeepSeek / MiMo-v2.5 / Qwen |

## 技术栈

| 层 | 技术 |
|---|------|
| 后端 | Python 3.12（conda env `jobai`）, FastAPI, SQLAlchemy 2.0, Pydantic v2 |
| 数据库 | MySQL 8.0 |
| 向量库 | ChromaDB（本地持久化，cosine 距离） |
| LLM | DeepSeek（`deepseek-flash`，默认）/ MiMo-v2.5 / Qwen3.8-27B-FP8（统一走 Provider 抽象层） |
| Rerank | BGE 服务 `/v1/rerank`（`RERANK_ENABLED` 开关，失败自动降级；不引入 torch） |
| 多智能体 | LangGraph + langchain-openai（城市择居研究，`services/advisor/`） |
| 爬虫 | Playwright + playwright-stealth + DrissionPage |
| 前端 | Vue 3, Vite, Element Plus, ECharts |
| 部署 | Uvicorn + 静态托管 |

## 快速开始

### 环境要求

- Python 3.12 —— 本项目固定使用 **conda 环境 `jobai`**（不用系统 Python，也不用仓库 `.venv`）
- MySQL 8.0
- Node.js 18+

### 启动后端

```powershell
# 0) 首次搭建才需要（环境已存在则跳过）
conda create -n jobai python=3.12 -y

# 1) 每开一个新终端都要先激活；确认输出含 envs\jobai
conda activate jobai
python -c "import sys; print(sys.prefix)"

# 2) 装依赖、自检、浏览器、配置
cd backend
python -m pip install -r requirements.txt
# 延迟 import 会掩盖缺失（pypdf/python-docx 曾缺失而启动与测试全绿），装完先自检
python -c "import fastapi,pymysql,chromadb,tavily,pypdf,docx,jieba,bs4,pandas; print('deps OK')"
python -m playwright install chromium
Copy-Item .env.example .env      # 编辑：DB_PASSWORD / JWT_SECRET_KEY / MIMO_API_KEY / BGE_API_BASE_URL / TAVILY_API_KEY
python -m database.init_db
python main.py --reload      # 开发：改代码自动重启；不带 --reload 就是生产形态（单进程、不热重载）
```

### 启动前端

```bash
cd frontend
npm install
npm run dev
```

访问 http://localhost:5180

## 项目结构

```
job-analysis-system/
├── backend/                    # FastAPI 后端
│   ├── main.py                 # 入口（中间件、异常处理器、路由）
│   ├── core/                   # 配置、安全、异常、日志
│   ├── api/routes/             # API 接口（78 个）：auth / chat / jobs / advisor / recommendation / resume / resume_analysis / upload / log
│   ├── models/                 # SQLAlchemy ORM 模型
│   ├── schemas/                # Pydantic 校验 Schema
│   ├── services/               # 业务逻辑
│   │   ├── llm/                # LLM Provider 抽象层
│   │   ├── rag/                # RAG 检索 + HyDE + 多轮上下文
│   │   ├── agent_service.py    # Agent Function Calling
│   │   └── crawlers/           # 6 平台爬虫
│   ├── database/               # 数据库连接 + 初始化
│   └── .env.example            # 环境变量模板
├── frontend/                   # Vue 3 单页应用
│   └── src/views/              # 页面：Chat / Dashboard / JobList 等
├── docs/                       # 中文文档（24 份 md + 1 html + 10 张图）
├── AGENTS.md                   # AI 协作指南
├── CHANGELOG.md                # 版本变更记录
└── PROGRESS.md                 # 开发进度
```

## API 概览

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/auth/register` | POST | 用户注册 |
| `/api/auth/login` | POST | JWT 登录 |
| `/api/chat/conversations` | POST | 创建会话 |
| `/api/chat/conversations/{id}/messages` | POST | 发送消息（RAG 或 Agent 模式） |
| `/api/chat/agent/tools` | GET | Agent 工具列表 |
| `/api/chat/rag/enhancements` | GET | RAG 增强配置 |
| `/api/jobs/search` | POST | 岗位查询（10 维度） |
| `/api/jobs/crawl/tasks/{id}/cancel` | POST | 取消采集任务（幂等，返回 `was_running`） |
| `/api/jobs/stats/dashboard` | GET | 仪表盘统计 |
| `/api/upload/image` | POST | 图片上传 |

完整接口文档：[docs/接口文档.md](docs/接口文档.md)

## 文档

| 文档 | 说明 |
|------|------|
| [AGENTS.md](AGENTS.md) | AI 协作指南（Cursor / Claude Code / Trae） |
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录 |
| [docs/新手学习指南.md](docs/新手学习指南.md) | 新人入门必看 |
| [docs/接口文档.md](docs/接口文档.md) | API 接口详细说明 |
| [docs/技术设计与边界.md](docs/技术设计与边界.md) | 架构设计 |
| [docs/操作手册.md](docs/操作手册.md) | 部署运维 |
| [docs/问题记录与面试要点.md](docs/问题记录与面试要点.md) | 问题记录 + 面试要点 |
| [docs/AI学习记录.md](docs/AI学习记录.md) | AI 学习记录 |

## 贡献指南

1. Fork 本仓库
2. 创建功能分支（`git checkout -b feat/xxx`）
3. 使用 [Conventional Commits](https://www.conventionalcommits.org/) 规范提交（`git commit -m "feat: 新增 xxx"`）
4. 推送分支（`git push origin feat/xxx`）
5. 提交 Pull Request
