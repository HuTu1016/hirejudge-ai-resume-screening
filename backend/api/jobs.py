import io
import json
from uuid import UUID
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from agents.job_agent import parse_jd_to_job_draft
from core.exceptions import HireJudgeError
from core.security import RequestContext, decrypt_pii, get_request_context, require_hr_admin
from db.cache import cache_client
from db.pool import get_db_pool
from schemas.hirejudge import (
    CandidateFeedResponse,
    CandidateSummary,
    CreateJobRequest,
    DimensionWeights,
    ExportExcelRequest,
    FunnelStats,
    JobProfile,
    ParseJdRequest,
    ParseJdResponse,
    QuarantineDocument,
    RecalculateWeightsRequest,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_excel_cell(val: object) -> str:
    if val is None:
        return "-"
    s = str(val)
    if s.startswith(_FORMULA_PREFIXES):
        return f"'{s}"
    return s


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


def _row_to_job_profile(row: dict) -> JobProfile:
    criteria = _parse_json(row.get("structured_criteria"), {}) or {}
    hard_filters = _parse_json(row.get("hard_filters"), {}) or {}
    weights_raw = _parse_json(row.get("scoring_weights"), {}) or {}
    redlines = _parse_json(row.get("redline_keywords"), []) or []
    caps = criteria.get("required_skills", []) + criteria.get("preferred_skills", [])
    return JobProfile(
        id=str(row["id"]),
        title=row["title"],
        capabilities=[str(x) for x in caps],
        weights=DimensionWeights(
            skill=float(weights_raw.get("skill", 45)),
            project=float(weights_raw.get("project", 25)),
            experience=float(weights_raw.get("experience", 15)),
            education=float(weights_raw.get("education", 15)),
        ),
        hard_gates_summary=str(hard_filters.get("summary", "")),
        redline_keywords=[str(x) for x in redlines],
        vector_degraded=bool(row.get("vector_degraded", False)),
    )


def _validate_uuid(raw_id: str, label: str = "jobId") -> UUID:
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {label}：{raw_id}", "NOT_FOUND") from exc


_DEFAULT_JOBS = [
    {
        "title": "高级 Python 后端与大模型智能体工程师",
        "department": "AI 平台研发部",
        "description": "负责高并发 FastAPI 后端服务、LangGraph 多智能体编排与 PostgreSQL/pgvector 检索系统建设。",
        "structured_criteria": {
            "required_skills": ["Python", "FastAPI", "PostgreSQL", "LangGraph", "RAG", "Redis"],
            "preferred_skills": ["Docker", "Pytest", "向量数据库"],
        },
        "hard_filters": {
            "enabled": True,
            "cap_score": 50.0,
            "summary": "本科及以上学历 · 具备 Python 后端与数据库开发经验 · 必持 Python / FastAPI 核心技能",
        },
        "scoring_weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
        "redline_keywords": ["简历造假", "竞业限制未解除"],
    },
    {
        "title": "全栈前端架构师 (React 18 / TypeScript)",
        "department": "企业级 SaaS 产品部",
        "description": "负责高信息密度 B2B SaaS 工作台架构设计、Design System 组件库与大规模虚拟列表性能优化。",
        "structured_criteria": {
            "required_skills": ["React", "TypeScript", "Tailwind CSS", "Zustand", "Vite"],
            "preferred_skills": ["Radix UI", "shadcn/ui", "无障碍设计"],
        },
        "hard_filters": {
            "enabled": True,
            "cap_score": 50.0,
            "summary": "本科及以上学历 · 精通 React 18 与 TypeScript 强类型工程体系",
        },
        "scoring_weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
        "redline_keywords": ["外包挂靠"],
    },
]


@router.get("", response_model=list[JobProfile])
async def list_jobs() -> list[JobProfile]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM jobs WHERE status != 'archived' ORDER BY updated_at DESC"
        )
        if not rows:
            for item in _DEFAULT_JOBS:
                await conn.execute(
                    """
                    INSERT INTO jobs (title, department, description, structured_criteria, hard_filters, scoring_weights, redline_keywords)
                    VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7::jsonb)
                    """,
                    item["title"],
                    item["department"],
                    item["description"],
                    json.dumps(item["structured_criteria"], ensure_ascii=False),
                    json.dumps(item["hard_filters"], ensure_ascii=False),
                    json.dumps(item["scoring_weights"], ensure_ascii=False),
                    json.dumps(item["redline_keywords"], ensure_ascii=False),
                )
            rows = await conn.fetch(
                "SELECT * FROM jobs WHERE status != 'archived' ORDER BY updated_at ASC"
            )
    return [_row_to_job_profile(dict(r)) for r in rows]


