"""
JobAgent 工具集（domain='job'，共 8 个只读/计算工具，写操作以 ActionProposal 提交总控闸门）：
覆盖岗位检索、规则详情、JD 智能拆解、合规与偏见审计、漏斗瓶颈诊断、What-If 权重/门槛仿真及建岗/改规则建议。
"""

import json
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from agents.copilot_tools import tool_diagnose_job_funnel
from agents.job_agent import parse_jd_to_job_draft
from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.registry import ADMIN_ONLY, ALL_ROLES, Risk, ToolResult, register_tool
from db.pool import get_db_pool
from pipeline.scoring import compute_final_screening_score

_JD_BIAS_RE = re.compile(
    r"(仅限男性|仅限女性|男士优先|女士优先|已婚已育优先|未婚未育|严禁怀孕|\b[123]\d\s*岁以下|35岁以下|星座|属相)",
    re.IGNORECASE,
)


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


class SearchJobsArgs(BaseModel):
    keyword: str = Field(default="", description="岗位名称或部门关键词（留空列出全部）")
    status: Literal["all", "active", "draft", "archived"] = Field(default="active", description="岗位状态过滤")


@register_tool(
    name="search_jobs",
    description="按关键词或状态检索企业招聘岗位列表及在途候选人数",
    args_model=SearchJobsArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_search_jobs(args: SearchJobsArgs, _ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    kw = f"%{args.keyword.strip()}%" if args.keyword.strip() else "%"
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT j.id::text AS id, j.title, j.department, j.status, j.scoring_weights,
                   (SELECT count(*) FROM resumes r WHERE r.job_id = j.id AND r.is_archived = FALSE) AS candidate_count
            FROM jobs j
            WHERE ($1 = 'all' OR j.status = $1)
              AND (j.title ILIKE $2 OR j.department ILIKE $2)
            ORDER BY j.updated_at DESC
            LIMIT 20
            """,
            args.status,
            kw,
        )
    items = [
        {
            "jobId": r["id"],
            "title": r["title"],
            "department": r["department"],
            "status": r["status"],
            "weights": _as_dict(r["scoring_weights"]),
            "candidateCount": int(r["candidate_count"] or 0),
        }
        for r in rows
    ]
    return ToolResult(
        ok=True,
        summary=f"共检索到 {len(items)} 个岗位",
        data={"jobs": items},
    )


class GetJobSpecArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传则默认取当前选中岗位）")


@register_tool(
    name="get_job_spec",
    description="获取单个岗位的完整 JD、结构化能力要求、四维权重、一票否决硬门槛与风控红线词",
    args_model=GetJobSpecArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_get_job_spec(args: GetJobSpecArgs, ctx: RunContext) -> ToolResult:
    raw_id = (args.job_id or ctx.active_job_id or "").strip()
    if not raw_id:
        return ToolResult(ok=False, summary="未指定岗位 ID", hint="请先调用 search_jobs 查找岗位 UUID。")
    try:
        jid = UUID(raw_id)
    except ValueError:
        return ToolResult(ok=False, summary=f"非法岗位 UUID: {raw_id}", hint="请传入合法的 UUID 字符串。")

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", jid)
    if row is None:
        return ToolResult(ok=False, summary=f"未找到岗位 {raw_id}", hint="请调用 search_jobs 确认有效岗位 ID。")

    return ToolResult(
        ok=True,
        summary=f"已读取岗位「{row['title']}」完整规则配置",
        data={
            "jobId": str(row["id"]),
            "title": row["title"],
            "department": row["department"],
            "status": row["status"],
            "description": row["description"],
            "structuredCriteria": _as_dict(row["structured_criteria"]),
            "hardFilters": _as_dict(row["hard_filters"]),
            "scoringWeights": _as_dict(row["scoring_weights"]),
            "redlineKeywords": _as_list(row["redline_keywords"]),
        },
    )


class ParseJdDraftArgs(BaseModel):
    title: str = Field(..., min_length=2, description="目标岗位名称")
    raw_jd: str = Field(..., min_length=10, description="岗位职责与任职要求描述文本")


@register_tool(
    name="parse_jd_draft",
    description="将自然语言岗位需求智能拆解为结构化必选/加分技能、最低学历年限、硬门槛与四维权重草案",
    args_model=ParseJdDraftArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_parse_jd_draft(args: ParseJdDraftArgs, _ctx: RunContext) -> ToolResult:
    draft = await parse_jd_to_job_draft(args.title, args.raw_jd)
    return ToolResult(
        ok=True,
        summary=f"已完成「{args.title}」JD 结构化拆解",
        data=draft,
    )


class AuditJdArgs(BaseModel):
    title: str = Field(..., description="岗位名称")
    description: str = Field(..., description="岗位 JD 全文")
    skill_weight: int = Field(default=45, description="技能维度权重 (0-100)")
    project_weight: int = Field(default=25, description="项目维度权重 (0-100)")
    experience_weight: int = Field(default=15, description="经验维度权重 (0-100)")
    education_weight: int = Field(default=15, description="学历维度权重 (0-100)")


@register_tool(
    name="audit_jd",
    description="对岗位 JD 与四维权重执行就业合规歧视词扫描、逻辑冲突检查与权重和=100校验",
    args_model=AuditJdArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_audit_jd(args: AuditJdArgs, _ctx: RunContext) -> ToolResult:
    issues: list[str] = []
    bias_hits = [m.group(0) for m in _JD_BIAS_RE.finditer(args.description)]
    if bias_hits:
        issues.append(f"存在疑似就业歧视或不合规表述：{', '.join(set(bias_hits))}，建议移除以符合劳动合规与公平招聘原则。")

    total_w = args.skill_weight + args.project_weight + args.experience_weight + args.education_weight
    if total_w != 100:
        issues.append(f"四维权重总和当前为 {total_w}，必须严格等于 100。")

    if ("应届" in args.title or "实习" in args.title) and re.search(r"[3-9]\s*年以上", args.description):
        issues.append("岗位标题面向应届/实习，但正文中出现了 3 年以上工作经验要求，存在逻辑冲突。")

    return ToolResult(
        ok=True,
        summary="JD 合规审计通过" if not issues else f"发现 {len(issues)} 项需修正问题",
        data={"passed": len(issues) == 0, "issues": issues, "weightSum": total_w},
    )


class DiagnoseFunnelArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传默认当前岗位）")


@register_tool(
    name="diagnose_funnel",
    description="诊断当前岗位招聘漏斗分布、平均分、淘汰率、硬门槛拦截主因与高频缺失技能",
    args_model=DiagnoseFunnelArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_job_diagnose_funnel(args: DiagnoseFunnelArgs, ctx: RunContext) -> ToolResult:
    jid = args.job_id or ctx.active_job_id
    res = await tool_diagnose_job_funnel(job_id=jid)
    return ToolResult(ok=True, summary=res.summary, data=res.data)


class SimulateRulesArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传默认当前岗位）")
    skill_weight: int | None = Field(default=None, ge=0, le=100, description="拟模拟的新技能权重")
    project_weight: int | None = Field(default=None, ge=0, le=100, description="拟模拟的新项目权重")
    experience_weight: int | None = Field(default=None, ge=0, le=100, description="拟模拟的新经验权重")
    education_weight: int | None = Field(default=None, ge=0, le=100, description="拟模拟的新学历权重")
    relax_skill: str | None = Field(default=None, description="拟从必选降为加分的技能名")
    relax_knockout: bool = Field(default=False, description="是否模拟放宽一票否决硬门槛")


@register_tool(
    name="simulate_rules",
    description="只读沙盒推演（What-If）：模拟调整岗位四维权重或放宽硬门槛后，存量候选人的分数与档位变化",
    args_model=SimulateRulesArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="job",
)
async def tool_simulate_rules(args: SimulateRulesArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    if not jid_raw:
        return ToolResult(ok=False, summary="缺少目标岗位 ID", hint="请先指定 job_id。")

    diag = await tool_diagnose_job_funnel(
        job_id=jid_raw,
        relax_skill=args.relax_skill,
        relax_knockout=args.relax_knockout,
    )
    weight_sim: list[dict[str, Any]] = []
    if all(
        x is not None
        for x in (args.skill_weight, args.project_weight, args.experience_weight, args.education_weight)
    ):
        w_sum = int(args.skill_weight or 0) + int(args.project_weight or 0) + int(args.experience_weight or 0) + int(args.education_weight or 0)
        if w_sum != 100:
            return ToolResult(
                ok=False,
                summary=f"模拟权重总和为 {w_sum}，不等于 100",
                hint="请调整四个维度的整数权重使其总和等于 100 后重试。",
            )
        new_w = {
            "skill": int(args.skill_weight or 0),
            "project": int(args.project_weight or 0),
            "experience": int(args.experience_weight or 0),
            "education": int(args.education_weight or 0),
        }
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT r.candidate_code, s.ai_score, s.tier, s.dimension_scores,
                       s.knockout_failed, s.has_prompt_injection
                FROM screenings s
                JOIN resumes r ON r.id = s.resume_id
                WHERE s.job_id = $1 AND r.is_archived = FALSE
                ORDER BY s.effective_score DESC
                LIMIT 20
                """,
                UUID(jid_raw),
            )
        for r in rows:
            dims = _as_dict(r["dimension_scores"])
            sim_res = compute_final_screening_score(
                dimension_scores={k: float(dims.get(k, 0.0)) for k in ("skill", "project", "experience", "education")},
                weights=new_w,
                knockout_failed=False if args.relax_knockout else bool(r["knockout_failed"]),
                has_prompt_injection=bool(r["has_prompt_injection"]),
            )
            weight_sim.append(
                {
                    "candidateCode": r["candidate_code"],
                    "oldScore": float(r["ai_score"]),
                    "newScore": sim_res.ai_score,
                    "oldTier": r["tier"],
                    "newTier": sim_res.tier,
                }
            )
        weight_sim.sort(key=lambda x: x["newScore"], reverse=True)

    return ToolResult(
        ok=True,
        summary="已完成岗位规则只读推演模拟",
        data={
            "funnelSimulation": diag.data.get("whatIfSimulation"),
            "weightSimulationTop": weight_sim[:10],
        },
    )


class ProposeCreateJobArgs(BaseModel):
    title: str = Field(..., min_length=2, description="岗位名称")
    department: str = Field(default="研发与产品部", description="所属部门")
    description: str = Field(default="", description="岗位职责描述")
    required_skills: list[str] = Field(default_factory=list, description="核心必备技能列表")
    preferred_skills: list[str] = Field(default_factory=list, description="加分技能列表")
    min_years: float = Field(default=0.0, ge=0, description="最低工作年限")
    min_education: str = Field(default="本科", description="最低学历要求")
    hard_filter_enabled: bool = Field(default=True, description="是否启用一票否决硬门槛")
    hard_gates_summary: str = Field(default="", description="硬门槛简述")
    redline_keywords: list[str] = Field(default_factory=list, description="风控红线关键词")
    skill_weight: int = Field(default=45, ge=0, le=100)
    project_weight: int = Field(default=25, ge=0, le=100)
    experience_weight: int = Field(default=15, ge=0, le=100)
    education_weight: int = Field(default=15, ge=0, le=100)


@register_tool(
    name="propose_create_job",
    description="生成新建招聘岗位的结构化写操作建议（由总控智能体经权限闸门提交落库）",
    args_model=ProposeCreateJobArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="job",
)
async def tool_propose_create_job(args: ProposeCreateJobArgs, _ctx: RunContext) -> ToolResult:
    w_sum = args.skill_weight + args.project_weight + args.experience_weight + args.education_weight
    if w_sum != 100:
        return ToolResult(
            ok=False,
            summary=f"权重总和为 {w_sum}，必须等于 100",
            hint="请调整四维权重和为 100 后重新调用。",
        )
    payload = {
        "title": args.title.strip(),
        "department": args.department.strip(),
        "description": args.description.strip() or f"{args.title} 岗位招聘需求",
        "capabilities": list(dict.fromkeys(args.required_skills + args.preferred_skills)),
        "requiredSkills": args.required_skills,
        "preferredSkills": args.preferred_skills,
        "minYears": args.min_years,
        "minEducation": args.min_education,
        "hardFilterEnabled": args.hard_filter_enabled,
        "hardGatesSummary": args.hard_gates_summary or f"{args.min_education}及以上，{args.min_years}年经验",
        "redlineKeywords": args.redline_keywords,
        "weights": {
            "skill": args.skill_weight,
            "project": args.project_weight,
            "experience": args.experience_weight,
            "education": args.education_weight,
        },
    }
    proposal = ActionProposal(
        action_name="create_job",
        args=payload,
        summary=f"新建岗位「{args.title}」（部门：{args.department}）",
        preview={
            "岗位名称": args.title,
            "所属部门": args.department,
            "核心技能": "、".join(args.required_skills[:6]) or "通用能力",
            "四维权重": f"技能{args.skill_weight} / 项目{args.project_weight} / 经验{args.experience_weight} / 学历{args.education_weight}",
        },
        editable_fields=["title", "department", "minEducation", "minYears"],
    )
    return ToolResult(
        ok=True,
        summary=f"已生成新建岗位「{args.title}」的待提交提案",
        data=proposal.to_dict(),
        proposals=[proposal],
    )


class ProposeUpdateRulesArgs(BaseModel):
    job_id: str | None = Field(default=None, description="目标岗位 UUID（不传默认当前岗位）")
    skill_weight: int | None = Field(default=None, ge=0, le=100)
    project_weight: int | None = Field(default=None, ge=0, le=100)
    experience_weight: int | None = Field(default=None, ge=0, le=100)
    education_weight: int | None = Field(default=None, ge=0, le=100)
    preserve_overrides: bool = Field(default=True, description="重算时是否保留人工改分记录")
    new_status: Literal["active", "draft", "archived"] | None = Field(default=None, description="如需变更岗位状态则传入")


@register_tool(
    name="propose_update_rules",
    description="生成修改岗位四维权重并重算排名、或变更岗位上下线归档状态的建议动作",
    args_model=ProposeUpdateRulesArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="job",
)
async def tool_propose_update_rules(args: ProposeUpdateRulesArgs, ctx: RunContext) -> ToolResult:
    jid = (args.job_id or ctx.active_job_id or "").strip()
    if not jid:
        return ToolResult(ok=False, summary="缺少目标岗位 ID", hint="请先指定 job_id。")

    proposals: list[ActionProposal] = []
    if all(
        x is not None
        for x in (args.skill_weight, args.project_weight, args.experience_weight, args.education_weight)
    ):
        w_sum = int(args.skill_weight or 0) + int(args.project_weight or 0) + int(args.experience_weight or 0) + int(args.education_weight or 0)
        if w_sum != 100:
            return ToolResult(ok=False, summary=f"权重总和为 {w_sum}，必须为 100", hint="请修正权重和为 100。")
        weights = {
            "skill": int(args.skill_weight or 0),
            "project": int(args.project_weight or 0),
            "experience": int(args.experience_weight or 0),
            "education": int(args.education_weight or 0),
        }
        proposals.append(
            ActionProposal(
                action_name="update_job_rules",
                args={"jobId": jid, "weights": weights, "preserveOverrides": args.preserve_overrides},
                summary=f"更新岗位权重为 {weights} 并重算榜单",
                preview={"岗位ID": jid, "新四维权重": str(weights), "保留人工校准": "是" if args.preserve_overrides else "否"},
                editable_fields=["preserveOverrides"],
            )
        )

    if args.new_status is not None:
        proposals.append(
            ActionProposal(
                action_name="set_job_status",
                args={"jobId": jid, "status": args.new_status},
                summary=f"将岗位状态变更为 {args.new_status}",
                preview={"岗位ID": jid, "目标状态": args.new_status},
                editable_fields=["status"],
            )
        )

    if not proposals:
        return ToolResult(ok=False, summary="未提供新权重或新状态参数", hint="请传入完整的四维权重或 new_status。")

    return ToolResult(
        ok=True,
        summary=f"已生成 {len(proposals)} 项岗位规则变更提案",
        data={"proposals": [p.to_dict() for p in proposals]},
        proposals=proposals,
    )
