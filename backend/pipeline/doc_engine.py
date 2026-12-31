"""
OmniWork 统一多格式文档解析中心（直接复用 MinerU 4.5 核心引擎 `docvortex` + 移植 MinerU 防退化与渐进读模式）：
1. 一套引擎统一服务「简历筛选」「通用办公助手」「学习工坊」「企业知识库 RAG」四大链路；
2. 原生支持 16+ 格式：PDF / DOCX / DOC / PPTX / PPT / XLSX / XLS / WPS / ET / DPS / RTF / ODT / ODS / ODP / EPUB / HTML / OFD / CSV / MD / TXT / JSON；
3. PDF 逐页分级与防退化门禁（借鉴 MinerU `flash_layout.py` & `diagnostics.py`）：
   - 原生文字页直走 `docvortex`（多栏阅读序 + 表格转 Markdown + 跨页表格合并）；
   - 逐页校验有效字符覆盖率，若增强解析低于原生 PyMuPDF 70%（且原生 >= 80 字）自动回退保留原生页，杜绝丢字退化；
   - 基于对比度检测（`calculate_contrast`）自动识别扫描页/图片页：开发机优先离线 RapidOCR，云端 `LOW_MEMORY_MODE=true` 或本地 OCR 失败时无缝降级调用平台已有视觉 VLM 槽位，彻底解决云端扫描件“失明”；
4. SHA-256 进程级 LRU 缓存 + MinerU `Doclib` 风格分页/游标渐进读取（`page_range` + `after` 定位符 `p{page}:b{idx}`），终结 3000 字粗暴截断。
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import io
import logging
from pathlib import Path
import re
import threading
from typing import Any, Callable, Literal
from xml.etree import ElementTree as ET

from core.config import get_settings

logger = logging.getLogger(__name__)

# 抑制 docvortex 内部的 loguru DEBUG 刷屏，仅保留 WARNING 以上
try:
    from loguru import logger as _loguru_logger

    _loguru_logger.disable("docvortex")
except Exception:
    pass

QuarantineReason = Literal["encrypted_pdf", "parse_error"]
ParseSource = Literal["text", "ocr", "vlm", "hybrid"]

# DocVortex 原生直出支持的非纯文本二进制/标记文档扩展名
DOCVORTEX_SUPPORTED_EXTS: frozenset[str] = frozenset(
    {
        "pdf",
        "docx",
        "doc",
        "pptx",
        "ppt",
        "xlsx",
        "xls",
        "wps",
        "et",
        "dps",
        "rtf",
        "odt",
        "ods",
        "odp",
        "epub",
        "html",
        "htm",
        "ofd",
    }
)

PLAIN_TEXT_EXTS: frozenset[str] = frozenset({"txt", "md", "markdown", "json", "csv", "tsv", "log"})

ALL_DOCUMENT_EXTS: frozenset[str] = DOCVORTEX_SUPPORTED_EXTS | PLAIN_TEXT_EXTS

_EFFECTIVE_CHAR_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fa5]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_SYNTAX_STRIP_RE = re.compile(r"[#*_`>|~-]{2,}")

# 单次 PDF 扫描页 OCR / VLM 上限，防止百页扫描书拖垮内存与配额
_OCR_MAX_PAGES = 15
_VLM_MAX_PAGES = 8
_SCAN_PAGE_MIN_CHARS = 35
_SCAN_CONTRAST_THRESHOLD = 0.14
_REGRESSION_NATIVE_MIN_CHARS = 80
_REGRESSION_MIN_RETAIN_RATIO = 0.70

# 进程级 SHA-256 解析产物 LRU 缓存（借鉴 MinerU Doclib 去重缓存）
_CACHE_LOCK = threading.Lock()
_DOC_CACHE: OrderedDict[tuple[str, bool, bool], "UnifiedDocument"] = OrderedDict()
_DOC_CACHE_MAX_ITEMS = 48

_RAPID_OCR_SINGLETON: Any = None
_RAPID_OCR_FAILED = False


@dataclass
class DocBlock:
    page_no: int
    block_idx: int
    block_type: str
    markdown: str
    plain_text: str
    level: int | None = None
    bbox: list[float] | None = None

    @property
    def locator(self) -> str:
        return f"p{self.page_no}:b{self.block_idx}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "pageNo": self.page_no,
            "blockIdx": self.block_idx,
            "type": self.block_type,
            "level": self.level,
            "bbox": self.bbox,
            "markdown": self.markdown,
        }


@dataclass
class DocPage:
    page_no: int
    markdown: str
    plain_text: str
    blocks: list[DocBlock] = field(default_factory=list)
    source: Literal["native", "ocr", "vlm", "fallback"] = "native"
    native_char_count: int = 0
    output_char_count: int = 0


@dataclass
class UnifiedDocument:
    sha256: str
    file_name: str
    file_ext: str
    engine: str
    parse_source: ParseSource
    page_count: int
    pages: list[DocPage] = field(default_factory=list)
    markdown: str = ""
    plain_text: str = ""
    toc: list[dict[str, Any]] = field(default_factory=list)
    effective_char_count: int = 0
    diagnostics: list[str] = field(default_factory=list)
    quarantine_reason: QuarantineReason | None = None
    error_detail: str | None = None

    @property
    def page_offsets(self) -> list[tuple[int, int, int]]:
        """计算各页在 plain_text 中的精确字符区间 (page_no, start, end)。"""
        offsets: list[tuple[int, int, int]] = []
        cursor = 0
        for idx, p in enumerate(self.pages):
            txt = p.plain_text
            start = cursor
            end = start + len(txt)
            offsets.append((p.page_no, start, end))
            cursor = end + (1 if idx + 1 < len(self.pages) else 0)
        return offsets or [(1, 0, len(self.plain_text))]


def count_effective_chars(text: str) -> int:
    """仅统计有效中英文与数字字符数，拦截全乱码符号伪文本。"""
    return len(_EFFECTIVE_CHAR_RE.findall(text or ""))


def decode_text_bytes(raw: bytes) -> str:
    """多编码容错解码纯文本字节流（UTF-8-SIG -> UTF-8 -> GB18030 -> UTF-16）。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            if "\x00" not in text:
                return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def clear_doc_engine_cache() -> None:
    """清空进程级解析缓存（用于测试或手动刷新）。"""
    with _CACHE_LOCK:
        _DOC_CACHE.clear()


