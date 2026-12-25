from datetime import datetime, timedelta, timezone
import json
from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath
from agents.interview_agent import generate_p0_interview_questions
from agents.llm_client import is_llm_configured
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_CANDIDATES, build_error_responses
from core.security import (
    RequestContext,
    assert_job_accessible,
    decrypt_pii,
    load_candidates_pii_map,
    require_hiring_access,
    require_hr_admin,
    require_interviewer_or_hr,
)
from db.pool import get_db_pool
from schemas.hirejudge import (
    CandidateDetail,
    DimensionWeights,
    GenerateInterviewQuestionsResponse,
    InterviewFeedbackRecord,
    InterviewQuestionItem,
    InterviewScheduleInfo,
    JobProfile,
    ModelDisagreement,
    RecommendReason,
    ResumeSection,
    ReviewTraceInfo,
    ScoreOverrideRequest,
    SubmitInterviewFeedbackRequest,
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
        "面向所有拥有该岗位访问权限的已登录成员返回候选人完整四维评分明细、真实姓名与联系方式（永不含身份证号）、"
        "经过代码级子串核验的推荐理由与原文高亮锚点、大模型脱敏简历分节、风险警示及三模型仲裁分歧明细。"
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
    ctx: RequestContext = Depends(require_hiring_access),
) -> CandidateDetail:
    """查询候选人四维评分、原文证据引用与脱敏简历结构。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
        row = await conn.fetchrow(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext, r.education_plaintext,
                   r.sanitized_sections,
                   s.version, s.pipeline_stage, s.interview_questions,
                   s.interview_feedback, s.interview_schedule,
                   s.ai_summary, s.matched_skills, s.ai_score, s.override_score,
                   s.tier, s.status_badge, s.has_prompt_injection, s.knockout_failed,
                   s.model_mode, s.dimension_scores, s.recommend_reasons, s.risk_points,
                   s.model_disagreements, s.payload_sanitized_diff, s.review_trace
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = $2
            """,
            jid,
            cid,
        )
        if not row:
            raise HireJudgeError(404, "候选人记录不存在", "CANDIDATE_NOT_FOUND")

        sent_rows = await conn.fetch(
            """
            SELECT DISTINCT email_type
            FROM email_outbox_logs
            WHERE resume_id = $1 AND status IN ('sent', 'simulated_sent')
            """,
            cid,
        )

        pii_map = await load_candidates_pii_map(conn, [cid])
        pii = pii_map.get(str(cid), {})

    dims = _parse_json(row["dimension_scores"], {}) or {}
    reasons_raw = _parse_json(row["recommend_reasons"], []) or []
    sections_raw = _parse_json(row["sanitized_sections"], []) or []
    disagree_raw = _parse_json(row["model_disagreements"], None)
    questions_raw = _parse_json(row["interview_questions"], []) or []
    feedback_raw = _parse_json(row["interview_feedback"], None)
    schedule_raw = _parse_json(row["interview_schedule"], None)

    parsed_questions: list[InterviewQuestionItem] = []
    if isinstance(questions_raw, list):
        for item in questions_raw:
            if isinstance(item, dict):
                try:
                    parsed_questions.append(InterviewQuestionItem.model_validate(item))
                except Exception:
                    continue

    contact_info = UnmaskedPiiPayload(
        candidate_id=str(cid),
        real_name=pii.get("PERSON", "-"),
        phone=pii.get("PHONE", "-"),
        email=pii.get("EMAIL", "-"),
        wechat=pii.get("WECHAT"),
        qq=pii.get("QQ"),
        homepage=pii.get("URL"),
    )

    return CandidateDetail(
        id=str(row["id"]),
        version=int(row["version"] or 1),
        masked_name=row["candidate_code"],
        real_name=pii.get("PERSON"),
        phone=pii.get("PHONE"),
        email=pii.get("EMAIL"),
        contact_info=contact_info,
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
        pipeline_stage=row["pipeline_stage"] or "screened",
        has_interview_questions=len(parsed_questions) > 0,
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
        payload_sanitized_diff=row["payload_sanitized_diff"],
        interview_questions=parsed_questions,
        interview_feedback=(
            InterviewFeedbackRecord.model_validate(feedback_raw)
            if isinstance(feedback_raw, dict)
            else None
        ),
        interview_schedule=(
            InterviewScheduleInfo.model_validate(schedule_raw)
            if isinstance(schedule_raw, dict)
            else None
        ),
        sent_email_types=[str(r["email_type"]) for r in sent_rows],
        review_trace=(
            ReviewTraceInfo.model_validate(rt)
            if isinstance((rt := _parse_json(row.get("review_trace"), None)), dict) and rt
            else None
        ),
    )


