"""
通用多智能体系统（OmniSupervisor + 7 子智能体）与企业知识库路由：
- POST /api/v1/agent/chat：SSE 流式多轮多智能体协同对话；
- POST /api/v1/agent/runs/{thread_id}/resume：身份重验后从 PostgreSQL 检查点恢复挂起的审批任务（SSE）；
- POST /api/v1/agent/actions/{ledger_id}/undo：10 分钟窗口内执行补偿撤销；
- GET / PUT /api/v1/agent/execution-mode：查询与切换 Request Review / Turbo 执行模式（绑定 JWT jti）；
- POST /api/v1/agent/files & GET /api/v1/agent/files/{file_id}/download：通用办公文档与表格附件上传下载；
- GET / POST / DELETE /api/v1/kb/documents：企业规章制度向量知识库管理。
"""

from pathlib import Path
import time
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, Path as ApiPath, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import Field

from agents.runtime.policy import (
    get_execution_mode_for_jti,
    set_execution_mode_for_ctx,
    verify_and_resolve_pending_action,
)
from agents.runtime.undo import execute_undo_action
from agents.supervisor import stream_supervisor_run
from agents.tools.research_tools import _ensure_default_kb_seeded, ingest_kb_document_to_db
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AGENT, build_error_responses
from core.security import RequestContext, extract_bearer_token, get_request_context, require_hr_admin
from db.cache import cache_client
from db.pool import get_db_pool
from schemas.common import CamelModel

router = APIRouter(prefix="/agent", tags=[TAG_AGENT])
kb_router = APIRouter(prefix="/kb", tags=[TAG_AGENT])

_ALLOWED_AGENT_EXTS = {"xlsx", "csv", "docx", "pdf", "md", "txt", "json"}
_MAX_FILE_BYTES = 10 * 1024 * 1024

_RL_WINDOW_SEC = 60
_RL_MAX_REQ = 30
_MEM_RL: dict[str, list[float]] = {}


async def _enforce_agent_rate_limit(client_key: str) -> None:
    now = time.time()
    rkey = f"hirejudge:agent:rl:{client_key}"
    cached = await cache_client.get_json(rkey)
    ts = [float(t) for t in cached if now - float(t) < _RL_WINDOW_SEC] if isinstance(cached, list) else []
    if not ts:
        ts = [t for t in _MEM_RL.get(client_key, []) if now - t < _RL_WINDOW_SEC]
    if len(ts) >= _RL_MAX_REQ:
        raise HireJudgeError(429, "多智能体请求过于频繁，请稍候再试", "AGENT_RATE_LIMITED")
    ts.append(now)
    _MEM_RL[client_key] = ts
    await cache_client.set_json(rkey, ts, ttl_seconds=_RL_WINDOW_SEC + 5)


class AgentChatRequest(CamelModel):
    thread_id: str | None = Field(default=None, max_length=64, description="多轮会话与检查点线程 ID")
    message: str = Field(..., min_length=1, max_length=3000, description="用户任务或提问内容")
    job_id: str | None = Field(default=None, description="当前选中的岗位 UUID（可选）")
    candidate_id: str | None = Field(default=None, description="当前打开核验抽屉的候选人 UUID（可选）")
    selected_candidate_ids: list[str] = Field(default_factory=list, description="当前批量勾选的候选人 UUID 列表")
    file_ids: list[str] = Field(default_factory=list, description="关联的通用办公附件 fileId 列表")


class AgentResumeRequest(CamelModel):
    action_id: str = Field(..., description="挂起待审批动作 UUID (actionId)")
    decision: Literal["approve", "reject", "edit"] = Field(..., description="人工审批决定：批准 / 拒绝 / 修改参数后批准")
    edited_args: dict[str, Any] = Field(default_factory=dict, description="decision='edit' 时修改的参数字典")


class ExecutionModeResponse(CamelModel):
    mode: Literal["review", "turbo"] = Field(..., description="当前生效的执行模式")
    expires_at: int | None = Field(default=None, description="Turbo 模式自动回落时间戳（秒）")
    remaining_seconds: int = Field(default=0, ge=0, description="Turbo 剩余有效秒数")


class ExecutionModeUpdateRequest(CamelModel):
    mode: Literal["review", "turbo"] = Field(..., description="要切换的目标执行模式")
    job_id: str | None = Field(default=None, description="当前所在岗位 UUID（用于审计关联）")