def _get_cached_doc(key: tuple[str, bool, bool]) -> UnifiedDocument | None:
    with _CACHE_LOCK:
        doc = _DOC_CACHE.get(key)
        if doc is not None:
            _DOC_CACHE.move_to_end(key)
        return doc


def _put_cached_doc(key: tuple[str, bool, bool], doc: UnifiedDocument) -> None:
    if doc.quarantine_reason is not None:
        return
    with _CACHE_LOCK:
        _DOC_CACHE[key] = doc
        _DOC_CACHE.move_to_end(key)
        while len(_DOC_CACHE) > _DOC_CACHE_MAX_ITEMS:
            _DOC_CACHE.popitem(last=False)


def _get_rapidocr_engine() -> Any | None:
    global _RAPID_OCR_SINGLETON, _RAPID_OCR_FAILED
    if get_settings().low_memory_mode:
        return None
    if _RAPID_OCR_SINGLETON is not None:
        return _RAPID_OCR_SINGLETON
    if _RAPID_OCR_FAILED:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        _RAPID_OCR_SINGLETON = RapidOCR()
        return _RAPID_OCR_SINGLETON
    except Exception as exc:
        _RAPID_OCR_FAILED = True
        logger.debug("RapidOCR singleton unavailable: %s", exc)
        return None


