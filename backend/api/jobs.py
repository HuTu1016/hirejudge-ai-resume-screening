import io
import json
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from pydantic import Field
from agents.job_agent import parse_jd_to_job_draft
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_JOBS, build_error_responses
from core.security import (
    RequestContext,
    assert_job_accessible,
    decrypt_pii,
    get_request_context,
    require_authenticated_user,
    require_hr_admin,
)
from db.cache import cache_client
from db.pool import get_db_pool
from schemas.common import CamelModel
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
    UpdateJobRequest,
)

router = APIRouter(prefix="/jobs", tags=[TAG_JOBS])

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
        status=str(row.get("status") or "active"),
        department=str(row.get("department") or ""),
        description=str(row.get("description") or ""),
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


@router.get(
    "",
    summary="获取招聘岗位列表",
    description=(
        "按生命周期状态筛选招聘岗位档案（默认 `active` 返回所有未归档岗位；`archived` 仅返回已归档岗位；`all` 返回全部岗位），按更新时间倒序返回。"
    ),
    response_model=list[JobProfile],
    response_description="招聘岗位档案列表",
    responses=build_error_responses(503),
)
async def list_jobs(
    status: Literal["active", "archived", "all"] = Query(
        default="active",
        description="岗位状态筛选：active（在招/未归档）、archived（已归档）、all（全部）",
    ),
    ctx: RequestContext = Depends(require_authenticated_user),
) -> list[JobProfile]:
    """按状态与当前用户角色可见范围获取招聘岗位列表。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if not ctx.can_view_all_jobs:
            uid = ctx.operator_uuid
            if uid is None:
                return []
            rows = await conn.fetch(
                """
                SELECT j.*
                FROM jobs j
                JOIN job_members jm ON jm.job_id = j.id
                WHERE jm.user_id = $1 AND j.status != 'archived'
                ORDER BY j.updated_at DESC
                """,
                uid,
            )
        elif status == "archived":
            rows = await conn.fetch(
                "SELECT * FROM jobs WHERE status = 'archived' ORDER BY updated_at DESC"
            )
        elif status == "all":
            rows = await conn.fetch(
                "SELECT * FROM jobs ORDER BY updated_at DESC"
            )
        else:
            rows = await conn.fetch(
                "SELECT * FROM jobs WHERE status != 'archived' ORDER BY updated_at DESC"
            )
    return [_row_to_job_profile(dict(r)) for r in rows]


@router.post(
    "",
    summary="新建招聘岗位与筛选规则",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "创建一个新的招聘岗位并持久化其必备能力标签、四维评估权重、一票否决硬门槛及风险红线关键词，同时写入 Redis 缓存（TTL 1 小时）。\n\n"
        "### 权重校验规则\n"
        "- `weights` 中 `skill + project + experience + education` 四项整数之和必须严格等于 **100**；\n"
        "- 最多允许 **1 个** 维度权重为 `0`。"
    ),
    response_model=JobProfile,
    status_code=201,
    response_description="创建成功并返回新生成的岗位档案",
    responses=build_error_responses(401, 403, 422, 503),
)
async def create_job(
    body: CreateJobRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> JobProfile:
    """创建新招聘岗位并缓存岗位规则配置。"""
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


@router.put(
    "/{job_id}",
    summary="编辑并保存招聘岗位详情与评估规则",
    description="仅限 HR 管理员视角：更新指定岗位的名称、所属部门、JD 正文、核心能力、四维评估权重、硬门槛与风险红线词，并同步刷新缓存。",
    response_model=JobProfile,
    responses=build_error_responses(401, 403, 404, 422),
)
async def update_job(
    body: UpdateJobRequest,
    job_id: str = ApiPath(..., description="目标岗位 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> JobProfile:
    """编辑已有招聘岗位档案并持久化至 PostgreSQL 与 Redis。"""
    jid = _validate_uuid(job_id)
    pool = await get_db_pool()
    criteria = {"required_skills": body.capabilities, "preferred_skills": []}
    hard_filters = {
        "enabled": bool(body.hard_gates_summary.strip()),
        "cap_score": 50.0,
        "summary": body.hard_gates_summary.strip(),
    }
    weights_dict = body.weights.model_dump()
    async with pool.acquire() as conn:
        async with conn.transaction():
            existing = await conn.fetchrow(
                "SELECT scoring_weights FROM jobs WHERE id = $1 FOR UPDATE",
                jid,
            )
            if not existing:
                raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
            old_weights = _parse_json(existing["scoring_weights"], {}) or {}
            weights_changed = any(
                int(old_weights.get(k, -1)) != int(weights_dict[k])
                for k in ("skill", "project", "experience", "education")
            )

            row = await conn.fetchrow(
                """
                UPDATE jobs
                SET title = $2,
                    department = $3,
                    description = $4,
                    structured_criteria = $5::jsonb,
                    hard_filters = $6::jsonb,
                    scoring_weights = $7::jsonb,
                    redline_keywords = $8::jsonb,
                    updated_at = NOW()
                WHERE id = $1
                RETURNING *
                """,
                jid,
                body.title,
                body.department,
                body.description,
                json.dumps(criteria, ensure_ascii=False),
                json.dumps(hard_filters, ensure_ascii=False),
                json.dumps(weights_dict, ensure_ascii=False),
                json.dumps(body.redline_keywords, ensure_ascii=False),
            )

            if weights_changed:
                screenings = await conn.fetch(
                    """
                    SELECT id, dimension_scores, knockout_failed, has_prompt_injection, override_score
                    FROM screenings WHERE job_id = $1
                    """,
                    jid,
                )
                w = body.weights
                for s in screenings:
                    dims = _parse_json(s["dimension_scores"], {}) or {}
                    raw_score = (
                        float(dims.get("skill", 0)) * (w.skill / 100.0)
                        + float(dims.get("project", 0)) * (w.project / 100.0)
                        + float(dims.get("experience", 0)) * (w.experience / 100.0)
                        + float(dims.get("education", 0)) * (w.education / 100.0)
                    )
                    new_ai = round(min(raw_score, 50.0) if s["knockout_failed"] else raw_score, 2)
                    if s["knockout_failed"] or new_ai < 60:
                        new_tier = "不予推荐"
                    elif s["has_prompt_injection"] or new_ai < 80:
                        new_tier = "建议复核"
                    else:
                        new_tier = "强烈推荐"
                    if s["override_score"] is not None:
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
                            SET ai_score = $2, tier = $3, version = version + 1
                            WHERE id = $1
                            """,
                            s["id"],
                            new_ai,
                            new_tier,
                        )
    profile = _row_to_job_profile(dict(row))
    await cache_client.set_json(
        f"hirejudge:job:{profile.id}:profile",
        profile.model_dump(by_alias=True),
        ttl_seconds=3600,
    )
    return profile


