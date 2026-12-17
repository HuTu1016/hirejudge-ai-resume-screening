import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import UUID

_BATCH_LOCKS: dict[UUID, asyncio.Lock] = {}

from agents.graph import run_screening_graph
from agents.llm_client import (
    call_llm_json_with_model,
    get_free_quota_status,
    is_llm_configured,
)
from core.config import get_settings
from core.exceptions import AllFreeModelsExhaustedError
from core.security import decrypt_pii
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.deep_review import maybe_run_deep_review
from pipeline.embedder import embed_text_512
from pipeline.parser import chunk_sanitized_resume, parse_resume_file
from pipeline.pii_vault import VaultEntry, desensitize_resume_text, infer_candidate_name_hint
from pipeline.scoring import arbitrate_three_models
from schemas.hirejudge import DimensionWeights, JobProfile


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


def _build_job_profile(row: dict[str, Any]) -> JobProfile:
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


def _compute_identity_hash(vault_entries: list[VaultEntry]) -> str | None:
    primary_map: dict[str, str] = {}
    for entry in vault_entries:
        if entry.is_primary_contact and entry.entity_type in ("PERSON", "PHONE", "EMAIL"):
            if entry.entity_type not in primary_map:
                primary_map[entry.entity_type] = decrypt_pii(entry.nonce, entry.ciphertext).strip().lower()

    person = primary_map.get("PERSON", "")
    contact = primary_map.get("PHONE") or primary_map.get("EMAIL") or ""
    if not person and not contact:
        return None
    raw_key = f"{person}|{contact}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


async def _load_safety_words(conn: Any, job_profile: JobProfile) -> tuple[list[str], list[str]]:
    rule_rows = await conn.fetch(
        "SELECT rule_track, keyword FROM privacy_mask_rules WHERE enabled = TRUE"
    )
    custom_mask_words = [
        r["keyword"] for r in rule_rows if r["rule_track"] == "privacy_mask"
    ]
    redline_words = list(job_profile.redline_keywords)
    for r in rule_rows:
        if r["rule_track"] == "risk_redline" and r["keyword"] not in redline_words:
            redline_words.append(r["keyword"])
    return custom_mask_words, redline_words


