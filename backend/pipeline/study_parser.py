"""
学习工坊专用文档解析与语义切片管线（Markdown / PDF / TXT）：
- 区别于简历解析的硬编码章节正则，面向技术文档、读书笔记、论文与教材保留真实 Markdown 标题树或 PDF 目录与页码；
- 支持 PDF 扫描件自动走 RapidOCR 兜底；
- 复用本地 ONNX BAAI/bge-small-zh-v1.5 生成 512 维向量切片，并支持「跨文档联想桥（Analogous Bridge）」检索。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from pathlib import Path
import re
from typing import Any, Literal
from uuid import UUID

from pipeline.doc_engine import parse_document_unified
from pipeline.embedder import embed_text_512
from pipeline.parser import _decode_txt_bytes, _extract_pdf_pdfplumber, _run_rapidocr_sync, count_effective_chars

logger = logging.getLogger(__name__)

_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_CODE_HINT_RE = re.compile(r"(```|def\s+\w+|class\s+\w+|function\s+\w+|SELECT\s+.+\s+FROM|import\s+\w+)", re.IGNORECASE)
_PAPER_HINT_RE = re.compile(r"(abstract|introduction|methodology|experiment|conclusion|摘要|实验|参考文献)", re.IGNORECASE)
_METHOD_HINT_RE = re.compile(r"(步骤|方法论|框架|原则|清单|checklist|workflow|复盘|策略)", re.IGNORECASE)


@dataclass
class StudySection:
    section_id: str
    heading: str
    level: int
    page_start: int
    page_end: int
    content: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sectionId": self.section_id,
            "heading": self.heading,
            "level": self.level,
            "pageStart": self.page_start,
            "pageEnd": self.page_end,
            "content": self.content,
        }


@dataclass
class StudyChunkItem:
    chunk_index: int
    section_id: str
    heading: str
    page_number: int
    chunk_text: str


@dataclass
class ParsedStudyMaterial:
    title: str
    raw_text: str
    parse_source: Literal["text", "ocr"]
    toc_sections: list[StudySection] = field(default_factory=list)
    chunks: list[StudyChunkItem] = field(default_factory=list)
    detected_kind: str = "concept"
    estimated_minutes: int = 20
    summary_brief: str = ""


def _parse_markdown_sections(raw_text: str, fallback_title: str) -> list[StudySection]:
    """按 Markdown H1~H3 标题层级切分结构化段落，严格跳过代码块内部的 # 注释。"""
    lines = raw_text.replace("\r\n", "\n").split("\n")
    sections: list[StudySection] = []
    cur_heading = fallback_title
    cur_level = 1
    cur_lines: list[str] = []
    in_fence = False

    def _flush() -> None:
        body = "\n".join(cur_lines).strip()
        if not body and sections:
            return
        sec_idx = len(sections) + 1
        sections.append(
            StudySection(
                section_id=f"sec_{sec_idx}",
                heading=cur_heading[:160],
                level=cur_level,
                page_start=1,
                page_end=1,
                content=body,
            )
        )

    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            cur_lines.append(line)
            continue
        if not in_fence:
            m = _MD_HEADING_RE.match(line)
            if m:
                if cur_lines and "\n".join(cur_lines).strip():
                    _flush()
                cur_level = len(m.group(1))
                cur_heading = m.group(2).strip()
                cur_lines = []
                continue
        cur_lines.append(line)

    if cur_lines or not sections:
        _flush()

    # 若全文无任何标题导致单段过长，按自然段落拆为 1200 字以内的阅读节便于锚定
    if len(sections) == 1 and len(sections[0].content) > 2200:
        return _split_long_plain_text(sections[0].content, fallback_title)
    return [s for s in sections if s.content.strip()] or sections[:1]


def _split_long_plain_text(text: str, title: str, max_chars: int = 1400) -> list[StudySection]:
    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    sections: list[StudySection] = []
    buf: list[str] = []
    buf_len = 0
    for p in paras:
        if buf and buf_len + len(p) > max_chars:
            idx = len(sections) + 1
            first_line = buf[0].splitlines()[0][:36].strip()
            sections.append(
                StudySection(
                    section_id=f"sec_{idx}",
                    heading=f"第 {idx} 节 · {first_line}" if first_line else f"{title}（第 {idx} 节）",
                    level=2,
                    page_start=1,
                    page_end=1,
                    content="\n\n".join(buf),
                )
            )
            buf = [p]
            buf_len = len(p)
        else:
            buf.append(p)
            buf_len += len(p)
    if buf:
        idx = len(sections) + 1
        first_line = buf[0].splitlines()[0][:36].strip()
        sections.append(
            StudySection(
                section_id=f"sec_{idx}",
                heading=f"第 {idx} 节 · {first_line}" if idx > 1 else title,
                level=1 if idx == 1 else 2,
                page_start=1,
                page_end=1,
                content="\n\n".join(buf),
            )
        )
    return sections


