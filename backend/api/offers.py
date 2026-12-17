"""
录用定薪、自动化二级审批催办与电子 Offer 签发路由：
告别手工改 Word 模板、微信人工催审批：
- 录入定薪方案后由 python-docx 自动套模板生成带编号电子 Offer (.docx + HTML 预览)；
- 自动激活二级审批流（1. 用人部门负责人 -> 2. 薪酬 HRBP 负责人）；
- 支持一键催审批（经 QQ 邮箱通道向当前待审人发催办提醒并累计催办次数）；
- 终审通过后实时解密候选人真实姓名重渲染正式版电子 Offer，支持下载 .docx 并由 HR 手动触发邮件发送。
"""

from datetime import date, datetime, timezone
import json
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import APIRouter, Body, Depends, Path as ApiPath, Query
from fastapi.responses import FileResponse

from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_OFFERS, build_error_responses
from core.security import (
    RequestContext,
    assert_job_accessible,
    decrypt_pii,
    load_candidates_pii_map,
    require_hr_admin,
    require_offer_approver,
    require_offer_viewer,
)
from db.pool import get_db_pool
from pipeline.mail_service import (
    MailAttachment,
    mask_email,
    render_approval_remind_email,
    render_offer_letter_email,
    send_mail_via_qq,
)
from pipeline.offer_docx import render_offer_documents
from schemas.hirejudge import (
    CreateOfferRequest,
    OfferActionRequest,
    OfferApprovalStepItem,
    OfferRecordItem,
    OfferSendEmailResponse,
)

router = APIRouter(tags=[TAG_OFFERS])


