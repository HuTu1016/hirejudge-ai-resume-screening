"""
通用多智能体系统（OmniSupervisor + 7 子智能体）与企业知识库路由：
- POST /api/v1/agent/chat：SSE 流式多轮多智能体协同对话；
- POST /api/v1/agent/runs/{thread_id}/resume：身份重验后从 PostgreSQL 检查点恢复挂起的审批任务（SSE）；
- POST /api/v1/agent/actions/{ledger_id}/undo：10 分钟窗口内执行补偿撤销；
- GET / PUT /api/v1/agent/execution-mode：查询与切换 Request Review / Turbo 执行模式（绑定 JWT jti）；
- POST /api/v1/agent/files & GET /api/v1/agent/files/{file_id}/download：通用办公文档与表格附件上传下载；
- GET / POST / DELETE /api/v1/kb/documents：企业规章制度向量知识库管理。
"""

import json
from pathlib import Path
import time
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Path as ApiPath, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import Field

from agents.action_executor import (
    ACTION_CATALOG,
    build_action_preview,
    resolve_action_display_label,
    sanitize_user_visible_brief,
    sanitize_user_visible_run_error,
)
from agents.artifact_kit import (
    extract_artifact_versions_from_steps,
    extract_html_blocks_from_markdown,
    patch_artifact_with_llm,
    replace_html_block_in_markdown,
    sanitize_and_validate_artifact_html,
    switch_artifact_version_in_steps,
    upsert_artifact_version_in_steps,
)
from agents.runtime.guards import validate_memory_bias_free
from agents.runtime.policy import (
    SELF_SCOPED_USER_ACTIONS,
    get_execution_mode_for_jti,
    set_execution_mode_for_ctx,
    verify_and_resolve_pending_action,
)
from agents.runtime.undo import execute_undo_action
from agents.supervisor import clear_thread_history_cache, stream_supervisor_run
from agents.thread_meta import (
    RESERVED_MEMORY_SCOPES,
    delete_thread_title,
    load_pinned_thread_ids,
    load_thread_titles,
    save_pinned_thread_ids,
    save_thread_title,
)
from agents.tools.dingtalk_tools import (
    get_dingtalk_qr_png_bytes,
    get_dingtalk_user_status,
    logout_dingtalk_user,
    start_dingtalk_user_login,
)
from agents.tools.lark_tools import (
    get_lark_qr_png_bytes,
    get_lark_user_status,
    logout_lark_user,
    start_lark_user_login,
)
from agents.tools.wecom_tools import (
    get_wecom_qr_png_bytes,
    get_wecom_user_status,
    logout_wecom_user,
    start_wecom_user_login,
)
from agents.tools.research_tools import ingest_kb_document_to_db, search_kb_chunks_in_db
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AGENT, build_error_responses
from core.security import (
    RequestContext,
    extract_bearer_token,
    get_request_context,
    require_authenticated_user,
    require_hr_admin,
)
from core.workbenches import assert_workbench_accessible, normalize_workbench_id, normalize_workspace_scope
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.doc_engine import ALL_DOCUMENT_EXTS, parse_document_unified
from schemas.common import CamelModel

router = APIRouter(prefix="/agent", tags=[TAG_AGENT])
kb_router = APIRouter(prefix="/kb", tags=[TAG_AGENT])

_ALLOWED_AGENT_EXTS = {
    "xlsx",
    "xls",
    "csv",
    "docx",
    "doc",
    "pptx",
    "ppt",
    "wps",
    "et",
    "dps",
    "rtf",
    "odt",
    "ods",
    "odp",
    "epub",
    "html",
    "htm",
    "ofd",
    "pdf",
    "md",
    "txt",
    "json",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "bmp",
    "gif",
}
_MAX_FILE_BYTES = 15 * 1024 * 1024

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
    workspace_id: str = Field(default="hiring", max_length=32, description="所属工作台标识：general / hiring / grj")
    message: str = Field(..., min_length=1, max_length=6000, description="用户任务或提问内容")
    job_id: str | None = Field(default=None, description="当前选中的岗位 UUID（可选）")
    candidate_id: str | None = Field(default=None, description="当前打开核验抽屉的候选人 UUID（可选）")
    selected_candidate_ids: list[str] = Field(default_factory=list, description="当前批量勾选的候选人 UUID 列表")
    file_ids: list[str] = Field(default_factory=list, description="关联的通用办公附件 fileId 列表")
    kb_document_ids: list[str] = Field(default_factory=list, description="本轮通过 @ 显式引用的平台本地知识库文档 UUID 列表")
    manual_rule_slugs: list[str] = Field(default_factory=list, description="仅 grj 工作台：本轮通过 @ 显式召唤的手动规则 slug 列表")
    command_slug: str | None = Field(default=None, max_length=80, description="仅 grj 工作台：本轮通过 / 触发的个人快捷技能 slug")
    auto_execute_internal: bool = Field(
        default=False,
        description="是否对内部可逆写操作自动执行并附 10 分钟撤销（对外发信与特权操作仍强制人工审批）",
    )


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


class AgentFileListItem(CamelModel):
    file_id: str = Field(..., description="附件句柄 UUID")
    file_name: str = Field(..., description="原始文件名")
    file_ext: str = Field(..., description="文件后缀")
    size_bytes: int = Field(..., description="字节大小")
    role_mode: str = Field(..., description="归属角色视角")
    download_url: str = Field(..., description="下载地址")
    created_at: str = Field(..., description="创建时间 ISO8601")


class AgentThreadSummaryItem(CamelModel):
    thread_id: str = Field(..., description="会话线程 ID")
    workspace_id: str = Field(default="hiring", description="归属工作台标识")
    title: str = Field(..., description="会话标题（首条提问摘要）")
    last_message_preview: str = Field(default="", description="最近一轮回复摘要")
    turn_count: int = Field(default=0, description="对话轮数")
    status: str = Field(default="completed", description="最近运行状态")
    has_pending_approval: bool = Field(default=False, description="是否存在待审批写操作")
    pinned: bool = Field(default=False, description="是否已置顶")
    created_at: str = Field(..., description="创建时间 ISO8601")
    updated_at: str = Field(..., description="最后活跃时间 ISO8601")


class AgentThreadPinRequest(CamelModel):
    pinned: bool = Field(..., description="true 置顶聊天，false 取消置顶")


class AgentThreadRenameRequest(CamelModel):
    title: str = Field(..., min_length=1, max_length=60, description="新的会话标题")


class AgentThreadTraceItem(CamelModel):
    kind: Literal["stage", "agent", "tool"] = Field(default="tool")
    stage: Literal[
        "thinking",
        "planning",
        "orchestration",
        "sub_agent",
        "tool_call",
        "reflection",
        "synthesis",
    ] = Field(default="tool_call")
    agent: str
    name: str
    summary: str
    args_preview: str | None = None
    detail: str | None = None
    plan_items: list[dict[str, str]] | None = None
    parent_agent: str | None = None
    span_id: str | None = None
    ok: bool | None = None
    latency_ms: float | None = None


class AgentThreadApprovalItem(CamelModel):
    action_id: str
    action: str
    label: str
    risk: str
    args: dict[str, Any] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    editable_fields: list[str] = Field(default_factory=list)
    reason_hint: str = ""
    status: str = "pending"
    actionable: bool = False


class AgentThreadExecutedItem(CamelModel):
    ledger_id: str
    action: str
    label: str
    undoable: bool = False
    undo_until: str | None = None
    undone: bool = False
    result: dict[str, Any] = Field(default_factory=dict)


