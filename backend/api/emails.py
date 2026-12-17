"""
HR 人工手动批量邮件通知路由（QQ 邮箱 SMTP SSL + 安全沙盒双模式）：
- 所有面向候选人的发信必须由 HR 管理员手动触发，绝不全自动群发；
- 前端只传 candidateIds，后端从 AES-GCM 隐私金库实时解密姓名与邮箱并脱敏落库发件箱；
- 内置幂等防重复发送校验，全部发信动作记入只追加不可篡改审计表 pii_audit_logs。
"""

import json
from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath, Query

from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_EMAILS, build_error_responses
from core.security import RequestContext, decrypt_pii, load_candidates_pii_map, require_hr_admin
from db.pool import get_db_pool
from pipeline.mail_service import (
    MailAttachment,
    mask_email,
    render_interview_invite_email,
    render_interview_pass_email,
    render_rejection_email,
    send_mail_via_qq,
)
from pipeline.meeting_service import build_interview_ics_bytes, parse_tencent_meeting_invite
from schemas.hirejudge import (
    BatchEmailItemResult,
    BatchEmailSendResponse,
    BatchInterviewInviteRequest,
    BatchInterviewPassRequest,
    BatchRejectEmailRequest,
    EmailOutboxItem,
)

router = APIRouter(tags=[TAG_EMAILS])


