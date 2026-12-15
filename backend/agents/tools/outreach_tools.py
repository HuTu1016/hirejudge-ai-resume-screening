"""
OutreachAgent 工具集（domain='outreach'，共 7 个计算/只读工具，仅限 HR 管理员）：
负责腾讯会议信息解析、发件箱防重发核查、约面/婉拒/通过邮件渲染预览、Offer 薪资包测算、
待审批 Offer 巡检，以及发信和 Offer 审批流转的动作提案生成。
"""

from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from agents.copilot_tools import (
    tool_prepare_batch_email_draft,
    tool_prepare_offer_reminder_draft,
)
from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.guards import format_candidate_display, normalize_candidate_code
from agents.runtime.registry import ADMIN_ONLY, Risk, ToolResult, register_tool
from agents.tools.resume_tools import _resolve_resume_row
from core.config import get_settings
from db.pool import get_db_pool
from pipeline.mail_service import (
    render_interview_invite_email,
    render_interview_pass_email,
    render_rejection_email,
)
from pipeline.meeting_service import parse_tencent_meeting_invite


class ParseMeetingInviteArgs(BaseModel):
    raw_invite_text: str = Field(..., description="粘贴的腾讯会议邀请全文")
    scheduled_at: str = Field(default="待定时间", description="面试时间字符串")
    duration_minutes: int = Field(default=45, ge=15, le=180)
    interviewer_name: str = Field(default="面试官")