async def process_single_batch_item(
    conn: Any,
    job_profile: JobProfile,
    item_row: dict[str, Any],
    custom_mask_words: list[str],
    redline_words: list[str],
    force_overwrite_target_id: UUID | None = None,
    skip_resume_gate: bool = False,
) -> None:
    item_id: UUID = item_row["id"]
    batch_id: UUID = item_row["batch_id"]
    job_id: UUID = item_row["job_id"]
    filename: str = item_row["original_filename"]
    stored_path = Path(item_row["stored_file_path"] or "")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
    if ext not in ("pdf", "docx", "txt"):
        ext = "txt"

    await conn.execute(
        "UPDATE batch_task_items SET stage = 'ocr_parsing', progress = 30 WHERE id = $1",
        item_id,
    )

    if not stored_path.exists():
        await conn.execute(
            """
            UPDATE batch_task_items
            SET stage = 'timeout_failed', progress = 100, error_message = '原始上传文件不存在或已被清理'
            WHERE id = $1
            """,
            item_id,
        )
        return

    file_size = max(1, min(stored_path.stat().st_size, 10485760))
    parse_res = await parse_resume_file(stored_path, ext)

    quarantine_code = parse_res.quarantine_reason
    quarantine_text = parse_res.error_detail
    if quarantine_code is None and parse_res.effective_char_count < 30:
        quarantine_code = "not_a_resume"
        quarantine_text = "文档有效字数过少或未识别到有效简历结构，已移入隔离区"

    # 非强制重筛且文档无效/加密/非简历：直接隔离进 quarantined_documents，绝不占用 CAND-001 序号
    if quarantine_code is not None and not skip_resume_gate:
        reason_code = quarantine_code
        reason_text = quarantine_text or "文档解析失败或未达有效简历门槛"
        masked_fname = f"{item_row['display_code']}_隔离文档.{ext}"
        await conn.execute(
            """
            INSERT INTO quarantined_documents (job_id, source_batch_id, masked_filename, stored_file_path, reason_code, reason_text)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            job_id,
            batch_id,
            masked_fname,
            str(stored_path),
            reason_code,
            reason_text,
        )
        await conn.execute(
            """
            UPDATE batch_task_items
            SET stage = 'completed', progress = 100, error_message = $2
            WHERE id = $1
            """,
            item_id,
            reason_text,
        )
        return

    usable_text = parse_res.raw_text.strip() or f"强制重筛文档 ({item_row['display_code']})"

    await conn.execute(
        "UPDATE batch_task_items SET stage = 'pii_masking', progress = 55 WHERE id = $1",
        item_id,
    )

    name_hint = infer_candidate_name_hint(usable_text, item_row.get("original_filename"))
    desens = desensitize_resume_text(
        raw_text=usable_text,
        custom_mask_words=custom_mask_words,
        redline_words=redline_words,
        candidate_name_hint=name_hint,
    )
    content_hash = hashlib.sha256(usable_text.encode("utf-8")).hexdigest()
    identity_hash = _compute_identity_hash(desens.vault_entries)

    # 检查是否存在同人冲突或重复提交（仅在未指定 force_overwrite_target_id 时检查）
    if force_overwrite_target_id is None:
        conflict_row = await conn.fetchrow(
            """
            SELECT id FROM resumes
            WHERE job_id = $1 AND is_archived = FALSE
              AND (content_hash = $2 OR ($3::char(64) IS NOT NULL AND candidate_identity_hash = $3))
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            job_id,
            content_hash,
            identity_hash,
        )
        if conflict_row:
            await conn.execute(
                """
                UPDATE batch_task_items
                SET stage = 'person_conflict',
                    progress = 60,
                    conflict_target_candidate_id = $2,
                    error_message = '检测到同一候选人历史简历记录，请决断覆盖重评或保留旧版'
                WHERE id = $1
                """,
                item_id,
                conflict_row["id"],
            )
            return

    await conn.execute(
        "UPDATE batch_task_items SET stage = 'scoring', progress = 80 WHERE id = $1",
        item_id,
    )

    chunks = chunk_sanitized_resume(desens.sanitized_text)
    model_mode_used = "1M"
    review_trace: dict[str, Any] = {"triggered": False, "rulesHit": []}
    try:
        graph_res = await run_screening_graph(
            job=job_profile,
            sanitized_text=desens.sanitized_text,
            chunks=chunks,
            risk_redline_hits=desens.risk_redline_hits,
            model_mode="1M",
        )
        dr_out = await maybe_run_deep_review(
            file_path=stored_path,
            file_ext=ext,
            job_profile=job_profile,
            parse_res=parse_res,
            desens=desens,
            chunks=chunks,
            graph_res=graph_res,
            custom_mask_words=custom_mask_words,
            redline_words=redline_words,
            inline_3m=False,
        )
        parse_res = dr_out.parse_res
        desens = dr_out.desens
        chunks = dr_out.chunks
        graph_res = dr_out.graph_res
        model_mode_used = dr_out.model_mode
        review_trace = dr_out.review_trace
    except AllFreeModelsExhaustedError as exc:
        await conn.execute(
            """
            UPDATE batch_task_items
            SET stage = 'timeout_failed', progress = 100, error_message = $2
            WHERE id = $1
            """,
            item_id,
            exc.detail,
        )
        raise

    if graph_res.get("vector_degraded"):
        await conn.execute(
            "UPDATE jobs SET vector_degraded = TRUE WHERE id = $1",
            job_id,
        )

    if force_overwrite_target_id is not None:
        resume_id = force_overwrite_target_id
        await conn.execute(
            """
            UPDATE resumes
            SET file_name = $2,
                file_type = $3,
                file_size_bytes = $4,
                parse_source = $5,
                content_hash = $6,
                candidate_identity_hash = $7,
                masked_display_profile = $8::jsonb,
                school_plaintext = $9,
                education_plaintext = $10,
                sanitized_full_text = $11,
                sanitized_sections = $12::jsonb
            WHERE id = $1
            """,
            resume_id,
            filename,
            ext,
            file_size,
            parse_res.parse_source,
            content_hash,
            identity_hash,
            json.dumps(desens.masked_display_profile, ensure_ascii=False),
            graph_res["school_plaintext"],
            graph_res["education_plaintext"],
            desens.sanitized_text,
            json.dumps(graph_res["sanitized_resume_sections"], ensure_ascii=False),
        )
        await conn.execute("DELETE FROM candidate_pii_vault WHERE resume_id = $1", resume_id)
        await conn.execute("DELETE FROM resume_chunks WHERE resume_id = $1", resume_id)
    else:
        cand_code = await conn.fetchval(
            """
            UPDATE jobs
            SET next_candidate_seq = next_candidate_seq + 1
            WHERE id = $1
            RETURNING 'CAND-' || LPAD(next_candidate_seq::TEXT, 3, '0')
            """,
            job_id,
        )
        resume_id = await conn.fetchval(
            """
            INSERT INTO resumes (
                job_id, candidate_code, file_name, file_type, file_size_bytes, parse_source,
                content_hash, candidate_identity_hash, masked_display_profile,
                school_plaintext, education_plaintext, sanitized_full_text, sanitized_sections
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, $13::jsonb)
            RETURNING id
            """,
            job_id,
            cand_code,
            filename,
            ext,
            file_size,
            parse_res.parse_source,
            content_hash,
            identity_hash,
            json.dumps(desens.masked_display_profile, ensure_ascii=False),
            graph_res["school_plaintext"],
            graph_res["education_plaintext"],
            desens.sanitized_text,
            json.dumps(graph_res["sanitized_resume_sections"], ensure_ascii=False),
        )

    # 写入 AES-GCM 隐私加密金库
    for ve in desens.vault_entries:
        val_hash = hashlib.sha256(ve.ciphertext).hexdigest()
        await conn.execute(
            """
            INSERT INTO candidate_pii_vault (
                resume_id, placeholder, entity_type, is_primary_contact, nonce, ciphertext, value_hash
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (resume_id, placeholder) DO NOTHING
            """,
            resume_id,
            ve.placeholder,
            ve.entity_type,
            ve.is_primary_contact,
            ve.nonce,
            ve.ciphertext,
            val_hash,
        )

    # 写入 pgvector 512维切片表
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
            resume_id,
            ch.chunk_index,
            ch.page_number,
            ch.section_type,
            ch.chunk_text,
            ch.char_start,
            ch.char_end,
            vec_literal,
        )

    # 写入或更新 screenings 评估结果表（同步落盘 5 道多维度 P0 级面试题与规则深审轨迹）
    await conn.execute(
        """
        INSERT INTO screenings (
            resume_id, job_id, model_mode, knockout_failed, failed_dealbreakers,
            has_prompt_injection, payload_sanitized_diff, ai_score, tier, status_badge,
            dimension_scores, dimension_breakdown, matched_skills, ai_summary,
            recommend_reasons, risk_points, jury_status, model_disagreements,
            interview_questions, review_trace
        )
        VALUES (
            $1, $2, $19, $3, $4::jsonb,
            $5, $6, $7, $8, $9,
            $10::jsonb, $11::jsonb, $12::jsonb, $13,
            $14::jsonb, $15::jsonb, $16, $17::jsonb,
            $18::jsonb, $20::jsonb
        )
        ON CONFLICT (resume_id, job_id) DO UPDATE SET
            model_mode = EXCLUDED.model_mode,
            knockout_failed = EXCLUDED.knockout_failed,
            failed_dealbreakers = EXCLUDED.failed_dealbreakers,
            has_prompt_injection = EXCLUDED.has_prompt_injection,
            payload_sanitized_diff = EXCLUDED.payload_sanitized_diff,
            ai_score = EXCLUDED.ai_score,
            override_score = NULL,
            override_reason = NULL,
            tier = EXCLUDED.tier,
            status_badge = EXCLUDED.status_badge,
            dimension_scores = EXCLUDED.dimension_scores,
            dimension_breakdown = EXCLUDED.dimension_breakdown,
            matched_skills = EXCLUDED.matched_skills,
            ai_summary = EXCLUDED.ai_summary,
            recommend_reasons = EXCLUDED.recommend_reasons,
            risk_points = EXCLUDED.risk_points,
            jury_status = EXCLUDED.jury_status,
            model_disagreements = EXCLUDED.model_disagreements,
            interview_questions = EXCLUDED.interview_questions,
            review_trace = EXCLUDED.review_trace,
            version = screenings.version + 1
        """,
        resume_id,
        job_id,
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
        model_mode_used,
        json.dumps(review_trace, ensure_ascii=False),
    )

    final_stage = (
        "prompt_injection_locked"
        if graph_res["has_prompt_injection"]
        else "completed"
    )
    await conn.execute(
        """
        UPDATE batch_task_items
        SET stage = $2, progress = 100, result_resume_id = $3, error_message = NULL
        WHERE id = $1
        """,
        item_id,
        final_stage,
        resume_id,
    )