def _markdown_to_plain_text(md: str) -> str:
    """将 Markdown/HTML 表格片段转为保留行结构与单元格分隔的清晰纯文本（供简历脱敏与偏移对齐）。"""
    if not md:
        return ""
    text = md.replace("\r\n", "\n")
    if "<table" in text.lower() or "<td" in text.lower():
        text = re.sub(r"</t[dh]\s*>", " | ", text, flags=re.IGNORECASE)
        text = re.sub(r"</tr\s*>", "\n", text, flags=re.IGNORECASE)
        text = _HTML_TAG_RE.sub(" ", text)
    # 剔除 Markdown 标题井号前缀与表格分隔线，保留真实语义文字
    lines: list[str] = []
    for raw_line in text.split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if re.match(r"^\|?[\s:|-]+\|?$", stripped) and "-" in stripped:
            continue
        cleaned = re.sub(r"^#{1,6}\s+", "", stripped)
        cleaned = cleaned.replace("**", "").replace("__", "")
        # 还原 DocVortex Markdown 渲染器为防斜体/语法冲突而加的反斜杠转义（如 \_ \* \[ \]），
        # 避免简历邮箱（zhang_san@corp.com）或代码/工单号在纯文本脱敏与检索中失真。
        cleaned = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|])", r"\1", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _extract_docx_extras_sync(file_path: Path) -> list[str]:
    """补充提取 DOCX 页眉/页脚与悬浮文本框（防止简历联系方式写在页眉或文本框中漏检）。"""
    try:
        from docx import Document

        doc = Document(str(file_path))
        extras: list[str] = []
        for section in doc.sections:
            for hdr in (section.header, section.footer):
                if hdr is not None:
                    for p in hdr.paragraphs:
                        t = p.text.strip()
                        if t:
                            extras.append(t)
        xml_bytes = doc.element.xml.encode("utf-8")
        root = ET.fromstring(xml_bytes)
        for txbx in root.iter():
            if txbx.tag.endswith("txbxContent"):
                tx_texts = [t.text.strip() for t in txbx.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                if tx_texts:
                    extras.append(" ".join(tx_texts))
        return extras
    except Exception:
        return []


def _extract_pdf_native_pages_pymupdf(raw_bytes: bytes) -> tuple[int, list[str], list[tuple[int, str]]]:
    """
    使用 PyMuPDF 一次性校验 PDF 完整性/加密态，并按页提取原生文本基线与内置目录大纲。
    遇到损坏或加密 PDF 抛出 ValueError('encrypted_or_corrupted')。
    """
    import pymupdf as fitz

    try:
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"encrypted_or_corrupted: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise ValueError("encrypted_or_corrupted: PDF is encrypted")
        page_texts: list[str] = []
        for page in doc:
            blocks = page.get_text("blocks")
            sorted_blocks = sorted(blocks, key=lambda b: (round(b[1] / 12.0), b[0]))
            p_txt = "\n".join(str(b[4]).strip() for b in sorted_blocks if len(b) > 4 and str(b[4]).strip())
            page_texts.append(p_txt)
        toc_raw = doc.get_toc() or []
        native_toc = [
            (max(1, min(6, int(lvl))), str(title).strip())
            for lvl, title, _p in toc_raw
            if str(title).strip()
        ]
        return len(page_texts), page_texts, native_toc
    finally:
        doc.close()


def _render_pdf_page_image_and_contrast(raw_bytes: bytes, page_idx_zero: int, dpi: int = 180) -> tuple[bytes, float]:
    """渲染单页 PDF 为 JPEG 字节（最长边 <= 1600px）并计算对比度（借鉴 MinerU calculate_contrast）。"""
    import numpy as np
    from PIL import Image
    import pymupdf as fitz

    doc = fitz.open(stream=raw_bytes, filetype="pdf")
    try:
        page = doc[page_idx_zero]
        pix = page.get_pixmap(dpi=dpi)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    finally:
        doc.close()

    # 降采样计算页面灰度对比度，区分“真白页”与“含扫描文字/图表的页面”
    arr = np.asarray(img)[::4, ::4]
    contrast = 0.0
    try:
        from docvortex.assets import calculate_contrast

        contrast = float(calculate_contrast(arr, "rgb"))
    except Exception:
        gray = arr.mean(axis=2) / 255.0
        contrast = float(gray.std())

    if max(img.size) > 1600:
        img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=84, optimize=True)
    return buf.getvalue(), contrast


def _run_rapidocr_on_image_bytes(img_bytes: bytes) -> str:
    engine = _get_rapidocr_engine()
    if engine is None:
        return ""
    try:
        result, _ = engine(img_bytes)
        lines = [str(item[1]).strip() for item in (result or []) if len(item) > 1 and str(item[1]).strip()]
        return "\n".join(lines)
    except Exception as exc:
        logger.debug("RapidOCR single-page fallback failed: %s", exc)
        return ""


def _convert_middle_json_to_pages(
    middle_json: Any,
    *,
    include_headers_footers: bool,
) -> tuple[list[DocPage], list[dict[str, Any]]]:
    """将 DocVortex MiddleJson 转为带精准 locator 的统一 DocPage 与目录 TOC。"""
    from docvortex.options import LatexDelimitersConfig
    from docvortex.render.markdown import render_single_block
    from docvortex.schema import BlockType

    delimiters = LatexDelimitersConfig()
    skip_types = set()
    if not include_headers_footers:
        skip_types = {BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER, BlockType.ASIDE_TEXT}

    pages: list[DocPage] = []
    toc: list[dict[str, Any]] = []

    for page_idx, page in enumerate(middle_json.pages or [], start=1):
        blocks: list[DocBlock] = []
        md_parts: list[str] = []
        plain_parts: list[str] = []

        for blk in page.blocks or []:
            btype = getattr(blk, "type", None)
            if btype in skip_types:
                continue
            btype_str = btype.value if hasattr(btype, "value") else str(btype or "text")
            try:
                rendered_md = (
                    render_single_block(
                        blk,
                        delimiters=delimiters,
                        asset_base_url="",
                    )
                    or ""
                ).strip()
            except Exception:
                rendered_md = ""

            if not rendered_md:
                continue

            plain = _markdown_to_plain_text(rendered_md)
            if not plain and btype_str not in ("image", "chart"):
                continue

            lvl_raw = getattr(blk, "level", None)
            lvl = int(lvl_raw) if isinstance(lvl_raw, int) else (1 if btype_str == "doc_title" else (2 if btype_str == "paragraph_title" else None))
            bbox_raw = getattr(blk, "bbox", None)
            bbox = [round(float(x), 1) for x in bbox_raw] if (bbox_raw and len(bbox_raw) == 4) else None

            block_idx = len(blocks) + 1
            doc_blk = DocBlock(
                page_no=page_idx,
                block_idx=block_idx,
                block_type=btype_str,
                markdown=rendered_md,
                plain_text=plain,
                level=lvl,
                bbox=bbox,
            )
            blocks.append(doc_blk)
            md_parts.append(rendered_md)
            if plain:
                plain_parts.append(plain)

            if btype_str in ("doc_title", "paragraph_title") and plain:
                toc.append(
                    {
                        "level": lvl or 2,
                        "title": plain[:160],
                        "pageNo": page_idx,
                        "locator": doc_blk.locator,
                    }
                )

        page_md = "\n\n".join(md_parts).strip()
        page_plain = "\n".join(plain_parts).strip()
        pages.append(
            DocPage(
                page_no=page_idx,
                markdown=page_md,
                plain_text=page_plain,
                blocks=blocks,
                source="native",
                output_char_count=count_effective_chars(page_plain),
            )
        )

    return pages, toc


