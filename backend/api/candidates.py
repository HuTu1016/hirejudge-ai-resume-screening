import json
from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_CANDIDATES, build_error_responses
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

router = APIRouter(prefix="/jobs/{job_id}/candidates", tags=[TAG_CANDIDATES])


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


@router.get(
    "/{candidate_id}",
    summary="获取候选人评估详情与证据链",
    description=(
        "支持 **面试官盲筛视角** 与 **HR 管理员视角** 调用，返回候选人完整四维评分明细、经过代码级子串核验的推荐理由与原文高亮锚点、"
        "脱敏结构化简历正文分节、风险警示及三模型仲裁分歧明细。\n\n"
        "### 双视角数据差异\n"
        "- **盲筛视角**：`payloadSanitizedDiff` 强制置为 `null`，且全程不包含真实姓名/手机号/邮箱；\n"
        "- **HR 管理员视角**（有效 JWT + `X-Role-Mode: hr_admin` + `X-Admin-Scope: true`）：返回 `payloadSanitizedDiff` 脱敏前后对比摘要。"
    ),
    response_model=CandidateDetail,
    response_description="候选人四维评估详情、原文引用链与脱敏简历正文",
    responses=build_error_responses(
        404,
        503,
        overrides={404: ("岗位或候选人记录不存在", "候选人记录不存在", "CANDIDATE_NOT_FOUND")},
    ),
)
async def get_candidate_detail(
    job_id: str = ApiPath(
        ...,
        description="所属招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    candidate_id: str = ApiPath(
        ...,
        description="候选人简历记录 UUID",
        examples=["a1b2c3d4-5678-4012-9abc-def012345678"],
    ),
    ctx: RequestContext = Depends(get_request_context),
) -> CandidateDetail:
    """查询候选人四维评分、原文证据引用与脱敏简历结构。"""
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


@router.post(
    "/{candidate_id}/unlock-pii",
    summary="按需解密查看候选人实名与联系方式",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**（`Authorization: Bearer <JWT>` + `X-Role-Mode: hr_admin` + `X-Admin-Scope: true`）。\n\n"
        "### 安全与合规约束\n"
        "- 从 `candidate_pii_vault` 读取密文并使用 12 字节随机 Nonce 执行 **AES-GCM** 实时解密，仅返回姓名、手机、邮箱、微信、QQ、个人主页；\n"
        "- **身份证号 (`ID_CARD`) 永久禁止解密返回**；\n"
        "- 每次调用均在同一数据库事务内强制写入不可篡改审计表 `pii_audit_logs`（`action = 'unlock_pii'`），记录操作角色与视角代次 `viewEpoch`。"
    ),
    response_model=UnmaskedPiiPayload,
    response_description="解密后的候选人实名与联系方式（不含身份证号）",
    responses=build_error_responses(
        401,
        403,
        404,
        503,
        overrides={404: ("候选人记录不存在", "候选人记录不存在", "CANDIDATE_NOT_FOUND")},
    ),
)
async def unlock_candidate_pii(
    job_id: str = ApiPath(
        ...,
        description="所属招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    candidate_id: str = ApiPath(
        ...,
        description="待解敏查看的候选人 UUID",
        examples=["a1b2c3d4-5678-4012-9abc-def012345678"],
    ),
    ctx: RequestContext = Depends(require_hr_admin),
) -> UnmaskedPiiPayload:
    """从 AES-GCM 隐私金库按需解密候选人实名与联系方式并落库审计。"""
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


@router.post(
    "/{candidate_id}/override",
    summary="提交人工改分与档位校准",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "允许 HR 管理员对 AI 评估结果进行人工校准覆盖，系统将原 AI 分与人工校准分分开持久化，并在列表与漏斗统计中优先以人工校准分作为生效分：\n"
        "- **支持合法 0 分**（`0 <= score <= 100`）；校准理由 `reason` 去除空格后不得少于 5 个有效字符；\n"
        "- **高风险二次确认**：若候选人命中提示词注入 (`hasPromptInjection=true`) 或一票否决硬门槛 (`knockoutFailed=true`)，必须显式传入 `highRiskAcknowledged: true`，否则拒绝并返回 `HTTP 422 HIGH_RISK_ACK_REQUIRED`；\n"
        "- **并发乐观锁**：支持传入 `expectedVersion`，若记录已被其他管理员更新则返回 `HTTP 409 VERSION_CONFLICT`；\n"
        "- 成功后标记 `statusBadge = 'calibrated'` 并强制写入只追加审计表 `pii_audit_logs`（`action = 'score_override'`）。"
    ),
    response_model=CandidateDetail,
    response_description="校准保存后最新的候选人完整评估详情",
    responses=build_error_responses(
        401,
        403,
        404,
        409,
        422,
        503,
        overrides={
            404: ("候选人评估记录不存在", "候选人评估记录不存在", "CANDIDATE_NOT_FOUND"),
            409: ("乐观锁版本号并发冲突", "并发修改冲突：该候选人评估记录已被更新，请刷新比对后重试", "VERSION_CONFLICT"),
            422: ("未勾选高风险二次确认或校准理由不足 5 字", "该候选人触发了安全注入或硬门槛告警，必须勾选高风险责任确认框方可人工覆写", "HIGH_RISK_ACK_REQUIRED"),
        },
    ),
)
async def submit_score_override(
    job_id: str = ApiPath(
        ...,
        description="所属招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    candidate_id: str = ApiPath(
        ...,
        description="待人工校准的候选人 UUID",
        examples=["a1b2c3d4-5678-4012-9abc-def012345678"],
    ),
    body: ScoreOverrideRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> CandidateDetail:
    """人工覆写候选人生效分数与推荐档位，支持高风险确认、乐观锁并发防覆盖与审计落库。"""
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
