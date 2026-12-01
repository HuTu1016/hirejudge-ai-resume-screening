import asyncio
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, File, Header, Path as ApiPath, UploadFile
from agents.llm_client import get_free_quota_status, is_llm_configured
from core.config import get_settings
from core.exceptions import AllFreeModelsExhaustedError, HireJudgeError
from core.openapi_docs import TAG_BATCHES, build_error_responses
from core.security import RequestContext, get_request_context, require_hr_admin
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.batch_runner import (
    resolve_conflict_and_execute,
    run_arbitration_for_candidates,
)
from pipeline.task_queue import enqueue_batch_task
from schemas.hirejudge import (
    ArbitrateCandidatesRequest,
    BatchQueueItem,
    BatchStatusResponse,
    BatchTriggerResponse,
    ResolveConflictRequest,
)

router = APIRouter(tags=[TAG_BATCHES])

_ALLOWED_EXT = {"pdf", "docx", "txt"}
_MAX_FILES = 50
_MAX_BYTES = 10 * 1024 * 1024


def _parse_uuid(raw: str, name: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {name}", "NOT_FOUND") from exc


@router.post(
    "/batches",
    summary="批量上传简历文件并投递异步筛选队列",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**，且必须在请求头携带目标岗位 ID（`X-Job-Id`）。\n\n"
        "### 文件与配额校验\n"
        "- **格式与大小限制**：支持 `.pdf` / `.docx` / `.txt`，单批 `1 ~ 50` 份，单文件大小须在 `1 Byte ~ 10 MB` 之间；\n"
        "- **额度预检**：若已配置云端大模型且天翼 AI + 阿里云百炼免费池全部熔断耗尽，立即返回 `HTTP 402 ALL_FREE_QUOTA_EXHAUSTED`；\n"
        "- **持久化断点恢复队列**：任务同步落盘 PostgreSQL `background_tasks` / `batch_task_items` 与 Redis List，立即返回 `HTTP 202 Accepted` 及 `batchId`，前端随后轮询 `GET /api/v1/batches/{batch_id}` 追踪微阶段进度。"
    ),
    response_model=BatchStatusResponse,
    status_code=202,
    response_description="已受理并入队，返回 batchId 与各文件初始队列条目",
    responses=build_error_responses(
        400,
        401,
        402,
        403,
        404,
        422,
        503,
        overrides={
            404: ("目标岗位不存在或 X-Job-Id 非法", "目标岗位不存在", "JOB_NOT_FOUND"),
            422: ("文件数量、扩展名或文件大小不符合限制", "不支持的文件格式：resume.exe（仅允许 .pdf / .docx / .txt）", "UNSUPPORTED_FILE"),
        },
    ),
)
async def upload_resume_batch(
    files: list[UploadFile] = File(
        ...,
        description="待筛选的简历文件列表（multipart/form-data，支持多选 1~50 份，仅允许 .pdf / .docx / .txt，单文件 <= 10MB）",
    ),
    x_job_id: str = Header(
        ...,
        alias="X-Job-Id",
        description="必填，简历归属的目标招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchStatusResponse:
    """校验并持久化上传简历文件，创建批处理任务并投递至 Redis/PG 持久化队列。"""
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


@router.get(
    "/batches/{batch_id}",
    summary="轮询批处理任务进度与各简历微阶段状态",
    description=(
        "支持 **面试官盲筛视角** 与 **HR 管理员视角** 轮询（优先命中 Redis 热缓存，离线自动回退 PostgreSQL）。\n\n"
        "### 双视角隐私隔离\n"
        "- **盲筛视角**：强制将所有队列条目的 `originalFilename` 置为 `null`，防止从文件名（如「张三_简历.pdf」）泄露候选人真实姓名；\n"
        "- **HR 管理员视角**：返回完整原始文件名，便于定位重复投递冲突或解析失败文件。"
    ),
    response_model=BatchStatusResponse,
    response_description="该批次下各简历条目的最新微阶段与进度百分比",
    responses=build_error_responses(
        404,
        503,
        overrides={404: ("批处理任务不存在或 UUID 非法", "批次任务不存在", "BATCH_NOT_FOUND")},
    ),
)
async def get_batch_status(
    batch_id: str = ApiPath(
        ...,
        description="批处理任务 UUID（由 `POST /api/v1/batches` 返回）",
        examples=["99887766-5544-4332-8110-aabbccddeeff"],
    ),
    ctx: RequestContext = Depends(get_request_context),
) -> BatchStatusResponse:
    """查询批处理队列的微阶段进度（盲筛视角自动剥离原始文件名）。"""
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


@router.post(
    "/batches/{batch_id}/items/{item_id}/resolve-conflict",
    summary="处置同岗位重复候选人身份冲突",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "当队列中某份简历命中同岗位既有候选人（`stage == 'person_conflict'`）时，调用本接口执行人工决断：\n"
        "- `overwrite_reassess`：使用本次上传的新版简历覆盖旧记录并重新执行脱敏、向量化与四智能体打分；\n"
        "- `keep_existing_skip`：保留已有评估记录，跳过本次重复文件并将队列条目置为终态。"
    ),
    response_model=BatchQueueItem,
    response_description="冲突决断执行后该队列条目的最新状态",
    responses=build_error_responses(
        401,
        403,
        404,
        422,
        503,
        overrides={404: ("批次或队列条目不存在", "队列条目不存在", "BATCH_ITEM_NOT_FOUND")},
    ),
)
async def resolve_batch_conflict(
    batch_id: str = ApiPath(
        ...,
        description="批处理主任务 UUID",
        examples=["99887766-5544-4332-8110-aabbccddeeff"],
    ),
    item_id: str = ApiPath(
        ...,
        description="存在冲突的队列子条目 UUID",
        examples=["11223344-5566-4778-99aa-bbccddeeff00"],
    ),
    body: ResolveConflictRequest = ...,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchQueueItem:
    """对同岗位重复投递候选人执行覆盖重评或保留跳过决断。"""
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


@router.post(
    "/batches/{batch_id}/items/{item_id}/retry",
    summary="重试解析或评分失败的队列条目",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "将指定的队列子条目重置为 `ocr_parsing`（进度 25%，清空原错误信息）、失效 Redis 状态缓存并重新投入持久化批处理队列。"
    ),
    response_model=BatchQueueItem,
    response_description="重置并重新入队后的队列条目状态",
    responses=build_error_responses(
        401,
        403,
        404,
        503,
        overrides={404: ("队列条目不存在", "队列条目不存在", "BATCH_ITEM_NOT_FOUND")},
    ),
)
async def retry_batch_item(
    batch_id: str = ApiPath(
        ...,
        description="批处理主任务 UUID",
        examples=["99887766-5544-4332-8110-aabbccddeeff"],
    ),
    item_id: str = ApiPath(
        ...,
        description="待重试的队列子条目 UUID",
        examples=["11223344-5566-4778-99aa-bbccddeeff00"],
    ),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> BatchQueueItem:
    """重置失败队列条目并重新投递至批处理队列。"""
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


@router.post(
    "/jobs/{job_id}/quarantine/{doc_id}/rescreen",
    summary="对异常隔离区文档执行强制重筛",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "当 HR 人工复核确认隔离区文档属于误拦（如版式特殊的作品集或简版简历）时，调用本接口：\n"
        "- 为该文档创建一个单文件新批处理任务并标记 `skip_resume_gate=True`（跳过非简历门禁直通脱敏与打分流程）；\n"
        "- 将隔离区原记录标记为 `resolved = TRUE` 并关联 `rescreened_batch_id`；\n"
        "- 强制写入不可篡改审计日志（`action = 'force_rescreen'`）。"
    ),
    response_model=BatchTriggerResponse,
    response_description="强制重筛新创建的批处理任务 batchId（可用于轮询进度）",
    responses=build_error_responses(
        401,
        403,
        404,
        503,
        overrides={404: ("隔离区文档不存在或不属于该岗位", "隔离区文档不存在", "QUARANTINE_NOT_FOUND")},
    ),
)
async def force_rescreen_quarantined(
    job_id: str = ApiPath(
        ...,
        description="所属招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    doc_id: str = ApiPath(
        ...,
        description="隔离区文档记录 UUID",
        examples=["c9e8d7f6-1122-4334-8556-77889900aabb"],
    ),
    ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, str]:
    """对隔离区文档解除隔离并跳过非简历门禁重新入队筛选。"""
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


@router.post(
    "/jobs/{job_id}/arbitrate",
    summary="发起跨厂商异构三模型并发中位数仲裁 (3M Jury)",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "对勾选的候选人并发调度 3 个不同厂商/架构大模型（如 `teleai/Xing4.1-Preview`、`dashscope/qwen3.8-omni-flash`、`dashscope/kimi-k3.1-pro`）执行独立盲评：\n"
        "- 取三模型得分**中位数**作为最终共识分，有效抵抗单一模型打分漂移；\n"
        "- 若三模型极差（`max - min`）`> 12` 分，自动写入 `modelDisagreements` 并标亮 `statusBadge = 'model_divergence'` 分歧预警；\n"
        "- 完成后候选人卡片将切换为 `modelMode = '3M'`，可通过 `GET /api/v1/jobs/{job_id}/candidates/{candidate_id}` 查看三模型详细打分。"
    ),
    response_model=BatchTriggerResponse,
    response_description="本次仲裁任务的 batchId",
    responses=build_error_responses(
        401,
        402,
        403,
        404,
        422,
        503,
        overrides={422: ("未勾选任何候选人", "请至少勾选 1 位候选人发起三模型仲裁", "EMPTY_SELECTION")},
    ),
)
async def trigger_multi_model_arbitration(
    job_id: str = ApiPath(
        ...,
        description="所属招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    ),
    body: ArbitrateCandidatesRequest = ...,
    _ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, str]:
    """对选中候选人发起跨厂商异构三模型并发中位数盲评仲裁。"""
    jid = _parse_uuid(job_id, "jobId")
    candidate_ids = body.candidate_ids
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