def _parse_uuid(raw: str, label: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {label}：{raw}", "NOT_FOUND") from exc


def _parse_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError as exc:
        raise HireJudgeError(422, f"期望入职日期格式须为 YYYY-MM-DD：{raw}", "INVALID_DATE") from exc


async def _load_candidate_person_email(conn, resume_id: UUID) -> tuple[str, str]:
    """仅在后端内部从 AES-GCM 金库读取候选人实名与邮箱（严禁触碰 ID_CARD）。"""
    rows = await conn.fetch(
        """
        SELECT entity_type, nonce, ciphertext
        FROM candidate_pii_vault
        WHERE resume_id = $1 AND is_primary_contact = TRUE AND entity_type IN ('PERSON', 'EMAIL')
        """,
        resume_id,
    )
    res: dict[str, str] = {}
    for r in rows:
        res[r["entity_type"]] = decrypt_pii(bytes(r["nonce"]), bytes(r["ciphertext"]))
    return res.get("PERSON", ""), res.get("EMAIL", "")


async def _fetch_offer_item(
    conn,
    offer_id: UUID,
    pii_map: dict[str, dict[str, str]] | None = None,
) -> OfferRecordItem:
    row = await conn.fetchrow(
        """
        SELECT id::text, offer_number, job_id::text, resume_id::text, candidate_code,
               job_title, department, job_level, base_salary_monthly, bonus_months,
               annual_package_estimate, probation_months, probation_salary_ratio,
               expected_onboard_date::text, work_location, remarks, status,
               docx_file_path, rendered_html, remind_count, last_reminded_at::text, created_at::text
        FROM offer_records
        WHERE id = $1
        """,
        offer_id,
    )
    if not row:
        raise HireJudgeError(404, "Offer 记录不存在", "OFFER_NOT_FOUND")

    if pii_map is None:
        pii_map = await load_candidates_pii_map(conn, [row["resume_id"]])
    real_name = pii_map.get(str(row["resume_id"]), {}).get("PERSON")

    step_rows = await conn.fetch(
        """
        SELECT id::text, step_order, approver_role, approver_name, approver_email,
               status, comment, acted_at::text
        FROM offer_approval_steps
        WHERE offer_id = $1
        ORDER BY step_order ASC
        """,
        offer_id,
    )
    steps = [
        OfferApprovalStepItem(
            id=s["id"],
            step_order=int(s["step_order"]),
            approver_role=s["approver_role"],
            approver_name=s["approver_name"],
            approver_email_masked=mask_email(s["approver_email"]) if s["approver_email"] else "-",
            status=s["status"],
            comment=s["comment"] or "",
            acted_at=s["acted_at"],
        )
        for s in step_rows
    ]
    docx_path = row["docx_file_path"]
    return OfferRecordItem(
        id=row["id"],
        offer_number=row["offer_number"],
        job_id=row["job_id"],
        resume_id=row["resume_id"],
        candidate_code=row["candidate_code"],
        real_name=real_name,
        job_title=row["job_title"],
        department=row["department"] or "",
        job_level=row["job_level"],
        base_salary_monthly=int(row["base_salary_monthly"]),
        bonus_months=float(row["bonus_months"]),
        annual_package_estimate=int(row["annual_package_estimate"]),
        probation_months=int(row["probation_months"]),
        probation_salary_ratio=int(row["probation_salary_ratio"]),
        expected_onboard_date=row["expected_onboard_date"],
        work_location=row["work_location"],
        remarks=row["remarks"] or "",
        status=row["status"],
        has_docx=bool(docx_path and Path(docx_path).exists()),
        rendered_html=row["rendered_html"] or "",
        remind_count=int(row["remind_count"] or 0),
        last_reminded_at=row["last_reminded_at"],
        approval_steps=steps,
        created_at=row["created_at"],
    )


@router.post(
    "/jobs/{job_id}/candidates/{candidate_id}/offers",
    summary="录用定薪并自动套模板发起二级审批",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "HR 填写录用定薪与入职方案后：\n"
        "1. 后端自动计算税前预估年总包，基于 `python-docx` 自动套用企业标准 Offer 模板生成带唯一编号的 `.docx` 草案与 HTML 预览；\n"
        "2. 自动初始化二级审批链（1. 用人部门负责人 `pending` → 2. 薪酬 HRBP 负责人 `waiting`）；\n"
        "3. 推进候选人状态至 `offer_approval` 并写入不可篡改审计日志 `offer_create`。"
    ),
    response_model=OfferRecordItem,
    status_code=201,
    response_description="创建成功并返回带审批链进度与 HTML 预览的电子 Offer 档案",
    responses=build_error_responses(401, 403, 404, 422, 503),
)
async def create_offer_and_start_approval(
    job_id: str = ApiPath(..., description="所属招聘岗位 UUID"),
    candidate_id: str = ApiPath(..., description="待录用候选人 UUID"),
    body: CreateOfferRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> OfferRecordItem:
    """录用定薪并自动套用 Word 模板生成电子 Offer 草案并发起二级审批流。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    onboard_date = _parse_date(body.expected_onboard_date)
    settings = get_settings()
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT id, title, department FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        cand_row = await conn.fetchrow(
            """
            SELECT r.id, r.candidate_code, s.id AS screening_id
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = $2
            """,
            jid,
            cid,
        )
        if not cand_row:
            raise HireJudgeError(404, "候选人记录不存在", "CANDIDATE_NOT_FOUND")

        real_name, _ = await _load_candidate_person_email(conn, cid)
        candidate_display = real_name or cand_row["candidate_code"]

        job_title = body.job_title.strip() or job_row["title"]
        department = body.department.strip() or job_row["department"] or "核心业务部"
        annual_estimate = int(round(body.base_salary_monthly * (12.0 + float(body.bonus_months))))
        offer_number = f"HJ-OFFER-{date.today().year}-{uuid4().hex[:6].upper()}"

        offer_dir = Path(settings.upload_dir) / "offers"
        docx_path = offer_dir / f"{offer_number}.docx"

        initial_steps = [
            {
                "stepOrder": 1,
                "approverRole": "用人部门负责人",
                "approverName": body.manager_approver_name.strip(),
                "status": "pending",
                "comment": "",
            },
            {
                "stepOrder": 2,
                "approverRole": "薪酬 HRBP 负责人",
                "approverName": body.hrbp_approver_name.strip(),
                "status": "waiting",
                "comment": "",
            },
        ]

        rendered_html = render_offer_documents(
            output_path=docx_path,
            offer_number=offer_number,
            company_name=settings.company_name,
            candidate_display_name=candidate_display,
            job_title=job_title,
            department=department,
            job_level=body.job_level.strip(),
            base_salary_monthly=int(body.base_salary_monthly),
            bonus_months=float(body.bonus_months),
            annual_package_estimate=annual_estimate,
            probation_months=int(body.probation_months),
            probation_salary_ratio=int(body.probation_salary_ratio),
            expected_onboard_date=onboard_date.isoformat(),
            work_location=body.work_location.strip(),
            remarks=body.remarks,
            is_final_approved=False,
            approval_summary=initial_steps,
        )

        async with conn.transaction():
            offer_id = await conn.fetchval(
                """
                INSERT INTO offer_records (
                    offer_number, job_id, resume_id, candidate_code, job_title, department,
                    job_level, base_salary_monthly, bonus_months, annual_package_estimate,
                    probation_months, probation_salary_ratio, expected_onboard_date,
                    work_location, remarks, status, docx_file_path, rendered_html, created_by
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6,
                    $7, $8, $9, $10,
                    $11, $12, $13,
                    $14, $15, 'pending_approval', $16, $17, $18
                )
                RETURNING id
                """,
                offer_number,
                jid,
                cid,
                cand_row["candidate_code"],
                job_title,
                department,
                body.job_level.strip(),
                int(body.base_salary_monthly),
                float(body.bonus_months),
                annual_estimate,
                int(body.probation_months),
                int(body.probation_salary_ratio),
                onboard_date,
                body.work_location.strip(),
                body.remarks.strip(),
                str(docx_path),
                rendered_html,
                ctx.authenticated_user or "hr_admin",
            )
            await conn.execute(
                """
                INSERT INTO offer_approval_steps (offer_id, step_order, approver_role, approver_name, approver_email, status)
                VALUES
                    ($1, 1, '用人部门负责人', $2, $3, 'pending'),
                    ($1, 2, '薪酬 HRBP 负责人', $4, $5, 'waiting')
                """,
                offer_id,
                body.manager_approver_name.strip(),
                body.manager_approver_email.strip(),
                body.hrbp_approver_name.strip(),
                body.hrbp_approver_email.strip(),
            )
            await conn.execute(
                "UPDATE screenings SET pipeline_stage = 'offer_approval' WHERE id = $1",
                cand_row["screening_id"],
            )
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, 'offer_create', $3, $4, 'HR 发起录用定薪并套模板生成电子 Offer 审批', $5::jsonb)
                """,
                jid,
                cand_row["candidate_code"],
                ctx.role_mode,
                ctx.view_epoch,
                json.dumps(
                    {
                        "offerNumber": offer_number,
                        "jobLevel": body.job_level.strip(),
                        "annualPackage": annual_estimate,
                    },
                    ensure_ascii=False,
                ),
            )

        return await _fetch_offer_item(conn, offer_id)


