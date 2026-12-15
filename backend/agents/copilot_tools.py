"""
智筛（HireJudge）招聘智能体问答（Recruiting Copilot）7 个强类型受控工具库。

安全红线与工程铁律：
1. 严禁自由 Text-to-SQL，全部数据访问收敛在本模块的 7 个参数化异步函数中；
2. 物理禁止任何 SQL 触碰 `candidate_pii_vault`，绝不向第三方大模型泄露候选人明文姓名/手机/邮箱；
3. 按 `role_mode` 强隔离可用工具白名单（盲筛视角物理无法调用人才库与 HR 动作草案工具）；
4. 本地 ONNX BGE-512 向量推理全部通过 `asyncio.to_thread` 执行，绝不阻塞 FastAPI SSE 事件循环。
"""

import asyncio
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from db.pool import get_db_pool
from pipeline.embedder import embed_text_512
from pipeline.mail_service import mask_email

logger = logging.getLogger(__name__)

# 面试官盲筛视角允许的纯只读分析工具（零 PII、零写副作用）
BLIND_ALLOWED_TOOLS: tuple[str, ...] = (
    "get_candidate_evidence",
    "compare_candidates_pk",
    "hybrid_search_candidates",
    "diagnose_job_funnel",
)

# 仅 HR 管理员视角额外解锁的人才库检索与 Human-in-the-Loop 动作草案工具
ADMIN_EXTRA_TOOLS: tuple[str, ...] = (
    "search_talent_pool_semantic",
    "prepare_batch_email_draft",
    "prepare_offer_reminder_draft",
)

TOOL_CATALOG: dict[str, dict[str, str]] = {
    "get_candidate_evidence": {
        "label": "提取单人脱敏履历与证据切片",
        "description": "获取单个候选人的脱敏履历切片、四维评分细项、风险疑点、现有P0面试题及与问题最相关的pgvector原文切片（支持按candidateCode或activeCandidateId查询）。参数: {candidateCode?, query}",
    },
    "compare_candidates_pk": {
        "label": "多候选人横向 PK 对比",
        "description": "横向对比 2~5 位候选人的四维得分、核心技能、量化业绩、硬门槛与风险点。参数: {candidateCodes?: string[], topN?: number}",
    },
    "hybrid_search_candidates": {
        "label": "岗位内自然语言混合找人",
        "description": "结合 SQL 结构条件（最低/最高分、学历关键词、阶段、是否排除淘汰）与 pgvector 512维语义向量检索当前岗位最匹配的候选人。参数: {query, minScore?, maxScore?, educationKeyword?, pipelineStage?, excludeRejected?, limit?}",
    },
    "diagnose_job_funnel": {
        "label": "岗位漏斗诊断与规则模拟推演",
        "description": "聚合统计当前岗位各档位/阶段分布、硬门槛淘汰主因与高频缺失技能；可选传入 relaxSkill 或 relaxKnockout 做只读 What-If 放宽模拟。参数: {relaxSkill?, relaxKnockout?: boolean}",
    },
    "search_talent_pool_semantic": {
        "label": "企业人才库跨岗语义捞人（仅HR）",
        "description": "使用 pgvector 512 维向量在历史淘汰沉淀的企业人才库中语义召回高匹配人选并生成复捞确认卡。参数: {query, limit?}",
    },
    "prepare_batch_email_draft": {
        "label": "生成批量发信人工确认草案（仅HR）",
        "description": "按条件筛选候选人并自动过滤已发过同类型邮件的对象，生成约面/婉拒/面试通过的前端确认卡片（绝不自动发信）。参数: {emailMode: 'invite'|'reject'|'pass', minScore?, maxScore?, candidateCodes?}",
    },
    "prepare_offer_reminder_draft": {
        "label": "巡检待审批 Offer 并生成催办草案（仅HR）",
        "description": "查询当前审批中（或超时超过指定小时数）的录用 Offer 及当前待办审批人，生成一键打开 Offer 审批中心催办的确认卡片。参数: {minPendingHours?: number}",
    },
}

_CAND_CODE_RE = re.compile(
    r"(?:CAND[-_\s]*|候选人\s*#?)(\d{1,5})|(\d{1,5})\s*号候选人",
    re.IGNORECASE,
)


@dataclass
class ToolExecResult:
    """单个受控工具的结构化观测结果。"""

    tool_name: str
    label: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    evidences: list[dict[str, Any]] = field(default_factory=list)
    action_cards: list[dict[str, Any]] = field(default_factory=list)
    is_sensitive_admin_tool: bool = False


def get_allowed_tools(role_mode: Literal["interviewer_blind", "hr_admin"]) -> list[str]:
    """按当前鉴权角色返回硬编码允许调用的受控工具白名单。"""
    if role_mode == "hr_admin":
        return list(BLIND_ALLOWED_TOOLS + ADMIN_EXTRA_TOOLS)
    return list(BLIND_ALLOWED_TOOLS)