def _parse_plain_text_document(
    raw_bytes: bytes,
    *,
    sha256: str,
    file_name: str,
    file_ext: str,
) -> UnifiedDocument:
    text = decode_text_bytes(raw_bytes).replace("\r\n", "\n").strip()
    eff = count_effective_chars(text)
    blocks: list[DocBlock] = []
    toc: list[dict[str, Any]] = []
    in_fence = False
    para_buf: list[str] = []

    def _flush_para() -> None:
        nonlocal para_buf
        body = "\n".join(para_buf).strip()
        para_buf = []
        if not body:
            return
        bidx = len(blocks) + 1
        blocks.append(
            DocBlock(
                page_no=1,
                block_idx=bidx,
                block_type="text",
                markdown=body,
                plain_text=_markdown_to_plain_text(body) or body,
            )
        )

    for line in text.split("\n"):
        if re.match(r"^\s*(?:```|~~~)", line):
            in_fence = not in_fence
            para_buf.append(line)
            continue
        if not in_fence:
            m = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line)
            if m:
                _flush_para()
                lvl = len(m.group(1))
                title = m.group(2).strip()
                bidx = len(blocks) + 1
                blk = DocBlock(
                    page_no=1,
                    block_idx=bidx,
                    block_type="doc_title" if lvl == 1 else "paragraph_title",
                    markdown=line.strip(),
                    plain_text=title,
                    level=lvl,
                )
                blocks.append(blk)
                toc.append({"level": lvl, "title": title[:160], "pageNo": 1, "locator": blk.locator})
                continue
            if not line.strip():
                _flush_para()
                continue
        para_buf.append(line)
    _flush_para()

    page = DocPage(
        page_no=1,
        markdown=text,
        plain_text=text,
        blocks=blocks,
        source="native",
        native_char_count=eff,
        output_char_count=eff,
    )
    return UnifiedDocument(
        sha256=sha256,
        file_name=file_name,
        file_ext=file_ext,
        engine="text_native",
        parse_source="text",
        page_count=1,
        pages=[page],
        markdown=text,
        plain_text=text,
        toc=toc,
        effective_char_count=eff,
    )


def _run_docvortex_sync(
    raw_bytes: bytes,
    *,
    file_ext: str,
    include_headers_footers: bool,
) -> tuple[list[DocPage], list[dict[str, Any]], list[str]]:
    import docvortex

    dv_suffix = "html" if file_ext == "htm" else file_ext
    res = docvortex.parse(raw_bytes, file_suffix=dv_suffix)  # type: ignore[arg-type]
    pages, toc = _convert_middle_json_to_pages(
        res.middle_json,
        include_headers_footers=include_headers_footers,
    )
    diag_msgs = [f"{getattr(d, 'code', 'diag')}: {getattr(d, 'message', d)}" for d in (res.diagnostics or [])]
    return pages, toc, diag_msgs