@router.get(
    "/offers",
    summary="查询 Offer 审批流与电子签发列表",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "查看全部录用定薪审批记录、二级审批节点实时状态、累计催办次数及电子 Offer HTML 预览。"
    ),
    response_model=list[OfferRecordItem],
    response_description="按更新时间倒序排列的 Offer 列表",
    responses=build_error_responses(401, 403, 404, 503),
)
async def list_offers(
    job_id: str | None = Query(default=None, alias="jobId", description="可选，按岗位 UUID 过滤"),
    ctx: RequestContext = Depends(require_offer_viewer),
) -> list[OfferRecordItem]:
    """查询 Offer 审批与电子签约记录列表（审批主管仅看被授权岗位的 Offer）。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if not ctx.can_view_all_jobs:
            uid = ctx.operator_uuid
            if uid is None:
                return []
            if job_id:
                jid = _parse_uuid(job_id, "jobId")
                await assert_job_accessible(conn, ctx, jid)
                ids = await conn.fetch(
                    "SELECT id, resume_id FROM offer_records WHERE job_id = $1 ORDER BY updated_at DESC LIMIT 50",
                    jid,
                )
            else:
                ids = await conn.fetch(
                    """
                    SELECT o.id, o.resume_id
                    FROM offer_records o
                    JOIN job_members jm ON jm.job_id = o.job_id
                    WHERE jm.user_id = $1
                    ORDER BY o.updated_at DESC
                    LIMIT 50
                    """,
                    uid,
                )
        elif job_id:
            jid = _parse_uuid(job_id, "jobId")
            ids = await conn.fetch(
                "SELECT id, resume_id FROM offer_records WHERE job_id = $1 ORDER BY updated_at DESC LIMIT 50",
                jid,
            )
        else:
            ids = await conn.fetch("SELECT id, resume_id FROM offer_records ORDER BY updated_at DESC LIMIT 50")
        pii_map = await load_candidates_pii_map(conn, [r["resume_id"] for r in ids])
        return [await _fetch_offer_item(conn, r["id"], pii_map=pii_map) for r in ids]


@router.post(
    "/offers/{offer_id}/approve",
    summary="审批通过当前 Offer 节点（终审自动签发正式电子 Offer）",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "对当前处于 `pending` 状态的审批节点执行同意签核：\n"
        "- 若存在下一级审批节点，自动将其从 `waiting` 激活为 `pending`；\n"
        "- 若已通过最后一级审批，Offer 状态自动流转为 `approved`，后端重渲染正式签发版 `.docx` 电子 Offer，候选人进入 `offer_ready` 等待 HR 手动发送邮件。"
    ),
    response_model=OfferRecordItem,
    response_description="审批处理后的最新 Offer 档案",
    responses=build_error_responses(401, 403, 404, 409, 503),
)
async def approve_offer_step(
    offer_id: str = ApiPath(..., description="Offer 记录 UUID"),
    body: OfferActionRequest = Body(default_factory=OfferActionRequest),
    ctx: RequestContext = Depends(require_offer_approver),
) -> OfferRecordItem:
    """同意当前待审 Offer 节点（审批主管或系统管理员）；终审通过自动签发正式电子 Offer。"""
    oid = _parse_uuid(offer_id, "offerId")
    settings = get_settings()
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            offer_row = await conn.fetchrow("SELECT * FROM offer_records WHERE id = $1 FOR UPDATE", oid)
            if not offer_row:
                raise HireJudgeError(404, "Offer 记录不存在", "OFFER_NOT_FOUND")
            await assert_job_accessible(conn, ctx, offer_row["job_id"])
            if offer_row["status"] != "pending_approval":
                raise HireJudgeError(409, f"当前 Offer 状态为 {offer_row['status']}，无法执行审批通过", "OFFER_STATE_CONFLICT")

            pending_step = await conn.fetchrow(
                """
                SELECT * FROM offer_approval_steps
                WHERE offer_id = $1 AND status = 'pending'
                ORDER BY step_order ASC
                LIMIT 1
                """,
                oid,
            )
            if not pending_step:
                raise HireJudgeError(409, "未找到待审批的流程节点", "NO_PENDING_STEP")

            await conn.execute(
                """
                UPDATE offer_approval_steps
                SET status = 'approved', comment = $2, acted_at = NOW()
                WHERE id = $1
                """,
                pending_step["id"],
                body.comment.strip() or "同意录用定薪方案",
            )

            next_step = await conn.fetchrow(
                """
                SELECT * FROM offer_approval_steps
                WHERE offer_id = $1 AND step_order > $2 AND status = 'waiting'
                ORDER BY step_order ASC
                LIMIT 1
                """,
                oid,
                int(pending_step["step_order"]),
            )

            final_approved = next_step is None
            if next_step is not None:
                await conn.execute(
                    "UPDATE offer_approval_steps SET status = 'pending' WHERE id = $1",
                    next_step["id"],
                )

            all_steps = await conn.fetch(
                """
                SELECT step_order, approver_role, approver_name, status, comment
                FROM offer_approval_steps
                WHERE offer_id = $1
                ORDER BY step_order ASC
                """,
                oid,
            )
            step_summary = [
                {
                    "stepOrder": int(s["step_order"]),
                    "approverRole": s["approver_role"],
                    "approverName": s["approver_name"],
                    "status": s["status"],
                    "comment": s["comment"] or "",
                }
                for s in all_steps
            ]
            real_name, _ = await _load_candidate_person_email(conn, offer_row["resume_id"])
            candidate_display = real_name or offer_row["candidate_code"]
            docx_path = Path(offer_row["docx_file_path"] or (Path(settings.upload_dir) / "offers" / f"{offer_row['offer_number']}.docx"))

            rendered_html = render_offer_documents(
                output_path=docx_path,
                offer_number=offer_row["offer_number"],
                company_name=settings.company_name,
                candidate_display_name=candidate_display,
                job_title=offer_row["job_title"],
                department=offer_row["department"] or "",
                job_level=offer_row["job_level"],
                base_salary_monthly=int(offer_row["base_salary_monthly"]),
                bonus_months=float(offer_row["bonus_months"]),
                annual_package_estimate=int(offer_row["annual_package_estimate"]),
                probation_months=int(offer_row["probation_months"]),
                probation_salary_ratio=int(offer_row["probation_salary_ratio"]),
                expected_onboard_date=str(offer_row["expected_onboard_date"]),
                work_location=offer_row["work_location"],
                remarks=offer_row["remarks"] or "",
                is_final_approved=final_approved,
                approval_summary=step_summary,
            )

            if final_approved:
                await conn.execute(
                    """
                    UPDATE offer_records
                    SET status = 'approved', docx_file_path = $2, rendered_html = $3
                    WHERE id = $1
                    """,
                    oid,
                    str(docx_path),
                    rendered_html,
                )
                await conn.execute(
                    """
                    UPDATE screenings
                    SET pipeline_stage = 'offer_ready'
                    WHERE job_id = $1 AND resume_id = $2
                    """,
                    offer_row["job_id"],
                    offer_row["resume_id"],
                )
            else:
                await conn.execute(
                    "UPDATE offer_records SET docx_file_path = $2, rendered_html = $3 WHERE id = $1",
                    oid,
                    str(docx_path),
                    rendered_html,
                )

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, operator_user_id, operator_name, view_epoch, reason, details)
                VALUES ($1, $2, 'offer_approve', $3, $4, $5, $6, $7, $8::jsonb)
                """,
                offer_row["job_id"],
                offer_row["candidate_code"],
                ctx.role_mode,
                ctx.operator_uuid,
                ctx.operator_label,
                ctx.view_epoch,
                f"第 {pending_step['step_order']} 级审批通过（{pending_step['approver_role']}）",
                json.dumps(
                    {
                        "offerNumber": offer_row["offer_number"],
                        "stepOrder": int(pending_step["step_order"]),
                        "finalApproved": final_approved,
                    },
                    ensure_ascii=False,
                ),
            )

        return await _fetch_offer_item(conn, oid)


