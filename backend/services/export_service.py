# -*- coding: utf-8 -*-
"""
数据导出服务 - 导出筛选结果为 CSV / Excel
"""
import csv
import io
from typing import Optional
from sqlalchemy.orm import Session

from core.logger import get_logger
from models.job import Job
from services.job_service import query_jobs
from schemas.job import JobFilter

logger = get_logger("export_service")

# 导出上限。超限只导出前 N 条，必须留日志——用户看不到"被截断"就以为拿全了。
_EXPORT_MAX_ROWS = 10000
# Excel 打开 UTF-8 CSV 必须带 BOM，否则「岗位名称/公司」这些中文列在中文 Windows 上乱码
_CSV_BOM = "\ufeff"
# CSV/Excel 公式注入：爬来的岗位名以这些字符开头时，Excel/WPS 会当公式执行
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value) -> str:
    """CSV 单元格转义：防止第三方数据在 Excel 里被当公式执行。

    只用于 CSV。CSV 没有「单元格类型」这个概念，前导单引号是唯一手段。
    """
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def _text_cell(value) -> str:
    """Excel 分支的单元格：**不加**前导单引号。

    xlsx 有真正的单元格类型，正确做法是写成字符串类型而不是往数据里塞引号 ——
    塞了之后接收方看到的是 `'=cmd...`（可见的单引号），pandas 读回来也是脏值。
    防注入由 `_force_text_cells()` 在写完工作簿后统一声明类型完成。
    """
    return "" if value is None else str(value)


def _force_text_cells(worksheet) -> int:
    """把被 openpyxl 识别成公式的单元格改回字符串类型，返回修正数量。

    openpyxl 对以 `=` 开头的字符串默认写 `<f>`（公式）。改 `data_type` 为 `'s'`
    后写出的是文本节点，值本身不被修改，接收方看到的就是原始内容。
    """
    fixed = 0
    for row in worksheet.iter_rows():
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"
                fixed += 1
    return fixed


def _export_meta(total: int, exported: int) -> dict:
    """导出结果的元信息：调用方要能告诉用户「你拿到的不是全部」。"""
    return {
        "total": total,
        "exported": exported,
        "truncated": total > exported,
    }


def _export_filters(filters: JobFilter) -> JobFilter:
    """导出口径的筛选副本：不动调用方传进来的对象（翻页状态被改会让前端页码错乱）。"""
    return filters.model_copy(update={"page": 1, "page_size": _EXPORT_MAX_ROWS})


def _warn_if_truncated(kind: str, total: int, exported: int) -> None:
    if total > exported:
        logger.warning(
            f"[export] {kind} 导出被截断：匹配 {total} 条，实际导出 {exported} 条"
            f"（上限 {_EXPORT_MAX_ROWS}，可用筛选收窄范围）"
        )


def build_csv(db: Session, filters: JobFilter) -> tuple[io.StringIO, dict]:
    """导出为 CSV，返回 (内存文件对象, 元信息)，带 BOM，Excel 可直接打开。"""
    result = query_jobs(db, _export_filters(filters))
    meta = _export_meta(result.total, len(result.items))
    _warn_if_truncated("CSV", result.total, len(result.items))

    output = io.StringIO()
    output.write(_CSV_BOM)
    writer = csv.writer(output)

    # 写表头
    writer.writerow([
        "平台", "岗位名称", "公司", "城市", "薪资", "薪资单位",
        "岗位类型", "工作方式", "学历", "经验", "技能标签", "岗位链接", "采集时间",
    ])

    # 写数据
    for job in result.items:
        writer.writerow([
            _safe_cell(job.platform),
            _safe_cell(job.job_title),
            _safe_cell(job.company),
            _safe_cell(job.city),
            _safe_cell(job.salary),
            _safe_cell(job.salary_unit or ""),
            _safe_cell(job.job_type or ""),
            _safe_cell(job.work_mode or ""),
            _safe_cell(job.education or ""),
            _safe_cell(job.experience or ""),
            _safe_cell(job.skills or ""),
            _safe_cell(job.job_url or ""),
            _safe_cell(job.created_at or ""),
        ])

    output.seek(0)
    return output, meta


def export_csv(db: Session, filters: JobFilter) -> io.StringIO:
    """兼容旧调用：只要文件对象。需要截断信息请用 build_csv()。"""
    output, _ = build_csv(db, filters)
    return output


def build_excel(db: Session, filters: JobFilter) -> tuple[bytes, dict]:
    """导出为 Excel，返回 (字节数据, 元信息)。"""
    try:
        import pandas as pd
    except ImportError:
        raise RuntimeError("需要安装 pandas: pip install pandas openpyxl")

    result = query_jobs(db, _export_filters(filters))
    meta = _export_meta(result.total, len(result.items))
    _warn_if_truncated("Excel", result.total, len(result.items))

    data = []
    for job in result.items:
        data.append({
            "平台": _text_cell(job.platform),
            "岗位名称": _text_cell(job.job_title),
            "公司": _text_cell(job.company),
            "城市": _text_cell(job.city),
            "薪资": _text_cell(job.salary),
            "薪资单位": _text_cell(job.salary_unit or ""),
            "岗位类型": _text_cell(job.job_type or ""),
            "工作方式": _text_cell(job.work_mode or ""),
            "学历": _text_cell(job.education or ""),
            "经验": _text_cell(job.experience or ""),
            "技能标签": _text_cell(job.skills or ""),
            "岗位链接": _text_cell(job.job_url or ""),
            "采集时间": _text_cell(job.created_at or ""),
        })

    df = pd.DataFrame(data)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="岗位数据")
        ws = writer.book["岗位数据"]
        # openpyxl 会把「=cmd...」写成公式节点，这里统一改回文本类型
        fixed = _force_text_cells(ws)
        if fixed:
            logger.info(f"[export] Excel 已把 {fixed} 个公式类单元格改为文本")
        if ws.max_row >= 1:
            ws.auto_filter.ref = ws.dimensions
        ws.freeze_panes = "A2"
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18

    output.seek(0)
    return output.getvalue(), meta


def export_excel(db: Session, filters: JobFilter) -> bytes:
    """兼容旧调用：只要字节数据。需要截断信息请用 build_excel()。"""
    data, _ = build_excel(db, filters)
    return data
