# -*- coding: utf-8 -*-
"""上传扩展名白名单的守卫测试。

背景（第 32 轮取证）：
- `POST /api/upload/file` 原先只校验大小，**不校验扩展名**；落盘名沿用原始扩展名；
- `main.py` 把 `backend/uploads` 以 StaticFiles 挂到同源 `/uploads`，
  于是上传一个 `x.html` 就能得到一个同源可执行页面（存储型 XSS），`x.svg` 同理。
修复：按「图片 / 附件」两套白名单校验，白名单外（含无扩展名）一律 400。

这些用例不需要数据库：`_FakeDB` 只实现 `add/commit/refresh` 三个被调用的方法。
"""
import asyncio
import io

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from core.config import settings
from core.exceptions import BadRequestException
from services import upload_service


class _FakeDB:
    """最小 Session 替身：只记录 add 进来的记录，不做真实持久化。"""

    def __init__(self):
        self.rec = None

    def add(self, rec):
        self.rec = rec

    def commit(self):
        pass

    def refresh(self, rec):
        rec.id = 1

    def rollback(self):
        pass


def _upload(filename: str, content: bytes = b"<script>alert(1)</script>") -> UploadFile:
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": "application/octet-stream"}),
    )


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    """把落盘目录指到临时目录，避免测试污染 backend/uploads。"""
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("filename", ["x.html", "x.svg", "x.js", "x.htm", "no_ext"])
def test_dangerous_or_unknown_ext_rejected(upload_dir, filename):
    """HTML/SVG/JS 会让同源静态托管变成 XSS 入口；无扩展名无从判断，一并拒。"""
    with pytest.raises(BadRequestException):
        asyncio.run(upload_service.save_uploaded_file(_FakeDB(), 1, _upload(filename)))


def test_document_accepted(upload_dir):
    """白名单内的文档要能正常落盘，且 file_path 指向真实文件。"""
    rec = asyncio.run(
        upload_service.save_uploaded_file(_FakeDB(), 1, _upload("cv.pdf", b"%PDF-1.4\n"))
    )
    assert rec.file_type == "other"
    assert rec.file_path.startswith("files/")
    assert (upload_dir / rec.file_path).exists()


def test_image_ext_still_whitelisted(upload_dir):
    """图片分支原有白名单不能被新逻辑打乱：png 通过，bmp 拒绝。"""
    rec = asyncio.run(
        upload_service.save_uploaded_file(
            _FakeDB(), 1,
            UploadFile(file=io.BytesIO(b"\x89PNG"), filename="a.png",
                       headers=Headers({"content-type": "image/png"})),
        )
    )
    assert rec.file_type == "image"
    with pytest.raises(BadRequestException):
        asyncio.run(
            upload_service.save_uploaded_file(
                _FakeDB(), 1,
                UploadFile(file=io.BytesIO(b"BM"), filename="a.bmp",
                           headers=Headers({"content-type": "image/bmp"})),
            )
        )


def test_attachment_ext_not_misclassified_by_image_mime(upload_dir):
    """gap-list #156：客户端伪造 image/* 头不能把合法 .pdf 改判成图片并拒绝。"""
    rec = asyncio.run(
        upload_service.save_uploaded_file(
            _FakeDB(), 1,
            UploadFile(
                file=io.BytesIO(b"%PDF-1.4\n"),
                filename="cv.pdf",
                headers=Headers({"content-type": "image/png"}),
            ),
        )
    )
    assert rec.file_type == "other"
    assert rec.file_path.startswith("files/")
    assert upload_service._detect_type("pdf", "image/png") == "other"


def test_long_filename_and_mime_clipped_to_column_limits(upload_dir):
    """gap-list #155：超长文件名/MIME 截断到数据库列宽，避免 MySQL 严格模式插入失败留孤儿文件。"""
    from models.file import UploadedFile

    filename = "a" * 300 + ".txt"
    rec = asyncio.run(
        upload_service.save_uploaded_file(
            _FakeDB(), 1,
            UploadFile(
                file=io.BytesIO(b"data"),
                filename=filename,
                headers=Headers({"content-type": "x" * 180}),
            ),
        )
    )
    name_limit = UploadedFile.__table__.c.original_name.type.length
    mime_limit = UploadedFile.__table__.c.mime_type.type.length
    assert len(rec.original_name) == name_limit
    assert rec.original_name.endswith(".txt")
    assert len(rec.mime_type) == mime_limit


def test_db_failure_rolls_back_and_removes_written_file(upload_dir):
    """gap-list #154：落库失败必须回滚并删除已写磁盘的文件，不能在磁盘留下孤儿文件。"""

    class _FailingDB(_FakeDB):
        def __init__(self):
            super().__init__()
            self.rolled_back = False

        def commit(self):
            raise RuntimeError("db down")

        def rollback(self):
            self.rolled_back = True

    db = _FailingDB()
    with pytest.raises(RuntimeError):
        asyncio.run(
            upload_service.save_uploaded_file(
                db, 1,
                UploadFile(
                    file=io.BytesIO(b"data"),
                    filename="a.txt",
                    headers=Headers({"content-type": "text/plain"}),
                ),
            )
        )
    assert db.rolled_back is True
    assert db.rec is not None
    assert not (upload_dir / db.rec.file_path).exists()