def _parse_uuid(raw: str, label: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {label}：{raw}", "NOT_FOUND") from exc


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


async def _load_candidate_contacts(conn, cand_uuids: list[UUID]) -> dict[str, dict[str, str]]:
    """从 AES-GCM 金库仅提取主联系人姓名与邮箱（绝不触碰 ID_CARD）。"""
    vault_rows = await conn.fetch(
        """
        SELECT resume_id, entity_type, nonce, ciphertext
        FROM candidate_pii_vault
        WHERE resume_id = ANY($1::uuid[])
          AND is_primary_contact = TRUE
          AND entity_type IN ('PERSON', 'EMAIL')
        """,
        cand_uuids,
    )
    contacts: dict[str, dict[str, str]] = {}
    for vr in vault_rows:
        rid = str(vr["resume_id"])
        contacts.setdefault(rid, {})[vr["entity_type"]] = decrypt_pii(
            bytes(vr["nonce"]), bytes(vr["ciphertext"])
        )
    return contacts


@router.post(
    "/jobs/{job_id}/emails/interview-invite",
    summary="人工手动批量发送腾讯会议约面邮件",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**（绝不全自动发送，须由 HR 勾选候选人并在弹窗二次确认后调用）。\n\n"
        "### 核心能力\n"
        "- **腾讯会议个人版智能解析**：支持直接粘贴腾讯会议个人版客户端复制出的整段邀请文案，自动提取 9/10 位会议号、入会链接与密码；\n"
        "- **自动附带 `.ics` 会议日历文件**：候选人在 QQ 邮箱收到后可一键加入系统日程并设置 15 分钟会前提醒；\n"
        "- **金库内安全发信与幂等保护**：后端实时解密收件邮箱并脱敏落库，已发过约面邮件的候选人默认跳过（传 `forceResend=true` 可重发），发送后自动推进阶段至 `interview_invited` 并记入 `pii_audit_logs`。"
    ),
    response_model=BatchEmailSendResponse,
    response_description="批量约面邮件发送汇总与逐条回执",
    responses=build_error_responses(401, 403, 404, 422, 503),
)
async def send_batch_interview_invite(
    job_id: str = ApiPath(..., description="目标招聘岗位 UUID"),
    body: BatchInterviewInviteRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> BatchEmailSendResponse:
    """人工手动批量发送带腾讯会议信息与 .ics 日历附件的约面邮件。"""
    jid = _parse_uuid(job_id, "jobId")
    cand_uuids = [_parse_uuid(cid, "candidateId") for cid in body.candidate_ids]
    settings = get_settings()
    meeting = parse_tencent_meeting_invite(
        scheduled_at=body.scheduled_at,
        duration_minutes=body.duration_minutes,
        interviewer_name=body.interviewer_name,
        raw_invite_text=body.raw_invite_text,
        meeting_link=body.meeting_link,
        meeting_code=body.meeting_code,
        meeting_password=body.meeting_password,
    )
    if not meeting.meeting_code and not meeting.join_url:
        raise HireJudgeError(
            422,
            "请粘贴腾讯会议个人版邀请文案，或至少填写腾讯会议号 / 入会链接",
            "MEETING_INFO_REQUIRED",
        )

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT id, title FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        cand_rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, s.id AS screening_id
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = ANY($2::uuid[])
            ORDER BY r.candidate_code ASC
            """,
            jid,
            cand_uuids,
        )
        if not cand_rows:
            raise HireJudgeError(422, "未找到有效的目标候选人记录", "EMPTY_SELECTION")
        contacts = await _load_candidate_contacts(conn, cand_uuids)
        dup_rows = await conn.fetch(
            """
            SELECT DISTINCT resume_id
            FROM email_outbox_logs
            WHERE resume_id = ANY($1::uuid[])
              AND email_type = 'interview_invite'
              AND status IN ('sent', 'simulated_sent')
            """,
            cand_uuids,
        )
        already_sent = {str(r["resume_id"]) for r in dup_rows}

    results: list[BatchEmailItemResult] = []
    sent_count = skipped_count = failed_count = 0
    delivery_mode: str = "smtp_qq" if settings.qq_mail_ready else "simulated"

    for row in cand_rows:
        rid_str = str(row["id"])
        code = row["candidate_code"]
        pii = contacts.get(rid_str, {})
        to_email = pii.get("EMAIL", "").strip()
        real_name = pii.get("PERSON", code)

        if not body.force_resend and rid_str in already_sent:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked=mask_email(to_email) if to_email else "-",
                    status="skipped_duplicate",
                    message="该候选人已发送过约面邮件（幂等防重跳过，如需改期请勾选重新发送）",
                )
            )
            continue

        if not to_email:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked="-",
                    status="skipped_no_email",
                    message="简历中未提取到有效电子邮箱，已自动跳过",
                )
            )
            continue

        subject, body_html, body_text = render_interview_invite_email(
            candidate_name=real_name,
            job_title=job_row["title"],
            meeting=meeting,
            custom_note=body.custom_note,
            company_name=settings.company_name,
        )
        ics_bytes = build_interview_ics_bytes(
            summary=f"【面试】{job_row['title']}（{code}）",
            meeting=meeting,
            company_name=settings.company_name,
            candidate_display_name=real_name,
        )
        att_name = f"interview_{code}.ics"
        delivery = await send_mail_via_qq(
            to_email=to_email,
            subject=subject,
            body_html=body_html,
            body_text=body_text,
            attachments=[MailAttachment(filename=att_name, content=ics_bytes, maintype="text", subtype="calendar")],
        )
        delivery_mode = delivery.delivery_mode

        async with pool.acquire() as conn:
            async with conn.transaction():
                outbox_id = await conn.fetchval(
                    """
                    INSERT INTO email_outbox_logs (
                        job_id, resume_id, candidate_code, email_type, recipient_masked,
                        subject, body_html, body_text, meeting_info, attachment_name,
                        delivery_mode, status, error_message, operator_username
                    )
                    VALUES ($1, $2, $3, 'interview_invite', $4, $5, $6, $7, $8::jsonb, $9, $10, $11, $12, $13)
                    RETURNING id
                    """,
                    jid,
                    row["id"],
                    code,
                    delivery.recipient_masked,
                    subject,
                    body_html,
                    body_text,
                    json.dumps(meeting.to_dict(), ensure_ascii=False),
                    att_name,
                    delivery.delivery_mode,
                    delivery.status,
                    delivery.error_message,
                    ctx.authenticated_user or "hr_admin",
                )
                if delivery.status in ("sent", "simulated_sent"):
                    await conn.execute(
                        """
                        UPDATE screenings
                        SET pipeline_stage = 'interview_invited',
                            interview_schedule = $2::jsonb
                        WHERE id = $1
                        """,
                        row["screening_id"],
                        json.dumps(meeting.to_dict(), ensure_ascii=False),
                    )
                    await conn.execute(
                        """
                        INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                        VALUES ($1, $2, 'send_interview_invite', $3, $4, 'HR 手动批量发送腾讯会议约面邮件', $5::jsonb)
                        """,
                        jid,
                        code,
                        ctx.role_mode,
                        ctx.view_epoch,
                        json.dumps(
                            {
                                "deliveryMode": delivery.delivery_mode,
                                "scheduledAt": meeting.scheduled_at,
                                "meetingCode": meeting.meeting_code,
                            },
                            ensure_ascii=False,
                        ),
                    )

        if delivery.status == "failed":
            failed_count += 1
        else:
            sent_count += 1

        results.append(
            BatchEmailItemResult(
                candidate_id=rid_str,
                candidate_code=code,
                real_name=pii.get("PERSON"),
                recipient_masked=delivery.recipient_masked,
                status=delivery.status,
                outbox_id=str(outbox_id),
                message=(
                    delivery.error_message
                    if delivery.status == "failed"
                    else (
                        "已通过 QQ 邮箱真实发送约面邀请与 .ics 日历"
                        if delivery.delivery_mode == "smtp_qq"
                        else "已通过沙盒预演生成约面邮件与 .ics 日历并落库发件箱"
                    )
                ),
            )
        )

    return BatchEmailSendResponse(
        delivery_mode="smtp_qq" if delivery_mode == "smtp_qq" else "simulated",
        total_requested=len(cand_rows),
        sent_count=sent_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        results=results,
    )


@router.post(
    "/jobs/{job_id}/emails/reject",
    summary="人工手动批量发送婉拒摘要邮件并沉淀人才库",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "用于初筛淘汰或面试淘汰后由 HR **人工手动勾选触发**的礼貌婉拒通知：\n"
        "- 支持区分 `stage=screening`（初筛婉拒）与 `stage=interview`（面试婉拒）；\n"
        "- 默认自动将候选人沉淀至 **企业人才库 (`talent_pool_entries`)**，防止淘汰简历沉底吃灰，后续可通过 `pgvector` 向量一键跨岗复捞；\n"
        "- 内置幂等防重发与只追加审计日志留痕。"
    ),
    response_model=BatchEmailSendResponse,
    response_description="批量婉拒邮件发送汇总与人才库沉淀结果",
    responses=build_error_responses(401, 403, 404, 422, 503),
)
async def send_batch_rejection_email(
    job_id: str = ApiPath(..., description="目标招聘岗位 UUID"),
    body: BatchRejectEmailRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> BatchEmailSendResponse:
    """人工手动批量发送初筛或面试婉拒摘要邮件，并自动沉淀候选人至企业人才库。"""
    jid = _parse_uuid(job_id, "jobId")
    cand_uuids = [_parse_uuid(cid, "candidateId") for cid in body.candidate_ids]
    email_type = "screening_reject" if body.stage == "screening" else "interview_reject"
    settings = get_settings()

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT id, title FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        cand_rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext,
                   s.id AS screening_id, s.ai_summary, s.matched_skills, s.effective_score, s.risk_points
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = ANY($2::uuid[])
            ORDER BY r.candidate_code ASC
            """,
            jid,
            cand_uuids,
        )
        if not cand_rows:
            raise HireJudgeError(422, "未找到有效的目标候选人记录", "EMPTY_SELECTION")
        contacts = await _load_candidate_contacts(conn, cand_uuids)
        dup_rows = await conn.fetch(
            """
            SELECT DISTINCT resume_id
            FROM email_outbox_logs
            WHERE resume_id = ANY($1::uuid[])
              AND email_type = $2
              AND status IN ('sent', 'simulated_sent')
            """,
            cand_uuids,
            email_type,
        )
        already_sent = {str(r["resume_id"]) for r in dup_rows}

    results: list[BatchEmailItemResult] = []
    sent_count = skipped_count = failed_count = 0
    delivery_mode: str = "smtp_qq" if settings.qq_mail_ready else "simulated"

    for row in cand_rows:
        rid_str = str(row["id"])
        code = row["candidate_code"]
        pii = contacts.get(rid_str, {})
        to_email = pii.get("EMAIL", "").strip()
        real_name = pii.get("PERSON", code)

        if not body.force_resend and rid_str in already_sent:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked=mask_email(to_email) if to_email else "-",
                    status="skipped_duplicate",
                    message="该候选人已发送过婉拒通知（幂等防重跳过）",
                )
            )
            continue

        if not to_email:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked="-",
                    status="skipped_no_email",
                    message="简历中未提取到有效电子邮箱，已自动跳过",
                )
            )
            continue

        # 构造礼貌客观的婉拒摘要（严禁把内部越狱/隐私词直接暴露给候选人）
        summary_note = body.summary_note.strip() or (
            f"本次「{job_row['title']}」岗位优先匹配当前团队急需的特定细分经验方向，您的综合专业背景我们已珍视留档。"
        )
        subject, body_html, body_text = render_rejection_email(
            candidate_name=real_name,
            job_title=job_row["title"],
            stage=body.stage,
            summary_note=summary_note,
            keep_in_talent_pool=body.keep_in_talent_pool,
            company_name=settings.company_name,
        )
        delivery = await send_mail_via_qq(
            to_email=to_email,
            subject=subject,
            body_html=body_html,
            body_text=body_text,
        )
        delivery_mode = delivery.delivery_mode

        async with pool.acquire() as conn:
            async with conn.transaction():
                outbox_id = await conn.fetchval(
                    """
                    INSERT INTO email_outbox_logs (
                        job_id, resume_id, candidate_code, email_type, recipient_masked,
                        subject, body_html, body_text, delivery_mode, status, error_message, operator_username
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                    RETURNING id
                    """,
                    jid,
                    row["id"],
                    code,
                    email_type,
                    delivery.recipient_masked,
                    subject,
                    body_html,
                    body_text,
                    delivery.delivery_mode,
                    delivery.status,
                    delivery.error_message,
                    ctx.authenticated_user or "hr_admin",
                )
                if delivery.status in ("sent", "simulated_sent"):
                    await conn.execute(
                        "UPDATE screenings SET pipeline_stage = 'interview_rejected' WHERE id = $1",
                        row["screening_id"],
                    )
                    if body.keep_in_talent_pool:
                        tags = [t.strip() for t in body.talent_tags if t.strip()] or (
                            ["初筛婉拒沉淀", "跨岗潜质"] if body.stage == "screening" else ["面试婉拒沉淀", "高潜复捞"]
                        )
                        await conn.execute(
                            """
                            INSERT INTO talent_pool_entries (
                                resume_id, source_job_id, candidate_code, school_plaintext,
                                matched_skills, ai_summary, last_score, eliminated_stage,
                                elimination_reason, tags, status
                            )
                            VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9, $10::jsonb, 'active')
                            ON CONFLICT (resume_id) DO UPDATE SET
                                eliminated_stage = EXCLUDED.eliminated_stage,
                                elimination_reason = EXCLUDED.elimination_reason,
                                tags = EXCLUDED.tags,
                                status = 'active'
                            """,
                            row["id"],
                            jid,
                            code,
                            row["school_plaintext"],
                            json.dumps(_parse_json(row["matched_skills"], []) or [], ensure_ascii=False),
                            row["ai_summary"],
                            float(row["effective_score"]),
                            body.stage,
                            summary_note,
                            json.dumps(tags, ensure_ascii=False),
                        )
                    await conn.execute(
                        """
                        INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                        VALUES ($1, $2, 'send_rejection_email', $3, $4, 'HR 手动批量发送婉拒摘要邮件', $5::jsonb)
                        """,
                        jid,
                        code,
                        ctx.role_mode,
                        ctx.view_epoch,
                        json.dumps(
                            {"stage": body.stage, "keepInTalentPool": body.keep_in_talent_pool},
                            ensure_ascii=False,
                        ),
                    )

        if delivery.status == "failed":
            failed_count += 1
        else:
            sent_count += 1

        results.append(
            BatchEmailItemResult(
                candidate_id=rid_str,
                candidate_code=code,
                real_name=pii.get("PERSON"),
                recipient_masked=delivery.recipient_masked,
                status=delivery.status,
                outbox_id=str(outbox_id),
                message=(
                    delivery.error_message
                    if delivery.status == "failed"
                    else (
                        "已发送婉拒摘要邮件并自动沉淀至企业人才库"
                        if body.keep_in_talent_pool
                        else "已发送婉拒摘要邮件"
                    )
                ),
            )
        )

    return BatchEmailSendResponse(
        delivery_mode="smtp_qq" if delivery_mode == "smtp_qq" else "simulated",
        total_requested=len(cand_rows),
        sent_count=sent_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        results=results,
    )


