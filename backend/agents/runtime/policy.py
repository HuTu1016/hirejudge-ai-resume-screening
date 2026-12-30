"""
写操作权限闸门（Policy Gate）、Turbo 执行模式状态机与挂起审批身份重验（R7 / R10）：
1. 只读协作角色（面试官/审批主管）：一切非 READ/COMPUTE 动作硬拒绝；
2. 特权动作（PRIVILEGED：解锁实名、导出解敏 Excel、人工改分）：无论 Turbo 与否一律挂起确认；
3. Review 模式：所有写操作（WRITE_INTERNAL / WRITE_EXTERNAL / PRIVILEGED）挂起审批；
4. Turbo 模式：
   - WRITE_INTERNAL 自动执行并登记补偿撤销；
   - WRITE_EXTERNAL 在 TURBO_ALLOW_EXTERNAL=true 下自动执行，但若当前上下文被 web_content 或 injection 污染，强制降级为挂起审批！
5. 挂起恢复时强制重新校验：hr_admin 角色、token_jti 未吊销且与挂起时一致、view_epoch 一致。
"""

import json
import logging
import time
from typing import Any, Literal
from uuid import UUID

from agents.runtime.context import ExecutionMode, RunContext
from agents.runtime.registry import Risk
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.security import RequestContext
from db.cache import cache_client
from db.pool import get_db_pool

logger = logging.getLogger(__name__)

_EXEC_MODE_REDIS_PREFIX = "hirejudge:agent:exec_mode:"
_MEM_EXEC_MODES: dict[str, tuple[ExecutionMode, float]] = {}

# 严格绑定当前登录用户个人隔离沙箱的外部写动作（任意已登录企业角色均可操作本人空间，但一律强制本人审批确认）
SELF_SCOPED_USER_ACTIONS: frozenset[str] = frozenset({"lark_cli_exec", "dingtalk_cli_exec", "wecom_cli_exec"})


def decide_action_policy(
    risk: Risk,
    ctx: RunContext,
    action_name: str = "",
) -> Literal["execute", "interrupt", "deny"]:
    """核心权限矩阵裁决函数（纯确定性，模型无法干预）。"""
    if risk in (Risk.READ, Risk.COMPUTE):
        return "execute"

    if ctx.role_mode != "hr_admin" or not ctx.is_admin:
        if action_name in SELF_SCOPED_USER_ACTIONS and bool(ctx.operator_user_id) and bool(ctx.token_jti):
            return "interrupt"
        return "deny"

    if risk == Risk.PRIVILEGED:
        return "interrupt"

    if ctx.execution_mode != "turbo":
        return "interrupt"

    if risk == Risk.WRITE_EXTERNAL:
        settings = get_settings()
        if not settings.turbo_allow_external:
            return "interrupt"
        if ctx.taint.web_content or ctx.taint.injection:
            return "interrupt"
        return "execute"

    if ctx.taint.injection:
        return "interrupt"

    return "execute"


async def get_execution_mode_for_jti(
    role_mode: str,
    token_jti: str | None,
) -> dict[str, Any]:
    """读取指定 JWT jti 绑定的执行模式（盲筛或过期自动回落 review）。"""
    if role_mode != "hr_admin" or not token_jti:
        return {"mode": "review", "expiresAt": None, "remainingSeconds": 0}

    now = time.time()
    rkey = f"{_EXEC_MODE_REDIS_PREFIX}{token_jti}"
    cached = await cache_client.get_json(rkey)
    if isinstance(cached, dict):
        mode = cached.get("mode")
        exp = float(cached.get("expiresAt") or 0)
        if mode == "turbo" and exp > now:
            return {
                "mode": "turbo",
                "expiresAt": int(exp),
                "remainingSeconds": int(exp - now),
            }

    mem_entry = _MEM_EXEC_MODES.get(token_jti)
    if mem_entry is not None:
        m_mode, m_exp = mem_entry
        if m_mode == "turbo" and m_exp > now:
            return {
                "mode": "turbo",
                "expiresAt": int(m_exp),
                "remainingSeconds": int(m_exp - now),
            }
        _MEM_EXEC_MODES.pop(token_jti, None)

    return {"mode": "review", "expiresAt": None, "remainingSeconds": 0}


