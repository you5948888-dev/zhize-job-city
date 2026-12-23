# -*- coding: utf-8 -*-
"""城市择居后台任务表。

为什么需要：研究改成「后台线程跑、SSE 只订阅」之后，执行就不再挂在 HTTP 请求上。
进程内存里的任务登记在服务重启后必然消失 —— 用户回来只会看到「什么都没发生」，
分不清是没开始、跑完了、还是被重启打断了。

这张表只记**任务生命周期**，不存报告正文（那是 research_reports 的职责）：
- `running`      正在跑
- `succeeded`    正常出报告（report_id 指回 research_reports）
- `failed`       异常终止（error 存一句可展示的原因）
- `cancelled`    用户主动取消
- `interrupted`  服务重启时仍在 running，启动时统一改标

状态值刻意与采集任务（jobs/crawl_tasks）保持同一套词，前端不必学两套。
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String

from database.session import Base


class ResearchTask(Base):
    __tablename__ = "research_tasks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    question = Column(String(255), nullable=False)

    status = Column(String(20), default="running", index=True)
    # 成功的任务指回 research_reports；失败/取消为空
    report_id = Column(Integer, nullable=True)
    # 失败原因（截断到 255）：给用户看的一句话，不存堆栈
    error = Column(String(255), default="")

    started_at = Column(DateTime, default=datetime.now, index=True)
    finished_at = Column(DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "question": self.question,
            "status": self.status,
            "report_id": self.report_id,
            "error": self.error or "",
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