@router.post("", response_model=JobProfile, status_code=201)
async def create_job(
    body: CreateJobRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> JobProfile:
    pool = await get_db_pool()
    criteria = {"required_skills": body.capabilities, "preferred_skills": []}
    hard_filters = {
        "enabled": bool(body.hard_gates_summary.strip()),
        "cap_score": 50.0,
        "summary": body.hard_gates_summary.strip(),
    }
    weights_dict = body.weights.model_dump()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO jobs (title, department, description, structured_criteria, hard_filters, scoring_weights, redline_keywords)
            VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7::jsonb)
            RETURNING *
            """,
            body.title,
            body.department,
            body.description,
            json.dumps(criteria, ensure_ascii=False),
            json.dumps(hard_filters, ensure_ascii=False),
            json.dumps(weights_dict, ensure_ascii=False),
            json.dumps(body.redline_keywords, ensure_ascii=False),
        )
    profile = _row_to_job_profile(dict(row))
    await cache_client.set_json(
        f"hirejudge:job:{profile.id}:profile",
        profile.model_dump(by_alias=True),
        ttl_seconds=3600,
    )
    return profile


@router.post("/parse-jd", response_model=ParseJdResponse)
async def parse_job_description(
    body: ParseJdRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> ParseJdResponse:
    draft = await parse_jd_to_job_draft(body.title, body.description)
    w = draft["weights"]
    return ParseJdResponse(
        title=draft["title"],
        capabilities=draft["capabilities"],
        weights=DimensionWeights(
            skill=float(w.get("skill", 45)),
            project=float(w.get("project", 25)),
            experience=float(w.get("experience", 15)),
            education=float(w.get("education", 15)),
        ),
        hard_gates_summary=draft["hard_gates_summary"],
        redline_keywords=draft["redline_keywords"],
    )


@router.get("/{job_id}/candidates", response_model=CandidateFeedResponse)
async def get_candidate_feed(
    job_id: str,
    _ctx: RequestContext = Depends(get_request_context),
) -> CandidateFeedResponse:
    jid = _validate_uuid(job_id)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")

        cand_rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext,
                   s.ai_summary, s.matched_skills, s.ai_score, s.override_score,
                   s.effective_score, s.tier, s.status_badge,
                   s.has_prompt_injection, s.knockout_failed, s.model_mode
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.is_archived = FALSE
            ORDER BY s.effective_score DESC, s.ai_score DESC, r.candidate_code ASC
            """,
            jid,
        )

        quarantine_rows = await conn.fetch(
            """
            SELECT id, masked_filename, reason_code, reason_text
            FROM quarantined_documents
            WHERE job_id = $1 AND resolved = FALSE
            ORDER BY created_at DESC
            """,
            jid,
        )

    candidates = [
        CandidateSummary(
            id=str(r["id"]),
            masked_name=r["candidate_code"],
            school_plaintext=r["school_plaintext"],
            ai_summary=r["ai_summary"],
            matched_skills=[str(x) for x in (_parse_json(r["matched_skills"], []) or [])],
            ai_score=float(r["ai_score"]),
            override_score=float(r["override_score"]) if r["override_score"] is not None else None,
            tier=r["tier"],
            status_badge=r["status_badge"],
            has_prompt_injection=bool(r["has_prompt_injection"]),
            knockout_failed=bool(r["knockout_failed"]),
            model_mode=r["model_mode"],
        )
        for r in cand_rows
    ]

    quarantined = [
        QuarantineDocument(
            id=str(q["id"]),
            masked_filename=q["masked_filename"],
            reason_code=q["reason_code"],
            reason_text=q["reason_text"],
        )
        for q in quarantine_rows
    ]

    total = len(candidates)
    avg = (
        round(
            sum(c.override_score if c.override_score is not None else c.ai_score for c in candidates)
            / total,
            1,
        )
        if total > 0
        else None
    )

    funnel = FunnelStats(
        total_count=total,
        average_score=avg,
        recommended_count=sum(1 for c in candidates if c.tier == "强烈推荐"),
        review_count=sum(1 for c in candidates if c.tier == "建议复核"),
        rejected_count=sum(1 for c in candidates if c.tier == "不予推荐"),
        quarantined_count=len(quarantined),
    )

    return CandidateFeedResponse(
        job=_row_to_job_profile(dict(job_row)),
        funnel=funnel,
        candidates=candidates,
        quarantined=quarantined,
    )