class UndoActionResponse(CamelModel):
    ledger_id: str = Field(..., description="账本记录 UUID")
    undone: bool = Field(..., description="是否撤销成功")
    original_action: str = Field(..., description="被撤销的原写操作名")
    details: dict[str, Any] = Field(default_factory=dict, description="补偿动作执行明细")


class AgentFileUploadResponse(CamelModel):
    file_id: str = Field(..., description="上传附件句柄 UUID")
    file_name: str = Field(..., description="原始文件名")
    file_ext: str = Field(..., description="文件后缀")
    size_bytes: int = Field(..., description="字节大小")


class KbDocumentItem(CamelModel):
    id: str = Field(..., description="知识库文档 UUID")
    title: str = Field(..., description="制度或手册标题")
    category: str = Field(..., description="分类标识")
    source_name: str = Field(..., description="来源名称")
    chunk_count: int = Field(..., description="512 维向量切片数量")
    uploaded_by: str = Field(..., description="上传人")
    created_at: str = Field(..., description="创建时间 ISO8601")


class KbDocumentCreateRequest(CamelModel):
    title: str = Field(..., min_length=2, max_length=200, description="企业制度或手册标题")
    content_text: str = Field(..., min_length=10, max_length=60000, description="文档正文内容")
    category: str = Field(default="hr_policy", max_length=64, description="分类标识")