class AgentThreadTurnItem(CamelModel):
    run_id: str
    question: str
    brief: str = ""
    thinking: str = ""
    content: str
    status: str
    trace: list[AgentThreadTraceItem] = Field(default_factory=list)
    approvals: list[AgentThreadApprovalItem] = Field(default_factory=list)
    executed: list[AgentThreadExecutedItem] = Field(default_factory=list)
    artifact_versions: dict[str, Any] = Field(default_factory=dict)
    duration_ms: float | None = None
    created_at: str
    updated_at: str


class ArtifactSaveOrSwitchRequest(CamelModel):
    block_index: int = Field(default=0, ge=0, le=20, description="当前轮次回复中 HTML 作品代码块索引（从 0 开始）")
    action: Literal["save", "switch"] = Field(default="save", description="save 保存新版本 / switch 切换历史版本")
    html: str | None = Field(default=None, max_length=400000, description="action=save 时的新 HTML 内容")
    label: str = Field(default="直接修改文字", max_length=60, description="版本备注标签")
    source: Literal["inline_edit", "ai_patch", "self_heal", "switch"] = Field(default="inline_edit")
    target_version: int | None = Field(default=None, ge=1, le=999, description="action=switch 时要切换的历史版本号")


class ArtifactPatchRequest(CamelModel):
    block_index: int = Field(default=0, ge=0, le=20, description="当前轮次回复中 HTML 作品代码块索引（从 0 开始）")
    mode: Literal["edit", "heal"] = Field(default="edit", description="edit 点选局部 AI 微调 / heal 沙盒运行错误自愈")
    instruction: str = Field(..., min_length=1, max_length=1200, description="用户的局部微调说明或沙盒错误描述")
    current_html: str | None = Field(default=None, max_length=400000, description="当前画布正在展示的 HTML（可选，不传则从库读取）")
    selected_selector: str | None = Field(default=None, max_length=400, description="点选目标区块的 DOM 路径标识")
    selected_snippet: str | None = Field(default=None, max_length=4000, description="点选目标区块的 HTML 片段")
    error_message: str | None = Field(default=None, max_length=1000, description="mode=heal 时的沙盒运行异常堆栈摘要")


class ArtifactMutationResponse(CamelModel):
    run_id: str
    block_index: int
    html: str
    summary: str
    active_version: int
    versions: list[dict[str, Any]] = Field(default_factory=list)
    validation: dict[str, Any] = Field(default_factory=dict)


class AgentThreadDetailResponse(CamelModel):
    thread_id: str
    title: str
    role_mode: str
    created_at: str
    updated_at: str
    turns: list[AgentThreadTurnItem] = Field(default_factory=list)


class AgentMemoryItem(CamelModel):
    id: str = Field(..., description="偏好记忆 UUID")
    scope: str = Field(..., description="作用范围")
    workspace_id: str = Field(default="global", description="所属工作台：global / general / hiring")
    mem_key: str = Field(..., description="偏好键名")
    mem_value: str = Field(..., description="偏好内容")
    updated_by: str = Field(..., description="更新人")
    updated_at: str = Field(..., description="更新时间 ISO8601")


class AgentMemoryUpsertRequest(CamelModel):
    scope: str = Field(default="global", min_length=1, max_length=64, description="作用范围（默认 global）")
    workspace_id: str = Field(default="global", max_length=32, description="所属工作台：global / general / hiring")
    mem_key: str = Field(..., min_length=1, max_length=120, description="偏好键名")
    mem_value: str = Field(..., min_length=1, max_length=2000, description="偏好内容（严禁包含人口学偏见或明文 PII）")


class KbDocumentItem(CamelModel):
    id: str = Field(..., description="知识库文档 UUID")
    title: str = Field(..., description="制度或手册标题")
    category: str = Field(..., description="分类标识")
    workspace_id: str = Field(default="global", description="所属工作台：global / general / hiring")
    source_name: str = Field(..., description="来源名称")
    chunk_count: int = Field(..., description="512 维向量切片数量")
    uploaded_by: str = Field(..., description="上传人")
    content_preview: str = Field(default="", description="正文摘要预览")
    content_text: str = Field(default="", description="文档正文全文")
    created_at: str = Field(..., description="创建时间 ISO8601")