@register_tool(
    name="parse_meeting_invite",
    description="从腾讯会议邀请文本中自动提取会议号、入会密码与入会链接",
    args_model=ParseMeetingInviteArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_parse_meeting(args: ParseMeetingInviteArgs, _ctx: RunContext) -> ToolResult:
    parsed = parse_tencent_meeting_invite(
        scheduled_at=args.scheduled_at,
        duration_minutes=args.duration_minutes,
        interviewer_name=args.interviewer_name,
        raw_invite_text=args.raw_invite_text,
    )
    return ToolResult(
        ok=True,
        summary=f"已提取会议信息：会议号={parsed.meeting_code or '无'}，链接={bool(parsed.join_url)}",
        data={
            "scheduledAt": parsed.scheduled_at,
            "durationMinutes": parsed.duration_minutes,
            "interviewerName": parsed.interviewer_name,
            "meetingCode": parsed.meeting_code,
            "passcode": parsed.passcode,
            "joinUrl": parsed.join_url,
        },
    )


class CheckOutboxArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传查全局最近发信）")
    candidate_code: str | None = Field(default=None, description="可选过滤某个候选人代号")


@register_tool(
    name="check_outbox",
    description="查询发件箱历史记录（收件人仅显示脱敏邮箱），核查是否已发送过同类邮件防重复触达",
    args_model=CheckOutboxArgs,
    risk=Risk.READ,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_check_outbox(args: CheckOutboxArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    jid = UUID(jid_raw) if jid_raw else None
    code = normalize_candidate_code(args.candidate_code) or ""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT candidate_code, email_type, recipient_masked, subject, delivery_mode, status, created_at
            FROM email_outbox_logs
            WHERE ($1::uuid IS NULL OR job_id = $1)
              AND ($2 = '' OR UPPER(candidate_code) = $2)
            ORDER BY created_at DESC
            LIMIT 20
            """,
            jid,
            code,
        )
    items = [
        {
            "candidateCode": r["candidate_code"],
            "emailType": r["email_type"],
            "recipientMasked": r["recipient_masked"],
            "subject": r["subject"],
            "deliveryMode": r["delivery_mode"],
            "status": r["status"],
            "sentAt": r["created_at"].isoformat(),
        }
        for r in rows
    ]
    return ToolResult(ok=True, summary=f"查询到 {len(items)} 条历史发件记录", data={"outbox": items})


class DraftEmailsArgs(BaseModel):
    email_mode: Literal["invite", "reject", "pass"] = Field(..., description="邮件类型：invite(约面)/reject(婉拒)/pass(面试通过)")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    candidate_codes: list[str] = Field(default_factory=list, description="目标候选人代号列表")
    min_score: float | None = Field(default=None, description="按最低分筛选")
    max_score: float | None = Field(default=None, description="按最高分筛选")
    scheduled_at: str = Field(default="下周三 15:00", description="约面时间")
    interviewer_name: str = Field(default="业务面试官", description="面试官称呼")
    note: str = Field(default="", description="补充说明或反馈备注")


@register_tool(
    name="draft_emails",
    description="按条件筛选尚未收到过同类邮件的候选人，并渲染邮件主题与正文预览（无实际发信副作用）",
    args_model=DraftEmailsArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_draft_emails(args: DraftEmailsArgs, ctx: RunContext) -> ToolResult:
    jid = args.job_id or ctx.active_job_id
    prep = await tool_prepare_batch_email_draft(
        job_id=jid,
        email_mode=args.email_mode,
        min_score=args.min_score,
        max_score=args.max_score,
        candidate_codes=args.candidate_codes or None,
    )
    job_title = str(prep.data.get("jobTitle") or "目标岗位")
    company = get_settings().company_name
    if args.email_mode == "invite":
        m = parse_tencent_meeting_invite(
            scheduled_at=args.scheduled_at,
            duration_minutes=45,
            interviewer_name=args.interviewer_name,
        )
        subj, _, body_txt = render_interview_invite_email(
            candidate_name="候选人",
            job_title=job_title,
            meeting=m,
            custom_note=args.note,
            company_name=company,
        )
    elif args.email_mode == "reject":
        subj, _, body_txt = render_rejection_email(
            candidate_name="候选人",
            job_title=job_title,
            stage="screening",
            summary_note=args.note,
            kept_in_talent_pool=True,
            company_name=company,
        )
    else:
        subj, _, body_txt = render_interview_pass_email(
            candidate_name="候选人",
            job_title=job_title,
            feedback_note=args.note,
            company_name=company,
        )

    return ToolResult(
        ok=True,
        summary=prep.summary,
        data={
            **prep.data,
            "previewSubject": subj,
            "previewText": body_txt[:400],
        },
    )


class DraftOfferArgs(BaseModel):
    candidate_code: str = Field(..., description="候选人代号")
    job_level: str = Field(default="P6", description="定薪职级")
    base_salary_monthly: int = Field(..., ge=3000, le=500000, description="税前月基本工资（元）")
    bonus_months: float = Field(default=2.0, ge=0, le=24, description="年终目标绩效月数")
    probation_months: int = Field(default=3, ge=0, le=6, description="试用期月数")
    probation_salary_ratio: int = Field(default=100, ge=80, le=100, description="试用期薪资比例 (%)")
    expected_onboard_date: str = Field(
        default_factory=lambda: (date.today() + timedelta(days=21)).isoformat(),
        description="预计入职日期 YYYY-MM-DD",
    )
    work_location: str = Field(default="上海 / 远程混合", description="工作地点")


@register_tool(
    name="draft_offer",
    description="测算候选人年度总包薪资、试用期折算月薪与二级审批结构预览（只读测算）",
    args_model=DraftOfferArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_draft_offer(args: DraftOfferArgs, _ctx: RunContext) -> ToolResult:
    annual = int(round(args.base_salary_monthly * (12.0 + args.bonus_months)))
    prob_monthly = int(round(args.base_salary_monthly * args.probation_salary_ratio / 100.0))
    return ToolResult(
        ok=True,
        summary=f"{args.candidate_code} 定薪测算：{args.job_level}，月薪 {args.base_salary_monthly} 元，预计年包 {annual} 元",
        data={
            "candidateCode": args.candidate_code,
            "jobLevel": args.job_level,
            "baseSalaryMonthly": args.base_salary_monthly,
            "bonusMonths": args.bonus_months,
            "annualPackageEstimate": annual,
            "probationMonths": args.probation_months,
            "probationMonthlySalary": prob_monthly,
            "expectedOnboardDate": args.expected_onboard_date,
            "workLocation": args.work_location,
        },
    )


class ListPendingOffersArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传查全部岗位）")
    min_pending_hours: float = Field(default=0.0, ge=0, description="最小等待小时数过滤")


@register_tool(
    name="list_pending_offers",
    description="查询当前处于待审批或已审批待发信状态的电子 Offer 列表及当前卡单审批人",
    args_model=ListPendingOffersArgs,
    risk=Risk.READ,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_list_pending_offers(args: ListPendingOffersArgs, ctx: RunContext) -> ToolResult:
    res = await tool_prepare_offer_reminder_draft(
        job_id=args.job_id or ctx.active_job_id,
        min_pending_hours=args.min_pending_hours,
    )
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        all_rows = await conn.fetch(
            """
            SELECT id::text AS id, offer_number, candidate_code, job_title, job_level,
                   base_salary_monthly, annual_package_estimate, status
            FROM offer_records
            ORDER BY updated_at DESC LIMIT 15
            """
        )
    return ToolResult(
        ok=True,
        summary=f"当前待审批 Offer {len(res.data.get('pendingOffers') or [])} 份，历史总记录 {len(all_rows)} 份",
        data={
            "pendingOffers": res.data.get("pendingOffers") or [],
            "recentOffers": [dict(r) for r in all_rows],
        },
    )


class ProposeSendEmailsArgs(BaseModel):
    email_mode: Literal["invite", "reject", "pass"] = Field(..., description="invite / reject / pass")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    candidate_codes: list[str] = Field(default_factory=list, description="指定候选人代号列表")
    min_score: float | None = Field(default=None, description="按最低分筛选目标候选人")
    max_score: float | None = Field(default=None, description="按最高分筛选目标候选人")
    scheduled_at: str = Field(default="2026-12-10 15:00", description="面试时间（约面必填）")
    duration_minutes: int = Field(default=45, ge=15, le=180)
    interviewer_name: str = Field(default="技术与业务面试官")
    raw_invite_text: str = Field(default="", description="腾讯会议邀请文本（可选）")
    note: str = Field(default="", description="补充说明或婉拒/通过评语")


@register_tool(
    name="propose_send_emails",
    description="生成批量发送约面邀请、淘汰婉拒或面试通过通知邮件的执行提案（由总控提交写操作闸门执行）",
    args_model=ProposeSendEmailsArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_propose_send_emails(args: ProposeSendEmailsArgs, ctx: RunContext) -> ToolResult:
    jid = (args.job_id or ctx.active_job_id or "").strip()
    if not jid:
        return ToolResult(ok=False, summary="缺少岗位 ID", hint="请先确定目标岗位 job_id。")

    prep = await tool_prepare_batch_email_draft(
        job_id=jid,
        email_mode=args.email_mode,
        min_score=args.min_score,
        max_score=args.max_score,
        candidate_codes=args.candidate_codes or None,
    )
    cands = prep.data.get("candidates") or []
    if not cands:
        return ToolResult(
            ok=False,
            summary="未筛出满足条件且未重复发信的候选人",
            data=prep.data,
            hint="可能目标候选人已发送过同类邮件或分数区间无匹配人选。",
        )

    cids = [c["candidateId"] for c in cands]
    codes = [c["candidateCode"] for c in cands]
    job_title = str(prep.data.get("jobTitle") or "")

    if args.email_mode == "invite":
        action_name = "send_interview_invites"
        payload = {
            "jobId": jid,
            "candidateIds": cids,
            "candidateCodes": codes,
            "scheduledAt": args.scheduled_at,
            "durationMinutes": args.duration_minutes,
            "interviewerName": args.interviewer_name,
            "rawInviteText": args.raw_invite_text,
            "customNote": args.note,
        }
        editable = ["scheduledAt", "durationMinutes", "interviewerName", "customNote"]
        label = "发送面试邀请邮件"
    elif args.email_mode == "reject":
        action_name = "send_rejections"
        payload = {
            "jobId": jid,
            "candidateIds": cids,
            "candidateCodes": codes,
            "stage": "screening",
            "summaryNote": args.note,
            "keepInTalentPool": True,
        }
        editable = ["summaryNote", "keepInTalentPool"]
        label = "发送婉拒邮件并沉淀人才库"
    else:
        action_name = "send_interview_pass"
        payload = {
            "jobId": jid,
            "candidateIds": cids,
            "candidateCodes": codes,
            "feedbackNote": args.note,
        }
        editable = ["feedbackNote"]
        label = "发送面试通过通知邮件"

    proposal = ActionProposal(
        action_name=action_name,
        args=payload,
        summary=f"为「{job_title}」{len(codes)} 位候选人（{', '.join(codes)}）{label}",
        preview={
            "岗位": job_title,
            "发信类型": label,
            "收件人数": f"{len(codes)} 人（{'、'.join(codes)}）",
            "面试时间": args.scheduled_at if args.email_mode == "invite" else "-",
            "面试官": args.interviewer_name if args.email_mode == "invite" else "-",
            "备注": args.note or "无",
        },
        editable_fields=editable,
    )
    return ToolResult(ok=True, summary=proposal.summary, data=proposal.to_dict(), proposals=[proposal])


class ProposeOfferActionArgs(BaseModel):
    operation: Literal["create", "approve", "remind", "send_email"] = Field(..., description="Offer 操作类型")
    offer_id: str | None = Field(default=None, description="approve/remind/send_email 必填 Offer UUID")
    candidate_code: str | None = Field(default=None, description="create 时必填候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")
    job_level: str = Field(default="P6")
    base_salary_monthly: int = Field(default=25000, ge=3000)
    bonus_months: float = Field(default=2.0, ge=0)
    probation_months: int = Field(default=3, ge=0, le=6)
    probation_salary_ratio: int = Field(default=100, ge=80, le=100)
    expected_onboard_date: str = Field(default_factory=lambda: (date.today() + timedelta(days=21)).isoformat())
    work_location: str = Field(default="上海 / 远程混合")
    manager_approver_name: str = Field(default="用人部门总监")
    manager_approver_email: str = Field(default="dept_head@example.com")
    hrbp_approver_name: str = Field(default="HRBP 负责人")
    hrbp_approver_email: str = Field(default="hrbp_lead@example.com")
    comment: str = Field(default="同意录用定薪方案", description="审批意见或备注")


@register_tool(
    name="propose_offer_action",
    description="生成起草 Offer 审批单、审批通过当前节点、催办审批人或正式邮件发送录用通知书的执行提案",
    args_model=ProposeOfferActionArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="outreach",
)
async def tool_propose_offer_action(args: ProposeOfferActionArgs, ctx: RunContext) -> ToolResult:
    if args.operation == "create":
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            r_row = await _resolve_resume_row(conn, args.job_id or ctx.active_job_id, None, args.candidate_code)
        if r_row is None:
            return ToolResult(ok=False, summary="起草 Offer 需提供有效的 candidate_code")
        annual = int(round(args.base_salary_monthly * (12.0 + args.bonus_months)))
        proposal = ActionProposal(
            action_name="create_offer",
            args={
                "jobId": str(r_row["job_id"]),
                "candidateId": str(r_row["id"]),
                "candidateCode": r_row["candidate_code"],
                "jobLevel": args.job_level,
                "baseSalaryMonthly": args.base_salary_monthly,
                "bonusMonths": args.bonus_months,
                "probationMonths": args.probation_months,
                "probationSalaryRatio": args.probation_salary_ratio,
                "expectedOnboardDate": args.expected_onboard_date,
                "workLocation": args.work_location,
                "remarks": args.comment,
                "managerApproverName": args.manager_approver_name,
                "managerApproverEmail": args.manager_approver_email,
                "hrbpApproverName": args.hrbp_approver_name,
                "hrbpApproverEmail": args.hrbp_approver_email,
            },
            summary=f"为 {format_candidate_display(r_row['candidate_code'])} 发起电子 Offer 二级审批（月薪 {args.base_salary_monthly} 元）",
            preview={
                "候选人": format_candidate_display(r_row["candidate_code"]),
                "职级": args.job_level,
                "月基本薪资": f"{args.base_salary_monthly} 元",
                "预计总包": f"{annual} 元/年",
                "预计入职日": args.expected_onboard_date,
            },
            editable_fields=["jobLevel", "baseSalaryMonthly", "bonusMonths", "expectedOnboardDate", "workLocation"],
        )
        return ToolResult(ok=True, summary=proposal.summary, data=proposal.to_dict(), proposals=[proposal])

    if not args.offer_id:
        return ToolResult(ok=False, summary=f"{args.operation} 操作必须提供 offer_id", hint="请先调用 list_pending_offers 获取 offer_id。")

    action_map = {
        "approve": ("approve_offer", f"审批通过 Offer ({args.offer_id[:8]})"),
        "remind": ("remind_offer", f"发送 Offer 审批催办提醒 ({args.offer_id[:8]})"),
        "send_email": ("send_offer_email", f"向候选人正式发送电子 Offer 录用邮件 ({args.offer_id[:8]})"),
    }
    act_name, summary = action_map[args.operation]
    proposal = ActionProposal(
        action_name=act_name,
        args={"offerId": args.offer_id, "comment": args.comment},
        summary=summary,
        preview={"Offer ID": args.offer_id, "动作": summary, "备注": args.comment},
        editable_fields=["comment"] if args.operation == "approve" else [],
    )
    return ToolResult(ok=True, summary=summary, data=proposal.to_dict(), proposals=[proposal])
