# -*- coding: utf-8 -*-
"""
简历解析服务
支持 PDF、Word、TXT 格式的简历文件解析
使用 MiMo/Qwen LLM 进行结构化信息提取
"""
import io
import json
import re
import uuid
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

from fastapi import UploadFile

from core.config import BASE_DIR, settings
from core.logger import get_logger
from core.exceptions import ModelCallException
from services.skill_extractor import extract_skills, split_skills

logger = get_logger("resume_service")


class ResumeContentError(ValueError):
    """简历内容不满足解析条件（内容过少/无法提取），可直接展示给用户。"""

# 上传目录：跟随 RESUME_UPLOAD_DIR，相对路径以 backend 目录为基准
# （此前直接用 UPLOAD_DIR/"resumes" 并在代码里另写一份，.env 改了不生效）
_upload_dir = Path(settings.RESUME_UPLOAD_DIR)
if not _upload_dir.is_absolute():
    _upload_dir = BASE_DIR / _upload_dir
UPLOAD_DIR = _upload_dir
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 支持的文件类型：跟随 RESUME_ALLOWED_TYPES，不再在代码里维护第二份
ALLOWED_EXTENSIONS = {
    ext.strip().lower().lstrip(".")
    for ext in settings.RESUME_ALLOWED_TYPES
    if ext.strip()
}

# 大小上限：跟随 RESUME_MAX_FILE_SIZE
MAX_FILE_SIZE = settings.RESUME_MAX_FILE_SIZE


# ===== 简历解析 Prompt =====
RESUME_PARSE_PROMPT = """你是一个专业的简历解析助手。请从以下简历文本中提取结构化信息。

## 输出要求
请以 JSON 格式输出，包含以下字段：

```json
{
  "name": "姓名",
  "phone": "电话号码",
  "email": "邮箱地址",
  "education": "最高学历(博士/硕士/本科/大专/高中/不限)",
  "school": "毕业院校",
  "major": "专业",
  "experience_years": 工作年限(数字),
  "current_company": "当前/最近公司",
  "current_position": "当前/最近职位",
  "skills": ["技能1", "技能2", ...],
  "work_experience": [
    {
      "company": "公司名",
      "position": "职位",
      "duration": "时间段",
      "description": "工作描述"
    }
  ],
  "education_experience": [
    {
      "school": "学校",
      "degree": "学历",
      "major": "专业",
      "duration": "时间段"
    }
  ],
  "expected_cities": ["期望城市1", "期望城市2"],
  "expected_salary_min": 期望最低薪资(数字，元/月),
  "expected_salary_max": 期望最高薪资(数字，元/月),
  "expected_job_type": "期望用工身份(只能从 实习/校招/社招/兼职/外包 中选一个)",
  "self_evaluation": "自我评价"
}
```

## 注意事项
1. 如果某个字段在简历中找不到，设置为 null
2. 技能列表请提取所有提到的技术栈、工具、语言等
3. 工作年限请根据工作经历计算
4. 薪资请统一换算为元/月
5. 学历请标准化为：博士/硕士/本科/大专/高中

## 简历内容
{resume_text}

请输出 JSON 格式的解析结果："""


def _pdf_bytes_to_text(data: bytes) -> str:
    """
    从 PDF 字节流提取文本。
    按 pypdf → PyPDF2 → pdfplumber 顺序降级：
      - pypdf：PyPDF2 的官方继任者，持续维护，优先使用
      - PyPDF2：老版本兼容
      - pdfplumber：对扫描件/复杂排版效果更好，但依赖较重
    """
    # 1) pypdf
    try:
        from pypdf import PdfReader
    except ImportError:
        # 降级链路的一环，最终三级都缺才算功能不可用（末尾会打 warning）
        logger.debug("pypdf 不可用，降级 PyPDF2")
    else:
        reader = PdfReader(io.BytesIO(data))
        parts = [p.extract_text() for p in reader.pages]
        return "\n".join(t for t in parts if t)

    # 2) PyPDF2
    try:
        import PyPDF2
    except ImportError:
        logger.debug("PyPDF2 不可用，降级 pdfplumber")
    else:
        reader = PyPDF2.PdfReader(io.BytesIO(data))
        parts = [p.extract_text() for p in reader.pages]
        return "\n".join(t for t in parts if t)

    # 3) pdfplumber
    try:
        import pdfplumber
    except ImportError:
        raise RuntimeError("未安装 PDF 解析库: pip install pypdf（推荐）或 pdfplumber")

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        parts = [p.extract_text() for p in pdf.pages]
    return "\n".join(t for t in parts if t)