async def set_execution_mode_for_ctx(
    req_ctx: RequestContext,
    mode: ExecutionMode,
    job_id: str | None = None,
) -> dict[str, Any]:
    """切换执行模式（仅限 hr_admin），绑定当前 jti 并写入不可篡改审计表。"""
    if not req_ctx.is_admin or not req_ctx.token_jti:
        raise HireJudgeError(
            status_code=403,
            detail="仅已登录的 HR 管理员可切换智能体执行权限模式",
            code="FORBIDDEN_BLIND_ROLE",
        )

    settings = get_settings()
    ttl_sec = max(60, int(settings.turbo_ttl_minutes) * 60)
    jti = req_ctx.token_jti
    rkey = f"{_EXEC_MODE_REDIS_PREFIX}{jti}"

    if mode == "turbo":
        exp = time.time() + ttl_sec
        payload = {"mode": "turbo", "expiresAt": exp}
        _MEM_EXEC_MODES[jti] = ("turbo", exp)
        await cache_client.set_json(rkey, payload, ttl_seconds=ttl_sec)
        result = {"mode": "turbo", "expiresAt": int(exp), "remainingSeconds": ttl_sec}
    else:
        _MEM_EXEC_MODES.pop(jti, None)
        await cache_client.delete(rkey)
        result = {"mode": "review", "expiresAt": None, "remainingSeconds": 0}

    # 写入不可篡改审计日志（job_id 若无特定岗位则取首岗或零 UUID 保底以符合 NOT NULL）
    await write_agent_audit_log(
        action="execution_mode_change",
        role_mode="hr_admin",
        view_epoch=req_ctx.view_epoch,
        reason=f"HR 管理员 ({req_ctx.authenticated_user}) 将智能体执行模式切换为 {mode}",
        details={"mode": mode, "ttlMinutes": settings.turbo_ttl_minutes, "jtiPrefix": jti[:8]},
        job_id=job_id,
    )
    return result


async def revoke_agent_state_for_jti(token_jti: str | None) -> int:
    """当管理员注销时，立即销毁其 Turbo 状态并将所有绑定的挂起审批置为 voided。"""
    if not token_jti:
        return 0
    _MEM_EXEC_MODES.pop(token_jti, None)
    await cache_client.delete(f"{_EXEC_MODE_REDIS_PREFIX}{token_jti}")

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            res = await conn.execute(
                """
                UPDATE agent_pending_actions
                SET status = 'voided',
                    decision_note = '会话已注销，挂起审批自动作废',
                    decided_at = NOW()
                WHERE bound_jti = $1 AND status = 'pending'
                """,
                token_jti,
            )
            # asyncpg returns "UPDATE N"
            parts = str(res).split()
            return int(parts[-1]) if parts and parts[-1].isdigit() else 0
    except Exception as exc:
        logger.warning("Failed to void pending actions on logout: %s", exc)
        return 0


async def create_pending_action_record(
    *,
    run_id: UUID,
    thread_id: str,
    action_name: str,
    risk: Risk,
    args: dict[str, Any],
    preview: dict[str, Any],
    editable_fields: list[str],
    ctx: RunContext,
) -> UUID:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        action_id: UUID = await conn.fetchval(
            """
            INSERT INTO agent_pending_actions (
                run_id, thread_id, action_name, risk_level, args, preview,
                editable_fields, bound_jti, bound_view_epoch, status
            )
            VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7::jsonb, $8, $9, 'pending')
            RETURNING id
            """,
            run_id,
            thread_id,
            action_name,
            risk.value,
            json.dumps(args, ensure_ascii=False, default=str),
            json.dumps(preview, ensure_ascii=False, default=str),
            json.dumps(editable_fields, ensure_ascii=False),
            ctx.token_jti,
            ctx.view_epoch,
        )
        await conn.execute(
            "UPDATE agent_runs SET status = 'awaiting_approval' WHERE id = $1",
            run_id,
        )
    return action_id