@router.post("/{job_id}/recalculate", response_model=CandidateFeedResponse)
async def recalculate_job_weights(
    job_id: str,
    body: RecalculateWeightsRequest,
    ctx: RequestContext = Depends(require_hr_admin),
) -> CandidateFeedResponse:
    jid = _validate_uuid(job_id)
    pool = await get_db_pool()
    weights = body.weights

    async with pool.acquire() as conn:
        async with conn.transaction():
            running = await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM background_tasks WHERE job_id = $1 AND status IN ('queued', 'running'))",
                jid,
            )
            if running:
                raise HireJudgeError(409, "当前岗位存在运行中的批处理或重算任务，请稍后再试", "TASK_CONFLICT")

            job_row = await conn.fetchrow(
                "UPDATE jobs SET scoring_weights = $2::jsonb WHERE id = $1 RETURNING *",
                jid,
                json.dumps(weights.model_dump(), ensure_ascii=False),
            )
            if not job_row:
                raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")

            screenings = await conn.fetch(
                """
                SELECT id, dimension_scores, knockout_failed, has_prompt_injection, override_score
                FROM screenings WHERE job_id = $1
                """,
                jid,
            )

            for s in screenings:
                dims = _parse_json(s["dimension_scores"], {}) or {}
                raw_score = (
                    float(dims.get("skill", 0)) * (weights.skill / 100.0)
                    + float(dims.get("project", 0)) * (weights.project / 100.0)
                    + float(dims.get("experience", 0)) * (weights.experience / 100.0)
                    + float(dims.get("education", 0)) * (weights.education / 100.0)
                )
                new_ai = round(min(raw_score, 50.0) if s["knockout_failed"] else raw_score, 2)
                if s["knockout_failed"] or new_ai < 60:
                    new_tier = "不予推荐"
                elif s["has_prompt_injection"] or new_ai < 80:
                    new_tier = "建议复核"
                else:
                    new_tier = "强烈推荐"

                if s["override_score"] is not None and body.preserve_overrides:
                    await conn.execute(
                        """
                        UPDATE screenings
                        SET ai_score = $2, override_stale = TRUE, status_badge = 'rule_changed', version = version + 1
                        WHERE id = $1
                        """,
                        s["id"],
                        new_ai,
                    )
                else:
                    await conn.execute(
                        """
                        UPDATE screenings
                        SET ai_score = $2, override_score = NULL, override_reason = NULL,
                            override_stale = FALSE, tier = $3,
                            status_badge = CASE WHEN has_prompt_injection THEN 'prompt_injection'
                                                WHEN knockout_failed THEN 'knockout_failed'
                                                ELSE NULL END,
                            version = version + 1
                        WHERE id = $1
                        """,
                        s["id"],
                        new_ai,
                        new_tier,
                    )

            if not body.preserve_overrides:
                await conn.execute(
                    """
                    INSERT INTO pii_audit_logs (job_id, action, role_mode, view_epoch, reason, details)
                    VALUES ($1, 'score_override_reset', $2, $3, '规则重算清空人工校准分', $4::jsonb)
                    """,
                    jid,
                    ctx.role_mode,
                    ctx.view_epoch,
                    json.dumps({"weights": weights.model_dump()}, ensure_ascii=False),
                )

    await cache_client.delete(f"hirejudge:job:{job_id}:profile")
    return await get_candidate_feed(job_id, ctx)