def _extract_pdf_study_sections(file_path: Path, fallback_title: str) -> tuple[str, list[StudySection], Literal["text", "ocr"]]:
    """用 PyMuPDF 提取 PDF 目录大纲（TOC）与逐页阅读序正文，扫描件自动走 RapidOCR 兜底。"""
    import pymupdf as fitz

    doc = fitz.open(str(file_path))
    try:
        if doc.is_encrypted:
            raise ValueError("该 PDF 已加密，请解除密码保护后再上传学习")
        toc = doc.get_toc() or []
        page_texts: list[tuple[int, str]] = []
        for pno, page in enumerate(doc, start=1):
            blocks = page.get_text("blocks")
            sorted_blocks = sorted(blocks, key=lambda b: (round(b[1] / 12.0), b[0]))
            txt = "\n".join(str(b[4]).strip() for b in sorted_blocks if len(b) > 4 and str(b[4]).strip())
            page_texts.append((pno, txt))
        total_pages = len(page_texts)
    finally:
        doc.close()

    raw_text = "\n\n".join(f"--- 第 {p} 页 ---\n{t}" for p, t in page_texts if t)
    parse_source: Literal["text", "ocr"] = "text"

    if count_effective_chars(raw_text) < 80:
        try:
            plumbed = _extract_pdf_pdfplumber(file_path)
            if count_effective_chars(plumbed) >= 80:
                raw_text = plumbed
                page_texts = [(1, plumbed)]
                total_pages = 1
        except Exception:
            pass

    if count_effective_chars(raw_text) < 80:
        ocr_text, ocr_offsets = _run_rapidocr_sync(file_path)
        if count_effective_chars(ocr_text) >= 40:
            parse_source = "ocr"
            raw_text = ocr_text
            page_texts = [
                (pno, ocr_text[s:e].strip())
                for (pno, s, e) in ocr_offsets
                if ocr_text[s:e].strip()
            ] or [(1, ocr_text)]
            total_pages = len(page_texts)

    if count_effective_chars(raw_text) < 30:
        raise ValueError("未能从该 PDF 提取出有效文字内容，请确认文件未损坏或文字清晰可读")

    # 若 PDF 内嵌目录大纲有效，按目录范围组织结构化章节
    sections: list[StudySection] = []
    valid_toc = [(lvl, str(title).strip(), int(page)) for (lvl, title, page) in toc if 1 <= int(page) <= max(1, total_pages) and str(title).strip()]
    if 2 <= len(valid_toc) <= 40:
        page_map = {p: t for p, t in page_texts}
        for idx, (lvl, title, start_p) in enumerate(valid_toc):
            next_p = valid_toc[idx + 1][2] if idx + 1 < len(valid_toc) else total_pages
            end_p = max(start_p, next_p - 1 if next_p > start_p else start_p)
            body_parts = [page_map.get(p, "") for p in range(start_p, end_p + 1) if page_map.get(p, "").strip()]
            body = "\n\n".join(body_parts).strip()
            if not body:
                continue
            sections.append(
                StudySection(
                    section_id=f"sec_{len(sections) + 1}",
                    heading=title[:160],
                    level=min(3, max(1, int(lvl))),
                    page_start=start_p,
                    page_end=end_p,
                    content=body,
                )
            )

    if not sections:
        # 无目录时按页组装（页数较多时每 2 页合为一节，保证左侧目录清爽好点）
        group_size = 1 if len(page_texts) <= 12 else 2
        for i in range(0, len(page_texts), group_size):
            grp = page_texts[i : i + group_size]
            non_empty = [(p, t) for p, t in grp if t.strip()]
            if not non_empty:
                continue
            p_start = non_empty[0][0]
            p_end = non_empty[-1][0]
            first_line = non_empty[0][1].splitlines()[0][:36].strip()
            heading = (
                f"第 {p_start} 页 · {first_line}"
                if p_start == p_end
                else f"第 {p_start}-{p_end} 页 · {first_line}"
            )
            sections.append(
                StudySection(
                    section_id=f"sec_{len(sections) + 1}",
                    heading=heading[:160],
                    level=2,
                    page_start=p_start,
                    page_end=p_end,
                    content="\n\n".join(t for _, t in non_empty),
                )
            )

    if not sections:
        sections = _split_long_plain_text(raw_text, fallback_title)

    return raw_text, sections, parse_source