async def _enhance_scanned_pdf_page(
    raw_bytes: bytes,
    page_no: int,
    *,
    file_name: str,
    enable_vlm_fallback: bool,
    ocr_page_runner: Callable[[bytes, int], str] | None = None,
) -> tuple[str, Literal["ocr", "vlm"] | None]:
    """
    对单页扫描/图片型 PDF 执行分层补救：
    1. 优先本地 RapidOCR（非低内存模式，零外部费用）；
    2. 云端 LOW_MEMORY_MODE=true 或本地 OCR 失败时，自动走平台已有视觉 VLM 槽位，
       按 Markdown 还原正文、多栏、表格与公式，彻底解决云端扫描件失明问题。
    """
    img_bytes, contrast = await asyncio.to_thread(_render_pdf_page_image_and_contrast, raw_bytes, page_no - 1)
    if contrast < _SCAN_CONTRAST_THRESHOLD:
        # 真正空白页（无有效对比度），跳过 OCR/VLM 节省算力
        return "", None

    # 1. 本地 OCR 或外部注入测试替身
    if ocr_page_runner is not None:
        ocr_txt = await asyncio.to_thread(ocr_page_runner, img_bytes, page_no)
    else:
        ocr_txt = await asyncio.to_thread(_run_rapidocr_on_image_bytes, img_bytes)
    if count_effective_chars(ocr_txt) >= _SCAN_PAGE_MIN_CHARS:
        return ocr_txt.strip(), "ocr"

    # 2. 视觉 VLM 兜底（云端低内存扫描件救星）
    if enable_vlm_fallback:
        try:
            from agents.llm_client import analyze_image_with_vision_llm

            vlm_res = await analyze_image_with_vision_llm(
                img_bytes,
                mime="image/jpeg",
                hint=(
                    f"这是文档《{file_name}》第 {page_no} 页的扫描页面。"
                    "请按阅读顺序完整提取所有文字、标题（用 Markdown # 表示）、"
                    "表格（用 Markdown 表格语法）与数学公式（用 LaTeX $...$），严禁遗漏或编造内容。"
                ),
            )
            if vlm_res is not None:
                _slot_id, vlm_text = vlm_res
                if count_effective_chars(vlm_text) >= 20:
                    return vlm_text.strip(), "vlm"
        except Exception as exc:
            logger.info("VLM scan-page fallback skipped on %s p.%d: %s", file_name, page_no, exc)

    return ocr_txt.strip(), ("ocr" if ocr_txt.strip() else None)


