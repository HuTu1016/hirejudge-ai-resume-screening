import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal
from xml.etree import ElementTree as ET
import mammoth
from docx import Document
from core.config import get_settings
from pipeline.doc_engine import parse_document_unified

logger = logging.getLogger(__name__)

SectionKind = Literal["experience", "education", "skills", "projects", "summary", "other"]
QuarantineReason = Literal["encrypted_pdf", "parse_error"]

_EFFECTIVE_CHAR_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fa5]")
_SECTION_HEADING_RE = re.compile(
    r"^\s*(?:[一二三四五六七八九十\d]+[、.\s]*)?"
    r"(个人简介|自我评价|个人总结|职业概述|核心优势|summary|profile|"
    r"教育经历|教育背景|学历背景|学术背景|education|"
    r"工作经历|工作经验|工作履历|职业经历|任职经历|实习经历|社会实践|兼职经历|experience|employment|"
    r"项目经验|项目经历|核心项目|核心业绩|业绩亮点|销售业绩|主要成就|代表案例|案件经历|作品集|projects|achievements|portfolio|"
    r"专业技能|技能特长|技术栈|核心能力|专业能力|资格证书|资质证书|专业资质|证书与技能|荣誉奖项|语言能力|skills|certifications)\s*[:：]?\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_OCR_MAX_PAGES = 15
_OCR_TIMEOUT_SECONDS = 20.0


@dataclass
class ParsedDocument:
    raw_text: str
    effective_char_count: int
    parse_source: Literal["text", "ocr"] = "text"
    page_offsets: list[tuple[int, int, int]] = field(default_factory=list)
    quarantine_reason: QuarantineReason | None = None
    error_detail: str | None = None


@dataclass
class ResumeChunkData:
    chunk_index: int
    page_number: int
    section_type: SectionKind
    chunk_text: str
    char_start: int
    char_end: int


def count_effective_chars(text: str) -> int:
    """仅统计有效中英文与数字字符数，拦截全乱码符号伪文本（FR-6.1）。"""
    return len(_EFFECTIVE_CHAR_RE.findall(text))


def _decode_txt_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            if "\x00" not in text:
                return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _extract_docx_text(file_path: Path) -> str:
    doc = Document(str(file_path))
    parts: list[str] = []

    # 1. 页眉与页脚（常含姓名、电话、邮箱）
    for section in doc.sections:
        for hdr in (section.header, section.footer):
            if hdr is not None:
                for p in hdr.paragraphs:
                    if p.text.strip():
                        parts.append(p.text.strip())

    # 2. 正文段落
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())

    # 3. 表格（按底层 _tc 元素内存地址去重，彻底消除合并单元格重复提取）
    seen_tc: set[int] = set()
    for table in doc.tables:
        for row in table.rows:
            row_cells: list[str] = []
            for cell in row.cells:
                tc_id = id(cell._tc)
                if tc_id in seen_tc:
                    continue
                seen_tc.add(tc_id)
                cell_txt = cell.text.strip()
                if cell_txt:
                    row_cells.append(cell_txt)
            if row_cells:
                parts.append(" | ".join(row_cells))

    # 4. Word 悬浮文本框 (w:txbxContent)
    xml_bytes = doc.element.xml.encode("utf-8")
    root = ET.fromstring(xml_bytes)
    for txbx in root.iter():
        if txbx.tag.endswith("txbxContent"):
            tx_texts = [t.text.strip() for t in txbx.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
            if tx_texts:
                parts.append(" ".join(tx_texts))

    joined = "\n".join(parts)
    if count_effective_chars(joined) < 100:
        try:
            with file_path.open("rb") as f:
                m_res = mammoth.extract_raw_text(f)
                if count_effective_chars(m_res.value) > count_effective_chars(joined):
                    joined = m_res.value
        except Exception:
            pass
    return joined


def _extract_pdf_pymupdf(file_path: Path) -> tuple[str, list[tuple[int, int, int]]]:
    import pymupdf as fitz

    doc = fitz.open(str(file_path))
    try:
        if doc.is_encrypted:
            raise ValueError("Encrypted PDF")
        page_texts: list[str] = []
        offsets: list[tuple[int, int, int]] = []
        cursor = 0
        for page_idx, page in enumerate(doc, start=1):
            blocks = page.get_text("blocks")
            # 按 (y0, x0) 阅读序排列，兼容双栏与多块简历
            sorted_blocks = sorted(blocks, key=lambda b: (round(b[1] / 12.0), b[0]))
            p_txt = "\n".join(str(b[4]).strip() for b in sorted_blocks if len(b) > 4 and str(b[4]).strip())
            start = cursor
            page_texts.append(p_txt)
            cursor += len(p_txt) + 1
            offsets.append((page_idx, start, cursor))
        return "\n".join(page_texts), offsets
    finally:
        doc.close()


def _extract_pdf_pdfplumber(file_path: Path) -> str:
    import pdfplumber

    page_texts: list[str] = []
    with pdfplumber.open(str(file_path)) as pdf:
        for page in pdf.pages:
            txt = (page.extract_text() or "").strip()
            if txt:
                page_texts.append(txt)
    return "\n".join(page_texts)


def _run_rapidocr_sync(file_path: Path) -> tuple[str, list[tuple[int, int, int]]]:
    if get_settings().low_memory_mode:
        return "", []
    try:
        import pymupdf as fitz
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
    except ImportError:
        return "", []

    engine = RapidOCR()
    doc = fitz.open(str(file_path))
    try:
        texts: list[str] = []
        offsets: list[tuple[int, int, int]] = []
        cursor = 0
        for idx, page in enumerate(doc, start=1):
            if idx > _OCR_MAX_PAGES:
                break
            pix = page.get_pixmap(dpi=200)
            img_bytes = pix.tobytes("png")
            result, _ = engine(img_bytes)
            lines = [str(item[1]).strip() for item in (result or []) if len(item) > 1 and str(item[1]).strip()]
            p_txt = "\n".join(lines)
            start = cursor
            texts.append(p_txt)
            cursor += len(p_txt) + 1
            offsets.append((idx, start, cursor))
        return "\n".join(texts), offsets
    finally:
        doc.close()


async def parse_resume_file(
    file_path: Path,
    file_type: Literal["pdf", "docx", "txt"],
    ocr_runner: Callable[[Path], tuple[str, list[tuple[int, int, int]]]] | None = None,
) -> ParsedDocument:
    """
    多格式简历容错解析流水线（接入 DocVortex 多栏/表格主引擎 + 防退化回退 + 云端 VLM 扫描件兜底）：
    - TXT: UTF-8 -> GB18030 -> UTF-16
    - DOCX: DocVortex 原生结构化 + 页眉/页脚/文本框防漏校验 + 合并单元格自动去重 -> python-docx/mammoth 兜底
    - PDF: DocVortex 多栏与表格还原（含逐页 70% 防退化门禁回退 PyMuPDF） -> pdfplumber -> RapidOCR / 视觉 VLM 扫描件兜底
    """
    try:
        if not file_path.exists() or file_path.stat().st_size == 0:
            return ParsedDocument(
                raw_text="",
                effective_char_count=0,
                quarantine_reason="parse_error",
                error_detail="文件为空（0 字节）",
            )

        if file_type == "txt":
            text = _decode_txt_bytes(file_path.read_bytes())
            eff = count_effective_chars(text)
            if eff < 50:
                return ParsedDocument(
                    raw_text=text,
                    effective_char_count=eff,
                    quarantine_reason="parse_error",
                    error_detail=f"有效字符不足 50（当前 {eff}）",
                )
            return ParsedDocument(
                raw_text=text,
                effective_char_count=eff,
                parse_source="text",
                page_offsets=[(1, 0, len(text))],
            )

        if file_type == "docx":
            unified = await parse_document_unified(
                file_path=file_path,
                file_name=file_path.name,
                file_ext="docx",
                include_headers_footers=True,
                enable_vlm_fallback=False,
                use_cache=True,
            )
            if unified.quarantine_reason is not None:
                # 若 DocVortex 报错，再用 python-docx / mammoth 做一次兜底校验
                try:
                    fallback_text = _extract_docx_text(file_path)
                    fb_eff = count_effective_chars(fallback_text)
                    if fb_eff >= 50:
                        return ParsedDocument(
                            raw_text=fallback_text,
                            effective_char_count=fb_eff,
                            parse_source="text",
                            page_offsets=[(1, 0, len(fallback_text))],
                        )
                except Exception:
                    pass
                return ParsedDocument(
                    raw_text="",
                    effective_char_count=0,
                    quarantine_reason=unified.quarantine_reason,
                    error_detail=unified.error_detail or "DOCX 文件损坏或加密，无法提取正文",
                )

            best_text = unified.plain_text
            best_eff = unified.effective_char_count
            # 防退化：若 DocVortex 产出显著少于经典 python-docx 提取，合并/采用更完整版本
            if best_eff < 100:
                try:
                    legacy_text = _extract_docx_text(file_path)
                    legacy_eff = count_effective_chars(legacy_text)
                    if legacy_eff > best_eff:
                        best_text = legacy_text
                        best_eff = legacy_eff
                except Exception:
                    pass

            if best_eff < 50:
                return ParsedDocument(
                    raw_text=best_text,
                    effective_char_count=best_eff,
                    quarantine_reason="parse_error",
                    error_detail=f"DOCX 有效字符不足 50（当前 {best_eff}）",
                )
            return ParsedDocument(
                raw_text=best_text,
                effective_char_count=best_eff,
                parse_source="text",
                page_offsets=[(1, 0, len(best_text))],
            )

        # PDF：优先走统一引擎（含加密检查 + DocVortex 多栏/表格 + 逐页防退化 + 扫描页 RapidOCR/VLM 补救）
        # 当测试或调用方显式注入自定义 ocr_runner 时，先关闭内置单页 OCR/VLM 以尊重外部 ocr_runner 超时语义
        unified_pdf = await parse_document_unified(
            file_path=file_path,
            file_name=file_path.name,
            file_ext="pdf",
            include_headers_footers=True,
            enable_vlm_fallback=(ocr_runner is None),
            use_cache=(ocr_runner is None),
        )
        if unified_pdf.quarantine_reason == "encrypted_pdf":
            return ParsedDocument(
                raw_text="",
                effective_char_count=0,
                quarantine_reason="encrypted_pdf",
                error_detail="PDF 文件已加密或内部结构损坏，无法提取正文（已安全隔离）",
            )

        best_text = unified_pdf.plain_text
        best_eff = unified_pdf.effective_char_count
        offsets = unified_pdf.page_offsets
        parse_source: Literal["text", "ocr"] = "ocr" if unified_pdf.parse_source in ("ocr", "vlm", "hybrid") else "text"

        if best_eff < 100:
            try:
                plumber_text = _extract_pdf_pdfplumber(file_path)
                plumber_eff = count_effective_chars(plumber_text)
                if plumber_eff > best_eff:
                    best_text = plumber_text
                    best_eff = plumber_eff
                    offsets = [(1, 0, len(best_text))]
                    parse_source = "text"
            except Exception:
                pass

        if best_eff >= 50:
            return ParsedDocument(
                raw_text=best_text,
                effective_char_count=best_eff,
                parse_source=parse_source,
                page_offsets=offsets or [(1, 0, len(best_text))],
            )

        # 显式注入 ocr_runner 或兜底扫描件 RapidOCR（上限 15 页，硬超时 20s）
        runner = ocr_runner or _run_rapidocr_sync
        try:
            ocr_text, ocr_offsets = await asyncio.wait_for(
                asyncio.to_thread(runner, file_path),
                timeout=_OCR_TIMEOUT_SECONDS,
            )
            ocr_eff = count_effective_chars(ocr_text)
            if ocr_eff >= 50:
                return ParsedDocument(
                    raw_text=ocr_text,
                    effective_char_count=ocr_eff,
                    parse_source="ocr",
                    page_offsets=ocr_offsets or [(1, 0, len(ocr_text))],
                )
        except asyncio.TimeoutError:
            return ParsedDocument(
                raw_text=best_text,
                effective_char_count=best_eff,
                quarantine_reason="parse_error",
                error_detail="扫描件 OCR 识别超过 20s 硬超时已隔离",
            )
        except Exception:
            pass

        return ParsedDocument(
            raw_text=best_text,
            effective_char_count=best_eff,
            quarantine_reason="parse_error",
            error_detail=f"PDF 经多级解析后有效字符仍不足 50（当前 {best_eff}）",
        )
    except Exception as exc:
        logger.warning("Unexpected document parse error: %s", exc)
        return ParsedDocument(
            raw_text="",
            effective_char_count=0,
            quarantine_reason="parse_error",
            error_detail="文档解析发生内部异常，文件可能已损坏或格式不规范（已安全隔离）",
        )


def _classify_heading(raw_heading: str) -> SectionKind:
    h = raw_heading.lower()
    if any(k in h for k in ("教育", "学历", "学术", "education")):
        return "education"
    if any(k in h for k in ("工作", "职业", "任职", "实习", "实践", "兼职", "履历", "experience", "employment")):
        return "experience"
    if any(k in h for k in ("项目", "业绩", "成就", "案例", "案件", "作品", "project", "achievement", "portfolio")):
        return "projects"
    if any(k in h for k in ("技能", "技术", "能力", "证书", "资质", "荣誉", "语言", "skill", "certification")):
        return "skills"
    if any(k in h for k in ("简介", "评价", "总结", "概述", "优势", "summary", "profile")):
        return "summary"
    return "other"


def _page_for_offset(char_pos: int, page_offsets: list[tuple[int, int, int]]) -> int:
    for page_no, start, end in page_offsets:
        if start <= char_pos <= end:
            return page_no
    return 1


def chunk_sanitized_resume(
    sanitized_text: str,
    page_offsets: list[tuple[int, int, int]] | None = None,
    window_size: int = 500,
    overlap: int = 100,
) -> list[ResumeChunkData]:
    """
    按行首正则锚定章节，并以 500 字符窗口 / 100 字符重叠切分脱敏全文，
    确保每个切片的 sanitized_text[char_start:char_end] == chunk_text 100% 精确成立。
    """
    if not sanitized_text:
        return []
    offsets = page_offsets or [(1, 0, len(sanitized_text))]
    matches = list(_SECTION_HEADING_RE.finditer(sanitized_text))

    sections: list[tuple[SectionKind, int, int]] = []
    if not matches:
        sections.append(("other", 0, len(sanitized_text)))
    else:
        if matches[0].start() > 0:
            sections.append(("summary", 0, matches[0].start()))
        for idx, m in enumerate(matches):
            sec_kind = _classify_heading(m.group(1))
            sec_start = m.start()
            sec_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(sanitized_text)
            sections.append((sec_kind, sec_start, sec_end))

    chunks: list[ResumeChunkData] = []
    step = max(1, window_size - overlap)

    for sec_kind, sec_start, sec_end in sections:
        pos = sec_start
        while pos < sec_end:
            end = min(pos + window_size, sec_end)
            piece = sanitized_text[pos:end]
            if piece.strip():
                chunks.append(
                    ResumeChunkData(
                        chunk_index=len(chunks),
                        page_number=_page_for_offset(pos, offsets),
                        section_type=sec_kind,
                        chunk_text=piece,
                        char_start=pos,
                        char_end=end,
                    )
                )
            if end >= sec_end:
                break
            pos += step

    return chunks
