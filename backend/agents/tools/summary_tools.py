"""
SummaryAgent 工具集（domain='summary'，共 7 个只读/计算工具）：
面向结构化评估档案、横向 PK 对比、定制化面试题单、面评纪要结构化提炼与招聘统计周报生成。
"""

import json
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from agents.copilot_tools import tool_compare_candidates_pk, tool_get_candidate_evidence
from agents.interview_agent import generate_p0_interview_questions
from agents.llm_client import call_llm_json, is_llm_configured
from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.guards import format_candidate_display
from agents.runtime.registry import ADMIN_ONLY, ALL_ROLES, Risk, ToolResult, register_tool
from agents.tools.resume_tools import _resolve_resume_row
from db.pool import get_db_pool
from pipeline.batch_runner import _build_job_profile


def _as_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            obj = json.loads(val)
            return obj if isinstance(obj, list) else []
        except Exception:
            return []
    return []


class GetCandidateContextArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号如 CAND-001")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="get_candidate_context",
    description="读取单个候选人的结构化四维评估明细、推荐理由、风险疑点、现有面试题及面评结论",
    args_model=GetCandidateContextArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="summary",
    taints=frozenset({"candidate_data"}),
)
async def tool_summary_get_context(args: GetCandidateContextArgs, ctx: RunContext) -> ToolResult:
    res = await tool_get_candidate_evidence(
        job_id=args.job_id or ctx.active_job_id,
        candidate_id=ctx.active_candidate_id if not args.candidate_code else None,
        candidate_code=args.candidate_code,
        query="核心总结与风险",
    )
    ok = bool(res.data.get("found"))
    return ToolResult(ok=ok, summary=res.summary, data=res.data, evidences=res.evidences)


class BuildPkTableArgs(BaseModel):
    candidate_codes: list[str] = Field(default_factory=list, description="要对比的候选人代号列表，如 ['CAND-001','CAND-002']")
    top_n: int = Field(default=3, ge=2, le=10, description="若未指定代号，默认取岗位前 N 名对比")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="build_pk_table",
    description="构建 2~10 位候选人的四维得分、核心技能、量化成果与关键风险横向对比矩阵",
    args_model=BuildPkTableArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="summary",
    taints=frozenset({"candidate_data"}),
)
async def tool_summary_build_pk(args: BuildPkTableArgs, ctx: RunContext) -> ToolResult:
    res = await tool_compare_candidates_pk(
        job_id=args.job_id or ctx.active_job_id,
        candidate_ids=ctx.selected_candidate_ids if (not args.candidate_codes and len(ctx.selected_candidate_ids) >= 2) else None,
        candidate_codes=args.candidate_codes or None,
        top_n=args.top_n,
    )
    return ToolResult(ok=True, summary=res.summary, data=res.data, evidences=res.evidences)


class GenerateInterviewGuideArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    interview_round: Literal["first_tech", "second_biz", "hr_final"] = Field(
        default="first_tech",
        description="面试轮次：first_tech(专业一面) / second_biz(业务二面) / hr_final(HR终面)",
    )