@router.post(
    "/{candidate_id}/unlock-pii",
    summary="读取候选人实名与联系方式（兼容接口）",
    description=(
        "面向所有拥有该岗位访问权限的已登录成员，从 `candidate_pii_vault` 读取密文并使用 **AES-GCM** 实时解密，"
        "返回姓名、手机、邮箱、微信、QQ、个人主页（**身份证号 `ID_CARD` 永久禁止解密返回**），并写入审计日志 `pii_audit_logs`。"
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
        description="目标候选人 UUID",
        examples=["a1b2c3d4-5678-4012-9abc-def012345678"],
    ),
    ctx: RequestContext = Depends(require_hiring_access),
) -> UnmaskedPiiPayload:
    """从 AES-GCM 隐私金库解密候选人实名与联系方式并落库审计（需通过岗位可见权限校验）。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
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
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, operator_user_id, operator_name, view_epoch, reason)
                VALUES ($1, $2, 'unlock_pii', $3, $4, $5, $6, '按需解敏查看候选人实名与联系方式')
                """,
                jid,
                res["candidate_code"],
                ctx.role_mode,
                ctx.operator_uuid,
                ctx.operator_label,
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


@router.delete(
    "/{candidate_id}/override",
    summary="撤回人工校准，恢复 AI 原始评估分与档位",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "清空 `override_score` 与校准理由，按原始 `ai_score`、硬门槛与安全状态确定性恢复推荐档位，并记录 `score_override_reset` 审计日志。"
    ),
    response_model=CandidateDetail,
    responses=build_error_responses(401, 403, 404, 503),
)
async def reset_score_override(
    job_id: str = ApiPath(..., description="所属招聘岗位 UUID"),
    candidate_id: str = ApiPath(..., description="候选人 UUID"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> CandidateDetail:
    """撤回人工校准覆盖，恢复系统原始评估得分与推荐档位。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT s.id, s.ai_score, s.override_score, s.knockout_failed,
                       s.has_prompt_injection, s.jury_status, s.version, r.candidate_code
                FROM screenings s
                JOIN resumes r ON r.id = s.resume_id
                WHERE s.job_id = $1 AND s.resume_id = $2
                """,
                jid,
                cid,
            )
            if not row:
                raise HireJudgeError(404, "候选人评估记录不存在", "CANDIDATE_NOT_FOUND")

            ai_score = float(row["ai_score"] or 0.0)
            if row["knockout_failed"] or ai_score < 60:
                restored_tier = "不予推荐"
            elif row["has_prompt_injection"] or ai_score < 80:
                restored_tier = "建议复核"
            else:
                restored_tier = "强烈推荐"

            if row["has_prompt_injection"]:
                restored_badge = "prompt_injection"
            elif row["knockout_failed"]:
                restored_badge = "knockout_failed"
            elif row["jury_status"] == "diverged":
                restored_badge = "model_divergence"
            else:
                restored_badge = None

            await conn.execute(
                """
                UPDATE screenings
                SET override_score = NULL,
                    override_reason = NULL,
                    override_high_risk_ack = FALSE,
                    override_stale = FALSE,
                    tier = $2,
                    status_badge = $3,
                    version = version + 1
                WHERE id = $1
                """,
                row["id"],
                restored_tier,
                restored_badge,
            )

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, 'score_override_reset', $3, $4, $5, $6::jsonb)
                """,
                jid,
                row["candidate_code"],
                ctx.role_mode,
                ctx.view_epoch,
                "人工撤回校准，恢复 AI 原始评估分",
                json.dumps(
                    {
                        "previousOverrideScore": float(row["override_score"]) if row["override_score"] is not None else None,
                        "restoredAiScore": ai_score,
                        "restoredTier": restored_tier,
                    },
                    ensure_ascii=False,
                ),
            )

    return await get_candidate_detail(job_id, candidate_id, ctx)


@router.post(
    "/{candidate_id}/interview-questions",
    summary="AI 深度生成/刷新 5 道多维度 P0 级面试题",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "基于候选人脱敏简历中的具体专业技能、核心项目经历、岗位缺失能力 Gap 与风控疑点，调用大模型全面分析并产出 **5 道结构化 P0 级必问面试题**（全行业自适应）：\n"
        "1. `core_skill`（专业技能与底层深度）\n"
        "2. `project_deep_dive`（核心项目真实性拆解）\n"
        "3. `architecture_boundary`（复杂场景与边界风控）\n"
        "4. `quantified_impact`（业务成果与量化归因）\n"
        "5. `gap_and_risk`（岗位 Gap 与简历疑点）\n\n"
        "每题均附带简历事实锚点、2 条防背模板递进追问与面试官评分参考，生成后持久化至 `screenings.interview_questions`。"
    ),
    response_model=GenerateInterviewQuestionsResponse,
    response_description="生成并落盘后的 5 道 P0 级多维度面试题列表",
    responses=build_error_responses(401, 403, 404, 503),
)
async def generate_candidate_interview_questions(
    job_id: str = ApiPath(..., description="所属招聘岗位 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"]),
    candidate_id: str = ApiPath(..., description="候选人简历 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"]),
    ctx: RequestContext = Depends(require_interviewer_or_hr),
) -> GenerateInterviewQuestionsResponse:
    """结合岗位要求与脱敏简历全文，通过 AI 全面分析生成 5 道多维度 P0 级面试提问并持久化。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()

    # 1. 先读取岗位与候选人脱敏上下文（不将外部 LLM 调用包在数据库事务内）
    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
        job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        cand_row = await conn.fetchrow(
            """
            SELECT r.sanitized_full_text, r.sanitized_sections,
                   s.id AS screening_id, s.matched_skills, s.risk_points
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = $2
            """,
            jid,
            cid,
        )
        if not cand_row:
            raise HireJudgeError(404, "候选人记录不存在", "CANDIDATE_NOT_FOUND")

    criteria = _parse_json(job_row["structured_criteria"], {}) or {}
    hard_filters = _parse_json(job_row["hard_filters"], {}) or {}
    weights_raw = _parse_json(job_row["scoring_weights"], {}) or {}
    redlines = _parse_json(job_row["redline_keywords"], []) or []
    caps = [str(x) for x in (criteria.get("required_skills", []) + criteria.get("preferred_skills", []))]
    job_profile = JobProfile(
        id=str(job_row["id"]),
        title=job_row["title"],
        capabilities=caps,
        weights=DimensionWeights(
            skill=float(weights_raw.get("skill", 45)),
            project=float(weights_raw.get("project", 25)),
            experience=float(weights_raw.get("experience", 15)),
            education=float(weights_raw.get("education", 15)),
        ),
        hard_gates_summary=str(hard_filters.get("summary", "")),
        redline_keywords=[str(x) for x in redlines],
        vector_degraded=bool(job_row["vector_degraded"]),
    )

    matched_skills = [str(x) for x in (_parse_json(cand_row["matched_skills"], []) or [])]
    matched_lower = {m.lower() for m in matched_skills}
    missing_skills = [c for c in caps if c.lower() not in matched_lower]
    sections_raw = _parse_json(cand_row["sanitized_sections"], []) or []
    risk_points = [str(x) for x in (_parse_json(cand_row["risk_points"], []) or [])]

    # 2. 调用 AI 面试出题引擎生成 5 道多维度 P0 题
    used_llm = is_llm_configured()
    questions_raw = await generate_p0_interview_questions(
        job=job_profile,
        sanitized_text=str(cand_row["sanitized_full_text"] or ""),
        sections=sections_raw if isinstance(sections_raw, list) else [],
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        risk_points=risk_points,
        force_llm=used_llm,
    )

    # 3. 持久化至 screenings.interview_questions
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE screenings SET interview_questions = $2::jsonb WHERE id = $1",
            cand_row["screening_id"],
            json.dumps(questions_raw, ensure_ascii=False),
        )

    return GenerateInterviewQuestionsResponse(
        candidate_id=str(cid),
        generated_by="llm" if used_llm else "deterministic",
        questions=[InterviewQuestionItem.model_validate(q) for q in questions_raw],
    )