def extract_text_from_pdf(file_path: str) -> str:
    """从 PDF 文件提取文本"""
    try:
        with open(file_path, "rb") as f:
            return _pdf_bytes_to_text(f.read())
    except RuntimeError:
        raise
    except Exception as e:
        logger.error(f"PDF 解析失败: {e}")
        raise


def _docx_bytes_to_text(data: bytes) -> str:
    """从 Word 字节流提取文本（段落 + 表格）"""
    try:
        from docx import Document
    except ImportError:
        raise RuntimeError("未安装 python-docx: pip install python-docx")

    doc = Document(io.BytesIO(data))
    text_parts = []

    for para in doc.paragraphs:
        if para.text.strip():
            text_parts.append(para.text)

    # 也提取表格中的文本
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    text_parts.append(cell.text)

    return "\n".join(text_parts)


def extract_text_from_docx(file_path: str) -> str:
    """从 Word 文档提取文本"""
    try:
        with open(file_path, "rb") as f:
            return _docx_bytes_to_text(f.read())
    except RuntimeError:
        raise
    except Exception as e:
        logger.error(f"Word 文档解析失败: {e}")
        raise


def _txt_bytes_to_text(data: bytes) -> str:
    """从文本字节流解码，兼容 utf-8 / gbk / gb2312 / latin-1"""
    for encoding in ("utf-8", "gbk", "gb2312", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise RuntimeError("无法识别文件编码")


def extract_text_from_txt(file_path: str) -> str:
    """从 TXT 文件提取文本"""
    try:
        with open(file_path, "rb") as f:
            return _txt_bytes_to_text(f.read())
    except RuntimeError:
        raise
    except Exception as e:
        logger.error(f"TXT 文件解析失败: {e}")
        raise


def extract_text_from_bytes(content: bytes, file_ext: str) -> str:
    """
    从文件字节流直接提取文本（无需落盘）。
    供「上传即分析」这类不保存文件的接口复用，
    保证 PDF / Word 走真正的解析器，而不是按 utf-8 强行解码得到乱码。
    """
    ext = (file_ext or "").lower().lstrip(".")
    if ext == "pdf":
        return _pdf_bytes_to_text(content)
    if ext in ("docx", "doc"):
        return _docx_bytes_to_text(content)
    if ext == "txt":
        return _txt_bytes_to_text(content)
    raise ValueError(f"不支持的文件类型: {ext}")


def extract_text(file_path: str) -> str:
    """根据文件类型提取文本"""
    file_ext = Path(file_path).suffix.lower().lstrip('.')
    
    if file_ext == 'pdf':
        return extract_text_from_pdf(file_path)
    elif file_ext in ('docx', 'doc'):
        return extract_text_from_docx(file_path)
    elif file_ext == 'txt':
        return extract_text_from_txt(file_path)
    else:
        raise ValueError(f"不支持的文件类型: {file_ext}")


def parse_resume_with_llm(resume_text: str) -> Dict[str, Any]:
    """
    使用 LLM 解析简历文本
    
    Args:
        resume_text: 简历原始文本
    
    Returns:
        解析后的结构化数据
    """
    from services.llm.provider import get_provider
    
    # 获取 LLM Provider
    # 跟随配置，不再硬编码模型名（硬编码会绕过 RESUME_PARSE_MODEL，改配置无效）
    provider = get_provider(settings.RESUME_PARSE_MODEL)
    
    # 构建 prompt
    #
    # ⚠️ 这里绝对不能用 str.format()：模板里含 JSON 示例 `{ "name": ... }`，
    # .format() 会把 "name" 当成占位符并抛 KeyError: '\n  "name"'。
    # 该 bug 导致简历的 LLM 解析从未成功过（此前直接 500，加了降级后才被兜住）。
    prompt = RESUME_PARSE_PROMPT.replace("{resume_text}", resume_text[:4000])
    
    messages = [
        {"role": "system", "content": "你是一个专业的简历解析助手，输出格式为 JSON。"},
        {"role": "user", "content": prompt}
    ]
    
    try:
        # 调用 LLM。必须套同步闸门：本函数跑在线程池里（路由用 run_in_threadpool），
        # 拿不到 asyncio 版 llm_slot()，不套的话并发上限等于线程池大小（默认 120 路）。
        # 排不上槽位会抛 429，由 parse_resume 捕获后降级为规则解析并标注原因。
        from services.llm.concurrency import llm_slot_sync

        with llm_slot_sync():
            response = provider.chat(messages, temperature=0.1, max_tokens=2000)
        
        # 提取 JSON
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            parsed_data = json.loads(json_match.group())
            return parsed_data
        else:
            logger.warning("LLM 返回中未找到 JSON")
            return {"error": "解析失败", "raw_response": response[:500]}
            
    except json.JSONDecodeError as e:
        logger.error(f"JSON 解析失败: {e}")
        return {"error": f"JSON 解析失败: {e}"}
    except ModelCallException as e:
        logger.error(f"LLM 调用失败: {e}")
        raise
    except Exception as e:
        logger.error(f"简历解析异常: {e}")
        raise


def parse_resume_by_rules(text: str) -> Dict[str, Any]:
    """
    规则解析：LLM 不可用时的降级路径。

    只提取高置信度字段（电话 / 邮箱 / 学历 / 技能 / 年限）；
    姓名用启发式猜错率太高，宁可不填 —— 填错比空着更误导人。

    设计目的：内网模型一断，简历上传不该整条链路失败，
    至少要把能用正则拿到的结构化信息交出去，并明确标注「这是降级结果」。
    """
    result: Dict[str, Any] = {}

    phone_match = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", text)
    if phone_match:
        result["phone"] = phone_match.group(1)

    email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    if email_match:
        result["email"] = email_match.group(0)

    # 学历：取文本里出现的最高学历关键词
    for kw in ("博士", "硕士", "研究生", "本科", "大专", "专科", "高中", "中专"):
        if kw in text:
            result["education"] = kw
            break

    # 工作年限："3年经验" / "5 年以上开发经验"
    exp_match = re.search(r"(\d+)\s*年(?:以上)?[^\n。]{0,12}(?:工作|开发|经验|从业)", text)
    if exp_match:
        result["experience_years"] = float(exp_match.group(1))

    # 技能：复用已有的关键词提取（split_skills 会做规范名对齐与去重）
    skills = split_skills(extract_skills(text))
    if skills:
        result["skills"] = skills

    # 期望城市：「期望城市：北京/上海」
    city_match = re.search(r"期望城市[:：]\s*([^\n。]{2,30})", text)
    if city_match:
        result["expected_cities"] = [
            c.strip() for c in re.split(r"[/、,，\s]+", city_match.group(1)) if c.strip()
        ]

    return result


def normalize_education(education: str) -> str:
    """
    标准化学历。

    复用岗位侧的 field_normalizer 实现：此前这里是第二份映射表，
    两份各自演化会导致简历与岗位的学历口径对不上（例如学历匹配漏判）。
    """
    from services.field_normalizer import normalize_education as _normalize_education

    return _normalize_education(education)


def normalize_experience_years(years) -> Optional[float]:
    """标准化工作年限"""
    if years is None:
        return None
    
    try:
        years = float(years)
        if years < 0:
            return 0
        if years > 50:
            return 50
        return round(years, 1)
    except (ValueError, TypeError):
        return None


def get_file_ext(filename: str) -> str:
    """安全提取扩展名（小写、无点号），文件名缺失时返回空串"""
    return Path(filename or "").suffix.lower().lstrip(".")


async def read_upload_with_limit(file: UploadFile, max_size: int) -> bytes:
    """
    边读边校验大小，超限立即中断并丢弃已读内容。

    相比 await file.read()，避免把超大文件一次性读进内存（内存放大攻击）；
    同时读之前不做大小判断，因为客户端声明的 Content-Length 不可信。
    """
    chunks = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_size:
            raise ValueError(f"文件大小超过 {max_size // 1024 // 1024}MB 限制")
        chunks.append(chunk)
    return b"".join(chunks)


def save_uploaded_file(file_content: bytes, filename: str, user_id: int) -> Tuple[str, str]:
    """
    保存上传的文件。

    安全说明：原始文件名只用于展示，落盘名一律由 UUID 生成，
    不拼接任何外部输入，杜绝 "../../xxx" 穿越出上传目录。

    Returns:
        (file_path, file_type)
    """
    file_ext = get_file_ext(filename)
    if file_ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型: {file_ext}，支持: {', '.join(sorted(ALLOWED_EXTENSIONS))}")

    if len(file_content) > settings.RESUME_MAX_FILE_SIZE:
        raise ValueError(f"文件大小超过 {settings.RESUME_MAX_FILE_SIZE // 1024 // 1024}MB 限制")

    # 落盘名不含任何用户可控内容
    safe_filename = f"{user_id}_{uuid.uuid4().hex}.{file_ext}"
    file_path = UPLOAD_DIR / safe_filename

    # 保存文件
    with open(file_path, "wb") as f:
        f.write(file_content)

    logger.info(f"文件已保存: {file_path}（原始名: {filename}）")
    return str(file_path), file_ext


def parse_resume(file_path: str, file_type: str) -> Dict[str, Any]:
    """
    解析简历文件
    
    Args:
        file_path: 文件路径
        file_type: 文件类型
    
    Returns:
        解析结果
    """
    logger.info(f"开始解析简历: {file_path}")
    
    # 1. 提取文本
    raw_text = extract_text(file_path)
    if not raw_text or len(raw_text.strip()) < 50:
        raise ResumeContentError("简历内容过少或无法提取文本")
    
    logger.info(f"提取文本长度: {len(raw_text)}")
    
    # 2. LLM 解析；失败则降级为规则解析，保证断网/模型不可用时仍能出结果
    degraded = False
    degraded_reason = None
    try:
        parsed_data = parse_resume_with_llm(raw_text)
        # 模型返回 {"error": ...}（无 JSON / JSON 解析失败）或非 dict 时，
        # 以前被当成正常解析：degraded=False、status=parsed，字段却全空。
        error = None
        if not isinstance(parsed_data, dict):
            error = f"返回类型异常: {type(parsed_data).__name__}"
        elif parsed_data.get("error"):
            error = str(parsed_data.get("error"))
        if error:
            logger.warning(f"LLM 解析结果不可用，降级为规则解析: {error}")
            parsed_data = parse_resume_by_rules(raw_text)
            degraded = True
            degraded_reason = f"LLM 解析失败: {error}"[:200]
    except Exception as exc:  # noqa: BLE001  任何 LLM 侧失败都走降级，不能整条链路挂掉
        logger.warning(
            f"LLM 解析失败，降级为规则解析: {type(exc).__name__}: {exc}"
        )
        parsed_data = parse_resume_by_rules(raw_text)
        degraded = True
        degraded_reason = f"{type(exc).__name__}: {str(exc)[:200]}"

    # 3. 后处理
    result = {
        "raw_text": raw_text[:5000],  # 限制存储长度
        "parsed_data": parsed_data,
        # 降级标记：调用方/前端据此提示「AI 解析不可用，以下为规则提取结果」
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "name": parsed_data.get("name"),
        "phone": parsed_data.get("phone"),
        "email": parsed_data.get("email"),
        "education": normalize_education(parsed_data.get("education", "")),
        "school": parsed_data.get("school"),
        "major": parsed_data.get("major"),
        "experience_years": normalize_experience_years(parsed_data.get("experience_years")),
        "current_company": parsed_data.get("current_company"),
        "current_position": parsed_data.get("current_position"),
        "skills": parsed_data.get("skills", []),
        "expected_cities": parsed_data.get("expected_cities", []),
        "expected_salary_min": parsed_data.get("expected_salary_min"),
        "expected_salary_max": parsed_data.get("expected_salary_max"),
        "expected_job_type": parsed_data.get("expected_job_type", "社招"),
        "status": "parsed_degraded" if degraded else "parsed",
    }
    
    logger.info(f"简历解析完成: {result.get('name', '未知')}")
    return result


__all__ = [
    "extract_text",
    "extract_text_from_bytes",
    "parse_resume_with_llm",
    "parse_resume_by_rules",
    "parse_resume",
    "save_uploaded_file",
    "read_upload_with_limit",
    "get_file_ext",
    "normalize_education",
    "normalize_experience_years",
    "UPLOAD_DIR",
    "ALLOWED_EXTENSIONS",
]