@router.post(
    "/offers/{offer_id}/reject",
    summary="驳回 Offer 审批（支持改薪重新发起）",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "驳回当前待审节点的 Offer 申请并记录驳回意见，将候选人状态回退至 `interview_passed`，便于 HR 调整薪资结构后重新发起定薪审批。"
    ),
    response_model=OfferRecordItem,
    response_description="驳回后的 Offer 记录详情",
    responses=build_error_responses(401, 403, 404, 409, 503),
)
async def reject_offer_step(
    offer_id: str = ApiPath(..., description="Offer 记录 UUID"),
    body: OfferActionRequest = Body(default_factory=OfferActionRequest),
    ctx: RequestContext = Depends(require_offer_approver),
) -> OfferRecordItem:
    """驳回当前待审 Offer 节点（审批主管或系统管理员）。"""
    oid = _parse_uuid(offer_id, "offerId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            offer_row = await conn.fetchrow("SELECT * FROM offer_records WHERE id = $1 FOR UPDATE", oid)
            if not offer_row:
                raise HireJudgeError(404, "Offer 记录不存在", "OFFER_NOT_FOUND")
            await assert_job_accessible(conn, ctx, offer_row["job_id"])
            if offer_row["status"] != "pending_approval":
                raise HireJudgeError(409, f"当前 Offer 状态为 {offer_row['status']}，无法驳回", "OFFER_STATE_CONFLICT")

            pending_step = await conn.fetchrow(
                """
                SELECT * FROM offer_approval_steps
                WHERE offer_id = $1 AND status = 'pending'
                ORDER BY step_order ASC
                LIMIT 1
                """,
                oid,
            )
            reason_txt = body.comment.strip() or "薪酬带宽或职级需重新核定"
            if pending_step:
                await conn.execute(
                    "UPDATE offer_approval_steps SET status = 'rejected', comment = $2, acted_at = NOW() WHERE id = $1",
                    pending_step["id"],
                    reason_txt,
                )
            await conn.execute("UPDATE offer_records SET status = 'rejected' WHERE id = $1", oid)
            await conn.execute(
                "UPDATE screenings SET pipeline_stage = 'interview_passed' WHERE job_id = $1 AND resume_id = $2",
                offer_row["job_id"],
                offer_row["resume_id"],
            )
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, operator_user_id, operator_name, view_epoch, reason, details)
                VALUES ($1, $2, 'offer_reject', $3, $4, $5, $6, $7, $8::jsonb)
                """,
                offer_row["job_id"],
                offer_row["candidate_code"],
                ctx.role_mode,
                ctx.operator_uuid,
                ctx.operator_label,
                ctx.view_epoch,
                f"Offer 审批驳回：{reason_txt}",
                json.dumps({"offerNumber": offer_row["offer_number"]}, ensure_ascii=False),
            )

        return await _fetch_offer_item(conn, oid)


@router.post(
    "/offers/{offer_id}/remind",
    summary="一键催审批（向当前待审人发送催办提醒邮件）",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "针对仍处于 `pending_approval` 的 Offer，向当前卡点待办审批人发送 QQ 邮箱催办提醒，自动累加 `remindCount` 与更新 `lastRemindedAt`，并完整记入发件箱与不可篡改审计日志。"
    ),
    response_model=OfferRecordItem,
    response_description="催办完成后更新了催办次数的 Offer 档案",
    responses=build_error_responses(401, 403, 404, 409, 503),
)
async def remind_offer_approver(
    offer_id: str = ApiPath(..., description="Offer 记录 UUID"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> OfferRecordItem:
    """向当前待审节点的审批人发送催审批邮件并留痕计数。"""
    oid = _parse_uuid(offer_id, "offerId")
    settings = get_settings()
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        offer_row = await conn.fetchrow("SELECT * FROM offer_records WHERE id = $1", oid)
        if not offer_row:
            raise HireJudgeError(404, "Offer 记录不存在", "OFFER_NOT_FOUND")
        if offer_row["status"] != "pending_approval":
            raise HireJudgeError(409, "仅审批中的 Offer 支持发起催审批提醒", "OFFER_STATE_CONFLICT")
        pending_step = await conn.fetchrow(
            """
            SELECT * FROM offer_approval_steps
            WHERE offer_id = $1 AND status = 'pending'
            ORDER BY step_order ASC
            LIMIT 1
            """,
            oid,
        )
        if not pending_step:
            raise HireJudgeError(409, "未找到待审批节点", "NO_PENDING_STEP")

    next_count = int(offer_row["remind_count"] or 0) + 1
    approver_email = (pending_step["approver_email"] or "").strip() or "approver@qq.com"
    subject, body_html, body_text = render_approval_remind_email(
        approver_name=pending_step["approver_name"],
        offer_number=offer_row["offer_number"],
        candidate_code=offer_row["candidate_code"],
        job_title=offer_row["job_title"],
        job_level=offer_row["job_level"],
        base_salary_monthly=int(offer_row["base_salary_monthly"]),
        annual_package_estimate=int(offer_row["annual_package_estimate"]),
        remind_count=next_count,
        company_name=settings.company_name,
    )
    delivery = await send_mail_via_qq(
        to_email=approver_email,
        subject=subject,
        body_html=body_html,
        body_text=body_text,
    )

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                UPDATE offer_records
                SET remind_count = $2, last_reminded_at = $3
                WHERE id = $1
                """,
                oid,
                next_count,
                datetime.now(timezone.utc),
            )
            await conn.execute(
                """
                INSERT INTO email_outbox_logs (
                    job_id, resume_id, candidate_code, email_type, recipient_masked,
                    subject, body_html, body_text, delivery_mode, status, error_message, operator_username
                )
                VALUES ($1, $2, $3, 'approval_remind', $4, $5, $6, $7, $8, $9, $10, $11)
                """,
                offer_row["job_id"],
                offer_row["resume_id"],
                offer_row["candidate_code"],
                delivery.recipient_masked,
                subject,
                body_html,
                body_text,
                delivery.delivery_mode,
                delivery.status,
                delivery.error_message,
                ctx.authenticated_user or "hr_admin",
            )
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, 'offer_remind', $3, $4, $5, $6::jsonb)
                """,
                offer_row["job_id"],
                offer_row["candidate_code"],
                ctx.role_mode,
                ctx.view_epoch,
                f"一键催审批：提醒 {pending_step['approver_role']}（{pending_step['approver_name']}）第 {next_count} 次",
                json.dumps({"offerNumber": offer_row["offer_number"], "remindCount": next_count}, ensure_ascii=False),
            )
        return await _fetch_offer_item(conn, oid)


@router.get(
    "/offers/{offer_id}/download",
    summary="下载自动生成的电子 Offer (.docx 原件)",
    description="**权限要求**：仅限 **HR 管理员视角**。直接下载由 `python-docx` 自动套用企业模板生成的 `.docx` 电子 Offer 文件。",
    response_description="Word 2007+ 二进制文档流（.docx）",
    responses={
        200: {
            "description": "下载成功",
            "content": {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        },
        **build_error_responses(401, 403, 404, 503),
    },
)
async def download_offer_docx(
    offer_id: str = ApiPath(..., description="Offer 记录 UUID"),
    ctx: RequestContext = Depends(require_offer_viewer),
) -> FileResponse:
    """下载服务端生成的电子 Offer .docx 文件（含岗位级权限校验）。"""
    oid = _parse_uuid(offer_id, "offerId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT job_id, offer_number, docx_file_path FROM offer_records WHERE id = $1",
            oid,
        )
        if not row:
            raise HireJudgeError(404, "电子 Offer 文件不存在或无权访问", "OFFER_DOCX_NOT_FOUND")
        await assert_job_accessible(conn, ctx, row["job_id"])
    if not row["docx_file_path"] or not Path(row["docx_file_path"]).exists():
        raise HireJudgeError(404, "电子 Offer Word 文件不存在或尚未生成", "OFFER_DOCX_NOT_FOUND")
    return FileResponse(
        path=row["docx_file_path"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"{row['offer_number']}.docx",
    )


@router.post(
    "/offers/{offer_id}/send-email",
    summary="HR 人工手动发送正式电子 Offer 邮件（附 .docx）",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "仅允许对**终审已通过（`status == 'approved'` 或重发 `sent`）**的 Offer 执行人工发送：\n"
        "- 后端从 AES-GCM 金库实时解密候选人姓名与邮箱，自动附带 `.docx` 正式录用通知书通过 QQ 邮箱通道投递；\n"
        "- 发送后推进 Offer 状态为 `sent`、候选人阶段为 `offer_sent`，并强制写入 `pii_audit_logs`。"
    ),
    response_model=OfferSendEmailResponse,
    response_description="正式电子 Offer 邮件发送回执",
    responses=build_error_responses(401, 403, 404, 409, 422, 503),
)
async def send_approved_offer_email(
    offer_id: str = ApiPath(..., description="Offer 记录 UUID"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> OfferSendEmailResponse:
    """由 HR 人工确认发送终审通过的正式电子 Offer 邮件（携带 .docx 附件）。"""
    oid = _parse_uuid(offer_id, "offerId")
    settings = get_settings()
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        offer_row = await conn.fetchrow("SELECT * FROM offer_records WHERE id = $1", oid)
        if not offer_row:
            raise HireJudgeError(404, "Offer 记录不存在", "OFFER_NOT_FOUND")
        if offer_row["status"] not in ("approved", "sent"):
            raise HireJudgeError(
                409,
                "该 Offer 尚未通过全部内部审批，请先完成二级审批后再发送正式 Offer 邮件",
                "OFFER_NOT_APPROVED",
            )
        real_name, to_email = await _load_candidate_person_email(conn, offer_row["resume_id"])

    if not to_email:
        raise HireJudgeError(
            422,
            "该候选人简历未提取到有效电子邮箱，无法发送电子 Offer 邮件（请先下载 .docx 原件手动线下发送）",
            "CANDIDATE_NO_EMAIL",
        )

    docx_path = Path(offer_row["docx_file_path"] or "")
    if not docx_path.exists():
        raise HireJudgeError(404, "电子 Offer .docx 文件缺失，请重新审批生成", "OFFER_DOCX_NOT_FOUND")

    att_name = f"{offer_row['offer_number']}.docx"
    subject, body_html, body_text = render_offer_letter_email(
        candidate_name=real_name or offer_row["candidate_code"],
        offer_number=offer_row["offer_number"],
        job_title=offer_row["job_title"],
        expected_onboard_date=str(offer_row["expected_onboard_date"]),
        work_location=offer_row["work_location"],
        company_name=settings.company_name,
    )
    delivery = await send_mail_via_qq(
        to_email=to_email,
        subject=subject,
        body_html=body_html,
        body_text=body_text,
        attachments=[
            MailAttachment(
                filename=att_name,
                content=docx_path.read_bytes(),
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        ],
    )

    async with pool.acquire() as conn:
        async with conn.transaction():
            outbox_id = await conn.fetchval(
                """
                INSERT INTO email_outbox_logs (
                    job_id, resume_id, candidate_code, email_type, recipient_masked,
                    subject, body_html, body_text, attachment_name,
                    delivery_mode, status, error_message, operator_username
                )
                VALUES ($1, $2, $3, 'offer_letter', $4, $5, $6, $7, $8, $9, $10, $11, $12)
                RETURNING id
                """,
                offer_row["job_id"],
                offer_row["resume_id"],
                offer_row["candidate_code"],
                delivery.recipient_masked,
                subject,
                body_html,
                body_text,
                att_name,
                delivery.delivery_mode,
                delivery.status,
                delivery.error_message,
                ctx.authenticated_user or "hr_admin",
            )
            if delivery.status in ("sent", "simulated_sent"):
                await conn.execute("UPDATE offer_records SET status = 'sent' WHERE id = $1", oid)
                await conn.execute(
                    "UPDATE screenings SET pipeline_stage = 'offer_sent' WHERE job_id = $1 AND resume_id = $2",
                    offer_row["job_id"],
                    offer_row["resume_id"],
                )
                await conn.execute(
                    """
                    INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                    VALUES ($1, $2, 'offer_send_email', $3, $4, 'HR 手动发送正式电子 Offer 邮件（附 .docx）', $5::jsonb)
                    """,
                    offer_row["job_id"],
                    offer_row["candidate_code"],
                    ctx.role_mode,
                    ctx.view_epoch,
                    json.dumps(
                        {
                            "offerNumber": offer_row["offer_number"],
                            "deliveryMode": delivery.delivery_mode,
                            "attachmentName": att_name,
                        },
                        ensure_ascii=False,
                    ),
                )

    return OfferSendEmailResponse(
        offer_id=str(oid),
        offer_number=offer_row["offer_number"],
        recipient_masked=delivery.recipient_masked,
        delivery_mode=delivery.delivery_mode,
        status=delivery.status,
        attachment_name=att_name,
        outbox_id=str(outbox_id),
        message=(
            delivery.error_message
            if delivery.status == "failed"
            else (
                "已通过 QQ 邮箱携带 .docx 正式电子 Offer 附件投递成功"
                if delivery.delivery_mode == "smtp_qq"
                else "已通过安全沙盒完成正式 Offer 邮件与 .docx 附件打包并落库发件箱"
            )
        ),
    )
