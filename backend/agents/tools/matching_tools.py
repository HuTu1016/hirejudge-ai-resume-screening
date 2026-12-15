"""
MatchingAgent 工具集（domain='matching'，共 8 个只读/计算工具，物理零写权限）：
覆盖按岗位单条要求定向搜证、同义词与否定语境技能匹配、硬门槛校验、确定性评分协议、
三模型仲裁建议、岗位内混合找人、人才库跨岗召回及一历多岗反向匹配。
"""

import asyncio
import json
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from agents.copilot_tools import (
    tool_hybrid_search_candidates,
    tool_search_talent_pool_semantic,
)
from agents.matching_agent import evaluate_four_dimensions
from agents.resume_agent import extract_resume_structure
from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.guards import format_candidate_display, normalize_candidate_code
from agents.runtime.registry import ADMIN_ONLY, ALL_ROLES, Risk, ToolResult, register_tool
from agents.tools.resume_tools import _resolve_resume_row
from core.config import get_settings
from db.pool import get_db_pool
from pipeline.batch_runner import _build_job_profile
from pipeline.embedder import cosine_similarity, embed_text_512
from pipeline.parser import chunk_sanitized_resume
from pipeline.verifier import detect_prompt_injection, skill_matches


def _as_dict(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            obj = json.loads(val)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


class HuntEvidenceArgs(BaseModel):
    criterion: str = Field(..., min_length=2, description="要搜证的具体岗位能力或业绩要求")
    candidate_code: str | None = Field(default=None, description="候选人代号如 CAND-001")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    top_k: int = Field(default=4, ge=1, le=8, description="返回最相关原文切片条数")


@register_tool(
    name="hunt_evidence",
    description="针对单条岗位要求（如高并发架构、CPA合并报表）在候选人 512 维向量切片库中定向搜寻 Top-K 原文证据",
    args_model=HuntEvidenceArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_hunt_evidence(args: HuntEvidenceArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if row is None:
            return ToolResult(ok=False, summary="未找到目标候选人", hint="请指定有效的 candidate_code。")

        q_vec, _ = await asyncio.to_thread(embed_text_512, args.criterion)
        vec_lit = "[" + ",".join(f"{x:.6f}" for x in q_vec) + "]"
        c_rows = await conn.fetch(
            """
            SELECT section_type, page_number, chunk_text,
                   1 - (embedding <=> $2::vector) AS similarity
            FROM resume_chunks
            WHERE resume_id = $1 AND embedding IS NOT NULL
            ORDER BY embedding <=> $2::vector ASC
            LIMIT $3
            """,
            row["id"],
            vec_lit,
            args.top_k,
        )

    evidences: list[dict[str, Any]] = []
    snippets: list[dict[str, Any]] = []
    inj_detected = False
    for cr in c_rows:
        txt = str(cr["chunk_text"] or "").strip()
        if detect_prompt_injection(txt)[0]:
            inj_detected = True
        sim = round(float(cr["similarity"] or 0.0), 3)
        snippets.append(
            {
                "section": cr["section_type"],
                "page": int(cr["page_number"] or 1),
                "similarity": sim,
                "quote": txt[:240],
            }
        )
        evidences.append(
            {
                "candidateId": str(row["id"]),
                "candidateCode": row["candidate_code"],
                "section": str(cr["section_type"]),
                "quote": txt[:160],
            }
        )

    return ToolResult(
        ok=True,
        summary=f"为「{args.criterion}」在 {row['candidate_code']} 履历中搜得 {len(snippets)} 条相关原文切片",
        data={"candidateCode": row["candidate_code"], "criterion": args.criterion, "matches": snippets},
        evidences=evidences,
        detected_injection=inj_detected,
    )


class MatchSkillsArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="match_skills",
    description="使用严格词边界、全行业同义词扩展与否定语境排除器，核查候选人真实命中的岗位技能与缺失项",
    args_model=MatchSkillsArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_match_skills(args: MatchSkillsArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            jid_raw,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if r_row is None:
            return ToolResult(ok=False, summary="未找到候选人", hint="请传入有效 candidate_code。")
        j_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", r_row["job_id"])

    job_prof = _build_job_profile(dict(j_row))
    text = r_row["sanitized_full_text"] or ""
    matched = [cap for cap in job_prof.capabilities if skill_matches(cap, text)]
    missing = [cap for cap in job_prof.capabilities if cap not in matched]
    return ToolResult(
        ok=True,
        summary=f"{r_row['candidate_code']} 技能核验：命中 {len(matched)}/{len(job_prof.capabilities)} 项",
        data={
            "candidateCode": r_row["candidate_code"],
            "jobTitle": job_prof.title,
            "matchedSkills": matched,
            "missingSkills": missing,
        },
    )


class CheckKnockoutArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="check_knockout",
    description="读取并校验候选人是否触发岗位一票否决硬门槛（最低学历、净工龄、必备资质）及封顶原因",
    args_model=CheckKnockoutArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="matching",
    taints=frozenset({"candidate_data"}),
)
async def tool_check_knockout(args: CheckKnockoutArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if r_row is None:
            return ToolResult(ok=False, summary="未找到候选人", hint="请提供有效 candidate_code。")
        s_row = await conn.fetchrow(
            "SELECT knockout_failed, failed_dealbreakers, ai_score, effective_score, tier FROM screenings WHERE resume_id = $1 AND job_id = $2",
            r_row["id"],
            r_row["job_id"],
        )
    if s_row is None:
        return ToolResult(ok=False, summary="该候选人尚无评估记录")
    reasons = json.loads(s_row["failed_dealbreakers"]) if isinstance(s_row["failed_dealbreakers"], str) else list(s_row["failed_dealbreakers"] or [])
    return ToolResult(
        ok=True,
        summary=f"{r_row['candidate_code']} 硬门槛检查：{'未通过（已封顶<=50分）' if s_row['knockout_failed'] else '全部通过'}",
        data={
            "candidateCode": r_row["candidate_code"],
            "knockoutFailed": bool(s_row["knockout_failed"]),
            "failedDealbreakers": reasons,
            "effectiveScore": float(s_row["effective_score"]),
            "tier": s_row["tier"],
        },
    )


class ScoreCandidateArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="目标评估岗位 UUID（可跨岗模拟打分）")


@register_tool(
    name="score_candidate",
    description="执行固定公平评分协议：反事实净化 -> 四维评估 -> 原文子串防伪核验 -> 确定性加权 -> 硬门槛封顶（只读预览，不直接改库）",
    args_model=ScoreCandidateArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_score_candidate(args: ScoreCandidateArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if r_row is None:
            return ToolResult(ok=False, summary="未找到目标候选人", hint="请传入有效 candidate_code。")
        target_jid = UUID(args.job_id) if args.job_id else r_row["job_id"]
        j_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", target_jid)
        if j_row is None:
            return ToolResult(ok=False, summary="未找到目标岗位")

    job_prof = _build_job_profile(dict(j_row))
    sanitized_text = r_row["sanitized_full_text"] or ""
    chunks = chunk_sanitized_resume(sanitized_text)
    meta = extract_resume_structure(sanitized_text, chunks)
    eval_res = await evaluate_four_dimensions(
        job=job_prof,
        sanitized_text=sanitized_text,
        resume_meta=meta,
        model_mode="1M",
    )
    return ToolResult(
        ok=True,
        summary=f"{r_row['candidate_code']} 对标「{job_prof.title}」确定性协议评分：{eval_res['ai_score']} 分（{eval_res['tier']}）",
        data={
            "candidateCode": r_row["candidate_code"],
            "jobTitle": job_prof.title,
            "aiScore": eval_res["ai_score"],
            "tier": eval_res["tier"],
            "dimensionScores": eval_res["dimension_scores"],
            "knockoutFailed": eval_res["knockout_failed"],
            "hasPromptInjection": eval_res["has_prompt_injection"],
        },
        detected_injection=bool(eval_res["has_prompt_injection"]),
    )


class SuggestArbitrationArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（默认当前岗位）")
    candidate_code: str | None = Field(default=None, description="可选，指定候选人代号；留空则扫描岗位内所有临界分候选人")


@register_tool(
    name="suggest_arbitration",
    description="按统一临界分规则（默认 75-85 分）识别需要三模型异构盲评仲裁（3M Jury）的候选人，并生成仲裁提案",
    args_model=SuggestArbitrationArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="matching",
    taints=frozenset({"candidate_data"}),
)
async def tool_suggest_arbitration(args: SuggestArbitrationArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    if not jid_raw:
        return ToolResult(ok=False, summary="缺少岗位 ID", hint="请先指定 job_id。")

    lo, hi = get_settings().deep_review_band_tuple
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT r.id::text AS id, r.candidate_code, s.ai_score, s.effective_score, s.model_mode, s.jury_status
            FROM screenings s
            JOIN resumes r ON r.id = s.resume_id
            WHERE s.job_id = $1 AND r.is_archived = FALSE
              AND ($2 = '' OR UPPER(r.candidate_code) = $2)
            ORDER BY s.effective_score DESC
            """,
            UUID(jid_raw),
            normalize_candidate_code(args.candidate_code) or "",
        )

    eligible = [
        {
            "candidateId": r["id"],
            "candidateCode": r["candidate_code"],
            "aiScore": float(r["ai_score"]),
            "modelMode": r["model_mode"],
        }
        for r in rows
        if (args.candidate_code or (lo <= float(r["ai_score"]) <= hi and r["model_mode"] != "3M"))
    ]

    proposals: list[ActionProposal] = []
    if eligible and ctx.role_mode == "hr_admin":
        cids = [e["candidateId"] for e in eligible[:5]]
        codes = [e["candidateCode"] for e in eligible[:5]]
        proposals.append(
            ActionProposal(
                action_name="trigger_arbitration",
                args={"jobId": jid_raw, "candidateIds": cids},
                summary=f"对 {', '.join(format_candidate_display(c) for c in codes)} 发起三模型盲评复核",
                preview={"岗位ID": jid_raw, "仲裁对象": "、".join(codes), "触发区间": f"{lo}~{hi} 分"},
                editable_fields=[],
            )
        )

    return ToolResult(
        ok=True,
        summary=f"筛出 {len(eligible)} 位符合三模型仲裁条件的候选人",
        data={"scoreBand": [lo, hi], "eligibleCandidates": eligible},
        proposals=proposals,
    )


class SearchCandidatesArgs(BaseModel):
    query: str = Field(..., description="自然语言找人需求或技能描述")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    min_score: float | None = Field(default=None, description="最低综合分")
    max_score: float | None = Field(default=None, description="最高综合分")
    education_keyword: str | None = Field(default=None, description="学历或院校层次关键词，如 硕士")
    exclude_rejected: bool = Field(default=False, description="是否排除已淘汰候选人")
    limit: int = Field(default=6, ge=1, le=15)


@register_tool(
    name="search_candidates",
    description="结合 SQL 条件与 pgvector 512 维语义向量在当前岗位内混合检索候选人",
    args_model=SearchCandidatesArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_matching_search_candidates(args: SearchCandidatesArgs, ctx: RunContext) -> ToolResult:
    res = await tool_hybrid_search_candidates(
        job_id=args.job_id or ctx.active_job_id,
        query=args.query,
        min_score=args.min_score,
        max_score=args.max_score,
        education_keyword=args.education_keyword,
        exclude_rejected=args.exclude_rejected,
        limit=args.limit,
    )
    return ToolResult(ok=True, summary=res.summary, data=res.data, evidences=res.evidences)


class SearchTalentPoolArgs(BaseModel):
    query: str = Field(..., description="目标岗位需求或技能描述")
    job_id: str | None = Field(default=None, description="拟复捞的目标岗位 UUID")
    limit: int = Field(default=6, ge=1, le=15)


@register_tool(
    name="search_talent_pool",
    description="在历史沉淀的企业人才库中使用 512 维语义向量跨岗召回高潜遗珠候选人（仅限 HR 管理员）",
    args_model=SearchTalentPoolArgs,
    risk=Risk.READ,
    roles=ADMIN_ONLY,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_matching_search_talent_pool(args: SearchTalentPoolArgs, ctx: RunContext) -> ToolResult:
    target_jid = args.job_id or ctx.active_job_id
    res = await tool_search_talent_pool_semantic(
        target_job_id=target_jid,
        query=args.query,
        limit=args.limit,
    )
    proposals: list[ActionProposal] = []
    talents = res.data.get("talents") or []
    if talents and target_jid:
        top = talents[0]
        if top.get("entryId"):
            proposals.append(
                ActionProposal(
                    action_name="revive_talent",
                    args={"entryId": top["entryId"], "targetJobId": target_jid},
                    summary=f"将人才库遗珠 {top.get('candidateCode')} 跨岗复捞至当前岗位重评",
                    preview={
                        "候选人原代号": top.get("candidateCode"),
                        "原投递岗位": top.get("sourceJobTitle"),
                        "语义匹配度": f"{top.get('similarityPct')}%",
                    },
                    editable_fields=[],
                )
            )
    return ToolResult(ok=True, summary=res.summary, data=res.data, evidences=res.evidences, proposals=proposals)


class MatchResumeToJobsArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="候选人当前所在岗位 UUID")


@register_tool(
    name="match_resume_to_jobs",
    description="一历多岗反向匹配：给定一位候选人，与全公司所有活跃在招岗位计算 512 维语义相似度与技能重合度，推荐最适合他的岗位排序",
    args_model=MatchResumeToJobsArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="matching",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_match_resume_to_jobs(args: MatchResumeToJobsArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if r_row is None:
            return ToolResult(ok=False, summary="未找到目标候选人", hint="请提供有效的 candidate_code。")
        j_rows = await conn.fetch("SELECT * FROM jobs WHERE status = 'active' ORDER BY updated_at DESC")

    cand_text = (r_row["sanitized_full_text"] or "")[:1800]
    c_vec, _ = await asyncio.to_thread(embed_text_512, cand_text)

    ranked: list[dict[str, Any]] = []
    for jr in j_rows:
        jp = _build_job_profile(dict(jr))
        j_text = f"{jp.title} {' '.join(jp.capabilities)} {jr['description'] or ''}"[:1500]
        j_vec, _ = await asyncio.to_thread(embed_text_512, j_text)
        sim = cosine_similarity(c_vec, j_vec)
        hits = [c for c in jp.capabilities if skill_matches(c, cand_text)]
        overlap = (len(hits) / len(jp.capabilities)) if jp.capabilities else 0.5
        fit_score = round((sim * 0.55 + overlap * 0.45) * 100.0, 1)
        ranked.append(
            {
                "jobId": jp.id,
                "jobTitle": jp.title,
                "department": jr["department"],
                "fitScore": fit_score,
                "semanticSimilarityPct": round(sim * 100.0, 1),
                "matchedSkills": hits,
                "isCurrentJob": str(jr["id"]) == str(r_row["job_id"]),
            }
        )
    ranked.sort(key=lambda x: x["fitScore"], reverse=True)
    return ToolResult(
        ok=True,
        summary=f"已为 {r_row['candidate_code']} 完成全公司 {len(ranked)} 个在招岗位的横向匹配排序",
        data={"candidateCode": r_row["candidate_code"], "recommendedJobs": ranked[:6]},
    )