@register_tool(
    name="generate_interview_guide",
    description="按目标岗位、履历亮点与能力缺口定制 5 道核心必问面试题（含递进追问与评分参考）",
    args_model=GenerateInterviewGuideArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="summary",
    taints=frozenset({"candidate_data"}),
)
async def tool_generate_interview_guide(args: GenerateInterviewGuideArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
        if r_row is None:
            return ToolResult(ok=False, summary="未找到目标候选人", hint="请指定有效的 candidate_code。")
        j_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", r_row["job_id"])
        s_row = await conn.fetchrow(
            "SELECT matched_skills, risk_points FROM screenings WHERE resume_id = $1 AND job_id = $2",
            r_row["id"],
            r_row["job_id"],
        )

    job_prof = _build_job_profile(dict(j_row))
    matched = _as_list(s_row["matched_skills"]) if s_row else []
    missing = [c for c in job_prof.capabilities if c not in matched]
    risks = _as_list(s_row["risk_points"]) if s_row else []
    sections = _as_list(r_row["sanitized_sections"])

    questions = await generate_p0_interview_questions(
        job=job_prof,
        sanitized_text=r_row["sanitized_full_text"] or "",
        sections=[s for s in sections if isinstance(s, dict)],
        matched_skills=[str(x) for x in matched],
        missing_skills=missing,
        risk_points=[str(x) for x in risks],
        force_llm=True,
    )
    return ToolResult(
        ok=True,
        summary=f"已为 {format_candidate_display(r_row['candidate_code'])} 生成 {len(questions)} 道定制面试题（轮次：{args.interview_round}）",
        data={
            "candidateId": str(r_row["id"]),
            "jobId": str(r_row["job_id"]),
            "candidateCode": r_row["candidate_code"],
            "round": args.interview_round,
            "questions": questions,
        },
    )


class DigestInterviewNotesArgs(BaseModel):
    raw_notes: str = Field(..., min_length=6, description="面试官口述或粘贴的原始面评记录")
    interviewer_name: str = Field(default="面试官", description="面试官姓名或角色")


@register_tool(
    name="digest_interview_notes",
    description="将零散的面试官评价笔记提炼为结构化面试结论（pass/reject）、0-100 评分、规范面评摘要与人才库标签",
    args_model=DigestInterviewNotesArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="summary",
)
async def tool_digest_interview_notes(args: DigestInterviewNotesArgs, _ctx: RunContext) -> ToolResult:
    notes = args.raw_notes.strip()
    decision: Literal["pass", "reject"] = (
        "reject" if any(k in notes for k in ("淘汰", "不通过", "不合适", "基础薄弱", "未达标", "不录用")) else "pass"
    )
    score_m = re.search(r"(\d{2,3})\s*分", notes)
    score = int(score_m.group(1)) if score_m else (85 if decision == "pass" else 55)
    score = max(0, min(100, score))

    summary = notes[:200]
    tags = ["潜力候选人"] if decision == "reject" else ["面试通过"]

    if is_llm_configured():
        parsed = await call_llm_json(
            system_prompt=(
                "你是专业招聘面评整理助手。请将原始面评整理为 JSON: "
                '{"decision":"pass|reject", "score": 0-100整数, "summary": "客观精炼面评<=120字", "talentTags": ["标签1"]}。'
                "所有字段严禁使用任何表情符号（Emoji）、图标符号或颜文字，保持正式书面表达。"
            ),
            user_prompt=notes,
        )
        if isinstance(parsed, dict):
            if parsed.get("decision") in ("pass", "reject"):
                decision = parsed["decision"]
            if isinstance(parsed.get("score"), (int, float)):
                score = max(0, min(100, int(parsed["score"])))
            if parsed.get("summary"):
                summary = str(parsed["summary"]).strip()[:240]
            if isinstance(parsed.get("talentTags"), list):
                tags = [str(t) for t in parsed["talentTags"][:5]]

    return ToolResult(
        ok=True,
        summary=f"面评提炼完成：结论={decision}，面试分={score}",
        data={
            "decision": decision,
            "score": score,
            "interviewerName": args.interviewer_name,
            "summary": summary,
            "talentTags": tags,
        },
    )


class BuildRecruitingReportArgs(BaseModel):
    job_id: str | None = Field(default=None, description="可选，指定岗位 UUID；留空汇总全公司所有在招岗位")


@register_tool(
    name="build_recruiting_report",
    description="汇总单岗位或全公司招聘进度周报数据（各档位分布、各阶段人数、人才库沉淀数与 Offer 审批进度）",
    args_model=BuildRecruitingReportArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="summary",
)
async def tool_build_recruiting_report(args: BuildRecruitingReportArgs, ctx: RunContext) -> ToolResult:
    jid_filter = UUID(args.job_id) if args.job_id else None
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_rows = await conn.fetch(
            """
            SELECT j.id::text AS id, j.title, j.department,
                   count(s.id) AS total_screened,
                   round(avg(s.effective_score), 1) AS avg_score,
                   count(*) FILTER (WHERE s.tier = '强烈推荐') AS top_tier,
                   count(*) FILTER (WHERE s.tier = '建议复核') AS review_tier,
                   count(*) FILTER (WHERE s.pipeline_stage = 'interview_invited') AS invited,
                   count(*) FILTER (WHERE s.pipeline_stage = 'interview_passed') AS passed,
                   count(*) FILTER (WHERE s.pipeline_stage LIKE 'offer_%') AS offer_stage
            FROM jobs j
            LEFT JOIN screenings s ON s.job_id = j.id
            WHERE j.status = 'active' AND ($1::uuid IS NULL OR j.id = $1)
            GROUP BY j.id
            ORDER BY j.updated_at DESC
            """,
            jid_filter,
        )
        pool_count = await conn.fetchval("SELECT count(*) FROM talent_pool_entries WHERE status = 'active'")
        offer_count = await conn.fetchval("SELECT count(*) FROM offer_records")

    jobs_summary = [
        {
            "jobId": r["id"],
            "title": r["title"],
            "department": r["department"],
            "totalScreened": int(r["total_screened"] or 0),
            "avgScore": float(r["avg_score"] or 0.0),
            "strongRecommend": int(r["top_tier"] or 0),
            "needReview": int(r["review_tier"] or 0),
            "interviewInvited": int(r["invited"] or 0),
            "interviewPassed": int(r["passed"] or 0),
            "offerInFlight": int(r["offer_stage"] or 0),
        }
        for r in job_rows
    ]
    return ToolResult(
        ok=True,
        summary=f"已汇总 {len(jobs_summary)} 个活跃岗位招聘周报数据（人才库待激活 {int(pool_count or 0)} 人，累计 Offer {int(offer_count or 0)} 份）",
        data={
            "jobs": jobs_summary,
            "activeTalentPoolCount": int(pool_count or 0),
            "totalOffers": int(offer_count or 0),
        },
    )


class ProposeSaveGuideArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="propose_save_guide",
    description="提议为候选人重新生成并持久化保存 5 道核心必问面试题库（交由总控经权限闸门执行）",
    args_model=ProposeSaveGuideArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="summary",
)
async def tool_propose_save_guide(args: ProposeSaveGuideArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
    if r_row is None:
        return ToolResult(ok=False, summary="未找到候选人", hint="请指定有效 candidate_code。")

    proposal = ActionProposal(
        action_name="save_interview_guide",
        args={"jobId": str(r_row["job_id"]), "candidateId": str(r_row["id"]), "candidateCode": r_row["candidate_code"]},
        summary=f"为 {format_candidate_display(r_row['candidate_code'])} 生成并保存核心必问面试题单",
        preview={"候选人": format_candidate_display(r_row["candidate_code"]), "岗位ID": str(r_row["job_id"])},
        editable_fields=[],
    )
    return ToolResult(ok=True, summary=proposal.summary, data=proposal.to_dict(), proposals=[proposal])


class ProposeSaveFeedbackArgs(BaseModel):
    candidate_code: str = Field(..., description="候选人代号如 CAND-001")
    decision: Literal["pass", "reject"] = Field(..., description="面试结论：pass 或 reject")
    score: int = Field(..., ge=0, le=100, description="面试评分 0-100")
    interviewer_name: str = Field(default="面试官", description="面试官称呼")
    summary: str = Field(..., min_length=4, description="面评摘要")
    talent_tags: list[str] = Field(default_factory=list, description="淘汰沉淀至人才库时的标签")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="propose_save_feedback",
    description="生成录入面试评价并推进候选人招聘阶段（面试通过或淘汰入人才库）的写操作提案",
    args_model=ProposeSaveFeedbackArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="summary",
)
async def tool_propose_save_feedback(args: ProposeSaveFeedbackArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r_row = await _resolve_resume_row(conn, args.job_id or ctx.active_job_id, None, args.candidate_code)
    if r_row is None:
        return ToolResult(ok=False, summary=f"未找到候选人 {args.candidate_code}")

    proposal = ActionProposal(
        action_name="save_interview_feedback",
        args={
            "jobId": str(r_row["job_id"]),
            "candidateId": str(r_row["id"]),
            "candidateCode": r_row["candidate_code"],
            "decision": args.decision,
            "score": args.score,
            "interviewerName": args.interviewer_name,
            "summary": args.summary,
            "talentTags": args.talent_tags,
        },
        summary=f"录入 {r_row['candidate_code']} 面评（{args.decision} · {args.score}分）",
        preview={
            "候选人": r_row["candidate_code"],
            "面试结论": "面试通过" if args.decision == "pass" else "淘汰入人才库",
            "面试得分": f"{args.score} 分",
            "面评摘要": args.summary,
        },
        editable_fields=["score", "summary", "interviewerName"],
    )
    return ToolResult(ok=True, summary=proposal.summary, data=proposal.to_dict(), proposals=[proposal])