@router.post(
    "/{candidate_id}/interview-feedback",
    summary="录入面试评价与通过/淘汰结论",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "记录面试完成后的面试官评分、评价纪要与最终结论：\n"
        "- 结论为 `pass`：候选人状态推进至 `interview_passed`，随后 HR 可手动点击「发送面试通过邮件」并发起录用定薪审批；\n"
        "- 结论为 `reject`：候选人状态推进至 `interview_rejected`，**自动沉淀进入企业人才库 (`talent_pool_entries`)** 防止简历吃灰，随后 HR 可手动点击「发送面试婉拒邮件」。"
    ),
    response_model=CandidateDetail,
    response_description="更新面试结论后的最新候选人评估详情",
    responses=build_error_responses(401, 403, 404, 422, 503),
)
async def submit_interview_feedback(
    job_id: str = ApiPath(..., description="所属招聘岗位 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"]),
    candidate_id: str = ApiPath(..., description="候选人简历 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"]),
    body: SubmitInterviewFeedbackRequest = ...,
    ctx: RequestContext = Depends(require_interviewer_or_hr),
) -> CandidateDetail:
    """录入面试评价结论（支持业务面试官实名提交与 HR 补录）；若淘汰则自动沉淀进企业人才库供跨岗复捞。"""
    jid = _parse_uuid(job_id, "jobId")
    cid = _parse_uuid(candidate_id, "candidateId")
    pool = await get_db_pool()
    tz_cn = timezone(timedelta(hours=8))
    now_str = datetime.now(tz_cn).strftime("%Y-%m-%d %H:%M:%S+08:00")

    author_name = (
        (ctx.display_name or body.interviewer_name.strip())
        if ctx.system_role == "interviewer"
        else (body.interviewer_name.strip() or ctx.display_name or "面试官")
    )
    feedback_payload = {
        "decision": body.decision,
        "score": int(body.score),
        "interviewerName": author_name,
        "summary": body.summary.strip(),
        "recordedAt": now_str,
    }
    next_stage = "interview_passed" if body.decision == "pass" else "interview_rejected"

    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT s.id AS screening_id, s.ai_summary, s.matched_skills, s.effective_score,
                       r.candidate_code, r.school_plaintext
                FROM screenings s
                JOIN resumes r ON r.id = s.resume_id
                WHERE s.job_id = $1 AND s.resume_id = $2
                """,
                jid,
                cid,
            )
            if not row:
                raise HireJudgeError(404, "候选人评估记录不存在", "CANDIDATE_NOT_FOUND")

            await conn.execute(
                """
                UPDATE screenings
                SET pipeline_stage = $2,
                    interview_feedback = $3::jsonb
                WHERE id = $1
                """,
                row["screening_id"],
                next_stage,
                json.dumps(feedback_payload, ensure_ascii=False),
            )

            # 面试不通过：自动沉淀进企业人才库，杜绝简历沉底吃灰
            if body.decision == "reject":
                tags = [t.strip() for t in body.talent_tags if t.strip()] or ["面试淘汰沉淀", "可跨岗复捞"]
                await conn.execute(
                    """
                    INSERT INTO talent_pool_entries (
                        resume_id, source_job_id, candidate_code, school_plaintext,
                        matched_skills, ai_summary, last_score, eliminated_stage,
                        elimination_reason, tags, status
                    )
                    VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, 'interview', $8, $9::jsonb, 'active')
                    ON CONFLICT (resume_id) DO UPDATE SET
                        eliminated_stage = 'interview',
                        elimination_reason = EXCLUDED.elimination_reason,
                        tags = EXCLUDED.tags,
                        status = 'active'
                    """,
                    cid,
                    jid,
                    row["candidate_code"],
                    row["school_plaintext"],
                    json.dumps(_parse_json(row["matched_skills"], []) or [], ensure_ascii=False),
                    row["ai_summary"],
                    float(row["effective_score"]),
                    body.summary.strip(),
                    json.dumps(tags, ensure_ascii=False),
                )

    return await get_candidate_detail(job_id, candidate_id, ctx)