async def process_batch_task(batch_id: str | UUID, skip_resume_gate: bool = False) -> None:
    """异步执行整批简历解析、6+1 PII 金库脱敏、512维切片入库与 LangGraph 四智能体评分（幂等且并发安全）。"""
    bid = UUID(str(batch_id))
    lock = _BATCH_LOCKS.setdefault(bid, asyncio.Lock())
    async with lock:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            task_row = await conn.fetchrow("SELECT * FROM background_tasks WHERE id = $1", bid)
            if not task_row:
                return

            job_id: UUID = task_row["job_id"]
            job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", job_id)
            if not job_row:
                return

            job_profile = _build_job_profile(dict(job_row))
            custom_mask_words, redline_words = await _load_safety_words(conn, job_profile)

            await conn.execute(
                "UPDATE background_tasks SET status = 'running' WHERE id = $1",
                bid,
            )

            items = await conn.fetch(
                "SELECT * FROM batch_task_items WHERE batch_id = $1 ORDER BY created_at ASC",
                bid,
            )

            done_count = 0
            quota_exhausted_err: AllFreeModelsExhaustedError | None = None
            sem = asyncio.Semaphore(max(1, int(get_settings().batch_concurrency)))
            progress_lock = asyncio.Lock()

            pending_items: list[dict[str, Any]] = []
            for item in items:
                if item["stage"] in ("completed", "person_conflict", "prompt_injection_locked"):
                    done_count += 1
                else:
                    pending_items.append(dict(item))

            # 按文件内容哈希分为「首见唯一文件组（并发执行）」与「同批完全重复文件组（顺序执行以稳定触发冲突提示）」
            seen_hashes: set[str] = set()
            first_wave: list[dict[str, Any]] = []
            second_wave: list[dict[str, Any]] = []
            for it in pending_items:
                p = Path(it.get("stored_file_path") or "")
                fhash = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else str(it["id"])
                if fhash not in seen_hashes:
                    seen_hashes.add(fhash)
                    first_wave.append(it)
                else:
                    second_wave.append(it)

            async def _run_one(it_dict: dict[str, Any]) -> None:
                nonlocal done_count, quota_exhausted_err
                if quota_exhausted_err is not None:
                    return
                async with sem:
                    if quota_exhausted_err is not None:
                        return
                    async with pool.acquire() as item_conn:
                        try:
                            await process_single_batch_item(
                                conn=item_conn,
                                job_profile=job_profile,
                                item_row=it_dict,
                                custom_mask_words=custom_mask_words,
                                redline_words=redline_words,
                                skip_resume_gate=skip_resume_gate,
                            )
                        except AllFreeModelsExhaustedError as exc:
                            quota_exhausted_err = exc
                            return
                        async with progress_lock:
                            done_count += 1
                            await item_conn.execute(
                                "UPDATE background_tasks SET done_items = $2 WHERE id = $1",
                                bid,
                                done_count,
                            )
                    await cache_client.delete(f"hirejudge:batch:{bid}:status")

            if first_wave:
                await asyncio.gather(*(_run_one(it) for it in first_wave))
            for it in second_wave:
                if quota_exhausted_err is not None:
                    break
                await _run_one(it)

            if quota_exhausted_err is not None:
                for rem in pending_items:
                    await conn.execute(
                        """
                        UPDATE batch_task_items
                        SET stage = 'timeout_failed', progress = 100, error_message = $2
                        WHERE id = $1 AND stage NOT IN ('completed', 'person_conflict', 'prompt_injection_locked')
                        """,
                        rem["id"],
                        quota_exhausted_err.detail,
                    )

            if quota_exhausted_err is not None:
                await conn.execute(
                    """
                    UPDATE background_tasks
                    SET status = 'failed', error_message = $2
                    WHERE id = $1
                    """,
                    bid,
                    quota_exhausted_err.detail,
                )
            else:
                await conn.execute(
                    "UPDATE background_tasks SET status = 'completed' WHERE id = $1",
                    bid,
                )

        await cache_client.delete(f"hirejudge:batch:{bid}:status")


