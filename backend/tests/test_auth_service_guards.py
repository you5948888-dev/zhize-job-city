# -*- coding: utf-8 -*-
"""用户认证与账号注销链路的守卫测试（第 88 轮，gap-list #175/#176/#177）。

三个都是「只有真删到有数据的账号才暴露」的静默缺陷，SQLite 默认不强制外键，
所以 fixture 显式开 `PRAGMA foreign_keys=ON`（与 MySQL InnoDB NO ACTION 同行为）。
"""
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import models  # noqa: F401
from database.session import Base
from models.conversation import Conversation, Message
from models.file import UploadedFile
from models.research_report import ResearchReport
from models.research_task import ResearchTask
from models.user import User
from schemas.user import LoginRequest, RegisterRequest
from services import auth_service


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _users(db):
    admin = User(username="admin", password_hash="x", role="admin")
    victim = User(username="victim", password_hash="x", role="user")
    db.add_all([admin, victim])
    db.commit()
    return admin, victim


def test_delete_user_with_messages_and_image_reference_succeeds(db):
    """#175：批量删会话不触发 ORM 级联，必须先删消息。

    之前 `DELETE FROM conversations` 在 MySQL 外键下抛 1451（整次注销 500）；
    SQLite 未开外键时则静默留下孤儿消息。带 image_id 的消息还引用上传文件，
    同样必须先删消息再删文件记录。
    """
    _admin, victim = _users(db)
    conv = Conversation(user_id=victim.id, title="会话")
    file_row = UploadedFile(
        user_id=victim.id,
        original_name="a.png",
        stored_name="a.png",
        file_path="images/not-exists-a.png",
        file_url="/uploads/images/not-exists-a.png",
        mime_type="image/png",
        file_size=1,
        file_type="image",
    )
    db.add_all([conv, file_row])
    db.commit()
    db.add(Message(
        conversation_id=conv.id, role="user", content="你好", image_id=file_row.id
    ))
    db.commit()

    result = auth_service.delete_user(
        db, target_user_id=victim.id, current_user_id=_admin.id
    )

    assert result["conversations_deleted"] == 1
    assert db.query(User).filter(User.id == victim.id).count() == 0
    assert db.query(Conversation).count() == 0
    assert db.query(Message).count() == 0, "会话删掉后消息不能残留"
    assert db.query(UploadedFile).count() == 0


def test_user_deletion_clears_research_reports_and_tasks(db):
    """#176：单删与批量删都要清理择居报告与后台任务（两张表无外键，漏清不报错）。"""
    admin, victim1 = _users(db)
    victim2 = User(username="victim2", password_hash="x", role="user")
    db.add(victim2)
    db.commit()
    admin_id, v1_id, v2_id = admin.id, victim1.id, victim2.id
    db.add_all([
        ResearchReport(user_id=v1_id, question="北京还是上海", report="md1"),
        ResearchTask(user_id=v1_id, question="北京还是上海", status="succeeded"),
        ResearchReport(user_id=v2_id, question="杭州还是南京", report="md2"),
        ResearchTask(user_id=v2_id, question="杭州还是南京", status="failed"),
        ResearchReport(user_id=admin_id, question="管理员自己的报告", report="md3"),
    ])
    db.commit()

    single = auth_service.delete_user(
        db, target_user_id=v1_id, current_user_id=admin_id
    )
    assert single["research_reports_deleted"] == 1
    assert single["research_tasks_deleted"] == 1
    assert db.query(ResearchReport).filter(
        ResearchReport.user_id == v1_id
    ).count() == 0

    bulk = auth_service.bulk_delete_users(
        db, current_user_id=admin_id, ids=[v2_id], dry_run=False
    )
    assert bulk["deleted"] == 1
    assert db.query(ResearchReport).filter(
        ResearchReport.user_id == v2_id
    ).count() == 0
    assert db.query(ResearchTask).filter(
        ResearchTask.user_id == v2_id
    ).count() == 0
    # 没有删到其他用户的报告
    assert db.query(ResearchReport).filter(
        ResearchReport.user_id == admin_id
    ).count() == 1


def test_username_whitespace_normalized_and_blank_rejected():
    """#177：用户名先 trim 再校验，纯空白/trim 后不足 2 位不能注册。

    前端登录会 trim，后端若允许 `"  "` 入库，账号在界面上既搜不到也登不进。
    """
    with pytest.raises(ValidationError):
        RegisterRequest(username="  ", password="test123456")
    with pytest.raises(ValidationError):
        RegisterRequest(username="  a  ", password="test123456")

    req = RegisterRequest(username="  张三  ", password="test123456")
    assert req.username == "张三"
    assert LoginRequest(username="  alice  ", password="test123456").username == "alice"