async def parse_document_unified(
    *,
    file_path: Path | None = None,
    raw_bytes: bytes | None = None,
    file_name: str = "document",
    file_ext: str | None = None,
    include_headers_footers: bool = False,
    enable_vlm_fallback: bool = True,
    enable_title_leveling: bool = False,
    ocr_page_runner: Callable[[bytes, int], str] | None = None,
    use_cache: bool = True,
) -> UnifiedDocument:
    """
    统一文档解析主入口：
    - 接收 file_path 或 raw_bytes；
    - 自动命中 SHA-256 缓存；
    - PDF 具备加密校验 + DocVortex 多栏/表格解析 + 逐页防退化门禁 + 扫描页 OCR/VLM 分层补救；
    - 非 PDF（DOCX/DOC/PPTX/PPT/WPS/XLSX/RTF/HTML/EPUB/ODT 等）直走 DocVortex 毫秒级结构化解析。
    """
    if raw_bytes is None:
        if file_path is None or not file_path.exists():
            return UnifiedDocument(
                sha256="",
                file_name=file_name,
                file_ext=(file_ext or "").lower().lstrip("."),
                engine="none",
                parse_source="text",
                page_count=0,
                quarantine_reason="parse_error",
                error_detail="文档不存在或无法读取",
            )
        raw_bytes = await asyncio.to_thread(file_path.read_bytes)
        if file_name == "document":
            file_name = file_path.name

    ext = (file_ext or (file_path.suffix if file_path else Path(file_name).suffix) or "").lower().lstrip(".")
    if not raw_bytes:
        return UnifiedDocument(
            sha256="",
            file_name=file_name,
            file_ext=ext,
            engine="none",
            parse_source="text",
            page_count=0,
            quarantine_reason="parse_error",
            error_detail="文件为空（0 字节）",
        )

    sha = hashlib.sha256(raw_bytes).hexdigest()
    cache_key = (sha, bool(include_headers_footers), bool(enable_vlm_fallback))
    if use_cache and ocr_page_runner is None:
        cached = _get_cached_doc(cache_key)
        if cached is not None:
            return cached

    # 1. 纯文本 / Markdown / CSV / JSON
    if ext in PLAIN_TEXT_EXTS:
        doc = _parse_plain_text_document(raw_bytes, sha256=sha, file_name=file_name, file_ext=ext)
        if use_cache and ocr_page_runner is None:
            _put_cached_doc(cache_key, doc)
        return doc

    # 2. PDF：加密检查 + DocVortex 多栏表格主引擎 + MinerU 风格逐页防退化 & 扫描页补救
    if ext == "pdf":
        try:
            native_page_count, native_page_texts, native_toc = await asyncio.to_thread(
                _extract_pdf_native_pages_pymupdf, raw_bytes
            )
        except ValueError:
            return UnifiedDocument(
                sha256=sha,
                file_name=file_name,
                file_ext="pdf",
                engine="pymupdf_check",
                parse_source="text",
                page_count=0,
                quarantine_reason="encrypted_pdf",
                error_detail="PDF 文件已加密或内部结构损坏，无法提取正文（已安全隔离）",
            )

        diagnostics: list[str] = []
        pages: list[DocPage] = []
        toc: list[dict[str, Any]] = []
        engine_used = "docvortex"

        try:
            pages, toc, dv_diags = await asyncio.to_thread(
                _run_docvortex_sync,
                raw_bytes,
                file_ext="pdf",
                include_headers_footers=include_headers_footers,
            )
            diagnostics.extend(dv_diags[:12])
        except Exception as exc:
            logger.warning("DocVortex PDF parse failed, falling back to PyMuPDF: %s", exc)
            diagnostics.append(f"docvortex_fallback:{type(exc).__name__}")
            engine_used = "pymupdf_fallback"
            pages = []

        # 补齐页数对齐（若 docvortex 跳过了空扫描页）
        page_by_no = {p.page_no: p for p in pages}
        aligned_pages: list[DocPage] = []
        ocr_pages_count = 0
        vlm_pages_count = 0
        used_sources: set[str] = set()

        for pno in range(1, max(1, native_page_count) + 1):
            native_txt = native_page_texts[pno - 1] if pno - 1 < len(native_page_texts) else ""
            native_eff = count_effective_chars(native_txt)
            cur = page_by_no.get(pno)
            if cur is None:
                cur = DocPage(
                    page_no=pno,
                    markdown="",
                    plain_text="",
                    blocks=[],
                    source="native",
                    native_char_count=native_eff,
                    output_char_count=0,
                )
            else:
                cur.native_char_count = native_eff

            # 借鉴 MinerU flash_layout.py 防退化门禁：若 docvortex 产出低于原生 70% 且原生字数充足，自动回退该页原生文本
            if native_eff >= _REGRESSION_NATIVE_MIN_CHARS and cur.output_char_count < int(native_eff * _REGRESSION_MIN_RETAIN_RATIO):
                diagnostics.append(
                    f"page_{pno}_regression_guard:dv={cur.output_char_count}<native={native_eff}"
                )
                cur = DocPage(
                    page_no=pno,
                    markdown=native_txt,
                    plain_text=native_txt,
                    blocks=[
                        DocBlock(
                            page_no=pno,
                            block_idx=1,
                            block_type="text",
                            markdown=native_txt,
                            plain_text=native_txt,
                        )
                    ],
                    source="fallback",
                    native_char_count=native_eff,
                    output_char_count=native_eff,
                )

            # 借鉴 MinerU diagnostics.py：近空页尝试扫描件对比度检查 + OCR / VLM 补救
            if cur.output_char_count < _SCAN_PAGE_MIN_CHARS and pno <= _OCR_MAX_PAGES:
                allow_vlm_this_page = enable_vlm_fallback and (vlm_pages_count < _VLM_MAX_PAGES)
                rescued_txt, rescued_src = await _enhance_scanned_pdf_page(
                    raw_bytes,
                    pno,
                    file_name=file_name,
                    enable_vlm_fallback=allow_vlm_this_page,
                    ocr_page_runner=ocr_page_runner,
                )
                rescued_eff = count_effective_chars(rescued_txt)
                if rescued_eff > cur.output_char_count and rescued_src is not None:
                    plain_rescued = _markdown_to_plain_text(rescued_txt) or rescued_txt
                    cur = DocPage(
                        page_no=pno,
                        markdown=rescued_txt,
                        plain_text=plain_rescued,
                        blocks=[
                            DocBlock(
                                page_no=pno,
                                block_idx=1,
                                block_type="text",
                                markdown=rescued_txt,
                                plain_text=plain_rescued,
                            )
                        ],
                        source=rescued_src,
                        native_char_count=native_eff,
                        output_char_count=rescued_eff,
                    )
                    if rescued_src == "ocr":
                        ocr_pages_count += 1
                    elif rescued_src == "vlm":
                        vlm_pages_count += 1

            if cur.output_char_count > 0:
                used_sources.add(cur.source)
            aligned_pages.append(cur)

        if vlm_pages_count > 0 and ocr_pages_count == 0 and "native" not in used_sources:
            parse_source: ParseSource = "vlm"
            engine_used = f"{engine_used}+vlm"
        elif ocr_pages_count > 0 and "native" not in used_sources and vlm_pages_count == 0:
            parse_source = "ocr"
            engine_used = f"{engine_used}+ocr"
        elif ocr_pages_count > 0 or vlm_pages_count > 0:
            parse_source = "hybrid"
            engine_used = f"{engine_used}+{'vlm' if vlm_pages_count else 'ocr'}"
        else:
            parse_source = "text"

        # 组装全文 Markdown 与纯文本
        full_md = "\n\n".join(p.markdown for p in aligned_pages if p.markdown).strip()
        full_plain = "\n".join(p.plain_text for p in aligned_pages)
        eff_total = count_effective_chars(full_plain)

        # 如果文档没有从 DocVortex 抽出标题但 PDF 自带 TOC，补充 TOC
        if not toc and native_toc:
            toc = [{"level": lvl, "title": t[:160], "pageNo": 1, "locator": "p1:b1"} for lvl, t in native_toc[:50]]

        if enable_title_leveling and toc:
            from pipeline.title_leveling import refine_title_levels

            toc = await refine_title_levels(toc, allow_llm=True)

        result = UnifiedDocument(
            sha256=sha,
            file_name=file_name,
            file_ext="pdf",
            engine=engine_used,
            parse_source=parse_source,
            page_count=len(aligned_pages),
            pages=aligned_pages,
            markdown=full_md,
            plain_text=full_plain,
            toc=toc,
            effective_char_count=eff_total,
            diagnostics=diagnostics,
        )
        if use_cache and ocr_page_runner is None:
            _put_cached_doc(cache_key, result)
        return result

    # 3. Office / WPS / PPT / RTF / HTML / EPUB / OFD -> DocVortex 原生解析
    if ext in DOCVORTEX_SUPPORTED_EXTS:
        try:
            pages, toc, dv_diags = await asyncio.to_thread(
                _run_docvortex_sync,
                raw_bytes,
                file_ext=ext,
                include_headers_footers=include_headers_footers,
            )
        except Exception as exc:
            logger.warning("DocVortex failed for %s (%s): %s", ext, file_name, exc)
            # DOCX 损坏/加密时给出精准隔离语义
            if ext == "docx":
                return UnifiedDocument(
                    sha256=sha,
                    file_name=file_name,
                    file_ext=ext,
                    engine="docvortex",
                    parse_source="text",
                    page_count=0,
                    quarantine_reason="encrypted_pdf",
                    error_detail="DOCX 文件损坏或加密，无法提取正文",
                )
            return UnifiedDocument(
                sha256=sha,
                file_name=file_name,
                file_ext=ext,
                engine="docvortex",
                parse_source="text",
                page_count=0,
                quarantine_reason="parse_error",
                error_detail=f"{ext.upper()} 文档解析失败，文件可能已损坏或受密码保护",
            )

        # DOCX 简历模式补充检查页眉/页脚/悬浮文本框防漏（如联系方式位于页眉）
        if ext == "docx" and include_headers_footers and file_path is not None and file_path.exists():
            existing_plain = "\n".join(p.plain_text for p in pages)
            extras = await asyncio.to_thread(_extract_docx_extras_sync, file_path)
            missing_extras = [t for t in extras if t and t not in existing_plain]
            if missing_extras:
                extra_txt = "\n".join(dict.fromkeys(missing_extras))
                if pages:
                    pages[0].markdown = f"{extra_txt}\n\n{pages[0].markdown}".strip()
                    pages[0].plain_text = f"{extra_txt}\n{pages[0].plain_text}".strip()
                    pages[0].output_char_count = count_effective_chars(pages[0].plain_text)
                else:
                    pages = [
                        DocPage(
                            page_no=1,
                            markdown=extra_txt,
                            plain_text=extra_txt,
                            blocks=[
                                DocBlock(
                                    page_no=1,
                                    block_idx=1,
                                    block_type="header",
                                    markdown=extra_txt,
                                    plain_text=extra_txt,
                                )
                            ],
                            source="native",
                            output_char_count=count_effective_chars(extra_txt),
                        )
                    ]

        if enable_title_leveling and toc:
            from pipeline.title_leveling import refine_title_levels

            toc = await refine_title_levels(toc, allow_llm=True)

        full_md = "\n\n".join(p.markdown for p in pages if p.markdown).strip()
        full_plain = "\n".join(p.plain_text for p in pages)
        eff_total = count_effective_chars(full_plain)
        result = UnifiedDocument(
            sha256=sha,
            file_name=file_name,
            file_ext=ext,
            engine="docvortex",
            parse_source="text",
            page_count=max(1, len(pages)),
            pages=pages or [DocPage(page_no=1, markdown=full_md, plain_text=full_plain, output_char_count=eff_total)],
            markdown=full_md,
            plain_text=full_plain,
            toc=toc,
            effective_char_count=eff_total,
            diagnostics=dv_diags[:12],
        )
        if use_cache and ocr_page_runner is None:
            _put_cached_doc(cache_key, result)
        return result

    return UnifiedDocument(
        sha256=sha,
        file_name=file_name,
        file_ext=ext,
        engine="unsupported",
        parse_source="text",
        page_count=0,
        quarantine_reason="parse_error",
        error_detail=f"暂不支持的文件格式：.{ext or 'unknown'}",
    )


