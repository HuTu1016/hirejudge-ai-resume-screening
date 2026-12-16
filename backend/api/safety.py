from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath, Query

from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_SAFETY, build_error_responses
from core.security import RequestContext, require_authenticated_user, require_hr_admin, require_sys_admin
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

router = APIRouter(prefix="/safety-rules", tags=[TAG_SAFETY])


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


@router.post(
    "/preview",
    summary="隐私脱敏与风险红线沙盒预览",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "在不落库的情况下，对输入的示例简历文本即时演练 **6+1 隐私脱敏**、自定义屏蔽词替换与风险红线词命中检测：\n"
        "- 自动脱敏姓名、手机号、邮箱、身份证号、微信号、QQ号、个人主页及显式性别/年龄/婚育词；\n"
        "- **100% 明文保留**高校名称、专业与学历；\n"
        "- **白名单防误杀护栏**：若 `redlineWords` 或 `customMaskWords` 中包含受保护的高校名（如「中山大学」）或通用技术栈词（如「Go」「Python」），直接拒绝并返回 `HTTP 422 WHITELIST_CONFLICT`。"
    ),
    response_model=SafetyPreviewResult,
    response_description="脱敏替换后的文本、命中的风险红线词与总脱敏次数",
    responses=build_error_responses(
        401,
        403,
        422,
        overrides={
            422: (
                "词条命中受保护高校或通用技术栈白名单",
                "词条「Go」属于受保护的高校名称或通用技术栈白名单，禁止设为屏蔽词/红线词",
                "WHITELIST_CONFLICT",
            )
        },
    ),
)
async def preview_safety_rules(
    body: SafetyPreviewRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> SafetyPreviewResult:
    """在沙盒中实时预览隐私脱敏与风险红线规则效果。"""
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


@router.get(
    "",
    summary="查询全局安全规则列表",
    description=(
        "查询数据库中已配置的所有自定义 **隐私屏蔽词 (`privacy_mask`)** 与 **风险红线词 (`risk_redline`)** 规则，按规则轨道升序、创建时间倒序排列。\n\n"
        "所有启用状态的规则将在简历批处理入库阶段自动生效。"
    ),
    response_model=list[SafetyRuleItem],
    response_description="全局双轨安全规则列表",
    responses=build_error_responses(503),
)
async def list_safety_rules(
    _ctx: RequestContext = Depends(require_authenticated_user),
) -> list[SafetyRuleItem]:
    """查询全局隐私屏蔽词与风险红线词列表。"""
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


@router.post(
    "",
    summary="新增隐私屏蔽词或风险红线规则",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "向 `privacy_mask_rules` 新增一条全局生效的自定义屏蔽词或风险红线词：\n"
        "- 自动校验词条非空，并阻断高校与通用技术栈白名单冲突（`HTTP 422 WHITELIST_CONFLICT`）；\n"
        "- 同一规则轨道下忽略大小写去重，重复添加返回 `HTTP 409 DUPLICATE_SAFETY_RULE`。"
    ),
    response_model=SafetyRuleItem,
    status_code=201,
    response_description="创建成功并返回落库的安全规则对象",
    responses=build_error_responses(
        401,
        403,
        409,
        422,
        503,
        overrides={
            409: ("同一轨道下已存在重复词条", "该轨道下已存在相同词条「竞业限制未解除」", "DUPLICATE_SAFETY_RULE"),
            422: ("词条为空或与高校/技术栈白名单冲突", "词条「Python」属于受保护的高校名称或通用技术栈白名单，禁止设为屏蔽词/红线词", "WHITELIST_CONFLICT"),
        },
    ),
)
async def create_safety_rule(
    body: CreateSafetyRuleRequest,
    _ctx: RequestContext = Depends(require_sys_admin),
) -> SafetyRuleItem:
    """新增自定义隐私屏蔽词或风险红线规则。"""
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


@router.delete(
    "/{rule_id}",
    summary="删除指定安全规则",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "按规则 UUID 删除 `privacy_mask_rules` 中的对应条目，成功返回 `HTTP 204 No Content`。"
    ),
    status_code=204,
    response_description="删除成功（无响应体）",
    responses=build_error_responses(401, 403, 404, 503),
)
async def delete_safety_rule(
    rule_id: str = ApiPath(
        ...,
        description="待删除的安全规则 UUID",
        examples=["22334455-6677-4889-9aab-ccddeeff0011"],
    ),
    _ctx: RequestContext = Depends(require_sys_admin),
) -> None:
    """按 UUID 删除指定自定义安全规则。"""
    try:
        rid = UUID(rule_id)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的规则 ID：{rule_id}", "NOT_FOUND") from exc

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM privacy_mask_rules WHERE id = $1", rid)


@router.get(
    "/audit-logs",
    summary="查询不可篡改的 PII 与敏感操作审计日志",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "分页查询受 PostgreSQL `BEFORE UPDATE / DELETE` 触发器保护的只追加不可篡改审计日志表（`pii_audit_logs`），"
        "完整覆盖实名解敏（`unlock_pii`）、人工改分（`score_override`）、重算清空校准分（`score_override_reset`）、"
        "解敏 Excel 导出（`export_unmasked_excel`）与隔离区强制重筛（`force_rescreen`）。"
    ),
    response_model=list[PiiAuditLogItem],
    response_description="按时间倒序排列的只追加审计日志列表",
    responses=build_error_responses(401, 403, 404, 503),
)
async def list_pii_audit_logs(
    job_id: str | None = Query(
        default=None,
        alias="jobId",
        description="可选，按指定岗位 UUID 过滤审计记录；为空则返回全局最近审计日志",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    limit: int = Query(
        default=30,
        ge=1,
        le=200,
        description="返回的最大日志条数（默认 30，范围 1~200）",
        examples=[30],
    ),
    _ctx: RequestContext = Depends(require_sys_admin),
) -> list[PiiAuditLogItem]:
    """查询不可篡改的敏感操作与解敏审计日志（仅系统管理员）。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if job_id:
            try:
                jid = UUID(job_id)
            except ValueError as exc:
                raise HireJudgeError(404, f"无效的 jobId：{job_id}", "NOT_FOUND") from exc
            rows = await conn.fetch(
                """
                SELECT id, job_id::text AS job_id, candidate_code, action, role_mode,
                       operator_name, view_epoch, reason, created_at::text AS created_at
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
                SELECT id, job_id::text AS job_id, candidate_code, action, role_mode,
                       operator_name, view_epoch, reason, created_at::text AS created_at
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
            operator_name=r["operator_name"],
            view_epoch=int(r["view_epoch"]),
            reason=r["reason"] or "",
            created_at=r["created_at"],
        )
        for r in rows
    ]