def chunk_study_sections(sections: list[StudySection], max_chunk_chars: int = 680) -> list[StudyChunkItem]:
    """将结构化章节切分为 400~680 字的语义块，保留所属章节与页码供精准溯源和向量检索。"""
    chunks: list[StudyChunkItem] = []
    for sec in sections:
        text = sec.content.strip()
        if not text:
            continue
        paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        buf: list[str] = []
        buf_len = 0
        for p in paras:
            if buf and buf_len + len(p) > max_chunk_chars:
                chunks.append(
                    StudyChunkItem(
                        chunk_index=len(chunks),
                        section_id=sec.section_id,
                        heading=sec.heading,
                        page_number=sec.page_start,
                        chunk_text=f"【{sec.heading}】\n" + "\n\n".join(buf),
                    )
                )
                buf = [p[:max_chunk_chars]]
                buf_len = len(buf[0])
            else:
                buf.append(p[:max_chunk_chars] if len(p) > max_chunk_chars * 2 else p)
                buf_len += len(buf[-1])
        if buf:
            chunks.append(
                StudyChunkItem(
                    chunk_index=len(chunks),
                    section_id=sec.section_id,
                    heading=sec.heading,
                    page_number=sec.page_start,
                    chunk_text=f"【{sec.heading}】\n" + "\n\n".join(buf),
                )
            )
    return chunks[:240]


def _detect_study_metadata(title: str, raw_text: str, sections: list[StudySection]) -> tuple[str, int, str]:
    sample = raw_text[:6000]
    if len(_CODE_HINT_RE.findall(sample)) >= 3:
        kind = "code"
    elif len(_PAPER_HINT_RE.findall(sample)) >= 3:
        kind = "paper"
    elif len(_METHOD_HINT_RE.findall(sample)) >= 3:
        kind = "methodology"
    else:
        kind = "concept"

    eff_chars = count_effective_chars(raw_text)
    est_min = max(5, min(180, round(eff_chars / 320)))

    headings = [s.heading for s in sections[:5] if s.heading]
    if headings:
        brief = f"共 {len(sections)} 个知识章节，预计深度研学 {est_min} 分钟；核心涵盖：{'、'.join(headings[:4])}。"
    else:
        brief = f"全文约 {eff_chars} 有效字符，预计深度研学 {est_min} 分钟。"
    return kind, est_min, brief


def _build_study_sections_from_unified(unified: Any, fallback_title: str) -> list[StudySection]:
    """根据统一文档引擎（DocVortex + TitleLeveling）的块与校准后标题树组装学习章节。"""
    title_level_by_locator = {
        str(item.get("locator") or ""): int(item.get("level") or 2)
        for item in (unified.toc or [])
        if item.get("locator")
    }
    sections: list[StudySection] = []
    cur_heading = fallback_title
    cur_level = 1
    cur_p_start = 1
    cur_p_end = 1
    cur_parts: list[str] = []

    def _flush() -> None:
        nonlocal cur_parts
        body = "\n\n".join(cur_parts).strip()
        cur_parts = []
        if not body and sections:
            return
        sections.append(
            StudySection(
                section_id=f"sec_{len(sections) + 1}",
                heading=cur_heading[:160],
                level=min(3, max(1, cur_level)),
                page_start=cur_p_start,
                page_end=max(cur_p_start, cur_p_end),
                content=body,
            )
        )

    for page in unified.pages or []:
        blocks = page.blocks or []
        if not blocks and page.markdown:
            cur_parts.append(page.markdown)
            cur_p_end = page.page_no
            continue
        for blk in blocks:
            if blk.block_type in ("doc_title", "paragraph_title") and blk.plain_text.strip():
                if cur_parts:
                    _flush()
                cur_heading = blk.plain_text.strip()
                cur_level = title_level_by_locator.get(blk.locator, blk.level or (1 if blk.block_type == "doc_title" else 2))
                cur_p_start = page.page_no
                cur_p_end = page.page_no
            elif blk.markdown.strip():
                cur_parts.append(blk.markdown.strip())
                cur_p_end = page.page_no

    if cur_parts or not sections:
        _flush()

    valid = [s for s in sections if s.content.strip()]
    if len(valid) >= 2:
        return valid[:60]

    # 若 PDF 几乎无显式标题，按页组切分保持目录清晰
    non_empty_pages = [(p.page_no, p.markdown) for p in (unified.pages or []) if p.markdown.strip()]
    if len(non_empty_pages) >= 2:
        paged_sections: list[StudySection] = []
        group_size = 1 if len(non_empty_pages) <= 12 else 2
        for i in range(0, len(non_empty_pages), group_size):
            grp = non_empty_pages[i : i + group_size]
            p_start, p_end = grp[0][0], grp[-1][0]
            first_line = grp[0][1].splitlines()[0].lstrip("#").strip()[:36]
            heading = f"第 {p_start} 页 · {first_line}" if p_start == p_end else f"第 {p_start}-{p_end} 页 · {first_line}"
            paged_sections.append(
                StudySection(
                    section_id=f"sec_{len(paged_sections) + 1}",
                    heading=heading[:160],
                    level=2,
                    page_start=p_start,
                    page_end=p_end,
                    content="\n\n".join(md for _, md in grp),
                )
            )
        return paged_sections

    return _split_long_plain_text(unified.markdown or unified.plain_text, fallback_title)