def extract_candidate_codes(text: str) -> list[str]:
    """从用户输入文本中提取去重后的候选人编号，并统一标准化为内部代号 CAND-XXX。"""
    seen: set[str] = set()
    ordered: list[str] = []
    for m in _CAND_CODE_RE.finditer(text or ""):
        digits = m.group(1) or m.group(2)
        if not digits:
            continue
        code = f"CAND-{int(digits):03d}"
        if code not in seen:
            seen.add(code)
            ordered.append(code)
    return ordered


def _parse_json(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


def _safe_uuid(raw: str | None) -> UUID | None:
    if not raw:
        return None
    try:
        return UUID(str(raw).strip())
    except ValueError:
        return None


def _vec_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


async def _embed_async(text: str) -> tuple[list[float], bool]:
    """将同步 ONNX BGE-512 向量推理卸载到线程池，避免阻塞 SSE 事件循环。"""
    return await asyncio.to_thread(embed_text_512, text)


def _format_stage_cn(stage: str | None) -> str:
    mapping = {
        "screened": "初筛完成",
        "interview_invited": "已约面",
        "interview_passed": "面试通过",
        "interview_rejected": "已入人才库",
        "offer_approval": "Offer审批中",
        "offer_ready": "Offer待发送",
        "offer_sent": "Offer已发",
    }
    return mapping.get(stage or "screened", stage or "初筛完成")


async def tool_get_candidate_evidence(
    *,
    job_id: str | None,
    candidate_id: str | None,
    candidate_code: str | None = None,
    query: str = "",
) -> ToolExecResult:
    """工具 1：提取单人脱敏履历、评分依据、现有 P0 提问与 pgvector 最相关原文切片。"""
    pool = await get_db_pool()
    jid = _safe_uuid(job_id)
    from agents.runtime.guards import format_candidate_display, normalize_candidate_code

    cid = _safe_uuid(candidate_id)
    code_norm = normalize_candidate_code(candidate_code) or ""

    async with pool.acquire() as conn:
        row = None
        # 1. 优先按显式 candidate_code 或当前打开的 activeCandidateId 定位脱敏档案（绝不查 candidate_pii_vault）
        if code_norm and jid:
            row = await conn.fetchrow(
                """
                SELECT r.id::text AS id, r.job_id::text AS job_id, r.candidate_code,
                       r.school_plaintext, r.education_plaintext, r.total_years,
                       r.sanitized_sections, j.title AS job_title, j.structured_criteria,
                       s.ai_score, s.override_score, s.effective_score, s.tier,
                       s.pipeline_stage, s.knockout_failed, s.failed_dealbreakers,
                       s.dimension_scores, s.dimension_breakdown, s.matched_skills,
                       s.ai_summary, s.recommend_reasons, s.risk_points,
                       s.interview_questions, s.interview_feedback
                FROM resumes r
                JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
                JOIN jobs j ON j.id = r.job_id
                WHERE r.job_id = $1 AND UPPER(r.candidate_code) = $2 AND r.is_archived = FALSE
                LIMIT 1
                """,
                jid,
                code_norm,
            )
        if row is None and cid:
            row = await conn.fetchrow(
                """
                SELECT r.id::text AS id, r.job_id::text AS job_id, r.candidate_code,
                       r.school_plaintext, r.education_plaintext, r.total_years,
                       r.sanitized_sections, j.title AS job_title, j.structured_criteria,
                       s.ai_score, s.override_score, s.effective_score, s.tier,
                       s.pipeline_stage, s.knockout_failed, s.failed_dealbreakers,
                       s.dimension_scores, s.dimension_breakdown, s.matched_skills,
                       s.ai_summary, s.recommend_reasons, s.risk_points,
                       s.interview_questions, s.interview_feedback
                FROM resumes r
                JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
                JOIN jobs j ON j.id = r.job_id
                WHERE r.id = $1 AND r.is_archived = FALSE
                LIMIT 1
                """,
                cid,
            )

        if row is None:
            return ToolExecResult(
                tool_name="get_candidate_evidence",
                label=TOOL_CATALOG["get_candidate_evidence"]["label"],
                summary="未定位到目标候选人（请先在详情面板中打开候选人，或指明如「候选人 001」的匿名编号）",
                data={"found": False},
            )

        # 2. 按问题语义在 resume_chunks 上做 pgvector Top-4 切片检索
        top_chunks: list[dict[str, Any]] = []
        target_rid = UUID(row["id"])
        if query.strip():
            q_vec, _ = await _embed_async(query)
            chunk_rows = await conn.fetch(
                """
                SELECT chunk_index, section_type, chunk_text,
                       COALESCE(1 - (embedding <=> $2::vector), 0.5) AS sim
                FROM resume_chunks
                WHERE resume_id = $1 AND embedding IS NOT NULL
                ORDER BY embedding <=> $2::vector ASC
                LIMIT 4
                """,
                target_rid,
                _vec_literal(q_vec),
            )
            for cr in chunk_rows:
                top_chunks.append(
                    {
                        "chunkIndex": int(cr["chunk_index"]),
                        "sectionType": str(cr["section_type"]),
                        "text": str(cr["chunk_text"])[:450],
                        "similarity": round(float(cr["sim"] or 0.0), 3),
                    }
                )

    # 3. 抽取与 VerifyDrawer 左屏完全一致的 [E1..En] 证据索引
    sections = _parse_json(row["sanitized_sections"], []) or []
    evidences: list[dict[str, Any]] = []
    seen_ev_idx: set[int] = set()
    section_summaries: list[dict[str, str]] = []
    for sec in sections:
        sec_org = str(sec.get("org") or "履历模块")
        sec_period = str(sec.get("period") or "")
        sec_desc = str(sec.get("description") or "")[:450]
        section_summaries.append({"section": sec_org, "period": sec_period, "content": sec_desc})
        for ev in sec.get("evidences") or []:
            idx = int(ev.get("index") or 0)
            quote = str(ev.get("text") or ev.get("quote") or "").strip()
            if idx > 0 and idx not in seen_ev_idx and quote:
                seen_ev_idx.add(idx)
                evidences.append(
                    {
                        "tag": f"E{idx}",
                        "index": idx,
                        "candidateId": row["id"],
                        "candidateCode": row["candidate_code"],
                        "section": sec_org,
                        "quote": quote[:220],
                    }
                )
    evidences.sort(key=lambda x: x["index"])

    criteria = _parse_json(row["structured_criteria"], {}) or {}
    payload = {
        "found": True,
        "candidateId": row["id"],
        "candidateCode": row["candidate_code"],
        "jobTitle": row["job_title"],
        "requiredSkills": criteria.get("required_skills", [])[:12],
        "school": row["school_plaintext"],
        "education": row["education_plaintext"],
        "totalYears": float(row["total_years"] or 0.0),
        "effectiveScore": float(row["effective_score"]),
        "tier": row["tier"],
        "pipelineStage": _format_stage_cn(row["pipeline_stage"]),
        "knockoutFailed": bool(row["knockout_failed"]),
        "failedDealbreakers": _parse_json(row["failed_dealbreakers"], []),
        "dimensionScores": _parse_json(row["dimension_scores"], {}),
        "matchedSkills": _parse_json(row["matched_skills"], []),
        "aiSummary": str(row["ai_summary"] or ""),
        "recommendReasons": _parse_json(row["recommend_reasons"], [])[:6],
        "riskPoints": _parse_json(row["risk_points"], [])[:6],
        "existingP0Questions": [
            {
                "dimension": q.get("dimensionLabel") or q.get("dimension_label") or "",
                "question": q.get("question") or "",
            }
            for q in (_parse_json(row["interview_questions"], []) or [])[:5]
        ],
        "interviewFeedback": _parse_json(row["interview_feedback"], None),
        "sanitizedSections": section_summaries[:6],
        "topSemanticChunks": top_chunks,
    }
    return ToolExecResult(
        tool_name="get_candidate_evidence",
        label=TOOL_CATALOG["get_candidate_evidence"]["label"],
        summary=f"已提取 {format_candidate_display(row['candidate_code'])}（{float(row['effective_score']):.1f} 分 · {row['tier']}）的 {len(evidences)} 条原文依据与脱敏履历",
        data=payload,
        evidences=evidences,
    )


async def tool_compare_candidates_pk(
    *,
    job_id: str | None,
    candidate_ids: list[str] | None = None,
    candidate_codes: list[str] | None = None,
    top_n: int = 3,
) -> ToolExecResult:
    """工具 2：多候选人横向 PK 决策对比（最多 5 人，防 Token 爆炸）。"""
    jid = _safe_uuid(job_id)
    if not jid:
        return ToolExecResult(
            tool_name="compare_candidates_pk",
            label=TOOL_CATALOG["compare_candidates_pk"]["label"],
            summary="请先在左侧选择目标招聘岗位后再进行候选人横向对比",
            data={"candidates": []},
        )

    from agents.runtime.guards import format_candidate_display, normalize_candidate_code

    pool = await get_db_pool()
    safe_limit = max(2, min(5, int(top_n or 3)))
    valid_ids = [uid for uid in (_safe_uuid(x) for x in (candidate_ids or [])) if uid is not None][:5]
    norm_codes = [
        nc
        for nc in (normalize_candidate_code(c) for c in (candidate_codes or []))
        if nc
    ][:5]

    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT title, structured_criteria, scoring_weights FROM jobs WHERE id = $1", jid)
        if not job_row:
            return ToolExecResult(
                tool_name="compare_candidates_pk",
                label=TOOL_CATALOG["compare_candidates_pk"]["label"],
                summary="目标岗位不存在",
                data={"candidates": []},
            )

        if norm_codes:
            rows = await conn.fetch(
                """
                SELECT r.id::text AS id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                       r.total_years, r.sanitized_sections,
                       s.effective_score, s.ai_score, s.tier, s.pipeline_stage,
                       s.knockout_failed, s.failed_dealbreakers, s.dimension_scores,
                       s.matched_skills, s.ai_summary, s.risk_points, s.interview_feedback
                FROM resumes r
                JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
                WHERE r.job_id = $1 AND r.is_archived = FALSE AND UPPER(r.candidate_code) = ANY($2::text[])
                ORDER BY s.effective_score DESC
                LIMIT 5
                """,
                jid,
                norm_codes,
            )
        elif valid_ids:
            rows = await conn.fetch(
                """
                SELECT r.id::text AS id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                       r.total_years, r.sanitized_sections,
                       s.effective_score, s.ai_score, s.tier, s.pipeline_stage,
                       s.knockout_failed, s.failed_dealbreakers, s.dimension_scores,
                       s.matched_skills, s.ai_summary, s.risk_points, s.interview_feedback
                FROM resumes r
                JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
                WHERE r.job_id = $1 AND r.is_archived = FALSE AND r.id = ANY($2::uuid[])
                ORDER BY s.effective_score DESC
                LIMIT 5
                """,
                jid,
                valid_ids,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT r.id::text AS id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                       r.total_years, r.sanitized_sections,
                       s.effective_score, s.ai_score, s.tier, s.pipeline_stage,
                       s.knockout_failed, s.failed_dealbreakers, s.dimension_scores,
                       s.matched_skills, s.ai_summary, s.risk_points, s.interview_feedback
                FROM resumes r
                JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
                WHERE r.job_id = $1 AND r.is_archived = FALSE
                ORDER BY s.effective_score DESC
                LIMIT $2
                """,
                jid,
                safe_limit,
            )

    items: list[dict[str, Any]] = []
    evidences: list[dict[str, Any]] = []
    ev_seq = 1
    for r in rows:
        sections = _parse_json(r["sanitized_sections"], []) or []
        first_quote = ""
        first_section = "核心经历"
        for sec in sections:
            for ev in sec.get("evidences") or []:
                q = str(ev.get("text") or ev.get("quote") or "").strip()
                if q:
                    first_quote = q[:180]
                    first_section = str(sec.get("org") or "核心经历")
                    break
            if first_quote:
                break
        if first_quote:
            evidences.append(
                {
                    "tag": f"E{ev_seq}",
                    "index": ev_seq,
                    "candidateId": r["id"],
                    "candidateCode": r["candidate_code"],
                    "section": first_section,
                    "quote": first_quote,
                }
            )
            ev_seq += 1

        items.append(
            {
                "candidateId": r["id"],
                "candidateCode": r["candidate_code"],
                "school": r["school_plaintext"] or "未披露院校",
                "education": r["education_plaintext"] or "",
                "totalYears": float(r["total_years"] or 0.0),
                "effectiveScore": float(r["effective_score"]),
                "tier": r["tier"],
                "pipelineStage": _format_stage_cn(r["pipeline_stage"]),
                "knockoutFailed": bool(r["knockout_failed"]),
                "failedDealbreakers": _parse_json(r["failed_dealbreakers"], []),
                "dimensionScores": _parse_json(r["dimension_scores"], {}),
                "matchedSkills": (_parse_json(r["matched_skills"], []) or [])[:10],
                "aiSummary": str(r["ai_summary"] or "")[:240],
                "topRisks": (_parse_json(r["risk_points"], []) or [])[:3],
                "interviewFeedback": _parse_json(r["interview_feedback"], None),
            }
        )

    codes_str = " / ".join(format_candidate_display(x["candidateCode"]) for x in items) if items else "暂无"
    return ToolExecResult(
        tool_name="compare_candidates_pk",
        label="多候选人横向对比",
        summary=f"已加载 {len(items)} 位候选人（{codes_str}）的四维评分、技能与风险数据用于横向对比",
        data={
            "jobTitle": job_row["title"],
            "scoringWeights": _parse_json(job_row["scoring_weights"], {}),
            "candidates": items,
        },
        evidences=evidences,
    )


async def tool_hybrid_search_candidates(
    *,
    job_id: str | None,
    query: str,
    min_score: float | None = None,
    max_score: float | None = None,
    education_keyword: str | None = None,
    pipeline_stage: str | None = None,
    exclude_rejected: bool = False,
    limit: int = 8,
) -> ToolExecResult:
    """工具 3：SQL 条件过滤 + pgvector BGE-512 向量相似度融合的岗位内混合找人。"""
    jid = _safe_uuid(job_id)
    if not jid:
        return ToolExecResult(
            tool_name="hybrid_search_candidates",
            label=TOOL_CATALOG["hybrid_search_candidates"]["label"],
            summary="当前未选定岗位，无法检索候选人",
            data={"matches": []},
        )

    safe_limit = max(1, min(10, int(limit or 8)))
    q_text = (query or "").strip() or "综合能力匹配"
    q_vec, vec_degraded = await _embed_async(q_text)
    vec_lit = _vec_literal(q_vec)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_title = await conn.fetchval("SELECT title FROM jobs WHERE id = $1", jid) or ""
        rows = await conn.fetch(
            """
            SELECT r.id::text AS id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                   r.total_years, s.effective_score, s.tier, s.pipeline_stage,
                   s.knockout_failed, s.matched_skills, s.ai_summary,
                   COALESCE(MAX(1 - (rc.embedding <=> $2::vector)), 0.45) AS semantic_sim
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            LEFT JOIN resume_chunks rc ON rc.resume_id = r.id AND rc.embedding IS NOT NULL
            WHERE r.job_id = $1 AND r.is_archived = FALSE
            GROUP BY r.id, s.id
            ORDER BY (COALESCE(MAX(1 - (rc.embedding <=> $2::vector)), 0.45) * 60.0 + (s.effective_score * 0.4)) DESC
            LIMIT 40
            """,
            jid,
            vec_lit,
        )

    edu_kw = (education_keyword or "").strip().lower()
    stage_kw = (pipeline_stage or "").strip().lower()
    matches: list[dict[str, Any]] = []
    for r in rows:
        score = float(r["effective_score"])
        if min_score is not None and score < float(min_score):
            continue
        if max_score is not None and score > float(max_score):
            continue
        if exclude_rejected and (r["pipeline_stage"] == "interview_rejected" or r["tier"] == "不予推荐"):
            continue
        if stage_kw and r["pipeline_stage"] != stage_kw:
            continue
        edu_haystack = f"{r['school_plaintext']} {r['education_plaintext']}".lower()
        if edu_kw and edu_kw not in edu_haystack:
            continue

        sim = max(0.0, min(1.0, float(r["semantic_sim"] or 0.0)))
        skills = [str(x) for x in (_parse_json(r["matched_skills"], []) or [])]
        matches.append(
            {
                "candidateId": r["id"],
                "candidateCode": r["candidate_code"],
                "school": r["school_plaintext"] or "未披露",
                "education": r["education_plaintext"] or "",
                "effectiveScore": round(score, 1),
                "tier": r["tier"],
                "pipelineStage": _format_stage_cn(r["pipeline_stage"]),
                "semanticMatchPct": round(sim * 100.0, 1),
                "matchedSkills": skills[:8],
                "aiSummary": str(r["ai_summary"] or "")[:200],
            }
        )
        if len(matches) >= safe_limit:
            break

    return ToolExecResult(
        tool_name="hybrid_search_candidates",
        label=TOOL_CATALOG["hybrid_search_candidates"]["label"],
        summary=f"在「{job_title}」中完成语义+条件混合检索，命中 {len(matches)} 位候选人",
        data={
            "jobTitle": job_title,
            "query": q_text,
            "vectorDegraded": vec_degraded,
            "matches": matches,
        },
    )


async def tool_search_talent_pool_semantic(
    *,
    target_job_id: str | None,
    query: str,
    limit: int = 6,
) -> ToolExecResult:
    """工具 4（仅 HR 管理员）：在企业人才库中基于 pgvector 语义捞人并生成复捞确认卡。"""
    safe_limit = max(1, min(10, int(limit or 6)))
    tjid = _safe_uuid(target_job_id)
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        job_title = ""
        jd_context = ""
        if tjid:
            jrow = await conn.fetchrow("SELECT title, description, structured_criteria FROM jobs WHERE id = $1", tjid)
            if jrow:
                job_title = str(jrow["title"] or "")
                criteria = _parse_json(jrow["structured_criteria"], {}) or {}
                caps = criteria.get("required_skills", []) + criteria.get("preferred_skills", [])
                jd_context = f"{job_title} {' '.join(str(x) for x in caps)}"

        q_text = f"{(query or '').strip()} {jd_context}".strip() or "综合技术人才"
        q_vec, _ = await _embed_async(q_text)
        rows = await conn.fetch(
            """
            SELECT tp.id::text AS entry_id, tp.resume_id::text AS resume_id,
                   tp.source_job_id::text AS source_job_id, j.title AS source_job_title,
                   tp.candidate_code, tp.school_plaintext, tp.matched_skills,
                   tp.ai_summary, tp.last_score, tp.eliminated_stage,
                   tp.elimination_reason, tp.tags, tp.status,
                   COALESCE(MAX(1 - (rc.embedding <=> $1::vector)), 0.45) AS max_cosine
            FROM talent_pool_entries tp
            JOIN jobs j ON j.id = tp.source_job_id
            LEFT JOIN resume_chunks rc ON rc.resume_id = tp.resume_id AND rc.embedding IS NOT NULL
            WHERE tp.status = 'active'
            GROUP BY tp.id, j.title
            ORDER BY max_cosine DESC, tp.last_score DESC
            LIMIT $2
            """,
            _vec_literal(q_vec),
            safe_limit,
        )

    talents: list[dict[str, Any]] = []
    for r in rows:
        sim_pct = round(min(99.0, max(35.0, float(r["max_cosine"] or 0.45) * 100.0)), 1)
        talents.append(
            {
                "entryId": r["entry_id"],
                "candidateCode": r["candidate_code"],
                "sourceJobTitle": r["source_job_title"] or "",
                "school": r["school_plaintext"] or "",
                "lastScore": float(r["last_score"] or 0.0),
                "similarityPct": sim_pct,
                "matchedSkills": (_parse_json(r["matched_skills"], []) or [])[:8],
                "eliminatedStage": r["eliminated_stage"],
                "eliminationReason": (r["elimination_reason"] or "")[:160],
                "aiSummary": (r["ai_summary"] or "")[:200],
            }
        )

    action_cards: list[dict[str, Any]] = []
    if talents:
        action_cards.append(
            {
                "cardType": "open_talent_pool",
                "title": f"在企业人才库中捞出 {len(talents)} 位可激活遗珠",
                "description": (
                    f"最高语义匹配度 {talents[0]['similarityPct']}%（原 {talents[0]['sourceJobTitle']} · {talents[0]['candidateCode']}），"
                    "点击打开企业人才库核对并人工点击「一键复捞」"
                ),
                "buttonLabel": "打开企业人才库核对复捞",
                "payload": {
                    "targetJobId": target_job_id,
                    "entryIds": [t["entryId"] for t in talents],
                },
            }
        )

    return ToolExecResult(
        tool_name="search_talent_pool_semantic",
        label=TOOL_CATALOG["search_talent_pool_semantic"]["label"],
        summary=f"在企业人才库（待激活池）中召回 {len(talents)} 位高语义匹配历史候选人",
        data={"targetJobTitle": job_title, "talents": talents},
        action_cards=action_cards,
        is_sensitive_admin_tool=True,
    )


async def tool_diagnose_job_funnel(
    *,
    job_id: str | None,
    relax_skill: str | None = None,
    relax_knockout: bool = False,
) -> ToolExecResult:
    """工具 5：岗位漏斗瓶颈诊断与只读 What-If 规则放宽模拟（绝不修改数据库）。"""
    jid = _safe_uuid(job_id)
    if not jid:
        return ToolExecResult(
            tool_name="diagnose_job_funnel",
            label=TOOL_CATALOG["diagnose_job_funnel"]["label"],
            summary="请先选择目标岗位后再进行漏斗诊断",
            data={"total": 0},
        )

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_row = await conn.fetchrow(
            "SELECT title, structured_criteria, hard_filters, scoring_weights FROM jobs WHERE id = $1",
            jid,
        )
        if not job_row:
            return ToolExecResult(
                tool_name="diagnose_job_funnel",
                label=TOOL_CATALOG["diagnose_job_funnel"]["label"],
                summary="目标岗位不存在",
                data={"total": 0},
            )
        rows = await conn.fetch(
            """
            SELECT r.candidate_code, s.effective_score, s.ai_score, s.tier,
                   s.pipeline_stage, s.knockout_failed, s.failed_dealbreakers,
                   s.matched_skills, s.dimension_scores
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.is_archived = FALSE
            """,
            jid,
        )

    total = len(rows)
    tier_counts = Counter(str(r["tier"]) for r in rows)
    stage_counts = Counter(_format_stage_cn(r["pipeline_stage"]) for r in rows)
    dealbreaker_counter: Counter[str] = Counter()
    criteria = _parse_json(job_row["structured_criteria"], {}) or {}
    required_skills = [str(s) for s in (criteria.get("required_skills") or [])]
    missing_skill_counter: Counter[str] = Counter()

    knockout_count = 0
    avg_score = round(sum(float(r["effective_score"]) for r in rows) / total, 1) if total else 0.0
    reject_rate = round((tier_counts.get("不予推荐", 0) / total) * 100.0, 1) if total else 0.0

    # What-If 只读模拟：估算放宽硬门槛或将某必选技能降为加分项后的可捞回候选人
    relax_skill_norm = (relax_skill or "").strip().lower()
    simulated_recovered: list[dict[str, Any]] = []

    for r in rows:
        matched = [str(x) for x in (_parse_json(r["matched_skills"], []) or [])]
        matched_lower = {m.lower() for m in matched}
        for req in required_skills:
            if req.lower() not in matched_lower:
                missing_skill_counter[req] += 1

        failed_dbs = [str(x) for x in (_parse_json(r["failed_dealbreakers"], []) or [])]
        if r["knockout_failed"]:
            knockout_count += 1
            for db in failed_dbs:
                dealbreaker_counter[db] += 1

        if (relax_knockout or relax_skill_norm) and r["tier"] == "不予推荐":
            dims = _parse_json(r["dimension_scores"], {}) or {}
            weights = _parse_json(job_row["scoring_weights"], {}) or {}
            # 估算取消硬门槛封顶或放宽某必选技能后的理论加权分
            raw_weighted = (
                float(dims.get("skill", 0)) * float(weights.get("skill", 45))
                + float(dims.get("project", 0)) * float(weights.get("project", 25))
                + float(dims.get("experience", 0)) * float(weights.get("experience", 15))
                + float(dims.get("education", 0)) * float(weights.get("education", 15))
            ) / 100.0

            hit_relax_skill = bool(
                relax_skill_norm
                and (
                    any(relax_skill_norm in db.lower() for db in failed_dbs)
                    or (
                        any(relax_skill_norm == req.lower() for req in required_skills)
                        and relax_skill_norm not in matched_lower
                    )
                )
            )
            boosted_score = raw_weighted + (10.0 if hit_relax_skill else 0.0)
            if (relax_knockout and r["knockout_failed"] and boosted_score >= 60.0) or (
                hit_relax_skill and boosted_score >= 60.0
            ):
                simulated_recovered.append(
                    {
                        "candidateCode": r["candidate_code"],
                        "currentScore": round(float(r["effective_score"]), 1),
                        "simulatedScore": round(min(95.0, boosted_score), 1),
                        "reason": "放宽目标约束后预估可进入「建议复核/推荐」区间",
                    }
                )

    data = {
        "jobTitle": job_row["title"],
        "totalCandidates": total,
        "averageScore": avg_score,
        "rejectRatePct": reject_rate,
        "knockoutCount": knockout_count,
        "tierDistribution": dict(tier_counts),
        "stageDistribution": dict(stage_counts),
        "topKnockoutReasons": [{"reason": k, "count": v} for k, v in dealbreaker_counter.most_common(5)],
        "topMissingSkills": [{"skill": k, "missingCount": v} for k, v in missing_skill_counter.most_common(6)],
        "whatIfSimulation": {
            "enabled": bool(relax_knockout or relax_skill_norm),
            "relaxSkill": relax_skill or "",
            "relaxKnockout": bool(relax_knockout),
            "recoveredCount": len(simulated_recovered),
            "recoveredCandidates": simulated_recovered[:8],
        },
    }
    return ToolExecResult(
        tool_name="diagnose_job_funnel",
        label=TOOL_CATALOG["diagnose_job_funnel"]["label"],
        summary=f"已诊断「{job_row['title']}」（共 {total} 人，均分 {avg_score}，淘汰率 {reject_rate}%，硬门槛拦截 {knockout_count} 人）",
        data=data,
    )


async def tool_prepare_batch_email_draft(
    *,
    job_id: str | None,
    email_mode: Literal["invite", "reject", "pass"] = "invite",
    min_score: float | None = None,
    max_score: float | None = None,
    candidate_ids: list[str] | None = None,
    candidate_codes: list[str] | None = None,
) -> ToolExecResult:
    """工具 6（仅 HR 管理员）：生成批量约面/婉拒/面试通过发信确认卡（绝不自动发信）。"""
    jid = _safe_uuid(job_id)
    if not jid:
        return ToolExecResult(
            tool_name="prepare_batch_email_draft",
            label=TOOL_CATALOG["prepare_batch_email_draft"]["label"],
            summary="请先选择目标岗位",
            data={"candidates": []},
            is_sensitive_admin_tool=True,
        )

    outbox_type_map = {
        "invite": "interview_invite",
        "reject": "screening_reject",
        "pass": "interview_pass",
    }
    mode_label_map = {
        "invite": "腾讯会议约面邀请",
        "reject": "礼貌婉拒并沉淀人才库",
        "pass": "面试通过结果通知",
    }
    target_outbox_type = outbox_type_map[email_mode]

    # 默认阈值（若未显式指定分数与代号）
    eff_min = min_score
    eff_max = max_score
    norm_codes = [c.strip().upper() for c in (candidate_codes or []) if c.strip()]
    valid_ids = [uid for uid in (_safe_uuid(x) for x in (candidate_ids or [])) if uid is not None]
    if not norm_codes and not valid_ids and eff_min is None and eff_max is None:
        if email_mode == "invite":
            eff_min = 75.0
        elif email_mode == "reject":
            eff_max = 60.0

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_title = await conn.fetchval("SELECT title FROM jobs WHERE id = $1", jid) or ""
        rows = await conn.fetch(
            """
            SELECT r.id::text AS id, r.candidate_code, s.effective_score, s.tier, s.pipeline_stage
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.is_archived = FALSE
            ORDER BY s.effective_score DESC
            LIMIT 50
            """,
            jid,
        )
        sent_rows = await conn.fetch(
            """
            SELECT DISTINCT resume_id::text AS resume_id
            FROM email_outbox_logs
            WHERE job_id = $1 AND email_type = $2 AND status IN ('sent', 'simulated_sent')
              AND resume_id IS NOT NULL
            """,
            jid,
            target_outbox_type,
        )
    already_sent_ids = {str(r["resume_id"]) for r in sent_rows}

    selected: list[dict[str, Any]] = []
    skipped_already_sent: list[str] = []
    valid_id_strs = {str(u) for u in valid_ids}

    for r in rows:
        rid = str(r["id"])
        code = str(r["candidate_code"])
        score = float(r["effective_score"])
        if norm_codes and code.upper() not in norm_codes:
            continue
        if valid_id_strs and rid not in valid_id_strs:
            continue
        # 显式传入的分数门槛始终严格生效，防止误将低分候选人带入约面确认卡
        if min_score is not None and score < float(min_score):
            continue
        if max_score is not None and score > float(max_score):
            continue
        if not norm_codes and not valid_id_strs:
            if eff_min is not None and score < float(eff_min):
                continue
            if eff_max is not None and score > float(eff_max):
                continue
            if email_mode == "pass" and r["pipeline_stage"] != "interview_passed":
                continue
        if rid in already_sent_ids:
            skipped_already_sent.append(code)
            continue
        selected.append(
            {
                "candidateId": rid,
                "candidateCode": code,
                "effectiveScore": round(score, 1),
                "tier": r["tier"],
                "pipelineStage": _format_stage_cn(r["pipeline_stage"]),
            }
        )

    action_cards: list[dict[str, Any]] = []
    if selected:
        codes_preview = "、".join(x["candidateCode"] for x in selected[:5])
        action_cards.append(
            {
                "cardType": "open_batch_email_dialog",
                "title": f"已整理 {len(selected)} 位候选人待发「{mode_label_map[email_mode]}」",
                "description": (
                    f"目标候选人：{codes_preview}{' 等' if len(selected) > 5 else ''}（已自动排除重复发信对象）。"
                    "点击下方按钮自动预选并拉起批量发信弹窗，需人工核对后确认发送。"
                ),
                "buttonLabel": f"打开{mode_label_map[email_mode]}弹窗（{len(selected)} 人）",
                "payload": {
                    "jobId": str(jid),
                    "mode": email_mode,
                    "candidateIds": [x["candidateId"] for x in selected],
                    "candidateCodes": [x["candidateCode"] for x in selected],
                },
            }
        )

    return ToolExecResult(
        tool_name="prepare_batch_email_draft",
        label=TOOL_CATALOG["prepare_batch_email_draft"]["label"],
        summary=f"已为「{job_title}」筛选 {len(selected)} 位待发「{mode_label_map[email_mode]}」候选人（已跳过重复 {len(skipped_already_sent)} 人）",
        data={
            "jobTitle": job_title,
            "emailMode": email_mode,
            "candidates": selected,
            "skippedAlreadySent": skipped_already_sent,
        },
        action_cards=action_cards,
        is_sensitive_admin_tool=True,
    )


async def tool_prepare_offer_reminder_draft(
    *,
    job_id: str | None = None,
    min_pending_hours: float = 0.0,
) -> ToolExecResult:
    """工具 7（仅 HR 管理员）：巡检审批中 Offer 并生成一键打开 Offer 中心催办的确认卡片。"""
    jid = _safe_uuid(job_id)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if jid:
            rows = await conn.fetch(
                """
                SELECT o.id::text AS offer_id, o.offer_number, o.candidate_code, o.job_title,
                       o.job_level, o.base_salary_monthly, o.annual_package_estimate,
                       o.remind_count, o.updated_at,
                       s.step_order, s.approver_role, s.approver_name, s.approver_email, s.created_at AS step_created_at
                FROM offer_records o
                JOIN offer_approval_steps s ON s.offer_id = o.id AND s.status = 'pending'
                WHERE o.status = 'pending_approval' AND o.job_id = $1
                ORDER BY o.updated_at ASC
                LIMIT 20
                """,
                jid,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT o.id::text AS offer_id, o.offer_number, o.candidate_code, o.job_title,
                       o.job_level, o.base_salary_monthly, o.annual_package_estimate,
                       o.remind_count, o.updated_at,
                       s.step_order, s.approver_role, s.approver_name, s.approver_email, s.created_at AS step_created_at
                FROM offer_records o
                JOIN offer_approval_steps s ON s.offer_id = o.id AND s.status = 'pending'
                WHERE o.status = 'pending_approval'
                ORDER BY o.updated_at ASC
                LIMIT 20
                """
            )

    now = datetime.now(timezone.utc)
    pending_offers: list[dict[str, Any]] = []
    for r in rows:
        ref_time = r["updated_at"] or r["step_created_at"]
        waited_hours = 0.0
        if isinstance(ref_time, datetime):
            if ref_time.tzinfo is None:
                ref_time = ref_time.replace(tzinfo=timezone.utc)
            waited_hours = round(max(0.0, (now - ref_time).total_seconds() / 3600.0), 1)
        if waited_hours < max(0.0, float(min_pending_hours or 0.0)):
            continue
        pending_offers.append(
            {
                "offerId": r["offer_id"],
                "offerNumber": r["offer_number"],
                "candidateCode": r["candidate_code"],
                "jobTitle": r["job_title"],
                "jobLevel": r["job_level"],
                "annualPackageEstimate": int(r["annual_package_estimate"]),
                "remindCount": int(r["remind_count"] or 0),
                "waitedHours": waited_hours,
                "currentStepOrder": int(r["step_order"]),
                "approverRole": r["approver_role"],
                "approverName": r["approver_name"],
                "approverEmailMasked": mask_email(str(r["approver_email"] or "")),
            }
        )

    action_cards: list[dict[str, Any]] = []
    if pending_offers:
        action_cards.append(
            {
                "cardType": "open_offer_center",
                "title": f"发现 {len(pending_offers)} 份待审批 Offer 可执行催办",
                "description": (
                    f"首条待办：{pending_offers[0]['offerNumber']}（{pending_offers[0]['candidateCode']} · "
                    f"卡在第 {pending_offers[0]['currentStepOrder']} 级 {pending_offers[0]['approverRole']}），"
                    "点击打开 Offer 审批中心核对后人工点击「一键催审批」。"
                ),
                "buttonLabel": "打开 Offer 审批中心核对催办",
                "payload": {
                    "offerIds": [x["offerId"] for x in pending_offers],
                },
            }
        )

    return ToolExecResult(
        tool_name="prepare_offer_reminder_draft",
        label=TOOL_CATALOG["prepare_offer_reminder_draft"]["label"],
        summary=f"巡检完成，共发现 {len(pending_offers)} 份审批中 Offer",
        data={"pendingOffers": pending_offers},
        action_cards=action_cards,
        is_sensitive_admin_tool=True,
    )