@router.post(
    "/parse-jd",
    summary="AI 对标市场标准生成岗位 JD 与结构化画像",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "对照招聘市场主流标准并 100% 覆盖融合用户输入的原始需求，自动生成：\n"
        "- 标准化「岗位职责 + 任职要求」完整 JD 正文；\n"
        "- 精炼核心能力与资质标签列表；\n"
        "- 适配该职能的默认四维权重配比；\n"
        "- 一票否决硬门槛摘要与建议风险红线词。"
    ),
    response_model=ParseJdResponse,
    response_description="结构化岗位配置草案",
    responses=build_error_responses(401, 402, 403, 422),
)
async def parse_job_description(
    body: ParseJdRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> ParseJdResponse:
    """对照市场招聘标准并融合用户输入，生成完整 JD 与结构化岗位配置草案。"""
    draft = await parse_jd_to_job_draft(body.title, body.description, body.department)
    w = draft["weights"]
    return ParseJdResponse(
        title=draft["title"],
        department=draft.get("department", ""),
        description=draft.get("description", ""),
        capabilities=draft["capabilities"],
        weights=DimensionWeights(
            skill=float(w.get("skill", 40)),
            project=float(w.get("project", 30)),
            experience=float(w.get("experience", 20)),
            education=float(w.get("education", 10)),
        ),
        hard_gates_summary=draft["hard_gates_summary"],
        redline_keywords=draft["redline_keywords"],
    )


@router.get(
    "/{job_id}/candidates",
    summary="获取岗位候选人排行、漏斗统计与隔离区",
    description=(
        "工作台核心聚合查询接口（支持盲筛与管理员双视角），一次性返回：\n"
        "1. `job`：当前岗位规则档案；\n"
        "2. `funnel`：有效人数、生效均分及三档位（强烈推荐/建议复核/不予推荐）与隔离区计数；\n"
        "3. `candidates`：按生效总分降序排列的匿名候选人卡片列表（全程以 `CAND-001` 匿名展示，100% 保留高校明文）；\n"
        "4. `quarantined`：加密、损坏或非简历等异常文档隔离区待处理记录。"
    ),
    response_model=CandidateFeedResponse,
    response_description="岗位规则、漏斗统计、候选人排序列表与异常隔离区聚合数据",
    responses=build_error_responses(
        404,
        503,
        overrides={404: ("岗位不存在或 UUID 非法", "岗位不存在", "JOB_NOT_FOUND")},
    ),
)
async def get_candidate_feed(
    job_id: str = ApiPath(
        ...,
        description="目标招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    ctx: RequestContext = Depends(get_request_context),
) -> CandidateFeedResponse:
    """查询指定岗位的候选人排行、漏斗统计与隔离区文档（含岗位级数据权限校验）。"""
    jid = _validate_uuid(job_id)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
        job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", jid)
        if not job_row:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")

        cand_rows = await conn.fetch(
            """
            SELECT r.id, r.candidate_code, r.school_plaintext,
                   s.ai_summary, s.matched_skills, s.ai_score, s.override_score,
                   s.effective_score, s.tier, s.status_badge,
                   s.has_prompt_injection, s.knockout_failed, s.model_mode,
                   s.pipeline_stage,
                   jsonb_array_length(COALESCE(s.interview_questions, '[]'::jsonb)) AS question_count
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
            pipeline_stage=r["pipeline_stage"] or "screened",
            has_interview_questions=int(r["question_count"] or 0) > 0,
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


@router.post(
    "/{job_id}/recalculate",
    summary="调整四维权重并实时重算候选人分数",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "更新目标岗位的四维评估权重，并在同一数据库事务内利用已持久化的四维原始分重新计算全部候选人的 AI 总分与推荐档位（无需再次消耗大模型 Token）：\n"
        "- **任务互斥锁**：若该岗位存在 `queued` 或 `running` 状态的批处理任务，拒绝并发重算并返回 `HTTP 409 TASK_CONFLICT`；\n"
        "- **保留人工校准分 (`preserveOverrides=true`)**：保留原有 `overrideScore`，仅更新 `aiScore` 并将状态微标置为 `rule_changed` 提示复核；\n"
        "- **清空人工校准分 (`preserveOverrides=false`)**：重置 `overrideScore` 为空、恢复新 AI 档位，并强制记入不可篡改审计日志（`score_override_reset`）；\n"
        "- 一票否决硬门槛未通过的候选人重算后依然强制封顶 `<= 50` 分。"
    ),
    response_model=CandidateFeedResponse,
    response_description="重算完成并重新排序后的最新岗位看板聚合数据",
    responses=build_error_responses(
        401,
        403,
        404,
        409,
        422,
        503,
        overrides={
            404: ("岗位不存在或 UUID 非法", "岗位不存在", "JOB_NOT_FOUND"),
            409: ("当前岗位存在进行中的批处理任务", "当前岗位存在运行中的批处理或重算任务，请稍后再试", "TASK_CONFLICT"),
        },
    ),
)
async def recalculate_job_weights(
    job_id: str = ApiPath(
        ...,
        description="目标招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    body: RecalculateWeightsRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> CandidateFeedResponse:
    """更新岗位四维权重并事务性重算全岗位候选人总分与档位。"""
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
                    INSERT INTO pii_audit_logs (job_id, action, role_mode, operator_user_id, operator_name, view_epoch, reason, details)
                    VALUES ($1, 'score_override_reset', $2, $3, $4, $5, '规则重算清空人工校准分', $6::jsonb)
                    """,
                    jid,
                    ctx.role_mode,
                    ctx.operator_uuid,
                    ctx.operator_label,
                    ctx.view_epoch,
                    json.dumps({"weights": weights.model_dump()}, ensure_ascii=False),
                )

    await cache_client.delete(f"hirejudge:job:{job_id}:profile")
    return await get_candidate_feed(job_id, ctx)


@router.post(
    "/{job_id}/export",
    summary="导出候选人评估排名 Excel 报表",
    description=(
        "将选中的候选人评估记录按生效总分降序导出为 `.xlsx` 电子表格（内置 Excel 公式注入防护，所有 `= / + / - / @` 开头单元格自动前置单引号转义）。\n\n"
        "### 双模式导出权限\n"
        "- **脱敏导出 (`includeUnmaskedPii=false`)**：任意视角均可调用，导出列为：候选人代号、脱敏称呼、脱敏手机、院校与学历、AI共识分、人工校准分、生效总分、推荐档位、校准理由、AI评估摘要；\n"
        "- **解敏导出 (`includeUnmaskedPii=true`)**：**仅限 HR 管理员视角**（否则返回 `HTTP 403 FORBIDDEN_UNMASKED_EXPORT`），实时从 AES-GCM 金库解密姓名、电话、邮箱（**永不导出身份证号**），并强制写入只追加审计日志 `export_unmasked_excel`。"
    ),
    response_description="二进制 Excel 工作簿文件流（`hirejudge_export.xlsx`）",
    responses={
        200: {
            "description": "导出成功，返回 Excel 2007+ 二进制文件流",
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        },
        **build_error_responses(
            403,
            404,
            422,
            503,
            overrides={
                403: ("盲筛视角禁止导出解敏实名 Excel", "解敏全量导出仅限 HR 管理员权限执行", "FORBIDDEN_UNMASKED_EXPORT"),
                422: ("未找到匹配的可导出候选人记录", "未找到符合条件的导出候选人记录", "EMPTY_EXPORT"),
            },
        ),
    },
)
async def export_candidates_excel(
    job_id: str = ApiPath(
        ...,
        description="目标招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    body: ExportExcelRequest = ...,
    ctx: RequestContext = Depends(get_request_context),
) -> StreamingResponse:
    """导出选中候选人的评估排名 Excel 报表（支持脱敏/解敏双模式与公式注入防护）。"""
    if body.include_unmasked_pii and not ctx.is_admin:
        raise HireJudgeError(403, "解敏全量导出仅限 HR 管理员权限执行", "FORBIDDEN_UNMASKED_EXPORT")

    jid = _validate_uuid(job_id)
    cand_uuids = [_validate_uuid(cid, "candidateId") for cid in body.candidate_ids]
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        await assert_job_accessible(conn, ctx, jid)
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


class JobStatusUpdateRequest(CamelModel):
    status: Literal["active", "draft", "archived"] = Field(..., description="目标岗位状态")


class JobStatusUpdateResponse(CamelModel):
    id: str = Field(..., description="岗位 UUID")
    title: str = Field(..., description="岗位名称")
    status: Literal["active", "draft", "archived"] = Field(..., description="更新后的岗位状态")


@router.post(
    "/{job_id}/status",
    summary="更新招聘岗位生命周期状态",
    description="仅限 HR 管理员视角调用：将岗位状态在 `active`、`draft`、`archived` 之间切换（亦服务于智能体建岗撤销补偿）。",
    response_model=JobStatusUpdateResponse,
    responses=build_error_responses(401, 403, 404, 422),
)
async def update_job_status(
    body: JobStatusUpdateRequest,
    job_id: str = ApiPath(..., description="目标岗位 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> JobStatusUpdateResponse:
    new_status = body.status
    try:
        jid = UUID(job_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 job_id UUID 格式", "INVALID_UUID") from exc
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE jobs SET status = $2, updated_at = NOW() WHERE id = $1 RETURNING id::text AS id, title, status",
            jid,
            new_status,
        )
    if row is None:
        raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
    await cache_client.delete(f"hirejudge:job:{row['id']}:profile")
    return JobStatusUpdateResponse(id=row["id"], title=row["title"], status=row["status"])


class JobDeleteResponse(CamelModel):
    """彻底删除已归档岗位回执。"""

    id: str = Field(..., description="已删除岗位 UUID")
    title: str = Field(..., description="已删除岗位名称")
    deleted_resumes: int = Field(default=0, description="同步清理的关联简历数量")


@router.delete(
    "/{job_id}",
    summary="彻底删除已归档岗位",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "安全约束：仅允许彻底删除已处于 `archived`（已归档）状态且无运行中任务的岗位，将在单事务内按外键依赖顺序级联清理该岗位下的简历、评分、发件、Offer 与隔离区记录（合规审计日志保留不可篡改）。"
    ),
    response_model=JobDeleteResponse,
    responses=build_error_responses(401, 403, 404, 409),
)
async def delete_archived_job(
    job_id: str = ApiPath(..., description="目标已归档岗位 UUID"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> JobDeleteResponse:
    """单事务安全彻底删除已归档岗位及其关联业务记录。"""
    jid = _validate_uuid(job_id)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            job_row = await conn.fetchrow(
                "SELECT id, title, status FROM jobs WHERE id = $1 FOR UPDATE",
                jid,
            )
            if job_row is None:
                raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
            if job_row["status"] != "archived":
                raise HireJudgeError(
                    409,
                    "请先归档该岗位，再执行彻底删除操作",
                    "JOB_NOT_ARCHIVED",
                )

            running = await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM background_tasks WHERE job_id = $1 AND status IN ('queued', 'running'))",
                jid,
            )
            if running:
                raise HireJudgeError(
                    409,
                    "该岗位存在运行中的批处理任务，请等待完成后再删除",
                    "TASK_CONFLICT",
                )

            deleted_resumes = int(
                await conn.fetchval("SELECT COUNT(*) FROM resumes WHERE job_id = $1", jid) or 0
            )
            # 按严格外键依赖顺序清理子表（不触碰只追加的 pii_audit_logs 合规审计表）
            await conn.execute("DELETE FROM offer_records WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM email_outbox_logs WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM talent_pool_entries WHERE source_job_id = $1", jid)
            await conn.execute("DELETE FROM batch_task_items WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM background_tasks WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM screenings WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM resumes WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM quarantined_documents WHERE job_id = $1", jid)
            await conn.execute("DELETE FROM jobs WHERE id = $1", jid)

    await cache_client.delete(f"hirejudge:job:{jid}:profile")
    return JobDeleteResponse(
        id=str(jid),
        title=str(job_row["title"]),
        deleted_resumes=deleted_resumes,
    )
