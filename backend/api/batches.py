import asyncio
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, File, Header, UploadFile
from agents.llm_client import get_free_quota_status, is_llm_configured
from core.config import get_settings
from core.exceptions import AllFreeModelsExhaustedError, HireJudgeError
from core.security import RequestContext, get_request_context, require_hr_admin
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.batch_runner import (
    resolve_conflict_and_execute,
    run_arbitration_for_candidates,
)
from pipeline.task_queue import enqueue_batch_task
from schemas.hirejudge import (
    BatchQueueItem,
    BatchStatusResponse,
    ResolveConflictRequest,
)

router = APIRouter(tags=["batches"])

_ALLOWED_EXT = {"pdf", "docx", "txt"}
_MAX_FILES = 50
_MAX_BYTES = 10 * 1024 * 1024


def _parse_uuid(raw: str, name: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {name}", "NOT_FOUND") from exc


@router.post("/batches", response_model=BatchStatusResponse, status_code=202)
async def upload_resume_batch(
    files: list[UploadFile] = File(...),
    x_job_id: str = Header(..., alias="X-Job-Id"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchStatusResponse:
    if not files or len(files) > _MAX_FILES:
        raise HireJudgeError(422, f"单批上传简历数必须在 1 ~ {_MAX_FILES} 份之间", "BATCH_LIMIT_EXCEEDED")

    if is_llm_configured():
        quota_snapshot = await get_free_quota_status()
        if quota_snapshot["allFreeQuotaExhausted"]:
            raise AllFreeModelsExhaustedError(quota_snapshot["freeModelPool"])

    jid = _parse_uuid(x_job_id, "X-Job-Id")
    pool = await get_db_pool()
    upload_root = Path(get_settings().upload_dir) / str(jid)
    upload_root.mkdir(parents=True, exist_ok=True)

    prepared: list[tuple[str, str, Path]] = []
    for idx, uf in enumerate(files, start=1):
        fname = uf.filename or f"resume_{idx}.pdf"
        ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
        if ext not in _ALLOWED_EXT:
            raise HireJudgeError(422, f"不支持的文件格式：{fname}（仅允许 .pdf / .docx / .txt）", "UNSUPPORTED_FILE")
        raw = await uf.read()
        if len(raw) == 0 or len(raw) > _MAX_BYTES:
            raise HireJudgeError(422, f"文件大小非法或超过 10MB：{fname}", "INVALID_FILE_SIZE")
        safe_leaf = "".join(ch for ch in Path(fname).name if ch.isalnum() or ch in ("-", "_", ".", " "))[:80].strip()
        if not safe_leaf or not safe_leaf.lower().endswith(f".{ext}"):
            safe_leaf = f"resume_{idx}.{ext}"
        dest = (upload_root / f"{uuid4().hex}_{safe_leaf}").resolve()
        if upload_root.resolve() not in dest.parents:
            raise HireJudgeError(400, "非法上传文件名路径", "INVALID_FILE_PATH")
        dest.write_bytes(raw)
        prepared.append((f"BATCH-{idx:02d}", fname, dest))

    items: list[BatchQueueItem] = []
    async with pool.acquire() as conn:
        async with conn.transaction():
            exists = await conn.fetchval("SELECT EXISTS(SELECT 1 FROM jobs WHERE id = $1)", jid)
            if not exists:
                raise HireJudgeError(404, "目标岗位不存在", "JOB_NOT_FOUND")

            batch_id = await conn.fetchval(
                """
                INSERT INTO background_tasks (job_id, task_type, status, total_items, done_items)
                VALUES ($1, 'batch_ingest', 'queued', $2, 0)
                RETURNING id
                """,
                jid,
                len(prepared),
            )
            for code, fname, dest in prepared:
                item_id = await conn.fetchval(
                    """
                    INSERT INTO batch_task_items (batch_id, job_id, display_code, original_filename, stored_file_path, stage, progress)
                    VALUES ($1, $2, $3, $4, $5, 'uploading', 10)
                    RETURNING id
                    """,
                    batch_id,
                    jid,
                    code,
                    fname,
                    str(dest),
                )
                items.append(
                    BatchQueueItem(
                        item_id=str(item_id),
                        display_code=code,
                        original_filename=fname,
                        stage="uploading",
                        progress=10,
                    )
                )

    resp = BatchStatusResponse(batch_id=str(batch_id), items=items)
    await cache_client.set_json(
        f"hirejudge:batch:{batch_id}:status",
        resp.model_dump(by_alias=True),
        ttl_seconds=1800,
    )
    await enqueue_batch_task(batch_id)
    return resp


@router.get("/batches/{batch_id}", response_model=BatchStatusResponse)
async def get_batch_status(
    batch_id: str,
    ctx: RequestContext = Depends(get_request_context),
) -> BatchStatusResponse:
    bid = _parse_uuid(batch_id, "batchId")
    cache_key = f"hirejudge:batch:{bid}:status"
    cached = await cache_client.get_json(cache_key)
    if cached and isinstance(cached, dict):
        parsed = BatchStatusResponse.model_validate(cached)
        if not ctx.is_admin:
            for item in parsed.items:
                item.original_filename = None
        return parsed

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, display_code, original_filename, stage, progress,
                   conflict_target_candidate_id, error_message
            FROM batch_task_items
            WHERE batch_id = $1
            ORDER BY created_at ASC
            """,
            bid,
        )
    if not rows:
        raise HireJudgeError(404, "批次任务不存在", "BATCH_NOT_FOUND")

    items = [
        BatchQueueItem(
            item_id=str(r["id"]),
            display_code=r["display_code"],
            original_filename=r["original_filename"] if ctx.is_admin else None,
            stage=r["stage"],
            progress=int(r["progress"]),
            conflict_target_candidate_id=(
                str(r["conflict_target_candidate_id"])
                if r["conflict_target_candidate_id"]
                else None
            ),
            error_message=r["error_message"],
        )
        for r in rows
    ]
    return BatchStatusResponse(batch_id=str(bid), items=items)


@router.post("/batches/{batch_id}/items/{item_id}/resolve-conflict", response_model=BatchQueueItem)
async def resolve_batch_conflict(
    batch_id: str,
    item_id: str,
    body: ResolveConflictRequest,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchQueueItem:
    bid = _parse_uuid(batch_id, "batchId")
    iid = _parse_uuid(item_id, "itemId")

    row = await resolve_conflict_and_execute(bid, iid, body.decision)
    if not row:
        raise HireJudgeError(404, "队列条目不存在", "BATCH_ITEM_NOT_FOUND")

    return BatchQueueItem(
        item_id=str(row["id"]),
        display_code=row["display_code"],
        original_filename=row["original_filename"],
        stage=row["stage"],
        progress=int(row["progress"]),
        conflict_target_candidate_id=(
            str(row["conflict_target_candidate_id"]) if row["conflict_target_candidate_id"] else None
        ),
        error_message=row["error_message"],
    )


@router.post("/batches/{batch_id}/items/{item_id}/retry", response_model=BatchQueueItem)
async def retry_batch_item(
    batch_id: str,
    item_id: str,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchQueueItem:
    bid = _parse_uuid(batch_id, "batchId")
    iid = _parse_uuid(item_id, "itemId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE batch_task_items
            SET stage = 'ocr_parsing', progress = 25, error_message = NULL
            WHERE id = $1 AND batch_id = $2
            RETURNING id, display_code, original_filename, stage, progress, conflict_target_candidate_id, error_message
            """,
            iid,
            bid,
        )
    if not row:
        raise HireJudgeError(404, "队列条目不存在", "BATCH_ITEM_NOT_FOUND")

    await cache_client.delete(f"hirejudge:batch:{bid}:status")
    await enqueue_batch_task(bid)
    return BatchQueueItem(
        item_id=str(row["id"]),
        display_code=row["display_code"],
        original_filename=row["original_filename"],
        stage=row["stage"],
        progress=int(row["progress"]),
        conflict_target_candidate_id=(
            str(row["conflict_target_candidate_id"]) if row["conflict_target_candidate_id"] else None
        ),
        error_message=row["error_message"],
    )


@router.post("/jobs/{job_id}/quarantine/{doc_id}/rescreen")
async def force_rescreen_quarantined(
    job_id: str,
    doc_id: str,
    ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, str]:
    jid = _parse_uuid(job_id, "jobId")
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            doc = await conn.fetchrow(
                "SELECT * FROM quarantined_documents WHERE id = $1 AND job_id = $2",
                did,
                jid,
            )
            if not doc:
                raise HireJudgeError(404, "隔离区文档不存在", "QUARANTINE_NOT_FOUND")

            batch_id = await conn.fetchval(
                """
                INSERT INTO background_tasks (job_id, task_type, status, total_items, done_items)
                VALUES ($1, 'batch_ingest', 'queued', 1, 0)
                RETURNING id
                """,
                jid,
            )
            await conn.execute(
                """
                INSERT INTO batch_task_items (batch_id, job_id, display_code, original_filename, stored_file_path, stage, progress)
                VALUES ($1, $2, 'RESCREEN-01', $3, $4, 'uploading', 10)
                """,
                batch_id,
                jid,
                doc["masked_filename"],
                doc["stored_file_path"],
            )
            await conn.execute(
                """
                UPDATE quarantined_documents
                SET rescreened_batch_id = $2, resolved = TRUE
                WHERE id = $1
                """,
                did,
                batch_id,
            )
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, action, role_mode, view_epoch, reason)
                VALUES ($1, 'force_rescreen', $2, $3, 'HR 对隔离区文档执行强制重筛')
                """,
                jid,
                ctx.role_mode,
                ctx.view_epoch,
            )
    await enqueue_batch_task(batch_id, skip_resume_gate=True)
    return {"batchId": str(batch_id)}


@router.post("/jobs/{job_id}/arbitrate")
async def trigger_multi_model_arbitration(
    job_id: str,
    body: dict[str, list[str]],
    _ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, str]:
    jid = _parse_uuid(job_id, "jobId")
    candidate_ids = body.get("candidateIds", [])
    if not candidate_ids:
        raise HireJudgeError(422, "请至少勾选 1 位候选人发起三模型仲裁", "EMPTY_SELECTION")

    cand_uuids = [_parse_uuid(cid, "candidateId") for cid in candidate_ids]
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        batch_id = await conn.fetchval(
            """
            INSERT INTO background_tasks (job_id, task_type, status, total_items, done_items)
            VALUES ($1, 'arbitrate', 'queued', $2, 0)
            RETURNING id
            """,
            jid,
            len(cand_uuids),
        )
    await run_arbitration_for_candidates(batch_id, jid, cand_uuids)
    return {"batchId": str(batch_id)}
