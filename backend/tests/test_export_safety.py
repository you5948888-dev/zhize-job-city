# -*- coding: utf-8 -*-
"""导出（CSV/Excel）的三条逃生绳：BOM、公式注入、不篡改调用方筛选对象。

背景（第 32 轮取证）：
- `io.StringIO()` 直出、无 BOM → 中文 Windows 上 Excel 打开「岗位名称/公司」乱码；
- 字段原样写入 → 第三方爬来的岗位名以 `=`/`+`/`-`/`@` 开头时被 Excel 当公式执行；
- `filters.page/page_size` 被就地改成 1/10000 → 调用方（前端分页状态）被悄悄改掉。
"""
import io

import pytest

from schemas.job import JobFilter
from services import export_service


class _Job:
    platform = "BOSS直聘"
    job_title = "=cmd|' /C calc'!A0"          # 典型 CSV 注入载荷
    company = "某公司"
    city = "杭州"
    salary = "20-30K"
    salary_unit = "月"
    job_type = "社招"
    work_mode = "现场"
    education = "本科"
    experience = "3-5年"
    skills = "Python;Redis"
    job_url = "https://example.com/job/1"
    created_at = "2026-10-24 10:00:00"


def _patch_query(monkeypatch, items, total=None):
    from types import SimpleNamespace

    result = SimpleNamespace(items=items, total=len(items) if total is None else total)
    monkeypatch.setattr(export_service, "query_jobs", lambda db, f: result)
    return result


def test_csv_starts_with_bom(monkeypatch):
    """Excel 认 BOM 才按 UTF-8 解码，否则中文表头乱码。"""
    _patch_query(monkeypatch, [_Job()])
    text = export_service.export_csv(None, JobFilter()).getvalue()
    assert text.startswith("\ufeff")


def test_csv_escapes_formula_injection(monkeypatch):
    """以 = + - @ 开头的单元格必须加前缀，落到 Excel 里是文本而不是公式。"""
    _patch_query(monkeypatch, [_Job()])
    text = export_service.export_csv(None, JobFilter()).getvalue()
    assert "'=cmd" in text, "公式注入载荷没有被转义"


def test_export_does_not_mutate_caller_filters(monkeypatch):
    """导出用副本：调用方的 page/page_size 不能被改成 1/10000。"""
    _patch_query(monkeypatch, [])
    filters = JobFilter()
    export_service.export_csv(None, filters)
    assert filters.page == 1
    assert filters.page_size == 20


def test_truncation_is_logged(monkeypatch, caplog):
    """超过上限只导前 N 条时，必须留日志——用户看不到「被截断」就会以为拿全了。"""
    _patch_query(monkeypatch, [_Job()], total=50000)
    with caplog.at_level("WARNING"):
        export_service.export_csv(None, JobFilter())
    assert any("导出被截断" in r.message for r in caplog.records)


def test_excel_escapes_formula(monkeypatch):
    """xlsx 的防护方式是「声明为文本类型」，不是往值里塞前导单引号。

    CSV 没有单元格类型，才必须用 `'=...` 转义；xlsx 塞引号会把那个可见的
    单引号写进数据（接收方看到 `'=cmd...`，pandas 读回来也是脏值）。
    正确做法：值保持原样，单元格 data_type 声明为 's'。
    """
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from openpyxl import load_workbook

    _patch_query(monkeypatch, [_Job()])
    data = export_service.export_excel(None, JobFilter())
    ws = load_workbook(io.BytesIO(data)).active
    cells = list(ws[2])

    assert cells[0].value == "BOSS直聘"
    # 值不被污染
    assert cells[1].value == "=cmd|' /C calc'!A0"
    # 但它是文本，不是公式
    assert cells[1].data_type == "s", "公式类单元格必须写成文本类型"


def test_export_meta_reports_truncation(monkeypatch):
    """截断信息要能被接口层拿到（放进 X-Export-* 响应头），不能只写日志。"""
    _patch_query(monkeypatch, [_Job()], total=50000)
    _, meta = export_service.build_csv(None, JobFilter())
    assert meta == {"total": 50000, "exported": 1, "truncated": True}


def test_export_meta_not_truncated(monkeypatch):
    _patch_query(monkeypatch, [_Job()])
    _, meta = export_service.build_csv(None, JobFilter())
    assert meta == {"total": 1, "exported": 1, "truncated": False}
