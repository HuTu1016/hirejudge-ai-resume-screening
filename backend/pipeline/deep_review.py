"""
批处理「默认快路径 + 统一确定性规则深审」模块（解决 R3 / R4）：
所有深审加码动作（局部补 OCR、防伪归零维度二次真实片段搜证、临界分 3M 异构三模型仲裁）
均严格由确定性阈值规则统一触发，对所有候选人一视同仁，每份简历最多执行 1 次深审，
并将完整触发原因与前后分差落盘至 screenings.review_trace。
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents.graph import run_screening_graph
from agents.matching_agent import evaluate_four_dimensions
from agents.resume_agent import extract_resume_structure
from core.config import get_settings
from pipeline.parser import (
    ParsedDocument,
    ResumeChunkData,
    chunk_sanitized_resume,
    count_effective_chars,
)
from pipeline.pii_vault import DesensitizeResult, desensitize_resume_text
from pipeline.scoring import compute_final_screening_score
from pipeline.verifier import skill_matches, verify_dimension_evidence
from schemas.hirejudge import JobProfile


@dataclass
class DeepReviewOutcome:
    parse_res: ParsedDocument
    desens: DesensitizeResult
    chunks: list[ResumeChunkData]
    graph_res: dict[str, Any]
    model_mode: str
    review_trace: dict[str, Any]


def detect_low_density_pages(parse_res: ParsedDocument, min_page_chars: int) -> list[int]:
    """检测未走过全局 OCR 的多页文档中有效字符低于阈值的页码列表。"""
    if parse_res.parse_source == "ocr" or not parse_res.page_offsets:
        return []
    low_pages: list[int] = []
    raw = parse_res.raw_text or ""
    for page_num, start, end in parse_res.page_offsets:
        page_slice = raw[max(0, start) : max(0, end)]
        if count_effective_chars(page_slice) < min_page_chars:
            low_pages.append(int(page_num))
    return low_pages


def _ocr_selected_pdf_pages_sync(file_path: Path, target_pages: set[int]) -> dict[int, str]:
    if get_settings().low_memory_mode:
        return {}
    try:
        import pymupdf as fitz
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
    except ImportError:
        return {}
    if not file_path.exists():
        return {}
    engine = RapidOCR()
    doc = fitz.open(str(file_path))
    recovered: dict[int, str] = {}
    try:
        for idx, page in enumerate(doc, start=1):
            if idx not in target_pages:
                continue
            pix = page.get_pixmap(dpi=200)
            result, _ = engine(pix.tobytes("png"))
            lines = [str(it[1]).strip() for it in (result or []) if len(it) > 1 and str(it[1]).strip()]
            if lines:
                recovered[idx] = "\n".join(lines)
        return recovered
    finally:
        doc.close()


def _hunt_best_verbatim_line(
    sanitized_text: str,
    dimension: str,
    capabilities: list[str],
) -> str:
    """在脱敏原文中按维度确定性搜寻真实逐字原句（>=6 有效字符），用于修复大模型改写导致的防伪误清零。"""
    dim_hints = {
        "skill": capabilities,
        "project": ["项目", "负责", "架构", "提升", "业绩", "落地", *capabilities[:4]],
        "experience": ["年", "任职", "经历", "公司", "团队"],
        "education": ["大学", "学院", "本科", "硕士", "博士", "专业"],
    }
    kws = dim_hints.get(dimension, capabilities)
    best_line = ""
    best_hits = -1
    for raw_ln in (sanitized_text or "").splitlines():
        ln = raw_ln.strip()
        if count_effective_chars(ln) < 6 or ln.startswith("<"):
            continue
        hits = sum(1 for kw in kws if kw and (skill_matches(kw, ln) or kw.lower() in ln.lower()))
        if hits > best_hits:
            best_hits = hits
            best_line = ln
    return best_line


async def maybe_run_deep_review(
    *,
    file_path: Path,
    file_ext: str,
    job_profile: JobProfile,
    parse_res: ParsedDocument,
    desens: DesensitizeResult,
    chunks: list[ResumeChunkData],
    graph_res: dict[str, Any],
    custom_mask_words: list[str],
    redline_words: list[str],
    ocr_page_fn: Callable[[Path, set[int]], dict[int, str]] | None = None,
    screening_runner: Callable[..., Any] | None = None,
    inline_3m: bool = True,
) -> DeepReviewOutcome:
    """
    在快路径完成一轮评估后，按 3 条确定性公平规则判断是否触发深审（每份简历最多 1 轮）：
    1. 任一页有效字符 < DEEP_REVIEW_MIN_PAGE_CHARS 且未走 OCR -> 定向补 OCR + 重新脱敏评估；
    2. 任一维度 cleared_by_verification=True -> 定向搜寻真实逐字原句重新过防伪核验器修复；
    3. ai_score 落在临界分区间 DEEP_REVIEW_SCORE_BAND (默认 75~85) -> 自动升级 3M 三模型中位数仲裁。
    """
    settings = get_settings()
    runner = screening_runner or run_screening_graph
    score_before = float(graph_res["ai_score"])
    tier_before = str(graph_res["tier"])
    rules_hit: list[str] = []
    cur_parse = parse_res
    cur_desens = desens
    cur_chunks = chunks
    cur_graph = dict(graph_res)
    cur_mode = "1M"

    # 规则 1：低字符密度页面局部补 OCR
    low_pages = (
        detect_low_density_pages(cur_parse, settings.deep_review_min_page_chars)
        if file_ext == "pdf"
        else []
    )
    if low_pages:
        ocr_fn = ocr_page_fn or _ocr_selected_pdf_pages_sync
        recovered_map = await asyncio.to_thread(ocr_fn, file_path, set(low_pages))
        if recovered_map:
            rules_hit.append(f"low_density_page_ocr(pages={low_pages})")
            raw = cur_parse.raw_text or ""
            merged_pages: list[str] = []
            new_offsets: list[tuple[int, int, int]] = []
            cursor = 0
            for pno, s_off, e_off in cur_parse.page_offsets:
                orig_slice = raw[max(0, s_off) : max(0, e_off)].strip()
                rep = recovered_map.get(int(pno), "").strip()
                final_page_txt = rep if len(rep) > len(orig_slice) else orig_slice
                start = cursor
                merged_pages.append(final_page_txt)
                cursor += len(final_page_txt) + 1
                new_offsets.append((int(pno), start, cursor))
            new_raw = "\n".join(merged_pages)
            cur_parse = ParsedDocument(
                raw_text=new_raw,
                effective_char_count=count_effective_chars(new_raw),
                parse_source="ocr",
                page_offsets=new_offsets,
            )
            cur_desens = desensitize_resume_text(
                raw_text=new_raw,
                custom_mask_words=custom_mask_words,
                redline_words=redline_words,
            )
            cur_chunks = chunk_sanitized_resume(cur_desens.sanitized_text)
            cur_graph = await runner(
                job=job_profile,
                sanitized_text=cur_desens.sanitized_text,
                chunks=cur_chunks,
                risk_redline_hits=cur_desens.risk_redline_hits,
                model_mode="1M",
            )

    # 规则 2：引用防伪清零维度的确定性真实原句二次搜证修复（结果仍严格经 verify_dimension_evidence 校验）
    breakdown = list(cur_graph.get("dimension_breakdown") or [])
    cleared_dims = [b for b in breakdown if isinstance(b, dict) and b.get("cleared_by_verification")]
    if cleared_dims:
        repaired_any = False
        dim_scores = dict(cur_graph.get("dimension_scores") or {})
        new_breakdown: list[dict[str, Any]] = []
        for item in breakdown:
            if not isinstance(item, dict) or not item.get("cleared_by_verification"):
                new_breakdown.append(item)
                continue
            dim_key = str(item.get("dimension") or "")
            candidate_line = _hunt_best_verbatim_line(
                cur_desens.sanitized_text,
                dim_key,
                job_profile.capabilities,
            )
            raw_s = float(item.get("raw_score") or 0.0)
            if candidate_line and raw_s > 0:
                re_ver = verify_dimension_evidence(
                    dimension=dim_key,
                    raw_score=min(raw_s, 75.0),
                    evidence_quote=candidate_line,
                    sanitized_text=cur_desens.sanitized_text,
                )
                if not re_ver.cleared_by_verification and re_ver.verified_score > 0:
                    updated_item = dict(item)
                    updated_item["evidence_quote"] = re_ver.evidence_quote
                    updated_item["verified_score"] = re_ver.verified_score
                    updated_item["cleared_by_verification"] = False
                    dim_scores[dim_key] = re_ver.verified_score
                    new_breakdown.append(updated_item)
                    repaired_any = True
                    continue
            new_breakdown.append(item)

        if repaired_any:
            rules_hit.append("cleared_evidence_recovery")
            rescored = compute_final_screening_score(
                dimension_scores=dim_scores,
                weights=job_profile.weights.model_dump(),
                knockout_failed=bool(cur_graph["knockout_failed"]),
                has_prompt_injection=bool(cur_graph["has_prompt_injection"]),
            )
            cur_graph["dimension_scores"] = dim_scores
            cur_graph["dimension_breakdown"] = new_breakdown
            cur_graph["ai_score"] = rescored.ai_score
            cur_graph["tier"] = rescored.tier
            cur_graph["status_badge"] = rescored.status_badge

    # 规则 3：临界分区间（默认 75~85 分）自动升级跨厂商异构三模型仲裁（3M Jury）
    lo, hi = settings.deep_review_band_tuple
    cur_score = float(cur_graph["ai_score"])
    deferred_3m = False
    if lo <= cur_score <= hi and not cur_graph.get("knockout_failed"):
        if inline_3m:
            rules_hit.append(f"borderline_3m_arbitration(band={lo}..{hi})")
            cur_mode = "3M"
            if screening_runner is not None:
                cur_graph = await screening_runner(
                    job=job_profile,
                    sanitized_text=cur_desens.sanitized_text,
                    chunks=cur_chunks,
                    risk_redline_hits=cur_desens.risk_redline_hits,
                    model_mode="3M",
                )
            else:
                meta = extract_resume_structure(cur_desens.sanitized_text, cur_chunks)
                jury_res = await evaluate_four_dimensions(
                    job=job_profile,
                    sanitized_text=cur_desens.sanitized_text,
                    resume_meta=meta,
                    model_mode="3M",
                )
                for k in (
                    "dimension_scores",
                    "dimension_breakdown",
                    "matched_skills",
                    "ai_score",
                    "tier",
                    "status_badge",
                    "jury_status",
                    "model_disagreements",
                ):
                    if k in jury_res:
                        cur_graph[k] = jury_res[k]
        else:
            rules_hit.append(f"borderline_3m_arbitration_queued(band={lo}..{hi})")
            deferred_3m = True

    trace = {
        "triggered": len(rules_hit) > 0,
        "rulesHit": rules_hit,
        "scoreBefore": score_before,
        "scoreAfter": float(cur_graph["ai_score"]),
        "tierBefore": tier_before,
        "tierAfter": str(cur_graph["tier"]),
        "finalModelMode": "3M_queued" if deferred_3m else cur_mode,
    }
    return DeepReviewOutcome(
        parse_res=cur_parse,
        desens=cur_desens,
        chunks=cur_chunks,
        graph_res=cur_graph,
        model_mode=cur_mode,
        review_trace=trace,
    )