@router.post(
    "/chat",
    summary="通用多智能体协同对话（SSE 流式 + 原生工具循环 + 审批挂起）",
    description=(
        "驱动 `OmniSupervisor` 总控智能体及 7 个专业子智能体（`JobAgent`、`ResumeAgent`、`MatchingAgent`、`SummaryAgent`、`OutreachAgent`、`DataAgent`、`ResearchAgent`）：\n"
        "- 自动识别招聘任务、企业制度检索、联网薪酬调研与通用 Excel/文档分析；\n"
        "- 写操作经统一权限闸门，在 `Request Review` 模式或特权/污染场景下通过 PostgreSQL 检查点挂起并推送 `approval_required` 事件。"
    ),
    response_description="SSE 事件流（text/event-stream）",
    responses=build_error_responses(422, 429, 503),
)
async def agent_chat_stream(
    body: AgentChatRequest,
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    ctx: RequestContext = Depends(get_request_context),
) -> StreamingResponse:
    client_ip = request.client.host if request.client else "unknown"
    await _enforce_agent_rate_limit(f"{client_ip}:{ctx.role_mode}:{body.thread_id or 'new'}")
    bearer = extract_bearer_token(authorization)

    gen = stream_supervisor_run(
        thread_id=body.thread_id,
        user_message=body.message,
        req_ctx=ctx,
        bearer_token=bearer,
        active_job_id=body.job_id,
        active_candidate_id=body.candidate_id,
        selected_candidate_ids=body.selected_candidate_ids,
        file_ids=body.file_ids,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/runs/{thread_id}/resume",
    summary="审批确认并从检查点恢复挂起的智能体任务（SSE 流式）",
    description=(
        "对 `approval_required` 挂起的写操作提交人工决定（`approve` / `edit` / `reject`）。\n"
        "- 恢复前强制重验当前登录者仍为 `hr_admin`、`jti` 与挂起时一致且未注销、`view_epoch` 未发生盲筛切换，否则自动将挂起项置为 `voided` 并返回 403。"
    ),
    response_description="恢复后的 SSE 事件流（text/event-stream）",
    responses=build_error_responses(401, 403, 404, 409, 422),
)
async def resume_agent_run_stream(
    body: AgentResumeRequest,
    thread_id: str = ApiPath(..., min_length=2, max_length=64, description="挂起任务的 threadId"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    ctx: RequestContext = Depends(get_request_context),
) -> StreamingResponse:
    try:
        act_uuid = UUID(body.action_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 actionId UUID 格式", "INVALID_UUID") from exc

    resolved = await verify_and_resolve_pending_action(
        action_id=act_uuid,
        thread_id=thread_id,
        decision=body.decision,
        edited_args=body.edited_args,
        req_ctx=ctx,
    )
    bearer = extract_bearer_token(authorization)
    gen = stream_supervisor_run(
        thread_id=thread_id,
        user_message="",
        req_ctx=ctx,
        bearer_token=bearer,
        resume_command_payload=resolved,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/actions/{ledger_id}/undo",
    summary="对已执行的可逆内部写操作执行补偿式撤销",
    description="在 10 分钟撤销窗口且无下游业务数据冲突的前提下，执行账本登记的反向补偿动作并追加不可篡改审计记录。",
    response_model=UndoActionResponse,
    responses=build_error_responses(401, 403, 404, 409),
)
async def undo_agent_action_endpoint(
    ledger_id: str = ApiPath(..., description="动作补偿账本 UUID"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> UndoActionResponse:
    try:
        lid = UUID(ledger_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 ledgerId UUID", "INVALID_UUID") from exc

    res = await execute_undo_action(
        ledger_id=lid,
        req_ctx=ctx,
        bearer_token=extract_bearer_token(authorization),
    )
    return UndoActionResponse(
        ledger_id=res["ledgerId"],
        undone=res["undone"],
        original_action=res["originalAction"],
        details=res["details"],
    )


@router.get(
    "/execution-mode",
    summary="查询当前会话生效的智能体执行权限模式",
    description="返回当前身份对应的执行模式（`review` 人工审批模式或 `turbo` 自动驾驶模式）及 Turbo 剩余自动回落秒数。",
    response_model=ExecutionModeResponse,
)
async def get_execution_mode_endpoint(
    ctx: RequestContext = Depends(get_request_context),
) -> ExecutionModeResponse:
    role = "hr_admin" if ctx.is_admin else "interviewer_blind"
    info = await get_execution_mode_for_jti(role, ctx.token_jti if ctx.is_admin else None)
    return ExecutionModeResponse(
        mode=info["mode"],
        expires_at=info["expiresAt"],
        remaining_seconds=info["remainingSeconds"],
    )


@router.put(
    "/execution-mode",
    summary="切换智能体执行权限模式（Request Review / Turbo）",
    description=(
        "仅限 HR 管理员调用：切换 `review` 与 `turbo` 模式。Turbo 状态强绑定当前 JWT `jti`（默认 30 分钟自动回落，切回盲筛或登出即刻销毁）并记入审计日志。"
    ),
    response_model=ExecutionModeResponse,
    responses=build_error_responses(401, 403),
)
async def update_execution_mode_endpoint(
    body: ExecutionModeUpdateRequest,
    ctx: RequestContext = Depends(require_hr_admin),
) -> ExecutionModeResponse:
    info = await set_execution_mode_for_ctx(ctx, body.mode, job_id=body.job_id)
    return ExecutionModeResponse(
        mode=info["mode"],
        expires_at=info["expiresAt"],
        remaining_seconds=info["remainingSeconds"],
    )


@router.post(
    "/files",
    summary="上传通用办公文档或数据表格附件供 DataAgent 分析",
    description="支持上传 `.xlsx`、`.csv`、`.docx`、`.pdf`、`.md`、`.txt`、`.json`（单文件 <= 10MB），返回附件句柄 `fileId`。",
    response_model=AgentFileUploadResponse,
    responses=build_error_responses(413, 422),
)
async def upload_agent_file_endpoint(
    file: UploadFile = File(..., description="待分析的通用办公附件"),
    ctx: RequestContext = Depends(get_request_context),
) -> AgentFileUploadResponse:
    orig_name = (file.filename or "attachment.txt").strip()
    ext = orig_name.rsplit(".", 1)[-1].lower() if "." in orig_name else ""
    if ext not in _ALLOWED_AGENT_EXTS:
        raise HireJudgeError(
            422,
            f"不支持的附件类型 .{ext}（仅支持 {', '.join(sorted(_ALLOWED_AGENT_EXTS))}）",
            "UNSUPPORTED_FILE_TYPE",
        )
    raw = await file.read()
    if len(raw) == 0:
        raise HireJudgeError(422, "上传文件不能为空", "EMPTY_FILE")
    if len(raw) > _MAX_FILE_BYTES:
        raise HireJudgeError(413, "单个通用附件大小不能超过 10MB", "FILE_TOO_LARGE")

    fid = uuid4()
    dest_dir = Path(get_settings().upload_dir) / "agent_files"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(orig_name).name
    dest_path = dest_dir / f"{fid}_{safe_name}"
    dest_path.write_bytes(raw)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO agent_files (id, stored_path, original_name, file_ext, mime, size_bytes, role_mode, owner_jti)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            fid,
            str(dest_path),
            safe_name,
            ext,
            file.content_type or "application/octet-stream",
            len(raw),
            "hr_admin" if ctx.is_admin else "interviewer_blind",
            ctx.token_jti if ctx.is_admin else None,
        )

    return AgentFileUploadResponse(
        file_id=str(fid),
        file_name=safe_name,
        file_ext=ext,
        size_bytes=len(raw),
    )


@router.get(
    "/files/{file_id}/download",
    summary="下载 DataAgent 生成或导出的办公结果文件",
    description="按 `fileId` 下载已生成的 `.xlsx`、`.csv` 或 `.md` 分析结果文件。",
    responses=build_error_responses(403, 404),
)
async def download_agent_file_endpoint(
    file_id: str = ApiPath(..., description="附件或导出结果 UUID"),
    ctx: RequestContext = Depends(get_request_context),
) -> FileResponse:
    try:
        fid = UUID(file_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 fileId UUID", "INVALID_UUID") from exc

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM agent_files WHERE id = $1", fid)
    if row is None:
        raise HireJudgeError(404, "文件记录不存在", "FILE_NOT_FOUND")

    if row["role_mode"] == "hr_admin" and "unmasked" in str(row["stored_path"]) and not ctx.is_admin:
        raise HireJudgeError(403, "解敏导出文件仅限已登录 HR 管理员下载", "FORBIDDEN_BLIND_ROLE")

    fpath = Path(row["stored_path"])
    if not fpath.exists():
        raise HireJudgeError(404, "物理文件不存在或已被清理", "FILE_NOT_FOUND")

    return FileResponse(
        path=str(fpath),
        filename=row["original_name"],
        media_type=row["mime"] or "application/octet-stream",
    )


@kb_router.get(
    "/documents",
    summary="获取企业规章制度向量知识库文档列表",
    description="查询已入库的企业制度、薪酬职级与招聘手册文档列表（首次为空时自动初始化默认企业制度样例）。",
    response_model=list[KbDocumentItem],
)
async def list_kb_documents_endpoint(
    _ctx: RequestContext = Depends(get_request_context),
) -> list[KbDocumentItem]:
    await _ensure_default_kb_seeded()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id::text AS id, title, category, source_name, chunk_count, uploaded_by, created_at FROM kb_documents ORDER BY created_at DESC"
        )
    return [
        KbDocumentItem(
            id=r["id"],
            title=r["title"],
            category=r["category"],
            source_name=r["source_name"],
            chunk_count=int(r["chunk_count"] or 0),
            uploaded_by=r["uploaded_by"],
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]


@kb_router.post(
    "/documents",
    summary="新增企业制度或知识手册文档入库（512维向量索引）",
    description="仅限 HR 管理员调用：将企业规章制度文本自动清洗切分并通过本地 ONNX `BAAI/bge-small-zh-v1.5` 建立 HNSW 向量索引。",
    response_model=KbDocumentItem,
    responses=build_error_responses(401, 403, 422),
)
async def create_kb_document_endpoint(
    body: KbDocumentCreateRequest,
    ctx: RequestContext = Depends(require_hr_admin),
) -> KbDocumentItem:
    res = await ingest_kb_document_to_db(
        title=body.title,
        content_text=body.content_text,
        category=body.category,
        source_name="admin_api",
        uploaded_by=ctx.authenticated_user or "hr_admin",
    )
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow("SELECT * FROM kb_documents WHERE id = $1", UUID(res["documentId"]))
    return KbDocumentItem(
        id=str(r["id"]),
        title=r["title"],
        category=r["category"],
        source_name=r["source_name"],
        chunk_count=int(r["chunk_count"] or 0),
        uploaded_by=r["uploaded_by"],
        created_at=r["created_at"].isoformat(),
    )


@kb_router.delete(
    "/documents/{doc_id}",
    summary="删除指定的企业知识库文档及向量切片",
    description="仅限 HR 管理员调用：删除指定 `docId` 的企业知识库文档并级联清理 `kb_chunks` 向量切片。",
    responses=build_error_responses(401, 403, 404),
)
async def delete_kb_document_endpoint(
    doc_id: str = ApiPath(..., description="知识库文档 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, object]:
    try:
        did = UUID(doc_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 docId UUID", "INVALID_UUID") from exc

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM kb_documents WHERE id = $1", did)
    if res == "DELETE 0":
        raise HireJudgeError(404, "知识库文档不存在", "KB_DOC_NOT_FOUND")
    return {"deleted": True, "documentId": str(did)}