def _parse_jsonb(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


class KbDocumentCreateRequest(CamelModel):
    title: str = Field(..., min_length=2, max_length=200, description="企业制度或手册标题")
    content_text: str = Field(..., min_length=10, max_length=60000, description="文档正文内容")
    category: str = Field(default="hr_policy", max_length=64, description="分类标识")
    workspace_id: str = Field(default="global", max_length=32, description="所属工作台：global / general / hiring")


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
    ws_id = normalize_workbench_id(body.workspace_id, default="hiring")
    assert_workbench_accessible(ctx, ws_id)
    client_ip = request.client.host if request.client else "unknown"
    await _enforce_agent_rate_limit(f"{client_ip}:{ctx.role_mode}:{ws_id}:{body.thread_id or 'new'}")
    bearer = extract_bearer_token(authorization)

    gen = stream_supervisor_run(
        thread_id=body.thread_id,
        user_message=body.message,
        req_ctx=ctx,
        bearer_token=bearer,
        workspace_id=ws_id,
        active_job_id=body.job_id,
        active_candidate_id=body.candidate_id,
        selected_candidate_ids=body.selected_candidate_ids,
        file_ids=body.file_ids,
        kb_document_ids=body.kb_document_ids,
        auto_execute_internal=body.auto_execute_internal,
        manual_rule_slugs=body.manual_rule_slugs,
        command_slug=body.command_slug,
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
        "- 恢复前强制重验当前登录者仍为 `hr_admin`、`jti` 与挂起时一致且未注销、`view_epoch` 未发生切换，否则自动将挂起项置为 `voided` 并返回 403。"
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
        "仅限 HR 管理员调用：切换 `review` 与 `turbo` 模式。Turbo 状态强绑定当前 JWT `jti`（默认 30 分钟自动回落，登出即刻销毁）并记入审计日志。"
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
    "/threads",
    summary="获取当前视角下的历史会话列表（按最新活跃时间倒序）",
    description="基于 PostgreSQL `agent_runs` 严格按当前 `role_mode` 隔离返回历史会话列表，页面刷新或服务重启后可完整恢复。",
    response_model=list[AgentThreadSummaryItem],
)
async def list_agent_threads_endpoint(
    limit: int = Query(default=30, ge=1, le=100, description="最多返回的会话条数"),
    workspace_id: str | None = Query(default=None, description="可选工作台过滤：general / hiring"),
    ctx: RequestContext = Depends(get_request_context),
) -> list[AgentThreadSummaryItem]:
    ws_filter: str | None = None
    if workspace_id is not None and workspace_id.strip():
        ws_filter = normalize_workbench_id(workspace_id, default="hiring")
        assert_workbench_accessible(ctx, ws_filter)
    elif not ctx.can_access_hiring:
        ws_filter = "general"

    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            WITH scoped AS (
                SELECT * FROM agent_runs
                WHERE role_mode = $1
                  AND (user_id = $3 OR ($4::boolean AND user_id IS NULL))
                  AND ($5::text IS NULL OR workspace_id = $5)
            ),
            grouped AS (
                SELECT
                    thread_id,
                    MAX(workspace_id) AS workspace_id,
                    COUNT(*)::int AS turn_count,
                    MIN(created_at) AS first_created_at,
                    MAX(updated_at) AS last_updated_at
                FROM scoped
                GROUP BY thread_id
            ),
            first_msg AS (
                SELECT DISTINCT ON (thread_id)
                    thread_id,
                    user_message
                FROM scoped
                ORDER BY thread_id, created_at ASC
            ),
            last_run AS (
                SELECT DISTINCT ON (thread_id)
                    thread_id,
                    status,
                    final_answer
                FROM scoped
                ORDER BY thread_id, created_at DESC
            ),
            pending AS (
                SELECT thread_id, COUNT(*)::int AS pending_cnt
                FROM agent_pending_actions
                WHERE status = 'pending'
                GROUP BY thread_id
            )
            SELECT
                g.thread_id,
                g.workspace_id,
                f.user_message AS first_question,
                l.final_answer AS last_answer,
                l.status AS last_status,
                g.turn_count,
                g.first_created_at,
                g.last_updated_at,
                COALESCE(p.pending_cnt, 0) > 0 AS has_pending
            FROM grouped g
            JOIN first_msg f ON f.thread_id = g.thread_id
            JOIN last_run l ON l.thread_id = g.thread_id
            LEFT JOIN pending p ON p.thread_id = g.thread_id
            ORDER BY g.last_updated_at DESC
            LIMIT $2
            """,
            role_mode,
            limit,
            uid,
            include_legacy,
            ws_filter,
        )
        pinned_ids = await load_pinned_thread_ids(conn, role_mode, workspace_id=ws_filter)
        titles_map = await load_thread_titles(conn, role_mode)

    pinned_order = {tid: idx for idx, tid in enumerate(pinned_ids)}
    items: list[AgentThreadSummaryItem] = []
    for r in rows:
        tid = str(r["thread_id"])
        saved_meta = titles_map.get(tid)
        if saved_meta and saved_meta.get("title"):
            title = str(saved_meta["title"])
        else:
            raw_title = " ".join(str(r["first_question"] or "未命名会话").split())
            title = raw_title[:36] + ("…" if len(raw_title) > 36 else "")
        preview = " ".join(str(r["last_answer"] or "").split())[:90]
        items.append(
            AgentThreadSummaryItem(
                thread_id=tid,
                workspace_id=str(r["workspace_id"] or "hiring"),
                title=title or "未命名会话",
                last_message_preview=preview,
                turn_count=int(r["turn_count"] or 0),
                status=str(r["last_status"] or "completed"),
                has_pending_approval=bool(r["has_pending"]),
                pinned=tid in pinned_order,
                created_at=r["first_created_at"].isoformat(),
                updated_at=r["last_updated_at"].isoformat(),
            )
        )
    # 置顶会话优先（按置顶先后倒序），其余保持最近活跃倒序
    pinned_items = sorted(
        [it for it in items if it.pinned],
        key=lambda it: pinned_order.get(it.thread_id, 9999),
    )
    normal_items = [it for it in items if not it.pinned]
    return pinned_items + normal_items


@router.patch(
    "/threads/{thread_id}/pin",
    summary="置顶或取消置顶历史会话（按当前视角隔离持久化）",
    description="仅允许操作当前 `role_mode` 归属的历史会话；置顶状态持久化至 PostgreSQL，刷新页面后依然生效。",
    responses=build_error_responses(404),
)
async def pin_agent_thread_endpoint(
    body: AgentThreadPinRequest,
    thread_id: str = ApiPath(..., min_length=2, max_length=64, description="会话线程 ID"),
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, object]:
    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row_ws = await conn.fetchval(
            "SELECT workspace_id FROM agent_runs WHERE thread_id = $1 AND role_mode = $2 AND (user_id = $3 OR ($4::boolean AND user_id IS NULL)) ORDER BY created_at DESC LIMIT 1",
            thread_id,
            role_mode,
            uid,
            include_legacy,
        )
        if not row_ws:
            raise HireJudgeError(404, "历史会话不存在或无权操作", "THREAD_NOT_FOUND")
        ws_key = str(row_ws)
        pinned_ids = await load_pinned_thread_ids(conn, role_mode, workspace_id=ws_key)
        pinned_ids = [tid for tid in pinned_ids if tid != thread_id]
        if body.pinned:
            pinned_ids.insert(0, thread_id)
        await save_pinned_thread_ids(conn, role_mode, pinned_ids, workspace_id=ws_key)
    return {"threadId": thread_id, "pinned": body.pinned}


@router.patch(
    "/threads/{thread_id}/title",
    summary="手动重命名指定历史会话（按当前视角隔离持久化）",
    description="仅允许修改当前用户归属的历史会话标题，标记为手动标题后不会被异步自动命名覆盖。",
    responses=build_error_responses(404, 422),
)
async def rename_agent_thread_endpoint(
    body: AgentThreadRenameRequest,
    thread_id: str = ApiPath(..., min_length=2, max_length=64, description="会话线程 ID"),
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, object]:
    cleaned = " ".join(body.title.split()).strip()
    if not cleaned:
        raise HireJudgeError(422, "会话标题不能为空", "INVALID_THREAD_TITLE")
    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        exists = await conn.fetchval(
            "SELECT 1 FROM agent_runs WHERE thread_id = $1 AND role_mode = $2 AND (user_id = $3 OR ($4::boolean AND user_id IS NULL)) LIMIT 1",
            thread_id,
            role_mode,
            uid,
            include_legacy,
        )
        if not exists:
            raise HireJudgeError(404, "历史会话不存在或无权操作", "THREAD_NOT_FOUND")
        _, final_title = await save_thread_title(conn, role_mode, thread_id, cleaned, manual=True)
    return {"threadId": thread_id, "title": final_title}


@router.get(
    "/threads/{thread_id}",
    summary="获取指定历史会话的完整对话轮次、工具轨迹、审批与执行记录",
    description="严格校验当前用户归属（防越权读取跨用户会话），用于刷新页面或切换历史会话时完整还原对话流。",
    response_model=AgentThreadDetailResponse,
    responses=build_error_responses(404),
)
async def get_agent_thread_detail_endpoint(
    thread_id: str = ApiPath(..., min_length=2, max_length=64, description="会话线程 ID"),
    ctx: RequestContext = Depends(get_request_context),
) -> AgentThreadDetailResponse:
    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        runs = await conn.fetch(
            """
            SELECT id, user_message, final_answer, status, steps, created_at, updated_at
            FROM agent_runs
            WHERE thread_id = $1 AND role_mode = $2
              AND (user_id = $3 OR ($4::boolean AND user_id IS NULL))
            ORDER BY created_at ASC
            """,
            thread_id,
            role_mode,
            uid,
            include_legacy,
        )
        if not runs:
            raise HireJudgeError(404, "历史会话不存在或无权访问", "THREAD_NOT_FOUND")

        run_ids = [r["id"] for r in runs]
        pending_rows = await conn.fetch(
            """
            SELECT id, run_id, action_name, risk_level, args, preview, editable_fields,
                   bound_jti, bound_view_epoch, status
            FROM agent_pending_actions
            WHERE run_id = ANY($1::uuid[])
            ORDER BY created_at ASC
            """,
            run_ids,
        )
        ledger_rows = await conn.fetch(
            """
            SELECT id, run_id, action_name, args, result, compensation, undo_deadline, undone
            FROM agent_action_ledger
            WHERE run_id = ANY($1::uuid[])
            ORDER BY created_at ASC
            """,
            run_ids,
        )
        titles_map = await load_thread_titles(conn, role_mode)

    pending_by_run: dict[str, list[AgentThreadApprovalItem]] = {}
    for p in pending_rows:
        act_name = str(p["action_name"])
        status_val = str(p["status"] or "pending")
        can_approve_role = ctx.is_admin or (
            act_name in SELF_SCOPED_USER_ACTIONS and ctx.is_authenticated
        )
        actionable = (
            status_val == "pending"
            and can_approve_role
            and (not p["bound_jti"] or p["bound_jti"] == ctx.token_jti)
            and int(p["bound_view_epoch"] or 1) == ctx.view_epoch
        )
        parsed_args = _parse_jsonb(p["args"], {})
        stored_preview = _parse_jsonb(p["preview"], {})
        # 历史已落库的协同 CLI 待审批项在读取时自动用最新业务预览解析器重水合，消除旧版命令行泄漏
        hydrated_preview = (
            build_action_preview(act_name, parsed_args)
            if act_name in SELF_SCOPED_USER_ACTIONS and isinstance(parsed_args, dict)
            else stored_preview
        )
        pending_by_run.setdefault(str(p["run_id"]), []).append(
            AgentThreadApprovalItem(
                action_id=str(p["id"]),
                action=act_name,
                label=resolve_action_display_label(act_name, parsed_args),
                risk=str(p["risk_level"] or "write_internal"),
                args=parsed_args,
                preview=hydrated_preview,
                editable_fields=_parse_jsonb(p["editable_fields"], []),
                reason_hint=(
                    "请核对以下关键信息，确认无误后点击「批准执行」。"
                    if actionable
                    else ("本次确认已失效，请重新发送指令后再试。" if status_val == "pending" else "")
                ),
                status=status_val,
                actionable=actionable,
            )
        )

    ledger_by_run: dict[str, list[AgentThreadExecutedItem]] = {}
    for lrow in ledger_rows:
        act_name = str(lrow["action_name"])
        parsed_largs = _parse_jsonb(lrow["args"], {})
        comp = _parse_jsonb(lrow["compensation"], None)
        ledger_by_run.setdefault(str(lrow["run_id"]), []).append(
            AgentThreadExecutedItem(
                ledger_id=str(lrow["id"]),
                action=act_name,
                label=resolve_action_display_label(act_name, parsed_largs),
                undoable=bool(comp) and lrow["undo_deadline"] is not None,
                undo_until=lrow["undo_deadline"].isoformat() if lrow["undo_deadline"] else None,
                undone=bool(lrow["undone"]),
                result=_parse_jsonb(lrow["result"], {}),
            )
        )

    turns: list[AgentThreadTurnItem] = []
    for r in runs:
        rid = str(r["id"])
        raw_steps = _parse_jsonb(r["steps"], [])
        trace_items: list[AgentThreadTraceItem] = []
        turn_brief = ""
        turn_thinking = ""
        artifact_versions_map = extract_artifact_versions_from_steps(raw_steps)
        if isinstance(raw_steps, list):
            for st in raw_steps:
                if not isinstance(st, dict):
                    continue
                if st.get("kind") == "meta":
                    turn_brief = str(st.get("brief") or turn_brief)
                    turn_thinking = str(st.get("thinking") or turn_thinking)
                    continue
                if st.get("kind") == "artifact_versions":
                    continue
                raw_kind = str(st.get("kind") or "tool")
                norm_kind: Literal["stage", "agent", "tool"] = (
                    raw_kind if raw_kind in ("stage", "agent", "tool") else "tool"
                )
                tool_name = str(st.get("tool") or st.get("name") or "step")
                raw_stage = str(st.get("stage") or "")
                valid_stages = {
                    "thinking",
                    "planning",
                    "orchestration",
                    "sub_agent",
                    "tool_call",
                    "reflection",
                    "synthesis",
                }
                if raw_stage in valid_stages:
                    norm_stage = raw_stage
                elif tool_name == "plan_tasks":
                    norm_stage = "planning"
                elif tool_name in ("delegate", "delegate_parallel"):
                    norm_stage = "orchestration"
                elif norm_kind == "agent":
                    norm_stage = "sub_agent"
                elif st.get("ok") is False:
                    norm_stage = "reflection"
                else:
                    norm_stage = "tool_call"

                raw_plan = st.get("planItems")
                plan_items_clean = (
                    [
                        {
                            "id": str(p.get("id") or ""),
                            "title": str(p.get("title") or ""),
                            "status": str(p.get("status") or "pending"),
                        }
                        for p in raw_plan
                        if isinstance(p, dict) and p.get("title")
                    ]
                    if isinstance(raw_plan, list)
                    else None
                )
                trace_items.append(
                    AgentThreadTraceItem(
                        kind=norm_kind,
                        stage=norm_stage,  # type: ignore[arg-type]
                        agent=str(st.get("agent") or "OmniSupervisor"),
                        name=tool_name,
                        summary=str(st.get("summary") or ""),
                        args_preview=str(st["argsPreview"]) if st.get("argsPreview") else None,
                        detail=str(st["detail"]) if st.get("detail") else None,
                        plan_items=plan_items_clean or None,
                        parent_agent=str(st["parentAgent"]) if st.get("parentAgent") else None,
                        span_id=str(st["spanId"]) if st.get("spanId") else None,
                        ok=st.get("ok") if isinstance(st.get("ok"), bool) else None,
                        latency_ms=float(st["latencyMs"]) if isinstance(st.get("latencyMs"), (int, float)) else None,
                    )
                )
        dur_ms: float | None = None
        if r["created_at"] and r["updated_at"]:
            delta = (r["updated_at"] - r["created_at"]).total_seconds() * 1000.0
            if delta >= 100:
                dur_ms = round(delta, 1)

        content = sanitize_user_visible_run_error(str(r["final_answer"] or ""))
        run_approvals = pending_by_run.get(rid, [])
        if run_approvals and content.strip().startswith("已准备就绪待执行动作，请在下方审批卡片中确认"):
            content = ""
        elif not content and str(r["status"]) == "running":
            content = "（该轮对话此前已中断，可继续发送消息续聊）"

        turns.append(
            AgentThreadTurnItem(
                run_id=rid,
                question=str(r["user_message"] or ""),
                brief=sanitize_user_visible_brief(turn_brief),
                thinking=turn_thinking,
                content=content,
                status=str(r["status"] or "completed"),
                trace=trace_items,
                approvals=run_approvals,
                executed=ledger_by_run.get(rid, []),
                artifact_versions=artifact_versions_map,
                duration_ms=dur_ms,
                created_at=r["created_at"].isoformat(),
                updated_at=r["updated_at"].isoformat(),
            )
        )

    saved_meta = titles_map.get(thread_id)
    if saved_meta and saved_meta.get("title"):
        title = str(saved_meta["title"])
    else:
        first_q = " ".join(str(runs[0]["user_message"] or "未命名会话").split())
        title = first_q[:36] + ("…" if len(first_q) > 36 else "")
    return AgentThreadDetailResponse(
        thread_id=thread_id,
        title=title or "未命名会话",
        role_mode=role_mode,
        created_at=runs[0]["created_at"].isoformat(),
        updated_at=runs[-1]["updated_at"].isoformat(),
        turns=turns,
    )


@router.delete(
    "/threads/{thread_id}",
    summary="删除指定历史会话（仅允许删除当前视角归属会话）",
    description="删除 `agent_runs` 历史记录（级联清理挂起审批、保留审计账本）并同步清空短期记忆缓存。",
    responses=build_error_responses(404),
)
async def delete_agent_thread_endpoint(
    thread_id: str = ApiPath(..., min_length=2, max_length=64, description="待删除会话线程 ID"),
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, object]:
    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        ws_row = await conn.fetchval(
            "SELECT workspace_id FROM agent_runs WHERE thread_id = $1 AND role_mode = $2 AND (user_id = $3 OR ($4::boolean AND user_id IS NULL)) LIMIT 1",
            thread_id,
            role_mode,
            uid,
            include_legacy,
        )
        res = await conn.execute(
            "DELETE FROM agent_runs WHERE thread_id = $1 AND role_mode = $2 AND (user_id = $3 OR ($4::boolean AND user_id IS NULL))",
            thread_id,
            role_mode,
            uid,
            include_legacy,
        )
        if res != "DELETE 0":
            ws_key = str(ws_row) if ws_row else None
            for kws in {ws_key, None}:
                pinned_ids = await load_pinned_thread_ids(conn, role_mode, workspace_id=kws)
                if thread_id in pinned_ids:
                    await save_pinned_thread_ids(
                        conn, role_mode, [tid for tid in pinned_ids if tid != thread_id], workspace_id=kws
                    )
            await delete_thread_title(conn, role_mode, thread_id)
    if res == "DELETE 0":
        raise HireJudgeError(404, "历史会话不存在或无权删除", "THREAD_NOT_FOUND")
    await clear_thread_history_cache(role_mode, ctx.view_epoch, thread_id)
    return {"deleted": True, "threadId": thread_id}


@router.get(
    "/files",
    summary="获取通用办公附件与 DataAgent 导出文件列表",
    description="列出当前工作台已上传或导出的办公文件记录。",
    response_model=list[AgentFileListItem],
)
async def list_agent_files_endpoint(
    limit: int = Query(default=40, ge=1, le=100),
    ctx: RequestContext = Depends(get_request_context),
) -> list[AgentFileListItem]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, original_name, file_ext, size_bytes, role_mode, created_at
            FROM agent_files
            ORDER BY created_at DESC
            LIMIT $1
            """,
            limit,
        )
    return [
        AgentFileListItem(
            file_id=r["id"],
            file_name=r["original_name"],
            file_ext=r["file_ext"],
            size_bytes=int(r["size_bytes"] or 0),
            role_mode=str(r["role_mode"]),
            download_url=f"/api/v1/agent/files/{r['id']}/download",
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]


@router.get(
    "/memories",
    summary="获取智能体长期工作偏好记忆列表",
    description="查询长期办公偏好配置（如报告风格、常用排期规则、邮件落款等；严禁参与候选人简历评分）。",
    response_model=list[AgentMemoryItem],
)
async def list_agent_memories_endpoint(
    workspace_id: str | None = Query(default=None, description="可选工作台过滤：global / general / hiring"),
    ctx: RequestContext = Depends(get_request_context),
) -> list[AgentMemoryItem]:
    ws_filter = normalize_workspace_scope(workspace_id) if (workspace_id and workspace_id.strip()) else None
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, scope, workspace_id, mem_key, mem_value, updated_by, updated_at
            FROM agent_memories
            WHERE scope <> ALL($1::text[])
              AND ($2::text IS NULL OR workspace_id = $2)
              AND ($3::boolean OR workspace_id <> 'hiring')
            ORDER BY updated_at DESC
            """,
            list(RESERVED_MEMORY_SCOPES),
            ws_filter,
            ctx.can_access_hiring,
        )
    return [
        AgentMemoryItem(
            id=r["id"],
            scope=r["scope"],
            workspace_id=str(r["workspace_id"] or "global"),
            mem_key=r["mem_key"],
            mem_value=r["mem_value"],
            updated_by=r["updated_by"],
            updated_at=r["updated_at"].isoformat(),
        )
        for r in rows
    ]


@router.put(
    "/memories",
    summary="新增或更新智能体长期工作偏好记忆（带偏见与 PII 防护）",
    description="仅限 HR 管理员调用：经 R9 公平性偏见过滤器与 PII 扫描校验后持久化至 `agent_memories`。",
    response_model=AgentMemoryItem,
    responses=build_error_responses(401, 403, 422),
)
async def upsert_agent_memory_endpoint(
    body: AgentMemoryUpsertRequest,
    ctx: RequestContext = Depends(require_hr_admin),
) -> AgentMemoryItem:
    if body.scope.strip() in RESERVED_MEMORY_SCOPES:
        raise HireJudgeError(422, "该作用域为系统保留字段，请使用其他作用域名称", "RESERVED_SCOPE")
    ok, reason = validate_memory_bias_free(body.mem_key.strip(), body.mem_value.strip())
    if not ok:
        raise HireJudgeError(422, reason or "偏好内容未通过合规偏见校验", "MEMORY_POLICY_BLOCKED")
    ws_scope = normalize_workspace_scope(body.workspace_id, default="global")

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO agent_memories (scope, workspace_id, mem_key, mem_value, updated_by)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (scope, mem_key)
            DO UPDATE SET workspace_id = EXCLUDED.workspace_id, mem_value = EXCLUDED.mem_value, updated_by = EXCLUDED.updated_by, updated_at = NOW()
            RETURNING id::text AS id, scope, workspace_id, mem_key, mem_value, updated_by, updated_at
            """,
            body.scope.strip(),
            ws_scope,
            body.mem_key.strip(),
            body.mem_value.strip(),
            ctx.authenticated_user or "hr_admin",
        )
    return AgentMemoryItem(
        id=row["id"],
        scope=row["scope"],
        workspace_id=str(row["workspace_id"] or "global"),
        mem_key=row["mem_key"],
        mem_value=row["mem_value"],
        updated_by=row["updated_by"],
        updated_at=row["updated_at"].isoformat(),
    )