# =============================================================================
# MinerU Doclib 风格渐进式分页与定位符续读切片器
# =============================================================================


def parse_page_range_expr(page_range: str | None, total_pages: int) -> list[int]:
    """解析 '1-3,5' 类页码范围表达式，非法或为空则返回全部页码 [1..total_pages]。"""
    total = max(1, int(total_pages))
    raw = (page_range or "").strip().lower()
    if not raw or raw == "all":
        return list(range(1, total + 1))

    selected: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        seg = part.strip()
        if not seg:
            continue
        if "-" in seg:
            a_s, _, b_s = seg.partition("-")
            try:
                a = max(1, int(a_s.strip() or "1"))
                b = min(total, int(b_s.strip() or str(total)))
                if a <= b:
                    for p in range(a, b + 1):
                        if p not in seen:
                            seen.add(p)
                            selected.append(p)
            except ValueError:
                continue
        else:
            try:
                p = int(seg)
                if 1 <= p <= total and p not in seen:
                    seen.add(p)
                    selected.append(p)
            except ValueError:
                continue
    return selected or list(range(1, total + 1))


def _parse_locator_tuple(locator: str | None) -> tuple[int, int] | None:
    if not locator:
        return None
    m = re.match(r"^\s*p(\d+)(?::b(\d+))?\s*$", locator.strip(), re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or "0")