async def parse_study_material(
    *,
    file_name: str,
    file_type: Literal["md", "pdf", "txt"],
    raw_bytes: bytes | None = None,
    pasted_text: str | None = None,
    temp_path: Path | None = None,
    custom_title: str | None = None,
) -> ParsedStudyMaterial:
    """统一入口：解析上传的 Markdown/PDF/TXT 文件或直接粘贴的 Markdown 内容（PDF 走统一 DocVortex + 标题校准 + 扫描件 VLM 兜底）。"""
    fallback_title = (custom_title or "").strip() or re.sub(r"\.(md|pdf|txt)$", "", file_name, flags=re.IGNORECASE).strip() or "未命名学习资料"

    if file_type == "pdf":
        if temp_path is None or not temp_path.exists():
            raise ValueError("PDF 文件不存在，请重新上传")
        unified = await parse_document_unified(
            file_path=temp_path,
            file_name=file_name,
            file_ext="pdf",
            include_headers_footers=False,
            enable_vlm_fallback=True,
            enable_title_leveling=True,
            use_cache=True,
        )
        if unified.quarantine_reason == "encrypted_pdf":
            raise ValueError("该 PDF 已加密，请解除密码保护后再上传学习")
        if unified.quarantine_reason is not None or unified.effective_char_count < 30:
            raw_text, sections, parse_source = await asyncio.to_thread(_extract_pdf_study_sections, temp_path, fallback_title)
        else:
            raw_text = unified.markdown or unified.plain_text
            sections = _build_study_sections_from_unified(unified, fallback_title)
            parse_source = "ocr" if unified.parse_source in ("ocr", "vlm", "hybrid") else "text"
        title = fallback_title
    else:
        text = pasted_text if pasted_text is not None else _decode_txt_bytes(raw_bytes or b"")
        text = text.strip()
        if count_effective_chars(text) < 20:
            raise ValueError("学习资料有效文字太少（至少需要 20 个有效字符）")
        raw_text = text
        parse_source = "text"
        # 若 Markdown 首个一级标题存在且用户未显式命名，优先采用其作专题标题
        m_h1 = re.search(r"^#\s+(.+?)\s*#*$", text, re.MULTILINE)
        title = (custom_title or "").strip() or (m_h1.group(1).strip()[:160] if m_h1 else fallback_title)
        sections = _parse_markdown_sections(text, title)

    chunks = chunk_study_sections(sections)
    detected_kind, est_min, brief = _detect_study_metadata(title, raw_text, sections)

    return ParsedStudyMaterial(
        title=title[:180],
        raw_text=raw_text[:200000],
        parse_source=parse_source,
        toc_sections=sections,
        chunks=chunks,
        detected_kind=detected_kind,
        estimated_minutes=est_min,
        summary_brief=brief,
    )


async def find_cross_document_bridges(
    conn: Any,
    *,
    user_id: UUID,
    exclude_doc_id: UUID,
    query_text: str,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """
    跨文档联想桥（Analogous Bridge）：
    在当前用户历史上传的其他学习资料切片中做 512 维语义检索，找出底层原理相通或可类比迁移的历史片段。
    """
    vec, _degraded = embed_text_512(query_text[:1500])
    vec_literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"

    rows = await conn.fetch(
        """
        SELECT c.document_id::text AS doc_id,
               d.title AS doc_title,
               c.section_id,
               c.heading,
               c.page_number,
               c.chunk_text,
               (1.0 - (c.embedding <=> $1::vector)) AS similarity
        FROM study_chunks c
        JOIN study_documents d ON d.id = c.document_id
        WHERE c.user_id = $2
          AND c.document_id <> $3
          AND d.status <> 'archived'
          AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> $1::vector ASC
        LIMIT $4
        """,
        vec_literal,
        user_id,
        exclude_doc_id,
        top_k,
    )
    hits: list[dict[str, Any]] = []
    seen_docs: set[str] = set()
    for r in rows:
        sim = float(r["similarity"] or 0.0)
        if sim < 0.18:
            continue
        key = f"{r['doc_id']}:{r['section_id']}"
        if key in seen_docs:
            continue
        seen_docs.add(key)
        hits.append(
            {
                "docId": r["doc_id"],
                "docTitle": str(r["doc_title"]),
                "sectionId": str(r["section_id"] or ""),
                "heading": str(r["heading"] or ""),
                "pageNumber": int(r["page_number"] or 1),
                "excerpt": str(r["chunk_text"] or "")[:240],
                "similarity": round(sim, 3),
            }
        )
    return hits