async def resolve_conflict_and_execute(
    batch_id: UUID,
    item_id: UUID,
    decision: str,
) -> dict[str, Any] | None:
    """处理同人冲突决断：overwrite_reassess 立即覆盖重评旧记录，keep_existing_skip 保留旧记录并跳过。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        item_row = await conn.fetchrow(
            "SELECT * FROM batch_task_items WHERE id = $1 AND batch_id = $2",
            item_id,
            batch_id,
        )
        if not item_row:
            return None

        if decision == "overwrite_reassess" and item_row["conflict_target_candidate_id"]:
            job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", item_row["job_id"])
            if job_row:
                job_profile = _build_job_profile(dict(job_row))
                custom_mask_words, redline_words = await _load_safety_words(conn, job_profile)
                await process_single_batch_item(
                    conn=conn,
                    job_profile=job_profile,
                    item_row=dict(item_row),
                    custom_mask_words=custom_mask_words,
                    redline_words=redline_words,
                    force_overwrite_target_id=item_row["conflict_target_candidate_id"],
                )
        else:
            await conn.execute(
                """
                UPDATE batch_task_items
                SET stage = 'completed', progress = 100, error_message = NULL
                WHERE id = $1
                """,
                item_id,
            )

        updated = await conn.fetchrow(
            """
            SELECT id, display_code, original_filename, stage, progress, conflict_target_candidate_id, error_message
            FROM batch_task_items
            WHERE id = $1
            """,
            item_id,
        )

    await cache_client.delete(f"hirejudge:batch:{batch_id}:status")
    return dict(updated) if updated else None


async def run_arbitration_for_candidates(
    batch_id: UUID,
    job_id: UUID,
    candidate_ids: list[UUID],
) -> None:
    """
    对选中候选人执行 3M 三模型盲评中位数仲裁：
    - 若已配置 DASHSCOPE_API_KEY，并发调用 jury_model_list 三个真实大模型评分；
    - 若未配置 API Key，使用三套不同视角权重（技能侧重 / 项目经验侧重 / 均衡基准）执行本地确定性三评委仲裁，并如实标注模型来源。
    """
    settings = get_settings()
    live_llm = is_llm_configured()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE background_tasks SET status = 'running' WHERE id = $1",
            batch_id,
        )
        job_row = await conn.fetchrow("SELECT * FROM jobs WHERE id = $1", job_id)
        job_profile = _build_job_profile(dict(job_row)) if job_row else None
        done = 0
        for cid in candidate_ids:
            s_row = await conn.fetchrow(
                """
                SELECT s.id, s.ai_score, s.tier, s.knockout_failed, s.has_prompt_injection,
                       s.status_badge, s.dimension_scores, r.sanitized_full_text
                FROM screenings s
                JOIN resumes r ON r.id = s.resume_id
                WHERE s.job_id = $1 AND s.resume_id = $2
                """,
                job_id,
                cid,
            )
            if s_row:
                dims = _parse_json(s_row["dimension_scores"], {}) or {}
                d_skill = float(dims.get("skill", s_row["ai_score"]))
                d_proj = float(dims.get("project", s_row["ai_score"]))
                d_exp = float(dims.get("experience", s_row["ai_score"]))
                d_edu = float(dims.get("education", s_row["ai_score"]))

                jury_outputs: list[dict[str, float | str]] = []
                if live_llm and job_profile:
                    quota_snapshot = await get_free_quota_status()
                    available_models: list[str] = list(quota_snapshot["availableFreeModels"])
                    if not available_models:
                        err = AllFreeModelsExhaustedError(quota_snapshot["freeModelPool"])
                        await conn.execute(
                            "UPDATE background_tasks SET status = 'failed', error_message = $2 WHERE id = $1",
                            batch_id,
                            err.detail,
                        )
                        raise err

                    prompt_sys = (
                        "你是智筛(HireJudge)盲评裁判。请根据脱敏简历与岗位要求输出 JSON："
                        '{"score": 0到100的综合评分}'
                    )
                    prompt_user = (
                        f"岗位：{job_profile.title} | 技能要求：{job_profile.capabilities}\n"
                        f"脱敏简历：\n{str(s_row['sanitized_full_text'])[:2500]}"
                    )
                    models = available_models[:3]
                    responses = await asyncio.gather(
                        *(
                            call_llm_json_with_model(
                                prompt_sys,
                                prompt_user,
                                preferred_model=m,
                                allow_rotation=False,
                            )
                            for m in models
                        ),
                        return_exceptions=True,
                    )
                    exhausted_exc: AllFreeModelsExhaustedError | None = None
                    used_models: set[str] = set()
                    for resp in responses:
                        if isinstance(resp, AllFreeModelsExhaustedError):
                            exhausted_exc = resp
                            continue
                        if isinstance(resp, tuple) and len(resp) == 2:
                            actual_model, data = resp
                            if isinstance(data, dict) and "score" in data:
                                try:
                                    sc = round(max(0.0, min(100.0, float(data["score"]))), 2)
                                    jury_outputs.append({"model": actual_model, "score": sc})
                                    used_models.add(actual_model)
                                except (TypeError, ValueError):
                                    pass

                    # 若部分模型刚好在本轮耗尽但池中仍有其他可用免费模型，则补位调用
                    if len(jury_outputs) < 3:
                        after_snapshot = await get_free_quota_status()
                        backup_models = [
                            m for m in after_snapshot["availableFreeModels"] if m not in used_models
                        ]
                        for bm in backup_models:
                            if len(jury_outputs) >= 3:
                                break
                            try:
                                b_res = await call_llm_json_with_model(
                                    prompt_sys,
                                    prompt_user,
                                    preferred_model=bm,
                                    exclude_models=used_models,
                                    allow_rotation=False,
                                )
                            except AllFreeModelsExhaustedError as exc:
                                exhausted_exc = exc
                                break
                            if b_res is not None:
                                actual_model, data = b_res
                                if isinstance(data, dict) and "score" in data:
                                    try:
                                        sc = round(max(0.0, min(100.0, float(data["score"]))), 2)
                                        jury_outputs.append({"model": actual_model, "score": sc})
                                        used_models.add(actual_model)
                                    except (TypeError, ValueError):
                                        pass

                    # 配置了真实 API Key 时，若全部免费模型均已耗尽且无任何有效评分，必须明确报额度不够，禁止静默假打分
                    if not jury_outputs:
                        final_snapshot = await get_free_quota_status()
                        if exhausted_exc is not None or final_snapshot["allFreeQuotaExhausted"]:
                            err = exhausted_exc or AllFreeModelsExhaustedError(final_snapshot["freeModelPool"])
                            await conn.execute(
                                "UPDATE background_tasks SET status = 'failed', error_message = $2 WHERE id = $1",
                                batch_id,
                                err.detail,
                            )
                            raise err
                        await conn.execute(
                            "UPDATE background_tasks SET status = 'failed', error_message = $2 WHERE id = $1",
                            batch_id,
                            "阿里云大模型接口暂时超时或返回异常，请稍后重试",
                        )
                        continue

                if not jury_outputs and not live_llm:
                    # 仅在未配置真实 API Key（离线模式）下使用三套确定性侧重视角
                    score_balanced = round(float(s_row["ai_score"]), 2)
                    score_skill_focus = round(
                        d_skill * 0.60 + d_proj * 0.20 + d_exp * 0.10 + d_edu * 0.10, 2
                    )
                    score_delivery_focus = round(
                        d_skill * 0.30 + d_proj * 0.40 + d_exp * 0.20 + d_edu * 0.10, 2
                    )
                    jury_outputs = [
                        {"model": "deterministic-balanced", "score": score_balanced},
                        {"model": "deterministic-skill-focus", "score": score_skill_focus},
                        {"model": "deterministic-delivery-focus", "score": score_delivery_focus},
                    ]

                arb = arbitrate_three_models(jury_outputs)
                next_badge = s_row["status_badge"] or arb.status_badge
                final_arb_score = arb.median_score
                if bool(s_row["knockout_failed"]):
                    final_arb_score = round(min(final_arb_score, 50.0), 2)
                    next_tier = "不予推荐"
                elif bool(s_row["has_prompt_injection"]):
                    next_tier = "建议复核" if final_arb_score >= 60.0 else "不予推荐"
                elif final_arb_score >= 80.0:
                    next_tier = "强烈推荐"
                elif final_arb_score >= 60.0:
                    next_tier = "建议复核"
                else:
                    next_tier = "不予推荐"

                await conn.execute(
                    """
                    UPDATE screenings
                    SET model_mode = '3M',
                        ai_score = $2,
                        tier = $3,
                        jury_status = $4,
                        model_disagreements = $5::jsonb,
                        status_badge = $6,
                        version = version + 1
                    WHERE id = $1
                    """,
                    s_row["id"],
                    final_arb_score,
                    next_tier,
                    arb.jury_status,
                    json.dumps(arb.disagreements, ensure_ascii=False),
                    next_badge,
                )
            done += 1
            await conn.execute(
                "UPDATE background_tasks SET done_items = $2 WHERE id = $1",
                batch_id,
                done,
            )

        await conn.execute(
            "UPDATE background_tasks SET status = 'completed' WHERE id = $1",
            batch_id,
        )
