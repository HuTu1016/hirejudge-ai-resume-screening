"""
企业人才库沉淀与跨岗位 pgvector 语义向量复捞路由：
彻底解决“淘汰简历沉底吃灰”痛点：
- 初筛/面试淘汰候选人自动沉淀至 talent_pool_entries；
- 新建或切换目标岗位时，利用 PostgreSQL pgvector (BAAI/bge-small-zh-v1.5 512 维向量) 自动召回高匹配历史遗珠；
- 支持一键复捞至新岗位，自动克隆加密 PII 金库、重跑四智能体按新岗位重新评分建档并写入只追加审计日志。
"""

import hashlib
import json
from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath, Query

from agents.graph import run_screening_graph
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_TALENT_POOL, build_error_responses
from core.security import RequestContext, load_candidates_pii_map, require_hr_admin
from db.pool import get_db_pool
from pipeline.embedder import embed_text_512
from pipeline.parser import chunk_sanitized_resume
from schemas.hirejudge import (
    DimensionWeights,
    JobProfile,
    ReviveTalentRequest,
    ReviveTalentResponse,
    TalentPoolItem,
    TalentPoolRecommendItem,
)

router = APIRouter(prefix="/talent-pool", tags=[TAG_TALENT_POOL])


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


@router.get(
    "",
    summary="查询企业人才库沉淀档案列表",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "查看所有由初筛淘汰、面试淘汰或手动沉淀进入企业人才库的候选人画像，支持按关键词（能力/院校/摘要）与淘汰阶段筛选。"
    ),
    response_model=list[TalentPoolItem],
    response_description="按更新时间倒序排列的企业人才库列表",
    responses=build_error_responses(401, 403, 503),
)
async def list_talent_pool(
    keyword: str = Query(default="", description="可选关键词（匹配候选人姓名、技能标签、院校、摘要或系统编号）"),
    stage: str | None = Query(default=None, description="可选淘汰来源筛选：`screening` / `interview` / `manual`"),
    limit: int = Query(default=60, ge=1, le=200, description="返回最大条数"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[TalentPoolItem]:
    """查询企业人才库全部沉淀记录。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT tp.id::text, tp.resume_id::text, tp.source_job_id::text,
                   j.title AS source_job_title, tp.candidate_code, tp.school_plaintext,
                   tp.matched_skills, tp.ai_summary, tp.last_score, tp.eliminated_stage,
                   tp.elimination_reason, tp.tags, tp.status,
                   tp.revived_to_job_id::text, tp.created_at::text
            FROM talent_pool_entries tp
            JOIN jobs j ON j.id = tp.source_job_id
            ORDER BY tp.updated_at DESC
            LIMIT $1
            """,
            limit,
        )
        pii_map = await load_candidates_pii_map(conn, [r["resume_id"] for r in rows])

    kw = keyword.strip().lower()
    items: list[TalentPoolItem] = []
    for r in rows:
        if stage and r["eliminated_stage"] != stage:
            continue
        skills = [str(x) for x in (_parse_json(r["matched_skills"], []) or [])]
        tags = [str(x) for x in (_parse_json(r["tags"], []) or [])]
        real_name = pii_map.get(str(r["resume_id"]), {}).get("PERSON")
        haystack = " ".join([real_name or "", r["candidate_code"], r["school_plaintext"], r["ai_summary"], " ".join(skills), " ".join(tags)]).lower()
        if kw and kw not in haystack:
            continue
        items.append(
            TalentPoolItem(
                id=r["id"],
                resume_id=r["resume_id"],
                source_job_id=r["source_job_id"],
                source_job_title=r["source_job_title"] or "",
                candidate_code=r["candidate_code"],
                real_name=real_name,
                school_plaintext=r["school_plaintext"],
                matched_skills=skills,
                ai_summary=r["ai_summary"],
                last_score=float(r["last_score"]),
                eliminated_stage=r["eliminated_stage"],
                elimination_reason=r["elimination_reason"] or "",
                tags=tags,
                status=r["status"],
                revived_to_job_id=r["revived_to_job_id"],
                created_at=r["created_at"],
            )
        )
    return items


@router.get(
    "/recommend",
    summary="跨岗位 pgvector 向量智能召回历史淘汰人才",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "传入目标岗位 `targetJobId`，后端使用本地 ONNX `BAAI/bge-small-zh-v1.5` 生成岗位 JD 512 维语义向量，"
        "在 PostgreSQL `pgvector` 中与企业人才库候选人的 `resume_chunks.embedding` 计算最大余弦相似度并结合技能重合度排序，"
        "自动发掘历史淘汰但高度契合新岗位的遗珠人才。"
    ),
    response_model=list[TalentPoolRecommendItem],
    response_description="按跨岗位语义匹配度降序排列的推荐复活人才列表",
    responses=build_error_responses(401, 403, 404, 503),
)
async def recommend_talent_for_job(
    target_job_id: str = Query(..., alias="targetJobId", description="需要寻访人才的目标岗位 UUID"),
    top_k: int = Query(default=10, ge=1, le=50, description="最多返回的推荐人才数（1~50）"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[TalentPoolRecommendItem]:
    """利用 pgvector BGE-512 语义向量为目标新岗位跨岗推荐企业人才库历史遗珠。"""
    tjid = _parse_uuid(target_job_id, "targetJobId")
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", tjid)
        if not job_row:
            raise HireJudgeError(404, "目标岗位不存在", "JOB_NOT_FOUND")

        criteria = _parse_json(job_row["structured_criteria"], {}) or {}
        target_caps = [str(x) for x in (criteria.get("required_skills", []) + criteria.get("preferred_skills", []))]
        jd_query_text = f"{job_row['title']} {job_row['description']} {' '.join(target_caps)}".strip()
        q_vec, _ = embed_text_512(jd_query_text)
        vec_literal = "[" + ",".join(f"{x:.6f}" for x in q_vec) + "]"

        rows = await conn.fetch(
            """
            SELECT tp.id::text, tp.resume_id::text, tp.source_job_id::text,
                   j.title AS source_job_title, tp.candidate_code, tp.school_plaintext,
                   tp.matched_skills, tp.ai_summary, tp.last_score, tp.eliminated_stage,
                   tp.elimination_reason, tp.tags, tp.status,
                   tp.revived_to_job_id::text, tp.created_at::text,
                   COALESCE(MAX(1 - (rc.embedding <=> $1::vector)), 0.45) AS max_cosine
            FROM talent_pool_entries tp
            JOIN jobs j ON j.id = tp.source_job_id
            LEFT JOIN resume_chunks rc ON rc.resume_id = tp.resume_id AND rc.embedding IS NOT NULL
            WHERE tp.status = 'active'
            GROUP BY tp.id, j.title
            ORDER BY max_cosine DESC, tp.last_score DESC
            LIMIT $2
            """,
            vec_literal,
            top_k,
        )
        pii_map = await load_candidates_pii_map(conn, [r["resume_id"] for r in rows])

    target_cap_lower = {c.lower(): c for c in target_caps}
    recs: list[TalentPoolRecommendItem] = []
    for r in rows:
        skills = [str(x) for x in (_parse_json(r["matched_skills"], []) or [])]
        tags = [str(x) for x in (_parse_json(r["tags"], []) or [])]
        overlap = [target_cap_lower[s.lower()] for s in skills if s.lower() in target_cap_lower]
        raw_cos = max(0.0, min(1.0, float(r["max_cosine"] or 0.0)))
        bonus = min(0.15, len(overlap) * 0.04)
        sim_score = round(min(99.0, max(35.0, (raw_cos + bonus) * 100.0)), 1)
        overlap_text = f"命中新岗位能力：{'、'.join(overlap[:4])}" if overlap else "语义履历背景与新岗位职责高度相近"
        reason = f"与「{job_row['title']}」语义匹配度 {sim_score:.1f}%（{overlap_text}）"

        recs.append(
            TalentPoolRecommendItem(
                id=r["id"],
                resume_id=r["resume_id"],
                source_job_id=r["source_job_id"],
                source_job_title=r["source_job_title"] or "",
                candidate_code=r["candidate_code"],
                real_name=pii_map.get(str(r["resume_id"]), {}).get("PERSON"),
                school_plaintext=r["school_plaintext"],
                matched_skills=skills,
                ai_summary=r["ai_summary"],
                last_score=float(r["last_score"]),
                eliminated_stage=r["eliminated_stage"],
                elimination_reason=r["elimination_reason"] or "",
                tags=tags,
                status=r["status"],
                revived_to_job_id=r["revived_to_job_id"],
                created_at=r["created_at"],
                similarity_score=sim_score,
                recommend_reason=reason,
            )
        )

    recs.sort(key=lambda x: x.similarity_score, reverse=True)
    return recs


@router.post(
    "/{entry_id}/revive",
    summary="一键复捞历史人才至目标新岗位并重新评分",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "将企业人才库中的历史候选人一键复捞进入目标新岗位：\n"
        "1. 在目标新岗位原子分配新匿名代号 `CAND-XXX`，无损复制其脱敏全文与 AES-GCM 加密隐私金库；\n"
        "2. 针对新岗位规则重新执行 LangGraph 四智能体评估与 5 道 P0 级面试题生成；\n"
        "3. 标记原人才库条目为 `revived` 并在 `pii_audit_logs` 落盘 `talent_pool_revive` 审计记录。"
    ),
    response_model=ReviveTalentResponse,
    response_description="复捞成功并在新岗位新建档的候选人编号与新 AI 评估分",
    responses=build_error_responses(401, 403, 404, 409, 503),
)
async def revive_talent_to_job(
    entry_id: str = ApiPath(..., description="企业人才库记录 UUID"),
    body: ReviveTalentRequest = ...,
    ctx: RequestContext = Depends(require_hr_admin),
) -> ReviveTalentResponse:
    """将企业人才库候选人一键复捞至目标新岗位，复制加密金库并重新评分。"""
    eid = _parse_uuid(entry_id, "entryId")
    tjid = _parse_uuid(body.target_job_id, "targetJobId")
    pool = await get_db_pool()

    # 1. 读取原人才库、原简历与目标岗位上下文（不把 LLM 评估包在数据库事务内）
    async with pool.acquire() as conn:
        tp_row = await conn.fetchrow("SELECT * FROM talent_pool_entries WHERE id = $1", eid)
        if not tp_row:
            raise HireJudgeError(404, "人才库记录不存在", "TALENT_ENTRY_NOT_FOUND")
        src_resume = await conn.fetchrow("SELECT * FROM resumes WHERE id = $1", tp_row["resume_id"])
        if not src_resume:
            raise HireJudgeError(404, "原始简历记录不存在", "CANDIDATE_NOT_FOUND")
        target_job = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", tjid)
        if not target_job:
            raise HireJudgeError(404, "目标岗位不存在", "JOB_NOT_FOUND")
        vault_rows = await conn.fetch(
            """
            SELECT placeholder, entity_type, is_primary_contact, nonce, ciphertext, value_hash
            FROM candidate_pii_vault
            WHERE resume_id = $1
            """,
            src_resume["id"],
        )
        # 防重复复捞到同一岗位
        revive_hash = hashlib.sha256(f"revive:{src_resume['content_hash']}:{tjid}".encode("utf-8")).hexdigest()
        existing = await conn.fetchval(
            """
            SELECT id FROM resumes
            WHERE job_id = $1 AND is_archived = FALSE
              AND (content_hash = $2 OR content_hash = $3)
            LIMIT 1
            """,
            tjid,
            src_resume["content_hash"],
            revive_hash,
        )
        if existing:
            raise HireJudgeError(409, "该候选人已存在于目标岗位候选人池中，无需重复复捞", "ALREADY_IN_TARGET_JOB")

    criteria = _parse_json(target_job["structured_criteria"], {}) or {}
    hard_filters = _parse_json(target_job["hard_filters"], {}) or {}
    weights_raw = _parse_json(target_job["scoring_weights"], {}) or {}
    redlines = _parse_json(target_job["redline_keywords"], []) or []
    caps = [str(x) for x in (criteria.get("required_skills", []) + criteria.get("preferred_skills", []))]
    job_profile = JobProfile(
        id=str(target_job["id"]),
        title=target_job["title"],
        capabilities=caps,
        weights=DimensionWeights(
            skill=float(weights_raw.get("skill", 45)),
            project=float(weights_raw.get("project", 25)),
            experience=float(weights_raw.get("experience", 15)),
            education=float(weights_raw.get("education", 15)),
        ),
        hard_gates_summary=str(hard_filters.get("summary", "")),
        redline_keywords=[str(x) for x in redlines],
        vector_degraded=bool(target_job["vector_degraded"]),
    )

    sanitized_text = str(src_resume["sanitized_full_text"] or "")
    chunks = chunk_sanitized_resume(sanitized_text)
    graph_res = await run_screening_graph(
        job=job_profile,
        sanitized_text=sanitized_text,
        chunks=chunks,
        risk_redline_hits=[],
        model_mode="1M",
    )

    # 2. 在事务内写入新岗位简历、复制加密 PII 金库、写入新向量切片与新评估分
    async with pool.acquire() as conn:
        async with conn.transaction():
            new_code = await conn.fetchval(
                """
                UPDATE jobs
                SET next_candidate_seq = next_candidate_seq + 1
                WHERE id = $1
                RETURNING 'CAND-' || LPAD(next_candidate_seq::TEXT, 3, '0')
                """,
                tjid,
            )
            new_resume_id = await conn.fetchval(
                """
                INSERT INTO resumes (
                    job_id, candidate_code, file_name, file_type, file_size_bytes, parse_source,
                    content_hash, candidate_identity_hash, masked_display_profile,
                    school_plaintext, education_plaintext, sanitized_full_text, sanitized_sections
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, $13::jsonb)
                RETURNING id
                """,
                tjid,
                new_code,
                src_resume["file_name"],
                src_resume["file_type"],
                int(src_resume["file_size_bytes"]),
                src_resume["parse_source"],
                revive_hash,
                src_resume["candidate_identity_hash"],
                json.dumps(_parse_json(src_resume["masked_display_profile"], {}) or {}, ensure_ascii=False),
                graph_res["school_plaintext"],
                graph_res["education_plaintext"],
                sanitized_text,
                json.dumps(graph_res["sanitized_resume_sections"], ensure_ascii=False),
            )

            for vr in vault_rows:
                await conn.execute(
                    """
                    INSERT INTO candidate_pii_vault (
                        resume_id, placeholder, entity_type, is_primary_contact, nonce, ciphertext, value_hash
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    ON CONFLICT (resume_id, placeholder) DO NOTHING
                    """,
                    new_resume_id,
                    vr["placeholder"],
                    vr["entity_type"],
                    vr["is_primary_contact"],
                    bytes(vr["nonce"]),
                    bytes(vr["ciphertext"]),
                    vr["value_hash"],
                )

            for ch in chunks:
                vec_512, _ = embed_text_512(ch.chunk_text)
                vec_literal = "[" + ",".join(f"{x:.6f}" for x in vec_512) + "]"
                await conn.execute(
                    """
                    INSERT INTO resume_chunks (
                        resume_id, chunk_index, page_number, section_type, chunk_text, char_start, char_end, embedding
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::vector)
                    """,
                    new_resume_id,
                    ch.chunk_index,
                    ch.page_number,
                    ch.section_type,
                    ch.chunk_text,
                    ch.char_start,
                    ch.char_end,
                    vec_literal,
                )

            await conn.execute(
                """
                INSERT INTO screenings (
                    resume_id, job_id, model_mode, knockout_failed, failed_dealbreakers,
                    has_prompt_injection, payload_sanitized_diff, ai_score, tier, status_badge,
                    dimension_scores, dimension_breakdown, matched_skills, ai_summary,
                    recommend_reasons, risk_points, jury_status, model_disagreements,
                    interview_questions, pipeline_stage
                )
                VALUES (
                    $1, $2, '1M', $3, $4::jsonb,
                    $5, $6, $7, $8, $9,
                    $10::jsonb, $11::jsonb, $12::jsonb, $13,
                    $14::jsonb, $15::jsonb, $16, $17::jsonb,
                    $18::jsonb, 'screened'
                )
                """,
                new_resume_id,
                tjid,
                graph_res["knockout_failed"],
                json.dumps(graph_res["failed_dealbreakers"], ensure_ascii=False),
                graph_res["has_prompt_injection"],
                graph_res["payload_sanitized_diff"],
                graph_res["ai_score"],
                graph_res["tier"],
                graph_res["status_badge"],
                json.dumps(graph_res["dimension_scores"], ensure_ascii=False),
                json.dumps(graph_res["dimension_breakdown"], ensure_ascii=False),
                json.dumps(graph_res["matched_skills"], ensure_ascii=False),
                graph_res["ai_summary"],
                json.dumps(graph_res["recommend_reasons"], ensure_ascii=False),
                json.dumps(graph_res["risk_points"], ensure_ascii=False),
                graph_res["jury_status"],
                json.dumps(graph_res["model_disagreements"], ensure_ascii=False)
                if graph_res["model_disagreements"] is not None
                else None,
                json.dumps(graph_res.get("interview_questions", []), ensure_ascii=False),
            )

            await conn.execute(
                """
                UPDATE talent_pool_entries
                SET status = 'revived',
                    revived_to_job_id = $2,
                    revived_resume_id = $3
                WHERE id = $1
                """,
                eid,
                tjid,
                new_resume_id,
            )

            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, 'talent_pool_revive', $3, $4, 'HR 从企业人才库一键跨岗复捞候选人', $5::jsonb)
                """,
                tjid,
                new_code,
                ctx.role_mode,
                ctx.view_epoch,
                json.dumps(
                    {
                        "sourceEntryId": str(eid),
                        "sourceCandidateCode": tp_row["candidate_code"],
                        "newAiScore": graph_res["ai_score"],
                    },
                    ensure_ascii=False,
                ),
            )

    return ReviveTalentResponse(
        entry_id=str(eid),
        target_job_id=str(tjid),
        new_candidate_id=str(new_resume_id),
        new_candidate_code=new_code,
        ai_score=float(graph_res["ai_score"]),
        tier=graph_res["tier"],
    )
