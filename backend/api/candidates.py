import json
from uuid import UUID
from fastapi import APIRouter, Depends
from core.exceptions import HireJudgeError
from core.security import RequestContext, decrypt_pii, get_request_context, require_hr_admin
from db.pool import get_db_pool
from schemas.hirejudge import (
    CandidateDetail,
    DimensionWeights,
    ModelDisagreement,
    RecommendReason,
    ResumeSection,
    ScoreOverrideRequest,
    UnmaskedPiiPayload,
)

router = APIRouter(prefix="/jobs/{job_id}/candidates", tags=["candidates"])


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


def _parse_uuid(raw: str, name: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {name}", "NOT_FOUND") from exc


@router.get("/{candidate_id}", response_model=CandidateDetail)
async def get_candidate_detail(
    job_id: str,
    candidate_id: str,
    ctx: RequestContext = Depends(get_request_context),
) -> CandidateDetail:
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                   r.sanitized_sections,
                   s.ai_summary, s.matched_skills, s.ai_score, s.override_score,
                   s.tier, s.status_badge, s.has_prompt_injection, s.knockout_failed,
                   s.model_mode, s.dimension_scores, s.recommend_reasons, s.risk_points,
                   s.model_disagreements, s.payload_sanitized_diff
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = $2
            """,
            jid,
            cid,
        )
    if not row:
        raise HireJudgeError(404, "候选人记录不存在", "CANDIDATE_NOT_FOUND")

    dims = _parse_json(row["dimension_scores"], {}) or {}
    reasons_raw = _parse_json(row["recommend_reasons"], []) or []
    sections_raw = _parse_json(row["sanitized_sections"], []) or []
    disagree_raw = _parse_json(row["model_disagreements"], None)

    return CandidateDetail(
        id=str(row["id"]),
        masked_name=row["candidate_code"],
        school_plaintext=row["school_plaintext"],
        education_plaintext=row["education_plaintext"],
        ai_summary=row["ai_summary"],
        matched_skills=[str(x) for x in (_parse_json(row["matched_skills"], []) or [])],
        ai_score=float(row["ai_score"]),
        override_score=float(row["override_score"]) if row["override_score"] is not None else None,
        tier=row["tier"],
        status_badge=row["status_badge"],
        has_prompt_injection=bool(row["has_prompt_injection"]),
        knockout_failed=bool(row["knockout_failed"]),
        model_mode=row["model_mode"],
        dimension_scores=DimensionWeights(
            skill=float(dims.get("skill", 0)),
            project=float(dims.get("project", 0)),
            experience=float(dims.get("experience", 0)),
            education=float(dims.get("education", 0)),
        ),
        recommend_reasons=[RecommendReason.model_validate(item) for item in reasons_raw],
        risk_points=[str(x) for x in (_parse_json(row["risk_points"], []) or [])],
        sanitized_resume_sections=[ResumeSection.model_validate(sec) for sec in sections_raw],
        model_disagreements=(
            [ModelDisagreement.model_validate(m) for m in disagree_raw]
            if isinstance(disagree_raw, list)
            else None
        ),
        # 盲筛视角严禁返回清洗前 Payload Diff
        payload_sanitized_diff=row["payload_sanitized_diff"] if ctx.is_admin else None,
    )


@router.post("/{candidate_id}/unlock-pii", response_model=UnmaskedPiiPayload)
async def unlock_candidate_pii(
    job_id: str,
    candidate_id: str,
    ctx: RequestContext = Depends(require_hr_admin),
) -> UnmaskedPiiPayload:
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            res = await conn.fetchrow(
                "SELECT candidate_code FROM resumes WHERE id = $1 AND job_id = $2",
                cid,
                jid,
            )
            if not res:
                raise HireJudgeError(404, "候选人记录不存在", "CANDIDATE_NOT_FOUND")

            vault_rows = await conn.fetch(
                """
                SELECT entity_type, nonce, ciphertext
                FROM candidate_pii_vault
                WHERE resume_id = $1 AND is_primary_contact = TRUE AND entity_type != 'ID_CARD'
                """,
                cid,
            )
            decrypted: dict[str, str] = {}
            for vr in vault_rows:
                decrypted[vr["entity_type"]] = decrypt_pii(
                    bytes(vr["nonce"]), bytes(vr["ciphertext"])
                )

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason)
                VALUES ($1, $2, 'unlock_pii', $3, $4, 'HR 管理员抽屉内按需解敏查看')
                """,
                jid,
                res["candidate_code"],
                ctx.role_mode,
                ctx.view_epoch,
            )

    return UnmaskedPiiPayload(
        candidate_id=str(cid),
        real_name=decrypted.get("PERSON", "-"),
        phone=decrypted.get("PHONE", "-"),
        email=decrypted.get("EMAIL", "-"),
        wechat=decrypted.get("WECHAT"),
        qq=decrypted.get("QQ"),
        homepage=decrypted.get("URL"),
    )


@router.post("/{candidate_id}/override", response_model=CandidateDetail)
async def submit_score_override(
    job_id: str,
    candidate_id: str,
    body: ScoreOverrideRequest,
    ctx: RequestContext = Depends(require_hr_admin),
) -> CandidateDetail:
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT s.id, s.has_prompt_injection, s.knockout_failed, s.version, r.candidate_code
                FROM screenings s
                JOIN resumes r ON r.id = s.resume_id
                WHERE s.job_id = $1 AND s.resume_id = $2
                """,
                jid,
                cid,
            )
            if not row:
                raise HireJudgeError(404, "候选人评估记录不存在", "CANDIDATE_NOT_FOUND")

            if (row["has_prompt_injection"] or row["knockout_failed"]) and not body.high_risk_acknowledged:
                raise HireJudgeError(
                    422,
                    "该候选人触发了安全注入或硬门槛告警，必须勾选高风险责任确认框方可人工覆写",
                    "HIGH_RISK_ACK_REQUIRED",
                )

            if body.expected_version is not None and body.expected_version != row["version"]:
                raise HireJudgeError(
                    409,
                    "并发修改冲突：该候选人评估记录已被更新，请刷新比对后重试",
                    "VERSION_CONFLICT",
                )

            updated = await conn.execute(
                """
                UPDATE screenings
                SET override_score = $2,
                    tier = $3,
                    override_reason = $4,
                    override_high_risk_ack = $5,
                    override_stale = FALSE,
                    status_badge = 'calibrated',
                    version = version + 1
                WHERE id = $1 AND version = $6
                """,
                row["id"],
                body.score,
                body.tier,
                body.reason.strip(),
                body.high_risk_acknowledged,
                row["version"],
            )
            if updated == "UPDATE 0":
                raise HireJudgeError(409, "并发修改冲突，请重试", "VERSION_CONFLICT")

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, 'score_override', $3, $4, $5, $6::jsonb)
                """,
                jid,
                row["candidate_code"],
                ctx.role_mode,
                ctx.view_epoch,
                body.reason.strip(),
                json.dumps(
                    {
                        "score": body.score,
                        "tier": body.tier,
                        "highRiskAcknowledged": body.high_risk_acknowledged,
                    },
                    ensure_ascii=False,
                ),
            )

    return await get_candidate_detail(job_id, candidate_id, ctx)