@router.post(
    "/jobs/{job_id}/emails/interview-pass",
    summary="人工手动批量发送面试通过通知邮件",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "面试评估通过后，由 HR 人工触发向候选人发送「面试通过结果通知」，推进候选人阶段至 `interview_passed` 以便进入后续定薪审批与电子 Offer 流程。"
    ),
    response_model=BatchEmailSendResponse,
    response_description="面试通过邮件批量发送回执",
    responses=build_error_responses(401, 403, 404, 422, 503),
)
async def send_batch_interview_pass(
    job_id: str = ApiPath(..., description="目标招聘岗位 UUID"),
    body: BatchInterviewPassRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> BatchEmailSendResponse:
    """人工手动批量发送面试通过结果邮件。"""
    jid = _parse_uuid(job_id, "jobId")
    cand_uuids = [_parse_uuid(cid, "candidateId") for cid in body.candidate_ids]
    settings = get_settings()

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT id, title FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        cand_rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, s.id AS screening_id
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = ANY($2::uuid[])
            ORDER BY r.candidate_code ASC
            """,
            jid,
            cand_uuids,
        )
        if not cand_rows:
            raise HireJudgeError(422, "未找到有效的目标候选人记录", "EMPTY_SELECTION")
        contacts = await _load_candidate_contacts(conn, cand_uuids)
        dup_rows = await conn.fetch(
            """
            SELECT DISTINCT resume_id
            FROM email_outbox_logs
            WHERE resume_id = ANY($1::uuid[])
              AND email_type = 'interview_pass'
              AND status IN ('sent', 'simulated_sent')
            """,
            cand_uuids,
        )
        already_sent = {str(r["resume_id"]) for r in dup_rows}

    results: list[BatchEmailItemResult] = []
    sent_count = skipped_count = failed_count = 0
    delivery_mode: str = "smtp_qq" if settings.qq_mail_ready else "simulated"

    for row in cand_rows:
        rid_str = str(row["id"])
        code = row["candidate_code"]
        pii = contacts.get(rid_str, {})
        to_email = pii.get("EMAIL", "").strip()
        real_name = pii.get("PERSON", code)

        if not body.force_resend and rid_str in already_sent:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked=mask_email(to_email) if to_email else "-",
                    status="skipped_duplicate",
                    message="该候选人已发送过面试通过通知（幂等防重跳过）",
                )
            )
            continue

        if not to_email:
            skipped_count += 1
            results.append(
                BatchEmailItemResult(
                    candidate_id=rid_str,
                    candidate_code=code,
                    real_name=pii.get("PERSON"),
                    recipient_masked="-",
                    status="skipped_no_email",
                    message="简历中未提取到有效电子邮箱，已自动跳过",
                )
            )
            continue

        subject, body_html, body_text = render_interview_pass_email(
            candidate_name=real_name,
            job_title=job_row["title"],
            feedback_note=body.feedback_note,
            company_name=settings.company_name,
        )
        delivery = await send_mail_via_qq(
            to_email=to_email,
            subject=subject,
            body_html=body_html,
            body_text=body_text,
        )
        delivery_mode = delivery.delivery_mode

        async with pool.acquire() as conn:
            async with conn.transaction():
                outbox_id = await conn.fetchval(
                    """
                    INSERT INTO email_outbox_logs (
                        job_id, resume_id, candidate_code, email_type, recipient_masked,
                        subject, body_html, body_text, delivery_mode, status, error_message, operator_username
                    )
                    VALUES ($1, $2, $3, 'interview_pass', $4, $5, $6, $7, $8, $9, $10, $11)
                    RETURNING id
                    """,
                    jid,
                    row["id"],
                    code,
                    delivery.recipient_masked,
                    subject,
                    body_html,
                    body_text,
                    delivery.delivery_mode,
                    delivery.status,
                    delivery.error_message,
                    ctx.authenticated_user or "hr_admin",
                )
                if delivery.status in ("sent", "simulated_sent"):
                    await conn.execute(
                        "UPDATE screenings SET pipeline_stage = 'interview_passed' WHERE id = $1",
                        row["screening_id"],
                    )
                    await conn.execute(
                        """
                        INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                        VALUES ($1, $2, 'send_interview_result', $3, $4, 'HR 手动发送面试通过结果邮件', $5::jsonb)
                        """,
                        jid,
                        code,
                        ctx.role_mode,
                        ctx.view_epoch,
                        json.dumps({"result": "pass", "deliveryMode": delivery.delivery_mode}, ensure_ascii=False),
                    )

        if delivery.status == "failed":
            failed_count += 1
        else:
            sent_count += 1

        results.append(
            BatchEmailItemResult(
                candidate_id=rid_str,
                candidate_code=code,
                real_name=pii.get("PERSON"),
                recipient_masked=delivery.recipient_masked,
                status=delivery.status,
                outbox_id=str(outbox_id),
                message=delivery.error_message or "已发送面试通过通知，可继续发起录用定薪审批",
            )
        )

    return BatchEmailSendResponse(
        delivery_mode="smtp_qq" if delivery_mode == "smtp_qq" else "simulated",
        total_requested=len(cand_rows),
        sent_count=sent_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        results=results,
    )


@router.get(
    "/emails/outbox",
    summary="查询 QQ 邮箱发件记录与渲染正文预览",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "分页查询全部人工触发的约面邀请、初筛/面试婉拒、面试通过、审批催办及正式 Offer 邮件发件记录，支持在线预览渲染后的 HTML 邮件正文与附件信息（收件邮箱全程脱敏展示）。"
    ),
    response_model=list[EmailOutboxItem],
    response_description="按发送时间倒序排列的脱敏发件记录列表",
    responses=build_error_responses(401, 403, 404, 503),
)
async def list_email_outbox(
    job_id: str | None = Query(default=None, alias="jobId", description="可选，按岗位 UUID 过滤"),
    limit: int = Query(default=50, ge=1, le=200, description="返回最大条数（1~200）"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[EmailOutboxItem]:
    """查询脱敏后的邮件发件箱记录与渲染正文。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if job_id:
            jid = _parse_uuid(job_id, "jobId")
            rows = await conn.fetch(
                """
                SELECT id::text, job_id::text, resume_id::text, candidate_code, email_type,
                       recipient_masked, subject, body_html, meeting_info, attachment_name,
                       delivery_mode, status, error_message, operator_username, created_at::text
                FROM email_outbox_logs
                WHERE job_id = $1
                ORDER BY created_at DESC
                LIMIT $2
                """,
                jid,
                limit,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT id::text, job_id::text, resume_id::text, candidate_code, email_type,
                       recipient_masked, subject, body_html, meeting_info, attachment_name,
                       delivery_mode, status, error_message, operator_username, created_at::text
                FROM email_outbox_logs
                ORDER BY created_at DESC
                LIMIT $1
                """,
                limit,
            )
        pii_map = await load_candidates_pii_map(conn, [r["resume_id"] for r in rows if r["resume_id"]])

    return [
        EmailOutboxItem(
            id=r["id"],
            job_id=r["job_id"],
            resume_id=r["resume_id"],
            candidate_code=r["candidate_code"],
            real_name=pii_map.get(r["resume_id"], {}).get("PERSON") if r["resume_id"] else None,
            email_type=r["email_type"],
            recipient_masked=r["recipient_masked"],
            subject=r["subject"],
            body_html=r["body_html"],
            meeting_info=_parse_json(r["meeting_info"], None) if r["meeting_info"] else None,
            attachment_name=r["attachment_name"],
            delivery_mode=r["delivery_mode"],
            status=r["status"],
            error_message=r["error_message"],
            operator_username=r["operator_username"],
            created_at=r["created_at"],
        )
        for r in rows
    ]