@router.post("/{job_id}/export")
async def export_candidates_excel(
    job_id: str,
    body: ExportExcelRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> StreamingResponse:
    if body.include_unmasked_pii and not ctx.is_admin:
        raise HireJudgeError(403, "解敏全量导出仅限 HR 管理员权限执行", "FORBIDDEN_UNMASKED_EXPORT")

    jid = _validate_uuid(job_id)
    cand_uuids = [_validate_uuid(cid, "candidateId") for cid in body.candidate_ids]
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext, r.masked_display_profile,
                   s.ai_score, s.override_score, s.effective_score, s.tier,
                   s.override_reason, s.ai_summary
            FROM resumes r
            JOIN screenings s ON s.resume_id = r.id AND s.job_id = r.job_id
            WHERE r.job_id = $1 AND r.id = ANY($2::uuid[])
            ORDER BY s.effective_score DESC, s.ai_score DESC, r.candidate_code ASC
            """,
            jid,
            cand_uuids,
        )
        if not rows:
            raise HireJudgeError(422, "未找到符合条件的导出候选人记录", "EMPTY_EXPORT")

        pii_map: dict[str, dict[str, str]] = {}
        if body.include_unmasked_pii:
            vault_rows = await conn.fetch(
                """
                SELECT resume_id, entity_type, nonce, ciphertext
                FROM candidate_pii_vault
                WHERE resume_id = ANY($1::uuid[])
                  AND is_primary_contact = TRUE
                  AND entity_type != 'ID_CARD'
                """,
                cand_uuids,
            )
            for vr in vault_rows:
                rid = str(vr["resume_id"])
                pii_map.setdefault(rid, {})[vr["entity_type"]] = decrypt_pii(
                    bytes(vr["nonce"]), bytes(vr["ciphertext"])
                )

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, action, role_mode, view_epoch, reason, details)
                VALUES ($1, 'export_unmasked_excel', $2, $3, 'HR 导出入围面试邀约表', $4::jsonb)
                """,
                jid,
                ctx.role_mode,
                ctx.view_epoch,
                json.dumps(
                    {"count": len(rows), "candidateCodes": [r["candidate_code"] for r in rows]},
                    ensure_ascii=False,
                ),
            )

    wb = Workbook()
    ws = wb.active
    ws.title = "候选人评估排名"
    headers = (
        ["候选人代号", "真实姓名", "联系电话", "电子邮箱", "院校与学历", "AI共识分", "人工校准分", "生效总分", "推荐档位", "校准理由", "AI评估摘要"]
        if body.include_unmasked_pii
        else ["候选人代号", "脱敏称呼", "脱敏手机", "院校与学历", "AI共识分", "人工校准分", "生效总分", "推荐档位", "校准理由", "AI评估摘要"]
    )
    ws.append(headers)

    for r in rows:
        rid = str(r["id"])
        masked = _parse_json(r["masked_display_profile"], {}) or {}
        if body.include_unmasked_pii:
            pii = pii_map.get(rid, {})
            ws.append([
                _safe_excel_cell(r["candidate_code"]),
                _safe_excel_cell(pii.get("PERSON", "-")),
                _safe_excel_cell(pii.get("PHONE", "-")),
                _safe_excel_cell(pii.get("EMAIL", "-")),
                _safe_excel_cell(r["school_plaintext"]),
                float(r["ai_score"]),
                float(r["override_score"]) if r["override_score"] is not None else "-",
                float(r["effective_score"]),
                _safe_excel_cell(r["tier"]),
                _safe_excel_cell(r["override_reason"]),
                _safe_excel_cell(r["ai_summary"]),
            ])
        else:
            ws.append([
                _safe_excel_cell(r["candidate_code"]),
                _safe_excel_cell(masked.get("real_name_masked", "-")),
                _safe_excel_cell(masked.get("phone_masked", "-")),
                _safe_excel_cell(r["school_plaintext"]),
                float(r["ai_score"]),
                float(r["override_score"]) if r["override_score"] is not None else "-",
                float(r["effective_score"]),
                _safe_excel_cell(r["tier"]),
                _safe_excel_cell(r["override_reason"]),
                _safe_excel_cell(r["ai_summary"]),
            ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="hirejudge_export.xlsx"'},
    )
