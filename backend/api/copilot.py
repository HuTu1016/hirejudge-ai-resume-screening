"""
AI 招聘智能体问答副驾驶（Recruiting Copilot）路由：
- POST /api/v1/copilot/chat：SSE 流式问答（自动按 RequestContext 双视角裁剪受控工具，零 PII 泄露，写操作仅返人工确认卡）；
- DELETE /api/v1/copilot/sessions/{session_id}：立即销毁指定会话的 Redis 短期上下文记忆。
"""

import time
from fastapi import APIRouter, Depends, Path as ApiPath, Request
from fastapi.responses import StreamingResponse

from agents.copilot_agent import clear_copilot_session, run_copilot_stream
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_COPILOT, build_error_responses
from core.security import RequestContext, get_request_context
from db.cache import cache_client
from schemas.hirejudge import CopilotChatRequest, CopilotSessionClearResponse

router = APIRouter(prefix="/copilot", tags=[TAG_COPILOT])

# 进程级轻量滑动窗口限流兜底（单会话每分钟最多 20 次问答，防异常脚本狂刷免费额度）
_RATE_LIMIT_WINDOW_SEC = 60
_RATE_LIMIT_MAX_REQ = 20
_MEM_RATE_BUCKETS: dict[str, list[float]] = {}


async def _enforce_copilot_rate_limit(client_key: str) -> None:
    """对 Copilot 问答入口执行每分钟 20 次的轻量滑动窗口限流。"""
    now = time.time()
    redis_key = f"hirejudge:copilot:rl:{client_key}"
    cached = await cache_client.get_json(redis_key)
    timestamps = [float(t) for t in cached if now - float(t) < _RATE_LIMIT_WINDOW_SEC] if isinstance(cached, list) else []
    if not timestamps:
        timestamps = [t for t in _MEM_RATE_BUCKETS.get(client_key, []) if now - t < _RATE_LIMIT_WINDOW_SEC]

    if len(timestamps) >= _RATE_LIMIT_MAX_REQ:
        raise HireJudgeError(
            status_code=429,
            detail="招聘智能体问答过于频繁，请稍候片刻再试（每分钟上限 20 次）",
            code="COPILOT_RATE_LIMITED",
        )
    timestamps.append(now)
    _MEM_RATE_BUCKETS[client_key] = timestamps
    await cache_client.set_json(redis_key, timestamps, ttl_seconds=_RATE_LIMIT_WINDOW_SEC + 5)


@router.post(
    "/chat",
    summary="招聘智能体问答副驾驶（SSE 流式输出 + 受控工具 + 人工确认卡）",
    description=(
        "**权限模型（双视角自动适配）**：\n"
        "- **面试官盲筛视角（默认）**：仅开放 4 个只读无 PII 工具（单人简历深挖溯源、多候选人横向 PK、岗位内混合找人、漏斗瓶颈诊断），物理隔离 `candidate_pii_vault`；\n"
        "- **HR 管理员视角（需有效 JWT + `X-Role-Mode: hr_admin` + `X-Admin-Scope: true`）**：额外解锁企业人才库语义捞人、批量发信确认卡草案、审批超时 Offer 催办确认卡草案（严禁静默写库或自动发信，所有动作必须经前端弹窗人工点击确认）。\n\n"
        "**响应格式**：`text/event-stream`（SSE），依次推送 `status`、`tool_trace`、`delta`、`citations`、`action_card`、`done` 事件帧。"
    ),
    response_description="SSE 实时事件流（text/event-stream）",
    responses=build_error_responses(422, 429, 503),
)
async def copilot_chat_stream(
    body: CopilotChatRequest,
    request: Request,
    ctx: RequestContext = Depends(get_request_context),
) -> StreamingResponse:
    """流式执行 LangGraph 招聘智能体问答并返回标准 SSE 响应流。"""
    client_ip = request.client.host if request.client else "unknown"
    rl_key = f"{client_ip}:{ctx.role_mode}:{body.session_id or 'anon'}"
    await _enforce_copilot_rate_limit(rl_key)

    effective_role = "hr_admin" if ctx.is_admin else "interviewer_blind"

    generator = run_copilot_stream(
        session_id=body.session_id,
        role_mode=effective_role,
        view_epoch=ctx.view_epoch,
        authenticated_user=ctx.authenticated_user if ctx.is_admin else None,
        scope=body.scope,
        active_job_id=body.job_id,
        active_candidate_id=body.candidate_id,
        selected_candidate_ids=body.selected_candidate_ids,
        user_message=body.message,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete(
    "/sessions/{session_id}",
    summary="清空招聘智能体短期会话记忆",
    description="立即清除当前视角与代次（`role_mode` + `view_epoch`）下指定 `sessionId` 的 Redis 短期多轮对话缓存。",
    response_model=CopilotSessionClearResponse,
    response_description="会话清空回执",
)
async def delete_copilot_session(
    session_id: str = ApiPath(..., min_length=1, max_length=64, description="要清空的智能体会话 ID"),
    ctx: RequestContext = Depends(get_request_context),
) -> CopilotSessionClearResponse:
    """销毁当前视角下的指定 Copilot 短期会话记忆。"""
    effective_role = "hr_admin" if ctx.is_admin else "interviewer_blind"
    await clear_copilot_session(effective_role, ctx.view_epoch, session_id)
    return CopilotSessionClearResponse(session_id=session_id, cleared=True)
