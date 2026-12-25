"""
补偿式撤销账本（Compensating Undo Ledger，解决 R8）：
- 不直接篡改只追加审计表或强删已有下游关联的数据；
- 每个可逆内部写动作登记明确的反向补偿动作与窗口截止时间（默认 10 分钟）；
- 撤销前检查下游依赖前置条件（如新建岗位下尚无简历、面试阶段尚未推进到 Offer）；
- 撤销自身亦作为新事件追加写入 pii_audit_logs (action='agent_action_undo')。
"""

from datetime import datetime, timedelta, timezone
import json
from typing import Any
from uuid import UUID

from agents.runtime.context import RunContext
from agents.runtime.internal_api import call_internal_api
from agents.runtime.policy import write_agent_audit_log
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.security import RequestContext
from db.pool import get_db_pool


def _parse_json(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


async def record_action_to_ledger(
    *,
    ctx: RunContext,
    action_name: str,
    args: dict[str, Any],
    result: dict[str, Any],
    compensation: dict[str, Any] | None,
    job_id: str | None = None,
    candidate_code: str | None = None,
) -> dict[str, Any]:
    """将已执行的写动作记入补偿账本与不可篡改审计日志。"""
    settings = get_settings()
    undo_deadline: datetime | None = None
    if compensation is not None:
        undo_deadline = datetime.now(timezone.utc) + timedelta(minutes=max(1, settings.undo_window_minutes))

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        ledger_id: UUID = await conn.fetchval(
            """
            INSERT INTO agent_action_ledger (
                run_id, thread_id, action_name, args, result,
                compensation, undo_deadline, operator_username
            )
            VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7, $8)
            RETURNING id
            """,
            ctx.run_id,
            ctx.thread_id,
            action_name,
            json.dumps(args, ensure_ascii=False, default=str),
            json.dumps(result, ensure_ascii=False, default=str),
            json.dumps(compensation, ensure_ascii=False, default=str) if compensation is not None else None,
            undo_deadline,
            ctx.authenticated_user or "hr_admin",
        )

    await write_agent_audit_log(
        action="agent_action_execute",
        role_mode=ctx.role_mode,
        view_epoch=ctx.view_epoch,
        reason=f"智能体执行写操作 {action_name}（模式={ctx.execution_mode}）",
        details={
            "ledgerId": str(ledger_id),
            "action": action_name,
            "executionMode": ctx.execution_mode,
            "undoable": compensation is not None,
        },
        job_id=job_id or ctx.active_job_id,
        candidate_code=candidate_code,
    )

    return {
        "ledgerId": str(ledger_id),
        "undoable": compensation is not None,
        "undoUntil": undo_deadline.isoformat() if undo_deadline else None,
    }


async def execute_undo_action(
    *,
    ledger_id: UUID,
    req_ctx: RequestContext,
    bearer_token: str | None,
) -> dict[str, Any]:
    """校验时间窗口与下游依赖后执行登记的补偿撤销动作。"""
    if not req_ctx.is_admin:
        raise HireJudgeError(403, "仅 HR 管理员可执行撤销操作", "FORBIDDEN_BLIND_ROLE")

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM agent_action_ledger WHERE id = $1", ledger_id)
        if row is None:
            raise HireJudgeError(404, "未找到对应的动作账本记录", "LEDGER_NOT_FOUND")
        if row["undone"]:
            raise HireJudgeError(409, "该动作已完成撤销，不可重复撤销", "ALREADY_UNDONE")

        comp = _parse_json(row["compensation"], None)
        if not comp:
            raise HireJudgeError(
                409,
                f"动作「{row['action_name']}」属于外部不可逆或特权动作，不支持撤销",
                "ACTION_NOT_UNDOABLE",
            )

        deadline: datetime | None = row["undo_deadline"]
        now = datetime.now(timezone.utc)
        if deadline is not None and now > deadline:
            raise HireJudgeError(409, "已超过撤销时间窗口，无法自动撤销", "UNDO_WINDOW_EXPIRED")

        comp_type = str(comp.get("type") or "")
        run_ctx = RunContext(
            thread_id=str(row["thread_id"] or "undo"),
            role_mode="hr_admin",
            view_epoch=req_ctx.view_epoch,
            authenticated_user=req_ctx.authenticated_user,
            token_jti=req_ctx.token_jti,
            bearer_token=bearer_token,
        )

        undo_detail: dict[str, Any] = {"compType": comp_type}

        if comp_type == "archive_created_job":
            job_id = UUID(str(comp["jobId"]))
            resume_cnt = await conn.fetchval("SELECT count(*) FROM resumes WHERE job_id = $1", job_id)
            if int(resume_cnt or 0) > 0:
                raise HireJudgeError(
                    409,
                    "该新建岗位下已有入库简历，存在下游数据依赖，拒绝自动撤销",
                    "UNDO_DEPENDENCY_CONFLICT",
                )
            status_code, body = await call_internal_api(
                "POST",
                f"/jobs/{job_id}/status",
                run_ctx,
                {"status": "archived"},
            )
            if status_code >= 400:
                raise HireJudgeError(status_code, f"补偿归档岗位失败: {body}", "UNDO_EXECUTION_FAILED")
            undo_detail["jobId"] = str(job_id)

        elif comp_type == "restore_job_weights":
            job_id_str = str(comp["jobId"])
            prev_weights = comp["previousWeights"]
            status_code, body = await call_internal_api(
                "POST",
                f"/jobs/{job_id_str}/recalculate",
                run_ctx,
                {"weights": prev_weights, "preserveOverrides": True},
            )
            if status_code >= 400:
                raise HireJudgeError(status_code, f"恢复旧版权重失败: {body}", "UNDO_EXECUTION_FAILED")
            undo_detail["jobId"] = job_id_str

        elif comp_type == "restore_job_status":
            job_id_str = str(comp["jobId"])
            prev_status = str(comp["previousStatus"])
            status_code, body = await call_internal_api(
                "POST",
                f"/jobs/{job_id_str}/status",
                run_ctx,
                {"status": prev_status},
            )
            if status_code >= 400:
                raise HireJudgeError(status_code, f"恢复岗位状态失败: {body}", "UNDO_EXECUTION_FAILED")
            undo_detail["jobId"] = job_id_str

        elif comp_type == "restore_interview_fields":
            resume_id = UUID(str(comp["candidateId"]))
            job_id = UUID(str(comp["jobId"]))
            cur_row = await conn.fetchrow(
                "SELECT pipeline_stage FROM screenings WHERE resume_id = $1 AND job_id = $2",
                resume_id,
                job_id,
            )
            if cur_row and str(cur_row["pipeline_stage"]).startswith("offer_"):
                raise HireJudgeError(
                    409,
                    "候选人已进入 Offer 阶段，存在下游依赖，禁止回退面评或题库",
                    "UNDO_DEPENDENCY_CONFLICT",
                )
            await conn.execute(
                """
                UPDATE screenings
                SET interview_questions = $3::jsonb,
                    interview_feedback = $4::jsonb,
                    pipeline_stage = $5
                WHERE resume_id = $1 AND job_id = $2
                """,
                resume_id,
                job_id,
                json.dumps(comp.get("previousQuestions") or [], ensure_ascii=False),
                json.dumps(comp["previousFeedback"], ensure_ascii=False)
                if comp.get("previousFeedback") is not None
                else None,
                str(comp.get("previousStage") or "screened"),
            )
            undo_detail["candidateId"] = str(resume_id)

        elif comp_type == "delete_kb_document":
            doc_id = UUID(str(comp["documentId"]))
            await conn.execute("DELETE FROM kb_documents WHERE id = $1", doc_id)
            undo_detail["documentId"] = str(doc_id)

        elif comp_type == "delete_or_restore_memory":
            scope = str(comp.get("scope") or "global")
            mkey = str(comp["key"])
            prev_val = comp.get("previousValue")
            if prev_val is None:
                await conn.execute("DELETE FROM agent_memories WHERE scope = $1 AND mem_key = $2", scope, mkey)
            else:
                await conn.execute(
                    "UPDATE agent_memories SET mem_value = $3 WHERE scope = $1 AND mem_key = $2",
                    scope,
                    mkey,
                    str(prev_val),
                )
            undo_detail["memoryKey"] = mkey

        elif comp_type == "delete_personal_todo":
            todo_id = UUID(str(comp["todoId"]))
            owner_id = UUID(str(comp["userId"]))
            await conn.execute("DELETE FROM personal_todos WHERE id = $1 AND user_id = $2", todo_id, owner_id)
            undo_detail["todoId"] = str(todo_id)

        elif comp_type == "restore_personal_todo_status":
            todo_id = UUID(str(comp["todoId"]))
            owner_id = UUID(str(comp["userId"]))
            prev_status = str(comp.get("previousStatus") or "todo")
            await conn.execute(
                "UPDATE personal_todos SET status = $3, completed_at = CASE WHEN $3 = 'done' THEN completed_at ELSE NULL END WHERE id = $1 AND user_id = $2",
                todo_id,
                owner_id,
                prev_status,
            )
            undo_detail["todoId"] = str(todo_id)

        elif comp_type == "delete_personal_rule":
            rule_id = UUID(str(comp["ruleId"]))
            owner_id = UUID(str(comp["userId"]))
            await conn.execute("DELETE FROM personal_rules WHERE id = $1 AND user_id = $2", rule_id, owner_id)
            undo_detail["ruleId"] = str(rule_id)

        elif comp_type == "restore_personal_rule_enabled":
            rule_id = UUID(str(comp["ruleId"]))
            owner_id = UUID(str(comp["userId"]))
            prev_en = bool(comp.get("previousEnabled", True))
            await conn.execute(
                "UPDATE personal_rules SET enabled = $3 WHERE id = $1 AND user_id = $2",
                rule_id,
                owner_id,
                prev_en,
            )
            undo_detail["ruleId"] = str(rule_id)

        else:
            raise HireJudgeError(400, f"未知的补偿动作类型: {comp_type}", "UNKNOWN_COMPENSATION")

        await conn.execute(
            "UPDATE agent_action_ledger SET undone = TRUE, undone_at = NOW() WHERE id = $1",
            ledger_id,
        )

    await write_agent_audit_log(
        action="agent_action_undo",
        role_mode="hr_admin",
        view_epoch=req_ctx.view_epoch,
        reason=f"HR 管理员撤销了动作 {row['action_name']} (ledger={ledger_id})",
        details={"ledgerId": str(ledger_id), "originalAction": row["action_name"], **undo_detail},
        job_id=undo_detail.get("jobId"),
    )

    return {
        "ledgerId": str(ledger_id),
        "undone": True,
        "originalAction": row["action_name"],
        "details": undo_detail,
    }
