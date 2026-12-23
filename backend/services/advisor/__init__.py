# -*- coding: utf-8 -*-
"""
城市择居决策研究助手（多智能体）。

原为独立 CLI 项目，现作为子模块并入本系统：
  - 图与智能体：graph/ / agents/（LangGraph）
  - 数据源：tools/（本地岗位库 jobdb 优先，搜索兜底）
  - 入口：runner.run_research() 供 API 层调用（SSE 流式）
  - CLI 兼容：python -m services.advisor.main "做后端开发,去杭州还是郑州"
"""