def slice_document_for_agent(
    doc: UnifiedDocument,
    *,
    page_range: str | None = None,
    after: str | None = None,
    max_chars: int = 4500,
    include_locators: bool = True,
) -> dict[str, Any]:
    """
    面向多智能体的渐进式读取窗口（借鉴 MinerU `ContentReadService`）：
    - 支持 `page_range`（如 "1-3"）与 `after` 定位符（如 "p2:b4"）无缝续读；
    - 输出结构化 Markdown、目录大纲 TOC、块级定位符 `[p1:b2]`、截断状态与精确的 `nextRequest` 续读参数。
    """
    target_pages = set(parse_page_range_expr(page_range, doc.page_count))
    after_cursor = _parse_locator_tuple(after)

    rendered_pieces: list[str] = []
    used_chars = 0
    truncated = False
    last_locator: str | None = None
    covered_pages: list[int] = []
    next_page_no: int | None = None

    for page in doc.pages:
        if page.page_no not in target_pages:
            continue
        if after_cursor is not None and page.page_no < after_cursor[0]:
            continue

        page_blocks = page.blocks or (
            [
                DocBlock(
                    page_no=page.page_no,
                    block_idx=1,
                    block_type="text",
                    markdown=page.markdown,
                    plain_text=page.plain_text,
                )
            ]
            if page.markdown
            else []
        )

        page_header_emitted = False
        for blk in page_blocks:
            if after_cursor is not None:
                if page.page_no == after_cursor[0] and blk.block_idx <= after_cursor[1]:
                    continue

            chunk_md = blk.markdown.strip()
            if not chunk_md:
                continue

            prefix = f"<!-- {blk.locator} -->\n" if include_locators else ""
            header_prefix = (f"\n--- 第 {page.page_no}/{doc.page_count} 页 ---\n" if (doc.page_count > 1 and not page_header_emitted) else "")
            candidate = f"{header_prefix}{prefix}{chunk_md}"

            if used_chars > 0 and used_chars + len(candidate) > max_chars:
                truncated = True
                next_page_no = page.page_no
                break

            if len(candidate) > max_chars and used_chars == 0:
                candidate = candidate[:max_chars] + "\n…（单块超长，可调大 max_chars 查看完整内容）"
                truncated = True

            rendered_pieces.append(candidate)
            used_chars += len(candidate)
            last_locator = blk.locator
            page_header_emitted = True
            if page.page_no not in covered_pages:
                covered_pages.append(page.page_no)
            if truncated:
                break

        if truncated:
            break

    # 若指定了 page_range 且后面还有未读页码，也给出下一页提示
    max_selected = max(target_pages) if target_pages else doc.page_count
    has_later_pages = max_selected < doc.page_count
    next_request: dict[str, Any] | None = None
    if truncated and last_locator:
        next_request = {
            "after": last_locator,
            "pageRange": page_range or (f"{next_page_no or 1}-{doc.page_count}" if doc.page_count > 1 else "1"),
            "hint": f"如需继续阅读后续内容，请再次调用 read_office_file 并传入 after='{last_locator}'。",
        }
    elif has_later_pages:
        nxt_start = max_selected + 1
        nxt_end = min(doc.page_count, nxt_start + 4)
        next_request = {
            "pageRange": f"{nxt_start}-{nxt_end}",
            "after": None,
            "hint": f"文档共 {doc.page_count} 页，如需继续阅读请传 page_range='{nxt_start}-{nxt_end}'。",
        }

    return {
        "sha256": doc.sha256[:16],
        "engine": doc.engine,
        "parseSource": doc.parse_source,
        "pageCount": doc.page_count,
        "coveredPages": covered_pages,
        "totalChars": len(doc.markdown),
        "toc": doc.toc[:30],
        "contentMarkdown": "\n\n".join(rendered_pieces).strip(),
        "truncated": truncated or has_later_pages,
        "lastLocator": last_locator,
        "nextRequest": next_request,
        "diagnostics": doc.diagnostics[:6],
    }
