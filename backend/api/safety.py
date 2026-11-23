from uuid import UUID
from fastapi import APIRouter, Depends, Query

from core.exceptions import HireJudgeError
from core.security import RequestContext, require_hr_admin
from db.pool import get_db_pool
from pipeline.pii_vault import (
    PROTECTED_TECH_WHITELIST,
    PROTECTED_UNIVERSITY_WHITELIST,
    desensitize_resume_text,
)
from schemas.hirejudge import (
    CreateSafetyRuleRequest,
    PiiAuditLogItem,
    SafetyPreviewRequest,
    SafetyPreviewResult,
    SafetyRuleItem,
)

router = APIRouter(prefix="/safety-rules", tags=["safety"])


def _check_whitelist(words: list[str]) -> None:
    for word in words:
        w = word.strip()
        if not w:
            continue
        if w.lower() in PROTECTED_TECH_WHITELIST or w in PROTECTED_UNIVERSITY_WHITELIST:
            raise HireJudgeError(
                status_code=422,
                detail=f"词条「{w}」属于受保护的高校名称或通用技术栈白名单，禁止设为屏蔽词/红线词",
                code="WHITELIST_CONFLICT",
            )


@router.post("/preview", response_model=SafetyPreviewResult)
async def preview_safety_rules(
    body: SafetyPreviewRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> SafetyPreviewResult:
    _check_whitelist(body.redline_words)
    _check_whitelist(body.custom_mask_words)

    res = desensitize_resume_text(
        raw_text=body.sample_text,
        custom_mask_words=body.custom_mask_words,
        redline_words=body.redline_words,
    )
    return SafetyPreviewResult(
        annotated_text=res.sanitized_text,
        matched_redlines=res.risk_redline_hits,
        masked_tokens_count=res.masked_tokens_count,
    )


@router.get("", response_model=list[SafetyRuleItem])
async def list_safety_rules() -> list[SafetyRuleItem]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, rule_track, keyword, enabled, note, created_at::text AS created_at
            FROM privacy_mask_rules
            ORDER BY rule_track ASC, created_at DESC
            """
        )
    return [
        SafetyRuleItem(
            id=r["id"],
            rule_track=r["rule_track"],
            keyword=r["keyword"],
            enabled=bool(r["enabled"]),
            note=r["note"] or "",
            created_at=r["created_at"],
        )
        for r in rows
    ]


@router.post("", response_model=SafetyRuleItem, status_code=201)
async def create_safety_rule(
    body: CreateSafetyRuleRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> SafetyRuleItem:
    kw = body.keyword.strip()
    if not kw:
        raise HireJudgeError(status_code=422, detail="词条不得为空", code="EMPTY_KEYWORD")
    _check_whitelist([kw])

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            """
            SELECT id::text AS id FROM privacy_mask_rules
            WHERE rule_track = $1 AND LOWER(keyword) = LOWER($2)
            """,
            body.rule_track,
            kw,
        )
        if existing:
            raise HireJudgeError(
                status_code=409,
                detail=f"该轨道下已存在相同词条「{kw}」",
                code="DUPLICATE_SAFETY_RULE",
            )

        row = await conn.fetchrow(
            """
            INSERT INTO privacy_mask_rules (rule_track, keyword, enabled, note)
            VALUES ($1, $2, TRUE, $3)
            RETURNING id::text AS id, rule_track, keyword, enabled, note, created_at::text AS created_at
            """,
            body.rule_track,
            kw,
            body.note.strip(),
        )

    return SafetyRuleItem(
        id=row["id"],
        rule_track=row["rule_track"],
        keyword=row["keyword"],
        enabled=bool(row["enabled"]),
        note=row["note"] or "",
        created_at=row["created_at"],
    )


@router.delete("/{rule_id}", status_code=204)
async def delete_safety_rule(
    rule_id: str,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> None:
    try:
        rid = UUID(rule_id)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的规则 ID：{rule_id}", "NOT_FOUND") from exc

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM privacy_mask_rules WHERE id = $1", rid)


@router.get("/audit-logs", response_model=list[PiiAuditLogItem])
async def list_pii_audit_logs(
    job_id: str | None = Query(default=None, alias="jobId"),
    limit: int = Query(default=30, ge=1, le=200),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[PiiAuditLogItem]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if job_id:
            try:
                jid = UUID(job_id)
            except ValueError as exc:
                raise HireJudgeError(404, f"无效的 jobId：{job_id}", "NOT_FOUND") from exc
            rows = await conn.fetch(
                """
                SELECT id, job_id::text AS job_id, candidate_code, action, role_mode, view_epoch, reason, created_at::text AS created_at
                FROM pii_audit_logs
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
                SELECT id, job_id::text AS job_id, candidate_code, action, role_mode, view_epoch, reason, created_at::text AS created_at
                FROM pii_audit_logs
                ORDER BY created_at DESC
                LIMIT $1
                """,
                limit,
            )

    return [
        PiiAuditLogItem(
            id=int(r["id"]),
            job_id=r["job_id"],
            candidate_code=r["candidate_code"],
            action=r["action"],
            role_mode=r["role_mode"],
            view_epoch=int(r["view_epoch"]),
            reason=r["reason"] or "",
            created_at=r["created_at"],
        )
        for r in rows
    ]