@router.delete(
    "/memories/{memory_id}",
    summary="删除指定的智能体长期偏好记忆",
    responses=build_error_responses(401, 403, 404, 422),
)
async def delete_agent_memory_endpoint(
    memory_id: str = ApiPath(..., description="偏好记忆 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, object]:
    try:
        mid = UUID(memory_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 memoryId UUID", "INVALID_UUID") from exc
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM agent_memories WHERE id = $1", mid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "偏好记忆不存在", "MEMORY_NOT_FOUND")
    return {"deleted": True, "id": str(mid)}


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

    fpath = Path(row["stored_path"])
    if not fpath.exists():
        raise HireJudgeError(404, "物理文件不存在或已被清理", "FILE_NOT_FOUND")

    return FileResponse(
        path=str(fpath),
        filename=row["original_name"],
        media_type=row["mime"] or "application/octet-stream",
    )


@router.delete(
    "/files/{file_id}",
    summary="删除指定的办公附件或导出文件记录",
    description="仅限 HR 管理员调用：删除 `agent_files` 中的指定记录，并安全清理上传目录下的物理文件。",
    responses=build_error_responses(401, 403, 404, 422),
)
async def delete_agent_file_endpoint(
    file_id: str = ApiPath(..., description="附件或导出结果 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> dict[str, object]:
    try:
        fid = UUID(file_id.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的 fileId UUID", "INVALID_UUID") from exc

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "DELETE FROM agent_files WHERE id = $1 RETURNING id::text AS id, stored_path",
            fid,
        )
    if row is None:
        raise HireJudgeError(404, "文件记录不存在", "FILE_NOT_FOUND")

    stored_raw = str(row["stored_path"] or "").strip()
    if stored_raw:
        try:
            upload_root = Path(get_settings().upload_dir).resolve()
            fpath = Path(stored_raw).resolve()
            if upload_root in fpath.parents and fpath.is_file():
                fpath.unlink(missing_ok=True)
        except OSError:
            pass

    return {"deleted": True, "fileId": str(fid)}


@kb_router.get(
    "/documents",
    summary="获取企业规章制度向量知识库文档列表",
    description="查询 PostgreSQL 中真实已入库的企业制度、业务规范与手册文档列表（严格使用真实数据，绝不自动注入示例或假数据）。",
    response_model=list[KbDocumentItem],
)
async def list_kb_documents_endpoint(
    workspace_id: str | None = Query(default=None, description="可选工作台作用域过滤：global / general / hiring"),
    ctx: RequestContext = Depends(get_request_context),
) -> list[KbDocumentItem]:
    ws_filter = normalize_workspace_scope(workspace_id) if (workspace_id and workspace_id.strip()) else None
    if ws_filter == "hiring" and not ctx.can_access_hiring:
        raise HireJudgeError(403, "当前账号无权查看招聘专属制度文档", "FORBIDDEN_WORKBENCH_ACCESS")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, title, category, workspace_id, source_name, chunk_count, uploaded_by, content_text, created_at
            FROM kb_documents
            WHERE ($1::text IS NULL OR workspace_id = $1)
              AND ($2::boolean OR workspace_id <> 'hiring')
            ORDER BY created_at DESC
            """,
            ws_filter,
            ctx.can_access_hiring,
        )
    return [
        KbDocumentItem(
            id=r["id"],
            title=r["title"],
            category=r["category"],
            workspace_id=str(r["workspace_id"] or "global"),
            source_name=r["source_name"],
            chunk_count=int(r["chunk_count"] or 0),
            uploaded_by=r["uploaded_by"],
            content_preview=" ".join(str(r["content_text"] or "").split())[:240],
            content_text=str(r["content_text"] or ""),
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]


@kb_router.get(
    "/search",
    summary="在真实企业知识库中执行 512 维向量 + 关键词混合检索",
    description="直接针对已入库文档切片执行 RRF 融合检索，用于核验知识库命中效果与原文定位（按当前登录角色与工作台范围隔离）。",
    responses=build_error_responses(403, 422),
)
async def search_kb_documents_endpoint(
    q: str = Query(..., min_length=2, max_length=200, description="检索问题或精准条款/关键词"),
    workspace_id: str | None = Query(default=None, description="可选工作台作用域过滤：global / general / hiring"),
    document_title: str | None = Query(default=None, max_length=120, description="可选限定文档标题关键词"),
    top_k: int = Query(default=5, ge=1, le=10, description="返回最大命中切片数"),
    ctx: RequestContext = Depends(get_request_context),
) -> dict[str, Any]:
    ws_filter = normalize_workspace_scope(workspace_id) if (workspace_id and workspace_id.strip()) else None
    if ws_filter == "hiring" and not ctx.can_access_hiring:
        raise HireJudgeError(403, "当前账号无权检索招聘专属制度文档", "FORBIDDEN_WORKBENCH_ACCESS")
    if ws_filter:
        allowed_ws = [ws_filter]
    else:
        allowed_ws = ["global", "general", "hiring"] if ctx.can_access_hiring else ["global", "general"]
    return await search_kb_chunks_in_db(
        q,
        allowed_workspaces=allowed_ws,
        top_k=top_k,
        document_title=document_title,
    )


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
    ws_scope = normalize_workspace_scope(body.workspace_id, default="global")
    res = await ingest_kb_document_to_db(
        title=body.title,
        content_text=body.content_text,
        category=body.category,
        workspace_id=ws_scope,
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
        workspace_id=str(r["workspace_id"] or "global"),
        source_name=r["source_name"],
        chunk_count=int(r["chunk_count"] or 0),
        uploaded_by=r["uploaded_by"],
        content_preview=" ".join(str(r["content_text"] or "").split())[:240],
        content_text=str(r["content_text"] or ""),
        created_at=r["created_at"].isoformat(),
    )


@kb_router.post(
    "/documents/upload",
    summary="直接上传 PDF / Office / WPS / Markdown 制度文档并自动结构化解析入库",
    description=(
        "仅限 HR 管理员调用：通过统一文档解析引擎（DocVortex + 防退化校验 + 扫描页 OCR/VLM 兜底 + 标题层级校准）"
        "提取保留表格与标题树的 Markdown 正文，并切分建立 512 维向量与关键词混合索引。"
    ),
    response_model=KbDocumentItem,
    responses=build_error_responses(401, 403, 413, 422),
)
async def upload_kb_document_file_endpoint(
    file: UploadFile = File(..., description="制度或手册文档（支持 PDF/DOCX/DOC/PPTX/PPT/WPS/XLSX/RTF/HTML/MD/TXT）"),
    title: str = Form(default="", max_length=120, description="可选自定义标题（留空则自动使用文件名）"),
    category: str = Form(default="general", max_length=40, description="制度分类标签"),
    workspace_id: str = Form(default="global", max_length=32, description="可见工作台范围：global / general / hiring"),
    ctx: RequestContext = Depends(require_hr_admin),
) -> KbDocumentItem:
    raw_name = Path(file.filename or "制度文档.pdf").name
    ext = Path(raw_name).suffix.lower().lstrip(".")
    if ext not in ALL_DOCUMENT_EXTS:
        raise HireJudgeError(
            422,
            f"暂不支持该文件格式（.{ext or 'unknown'}），请上传 PDF、Word、PPT、WPS、Excel、Markdown 或 TXT 文档。",
            "UNSUPPORTED_KB_FILE_TYPE",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HireJudgeError(422, "上传文件为空，请重新选择有效文档", "EMPTY_FILE")
    if len(raw_bytes) > _MAX_FILE_BYTES:
        raise HireJudgeError(413, f"单个知识库文档不能超过 {_MAX_FILE_BYTES // (1024 * 1024)} MB", "FILE_TOO_LARGE")

    unified = await parse_document_unified(
        raw_bytes=raw_bytes,
        file_name=raw_name,
        file_ext=ext,
        include_headers_footers=False,
        enable_vlm_fallback=True,
        enable_title_leveling=True,
        use_cache=True,
    )
    if unified.quarantine_reason is not None or unified.effective_char_count < 15:
        raise HireJudgeError(
            422,
            unified.error_detail or "未能从该文档提取出足够的有效文字，请检查文件是否加密或损坏",
            "KB_DOCUMENT_PARSE_FAILED",
        )

    final_title = (title or "").strip() or Path(raw_name).stem[:110] or "未命名制度文档"
    ws_scope = normalize_workspace_scope(workspace_id, default="global")
    content_md = (unified.markdown or unified.plain_text).strip()[:120000]
    res = await ingest_kb_document_to_db(
        title=final_title,
        content_text=content_md,
        category=(category or "general").strip()[:40] or "general",
        workspace_id=ws_scope,
        source_name=f"file:{raw_name[:80]}",
        uploaded_by=ctx.authenticated_user or "hr_admin",
    )
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        r = await conn.fetchrow("SELECT * FROM kb_documents WHERE id = $1", UUID(res["documentId"]))
    return KbDocumentItem(
        id=str(r["id"]),
        title=r["title"],
        category=r["category"],
        workspace_id=str(r["workspace_id"] or "global"),
        source_name=r["source_name"],
        chunk_count=int(r["chunk_count"] or 0),
        uploaded_by=r["uploaded_by"],
        content_preview=" ".join(str(r["content_text"] or "").split())[:240],
        content_text=str(r["content_text"] or ""),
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


@router.get(
    "/lark-qr/{qr_id}.png",
    summary="获取对话内飞书扫码授权二维码图片（短时效 10 分钟）",
    description="返回 lark_cli 扫码建应用或个人 OAuth 登录生成的临时二维码 PNG 图片，10 分钟后自动过期清理。",
    responses=build_error_responses(404),
)
async def get_lark_qr_image_endpoint(
    qr_id: str = ApiPath(..., description="二维码短时效 UUID"),
) -> Response:
    png_bytes = get_lark_qr_png_bytes(qr_id)
    if png_bytes is None:
        raise HireJudgeError(404, "二维码已过期或不存在，请重新发起扫码授权", "LARK_QR_NOT_FOUND")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


class LarkLoginStartRequest(CamelModel):
    domains: str = Field(default="all", max_length=256, description="申请的飞书权限域，默认 all")
    force_new_app: bool = Field(default=False, description="是否显式重新扫码创建个人飞书应用")


@router.get(
    "/lark/status",
    summary="查询当前登录用户的飞书隔离绑定状态",
    description="严格按当前 JWT 登录用户（user_id）查询其独立沙箱中的飞书登录状态与待扫码进度，零跨账号共享。",
    responses=build_error_responses(401),
)
async def get_lark_status_endpoint(
    session_id: str = Query(default="", max_length=64, description="可选的本次扫码会话编号"),
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await get_lark_user_status(ctx.operator_uuid, session_id=session_id)


@router.post(
    "/lark/login/start",
    summary="为当前登录用户发起飞书个人扫码授权",
    description="在当前用户专属隔离沙箱内发起飞书扫码绑定，返回二维码图片地址、授权链接与步骤提示。",
    responses=build_error_responses(401, 503),
)
async def start_lark_login_endpoint(
    body: LarkLoginStartRequest | None = None,
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    domains = (body.domains if body is not None else "all") or "all"
    force_new = bool(body.force_new_app) if body is not None else False
    res = await start_lark_user_login(ctx.operator_uuid, domains=domains, force_new_app=force_new)
    if not res.get("ok"):
        raise HireJudgeError(
            503,
            str(res.get("error") or "发起飞书扫码授权失败，请稍后重试"),
            "LARK_LOGIN_START_FAILED",
        )
    return res


@router.post(
    "/lark/logout",
    summary="断开当前登录用户的飞书绑定并清空个人凭据",
    description="仅退出并物理清空当前用户的飞书隔离目录与数据库加密凭据记录，不影响平台任何其他账号。",
    responses=build_error_responses(401),
)
async def logout_lark_endpoint(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await logout_lark_user(ctx.operator_uuid)


@router.get(
    "/dingtalk-qr/{qr_id}.png",
    summary="获取钉钉扫码授权二维码图片（短时效 10 分钟）",
    description="返回当前用户发起钉钉 Device Flow 授权生成的临时二维码 PNG 图片，登录完成或过期后自动销毁。",
    responses=build_error_responses(404),
)
async def get_dingtalk_qr_image_endpoint(
    qr_id: str = ApiPath(..., description="二维码短时效随机标识"),
) -> Response:
    png_bytes = get_dingtalk_qr_png_bytes(qr_id)
    if png_bytes is None:
        raise HireJudgeError(404, "钉钉授权二维码已过期或不存在，请重新发起扫码绑定", "DINGTALK_QR_NOT_FOUND")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


class DingTalkLoginStartRequest(CamelModel):
    intl: bool = Field(default=False, description="是否使用钉钉国际版 (.io) 登录入口，默认 false")


@router.get(
    "/dingtalk/status",
    summary="查询当前登录用户的钉钉隔离绑定状态",
    description="严格按当前 JWT 登录用户（user_id）查询其独立沙箱中的钉钉登录状态与待扫码进度，零跨账号共享。",
    responses=build_error_responses(401),
)
async def get_dingtalk_status_endpoint(
    session_id: str = Query(default="", max_length=64, description="可选的本次扫码会话编号"),
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await get_dingtalk_user_status(ctx.operator_uuid, session_id=session_id)


@router.post(
    "/dingtalk/login/start",
    summary="为当前登录用户发起钉钉个人扫码授权",
    description="在当前用户专属隔离沙箱内发起钉钉 Device Flow 授权，返回二维码地址、预填授权链接与 8 位授权码。",
    responses=build_error_responses(401, 503),
)
async def start_dingtalk_login_endpoint(
    body: DingTalkLoginStartRequest | None = None,
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    intl = bool(body.intl) if body is not None else False
    res = await start_dingtalk_user_login(ctx.operator_uuid, intl=intl)
    if not res.get("ok"):
        raise HireJudgeError(
            503,
            str(res.get("error") or "发起钉钉扫码授权失败，请稍后重试"),
            "DINGTALK_LOGIN_START_FAILED",
        )
    return res


@router.post(
    "/dingtalk/logout",
    summary="断开当前登录用户的钉钉绑定并清空个人凭据",
    description="仅退出并物理清空当前用户的钉钉隔离目录与数据库加密凭据记录，不影响平台任何其他账号。",
    responses=build_error_responses(401),
)
async def logout_dingtalk_endpoint(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await logout_dingtalk_user(ctx.operator_uuid)


@router.get(
    "/wecom-qr/{qr_id}.png",
    summary="获取企业微信扫码授权二维码图片（短时效 10 分钟）",
    description="返回当前用户发起企业微信扫码授权生成的临时二维码 PNG 图片，登录完成或过期后自动销毁。",
    responses=build_error_responses(404),
)
async def get_wecom_qr_image_endpoint(
    qr_id: str = ApiPath(..., description="二维码短时效随机标识"),
) -> Response:
    png_bytes = get_wecom_qr_png_bytes(qr_id)
    if png_bytes is None:
        raise HireJudgeError(404, "企业微信授权二维码已过期或不存在，请重新发起扫码绑定", "WECOM_QR_NOT_FOUND")
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.get(
    "/wecom/status",
    summary="查询当前登录用户的企业微信隔离绑定状态",
    description="严格按当前 JWT 登录用户（user_id）查询其独立沙箱中的企业微信登录状态与待扫码进度，零跨账号共享。",
    responses=build_error_responses(401),
)
async def get_wecom_status_endpoint(
    session_id: str = Query(default="", max_length=64, description="可选的本次扫码会话编号"),
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await get_wecom_user_status(ctx.operator_uuid, session_id=session_id)


@router.post(
    "/wecom/login/start",
    summary="为当前登录用户发起企业微信个人扫码授权",
    description="在当前用户专属隔离沙箱内发起企业微信扫码绑定，返回二维码图片地址与授权链接。",
    responses=build_error_responses(401, 503),
)
async def start_wecom_login_endpoint(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    res = await start_wecom_user_login(ctx.operator_uuid)
    if not res.get("ok"):
        raise HireJudgeError(
            503,
            str(res.get("error") or "发起企业微信扫码授权失败，请稍后重试"),
            "WECOM_LOGIN_START_FAILED",
        )
    return res


@router.post(
    "/wecom/logout",
    summary="断开当前登录用户的企业微信绑定并清空个人凭据",
    description="仅物理清空当前用户的企业微信隔离目录与数据库加密凭据记录，不影响平台任何其他账号。",
    responses=build_error_responses(401),
)
async def logout_wecom_endpoint(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, Any]:
    if ctx.operator_uuid is None:
        raise HireJudgeError(401, "未识别到已登录账号，请重新登录", "AUTH_REQUIRED")
    return await logout_wecom_user(ctx.operator_uuid)


async def _load_owned_agent_run(conn: Any, run_id_raw: str, ctx: RequestContext) -> tuple[UUID, dict[str, Any], str]:
    """校验并返回当前登录用户归属的 agent_runs 记录（跨用户或不存在统一 404 防枚举）。"""
    try:
        rid = UUID(run_id_raw.strip())
    except ValueError as exc:
        raise HireJudgeError(422, "非法的会话运行编号", "INVALID_RUN_ID") from exc

    role_mode = "hr_admin" if ctx.is_admin else "interviewer_blind"
    uid = ctx.operator_uuid
    include_legacy = ctx.is_sys_admin
    row = await conn.fetchrow(
        """
        SELECT id, thread_id, final_answer, steps
        FROM agent_runs
        WHERE id = $1 AND role_mode = $2
          AND (user_id = $3 OR ($4::boolean AND user_id IS NULL))
        """,
        rid,
        role_mode,
        uid,
        include_legacy,
    )
    if not row:
        raise HireJudgeError(404, "对应会话作品不存在或无权访问", "AGENT_RUN_NOT_FOUND")
    return rid, dict(row), role_mode


@router.patch(
    "/runs/{run_id}/artifact",
    summary="保存交互办公作品双击改字结果或切换历史版本（零新建表持久化）",
    description="将双击修改后的 HTML 或历史版本切换持久化至当前会话轮次，刷新页面或切换历史对话绝不丢失。",
    response_model=ArtifactMutationResponse,
    responses=build_error_responses(404, 422),
)
async def mutate_run_artifact_endpoint(
    run_id: str = ApiPath(..., description="会话运行记录 UUID (runId)"),
    body: ArtifactSaveOrSwitchRequest = ...,
    ctx: RequestContext = Depends(get_request_context),
) -> ArtifactMutationResponse:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rid, row, role_mode = await _load_owned_agent_run(conn, run_id, ctx)
        final_answer = str(row.get("final_answer") or "")
        raw_steps = _parse_jsonb(row.get("steps"), [])
        blocks = extract_html_blocks_from_markdown(final_answer)
        cur_blk = next((b for b in blocks if b.index == body.block_index), None)
        if cur_blk is None:
            raise HireJudgeError(404, "未在当前回复中找到对应的交互作品", "ARTIFACT_BLOCK_NOT_FOUND")

        if body.action == "switch":
            if body.target_version is None:
                raise HireJudgeError(422, "请指定要切换的历史版本号", "MISSING_TARGET_VERSION")
            try:
                next_steps, block_state, target_html = switch_artifact_version_in_steps(
                    raw_steps,
                    block_index=body.block_index,
                    target_version=body.target_version,
                )
            except ValueError as exc:
                raise HireJudgeError(404, str(exc), "ARTIFACT_VERSION_NOT_FOUND") from exc
            rep = sanitize_and_validate_artifact_html(target_html)
            next_answer = replace_html_block_in_markdown(final_answer, body.block_index, rep.sanitized_html)
            summary = f"已切换至第 {body.target_version} 版"
        else:
            if not (body.html or "").strip():
                raise HireJudgeError(422, "修改后的作品内容不能为空", "EMPTY_ARTIFACT_HTML")
            rep = sanitize_and_validate_artifact_html(body.html or "")
            next_steps, block_state = upsert_artifact_version_in_steps(
                raw_steps,
                block_index=body.block_index,
                new_html=rep.sanitized_html,
                initial_html=cur_blk.code,
                label=body.label or "直接修改文字",
                source=body.source,
            )
            next_answer = replace_html_block_in_markdown(final_answer, body.block_index, rep.sanitized_html)
            summary = f"已保存为第 {block_state['activeVersion']} 版（{body.label or '直接修改文字'}）"

        await conn.execute(
            """
            UPDATE agent_runs
            SET final_answer = $2, steps = $3::jsonb
            WHERE id = $1
            """,
            rid,
            next_answer,
            json.dumps(next_steps, ensure_ascii=False),
        )

    await clear_thread_history_cache(role_mode, ctx.view_epoch, str(row["thread_id"]))
    return ArtifactMutationResponse(
        run_id=str(rid),
        block_index=body.block_index,
        html=rep.sanitized_html,
        summary=summary,
        active_version=int(block_state["activeVersion"]),
        versions=list(block_state["versions"]),
        validation=rep.to_dict(),
    )


@router.post(
    "/runs/{run_id}/artifact-patch",
    summary="点选局部区块 AI 微调或沙盒运行异常自动自愈",
    description="针对用户点选的局部模块执行外科手术式局部补丁（保留其余页面完好），或自动静默修复沙盒 JS 运行时报错，并自动落盘新版本快照。",
    response_model=ArtifactMutationResponse,
    responses=build_error_responses(404, 422, 503),
)
async def patch_run_artifact_endpoint(
    run_id: str = ApiPath(..., description="会话运行记录 UUID (runId)"),
    body: ArtifactPatchRequest = ...,
    ctx: RequestContext = Depends(get_request_context),
) -> ArtifactMutationResponse:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rid, row, role_mode = await _load_owned_agent_run(conn, run_id, ctx)
        final_answer = str(row.get("final_answer") or "")
        raw_steps = _parse_jsonb(row.get("steps"), [])
        blocks = extract_html_blocks_from_markdown(final_answer)
        cur_blk = next((b for b in blocks if b.index == body.block_index), None)
        if cur_blk is None:
            raise HireJudgeError(404, "未在当前回复中找到对应的交互作品", "ARTIFACT_BLOCK_NOT_FOUND")
        base_html = (body.current_html or "").strip() or cur_blk.code

    # 外部大模型局部精修调用严格置于数据库连接释放后，禁止长事务占用连接池
    patch_res = await patch_artifact_with_llm(
        current_html=base_html,
        instruction=body.instruction,
        mode=body.mode,
        selected_selector=body.selected_selector,
        selected_snippet=body.selected_snippet,
        error_message=body.error_message,
    )
    if not patch_res.get("ok"):
        raise HireJudgeError(
            503,
            str(patch_res.get("error") or "智能局部微调暂时不可用，请稍后重试"),
            "ARTIFACT_PATCH_FAILED",
        )

    patched_html = str(patch_res["html"])
    summary = str(patch_res.get("summary") or ("已完成交互组件自动校准" if body.mode == "heal" else "已完成局部微调"))
    ver_label = (
        "自动校准修复"
        if body.mode == "heal"
        else f"局部微调：{body.instruction.strip()[:22]}"
    )

    async with pool.acquire() as conn:
        rid2, fresh_row, _ = await _load_owned_agent_run(conn, run_id, ctx)
        fresh_answer = str(fresh_row.get("final_answer") or "")
        fresh_steps = _parse_jsonb(fresh_row.get("steps"), [])
        next_steps, block_state = upsert_artifact_version_in_steps(
            fresh_steps,
            block_index=body.block_index,
            new_html=patched_html,
            initial_html=cur_blk.code,
            label=ver_label,
            source="self_heal" if body.mode == "heal" else "ai_patch",
        )
        next_answer = replace_html_block_in_markdown(fresh_answer, body.block_index, patched_html)
        await conn.execute(
            """
            UPDATE agent_runs
            SET final_answer = $2, steps = $3::jsonb
            WHERE id = $1
            """,
            rid2,
            next_answer,
            json.dumps(next_steps, ensure_ascii=False),
        )

    await clear_thread_history_cache(role_mode, ctx.view_epoch, str(row["thread_id"]))
    return ArtifactMutationResponse(
        run_id=str(rid),
        block_index=body.block_index,
        html=patched_html,
        summary=summary,
        active_version=int(block_state["activeVersion"]),
        versions=list(block_state["versions"]),
        validation=dict(patch_res.get("validation") or {}),
    )