async def verify_and_resolve_pending_action(
    *,
    action_id: UUID,
    thread_id: str,
    decision: Literal["approve", "reject", "edit"],
    edited_args: dict[str, Any] | None,
    req_ctx: RequestContext,
) -> dict[str, Any]:
    """
    挂起恢复前强制身份重验（R10）：
    必须当前仍为 hr_admin、jti 与挂起时完全一致且未被吊销、view_epoch 未发生盲筛切换。
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM agent_pending_actions WHERE id = $1 AND thread_id = $2",
            action_id,
            thread_id,
        )
        if row is None:
            raise HireJudgeError(404, "未找到对应的待审批动作记录", "PENDING_ACTION_NOT_FOUND")

        if row["status"] != "pending":
            raise HireJudgeError(
                409,
                f"该审批项已处于终态（{row['status']}），无法重复操作",
                "APPROVAL_ALREADY_RESOLVED",
            )

        bound_jti = row["bound_jti"]
        bound_epoch = int(row["bound_view_epoch"])
        is_self_scoped = str(row["action_name"] or "") in SELF_SCOPED_USER_ACTIONS
        role_ok = (
            (req_ctx.is_authenticated and req_ctx.operator_uuid is not None)
            if is_self_scoped
            else req_ctx.is_admin
        )
        owner_ok = True
        if is_self_scoped:
            run_owner = await conn.fetchval(
                "SELECT user_id FROM agent_runs WHERE id = $1",
                row["run_id"],
            )
            if run_owner is None or req_ctx.operator_uuid is None or run_owner != req_ctx.operator_uuid:
                owner_ok = False

        if (
            not role_ok
            or not owner_ok
            or not req_ctx.token_jti
            or req_ctx.token_jti != bound_jti
            or req_ctx.view_epoch != bound_epoch
        ):
            await conn.execute(
                """
                UPDATE agent_pending_actions
                SET status = 'voided',
                    decision_note = '视角或登录令牌已变更，原挂起审批自动作废',
                    decided_at = NOW()
                WHERE id = $1
                """,
                action_id,
            )
            raise HireJudgeError(
                403,
                "当前登录会话或视角代次已变更，原挂起审批已自动作废，请重新发起操作",
                "APPROVAL_VOIDED",
            )

        orig_args = json.loads(row["args"]) if isinstance(row["args"], str) else dict(row["args"] or {})
        editable = (
            json.loads(row["editable_fields"])
            if isinstance(row["editable_fields"], str)
            else list(row["editable_fields"] or [])
        )
        final_args = dict(orig_args)
        if decision == "edit" and edited_args:
            for k, v in edited_args.items():
                if not editable or k in editable:
                    final_args[k] = v

        next_status = "rejected" if decision == "reject" else "approved"
        await conn.execute(
            """
            UPDATE agent_pending_actions
            SET status = $2,
                args = $3::jsonb,
                decided_at = NOW()
            WHERE id = $1
            """,
            action_id,
            next_status,
            json.dumps(final_args, ensure_ascii=False, default=str),
        )

    return {
        "action_id": str(action_id),
        "run_id": str(row["run_id"]),
        "action_name": row["action_name"],
        "risk_level": row["risk_level"],
        "decision": decision,
        "approved": next_status == "approved",
        "args": final_args,
    }


async def write_agent_audit_log(
    *,
    action: str,
    role_mode: str,
    view_epoch: int,
    reason: str,
    details: dict[str, Any],
    job_id: str | None = None,
    candidate_code: str | None = None,
) -> None:
    """安全写入不可篡改审计表 pii_audit_logs（自动解析或兜底 job_id UUID）。"""
    try:
        pool = await get_db_pool()
        jid: UUID | None = None
        if job_id:
            try:
                jid = UUID(str(job_id))
            except ValueError:
                jid = None
        async with pool.acquire() as conn:
            if jid is None:
                jid = await conn.fetchval("SELECT id FROM jobs ORDER BY created_at DESC LIMIT 1")
            if jid is None:
                jid = UUID("00000000-0000-0000-0000-000000000000")
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
                """,
                jid,
                candidate_code,
                action,
                role_mode if role_mode in ("hr_admin", "interviewer_blind") else "interviewer_blind",
                max(1, int(view_epoch)),
                reason,
                json.dumps(details, ensure_ascii=False, default=str),
            )
    except Exception as exc:
        logger.warning("write_agent_audit_log skipped (%s): %s", action, exc)
