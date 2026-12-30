"""
统一写操作执行与补偿登记器（Action Executor）：
总控智能体通过 submit_action 提交的所有写动作均汇聚于此：
1. 绑定静态风险等级（WRITE_INTERNAL / WRITE_EXTERNAL / PRIVILEGED）；
2. 生成人类可读的审批预览卡片字段与允许在线编辑的参数白名单；
3. 执行前采集旧状态以构造精确的反向补偿载荷（供 10 分钟窗口内一键撤销）；
4. 业务写操作统一经 call_internal_api 复用原路由的鉴权、乐观锁、防重发与审计逻辑。
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from agents.runtime.context import RunContext
from agents.runtime.guards import validate_memory_bias_free
from agents.runtime.internal_api import call_internal_api
from agents.runtime.registry import Risk
from agents.runtime.undo import record_action_to_ledger
from agents.tools.dingtalk_tools import (
    normalize_dingtalk_argv,
    run_dingtalk_cli_subprocess,
    validate_dingtalk_cli_args,
)
from agents.tools.lark_tools import normalize_lark_argv, run_lark_cli_subprocess, validate_lark_cli_args
from agents.tools.wecom_tools import (
    normalize_wecom_argv,
    run_wecom_cli_subprocess,
    validate_wecom_cli_args,
)
from agents.tools.research_tools import ingest_kb_document_to_db
from core.config import get_settings
from db.pool import get_db_pool


@dataclass(frozen=True)
class ActionDefinition:
    name: str
    label: str
    risk: Risk
    editable_fields: list[str] = field(default_factory=list)


ACTION_CATALOG: dict[str, ActionDefinition] = {
    "create_job": ActionDefinition("create_job", "新建招聘岗位", Risk.WRITE_INTERNAL, ["title", "department", "minEducation", "minYears"]),
    "update_job_rules": ActionDefinition("update_job_rules", "更新岗位四维权重并重算", Risk.WRITE_INTERNAL, ["preserveOverrides"]),
    "set_job_status": ActionDefinition("set_job_status", "变更岗位状态", Risk.WRITE_INTERNAL, ["status"]),
    "save_interview_guide": ActionDefinition("save_interview_guide", "生成并保存核心面试题单", Risk.WRITE_INTERNAL, []),
    "save_interview_feedback": ActionDefinition("save_interview_feedback", "录入面试评价并推进阶段", Risk.WRITE_INTERNAL, ["score", "summary", "interviewerName"]),
    "revive_talent": ActionDefinition("revive_talent", "人才库跨岗复捞候选人", Risk.WRITE_INTERNAL, []),
    "trigger_arbitration": ActionDefinition("trigger_arbitration", "触发三模型异构盲评仲裁", Risk.WRITE_INTERNAL, []),
    "send_interview_invites": ActionDefinition("send_interview_invites", "批量发送面试邀请邮件", Risk.WRITE_EXTERNAL, ["scheduledAt", "durationMinutes", "interviewerName", "customNote"]),
    "send_rejections": ActionDefinition("send_rejections", "批量发送婉拒邮件", Risk.WRITE_EXTERNAL, ["summaryNote", "keepInTalentPool"]),
    "send_interview_pass": ActionDefinition("send_interview_pass", "批量发送面试通过通知邮件", Risk.WRITE_EXTERNAL, ["feedbackNote"]),
    "create_offer": ActionDefinition("create_offer", "发起电子 Offer 二级审批", Risk.WRITE_INTERNAL, ["jobLevel", "baseSalaryMonthly", "bonusMonths", "expectedOnboardDate", "workLocation"]),
    "approve_offer": ActionDefinition("approve_offer", "审批通过电子 Offer 节点", Risk.WRITE_INTERNAL, ["comment"]),
    "remind_offer": ActionDefinition("remind_offer", "催办待审批电子 Offer", Risk.WRITE_INTERNAL, []),
    "send_offer_email": ActionDefinition("send_offer_email", "正式向候选人发送 Offer 录用邮件", Risk.WRITE_EXTERNAL, []),
    "override_score": ActionDefinition("override_score", "人工校准候选人评分（特权）", Risk.PRIVILEGED, ["score", "tier", "reason"]),
    "unlock_pii": ActionDefinition("unlock_pii", "解锁候选人实名与联系方式（特权）", Risk.PRIVILEGED, ["reason"]),
    "export_unmasked": ActionDefinition("export_unmasked", "导出含实名联系方式 Excel（特权）", Risk.PRIVILEGED, ["reason"]),
    "ingest_kb_doc": ActionDefinition("ingest_kb_doc", "新增企业制度知识库文档", Risk.WRITE_INTERNAL, ["title", "category"]),
    "memory_write": ActionDefinition("memory_write", "保存长期工作偏好记忆", Risk.WRITE_INTERNAL, ["value"]),
    "personal_todo_create": ActionDefinition("personal_todo_create", "新增个人待办/想法/计划", Risk.WRITE_INTERNAL, ["title"]),
    "personal_todo_complete": ActionDefinition("personal_todo_complete", "标记个人待办完成", Risk.WRITE_INTERNAL, []),
    "personal_habit_save": ActionDefinition("personal_habit_save", "记住个人工作与学习习惯", Risk.WRITE_INTERNAL, ["contentMd"]),
    "personal_rule_toggle": ActionDefinition("personal_rule_toggle", "开关个人规则包", Risk.WRITE_INTERNAL, []),
    "lark_cli_exec": ActionDefinition("lark_cli_exec", "执行飞书写入操作", Risk.WRITE_EXTERNAL, ["args", "intentSummary"]),
    "dingtalk_cli_exec": ActionDefinition("dingtalk_cli_exec", "执行钉钉写入操作", Risk.WRITE_EXTERNAL, ["args", "intentSummary"]),
    "wecom_cli_exec": ActionDefinition("wecom_cli_exec", "执行企业微信写入操作", Risk.WRITE_EXTERNAL, ["args", "intentSummary"]),
}


def build_action_preview(action_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """为前端审批卡生成清晰可读的中文预览字典。"""
    defn = ACTION_CATALOG.get(action_name)
    preview: dict[str, Any] = {"动作类型": defn.label if defn else action_name}
    for k, v in args.items():
        if k in ("candidateIds", "contentText"):
            continue
        if isinstance(v, (str, int, float, bool)) and str(v) != "":
            preview[k] = v
        elif isinstance(v, list) and v:
            preview[k] = "、".join(str(x) for x in v[:6])
        elif isinstance(v, dict) and v:
            preview[k] = json.dumps(v, ensure_ascii=False)
    if "contentText" in args:
        preview["内容长度"] = f"{len(str(args['contentText']))} 字符"
    return preview


async def execute_approved_action(
    action_name: str,
    args: dict[str, Any],
    ctx: RunContext,
) -> dict[str, Any]:
    """
    执行已通过权限闸门（Turbo 自动放行或人工批准恢复）的写动作，
    并自动写入 agent_action_ledger 与不可篡改审计表。
    """
    if action_name not in ACTION_CATALOG:
        return {"ok": False, "error": f"未知的写操作类型: {action_name}"}

    pool = await get_db_pool()
    compensation: dict[str, Any] | None = None
    job_id_for_audit: str | None = str(args.get("jobId") or ctx.active_job_id or "") or None
    cand_code_for_audit: str | None = str(args.get("candidateCode") or "") or None

    # 1. 需要保存旧状态以支持补偿撤销的内部写操作
    if action_name == "create_job":
        code, body = await call_internal_api("POST", "/jobs", ctx, args)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        new_jid = body.get("id")
        if new_jid:
            compensation = {"type": "archive_created_job", "jobId": new_jid}
            job_id_for_audit = str(new_jid)
        result = {"jobId": new_jid, "title": body.get("title")}

    elif action_name == "update_job_rules":
        jid = str(args["jobId"])
        async with pool.acquire() as conn:
            old_w = await conn.fetchval("SELECT scoring_weights FROM jobs WHERE id = $1", UUID(jid))
        prev_weights = json.loads(old_w) if isinstance(old_w, str) else dict(old_w or {})
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/recalculate",
            ctx,
            {"weights": args["weights"], "preserveOverrides": bool(args.get("preserveOverrides", True))},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_weights:
            compensation = {"type": "restore_job_weights", "jobId": jid, "previousWeights": prev_weights}
        result = {"jobId": jid, "updatedWeights": args["weights"]}

    elif action_name == "set_job_status":
        jid = str(args["jobId"])
        async with pool.acquire() as conn:
            prev_st = await conn.fetchval("SELECT status FROM jobs WHERE id = $1", UUID(jid))
        code, body = await call_internal_api("POST", f"/jobs/{jid}/status", ctx, {"status": args["status"]})
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_st:
            compensation = {"type": "restore_job_status", "jobId": jid, "previousStatus": prev_st}
        result = body

    elif action_name in ("save_interview_guide", "save_interview_feedback"):
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        async with pool.acquire() as conn:
            prev_row = await conn.fetchrow(
                "SELECT interview_questions, interview_feedback, pipeline_stage FROM screenings WHERE resume_id = $1 AND job_id = $2",
                UUID(cid),
                UUID(jid),
            )
        if action_name == "save_interview_guide":
            code, body = await call_internal_api("POST", f"/jobs/{jid}/candidates/{cid}/interview-questions", ctx)
        else:
            code, body = await call_internal_api(
                "POST",
                f"/jobs/{jid}/candidates/{cid}/interview-feedback",
                ctx,
                {
                    "decision": args["decision"],
                    "score": int(args["score"]),
                    "interviewerName": args.get("interviewerName", "面试官"),
                    "summary": args["summary"],
                    "talentTags": args.get("talentTags", []),
                },
            )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_row is not None:
            pq = json.loads(prev_row["interview_questions"]) if isinstance(prev_row["interview_questions"], str) else prev_row["interview_questions"]
            pf = json.loads(prev_row["interview_feedback"]) if isinstance(prev_row["interview_feedback"], str) else prev_row["interview_feedback"]
            compensation = {
                "type": "restore_interview_fields",
                "jobId": jid,
                "candidateId": cid,
                "previousQuestions": pq or [],
                "previousFeedback": pf,
                "previousStage": prev_row["pipeline_stage"],
            }
        result = {"candidateId": cid, "action": action_name}

    elif action_name == "revive_talent":
        entry_id = str(args["entryId"])
        code, body = await call_internal_api(
            "POST",
            f"/talent-pool/{entry_id}/revive",
            ctx,
            {"targetJobId": args["targetJobId"]},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "trigger_arbitration":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/arbitrate",
            ctx,
            {"candidateIds": args["candidateIds"]},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_interview_invites":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/interview-invite",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "scheduledAt": args.get("scheduledAt", "下周三 15:00"),
                "durationMinutes": int(args.get("durationMinutes", 45)),
                "interviewerName": args.get("interviewerName", "面试官"),
                "rawInviteText": args.get("rawInviteText", ""),
                "customNote": args.get("customNote", ""),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_rejections":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/reject",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "stage": args.get("stage", "screening"),
                "summaryNote": args.get("summaryNote", ""),
                "keepInTalentPool": bool(args.get("keepInTalentPool", True)),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_interview_pass":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/interview-pass",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "feedbackNote": args.get("feedbackNote", ""),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "create_offer":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/candidates/{cid}/offers",
            ctx,
            {
                "jobLevel": args.get("jobLevel", "P6"),
                "baseSalaryMonthly": int(args["baseSalaryMonthly"]),
                "bonusMonths": float(args.get("bonusMonths", 2.0)),
                "probationMonths": int(args.get("probationMonths", 3)),
                "probationSalaryRatio": int(args.get("probationSalaryRatio", 100)),
                "expectedOnboardDate": args["expectedOnboardDate"],
                "workLocation": args.get("workLocation", "上海 / 远程混合"),
                "remarks": args.get("remarks", ""),
                "managerApproverName": args.get("managerApproverName", "用人部门总监"),
                "managerApproverEmail": args.get("managerApproverEmail", "dept@example.com"),
                "hrbpApproverName": args.get("hrbpApproverName", "HRBP负责人"),
                "hrbpApproverEmail": args.get("hrbpApproverEmail", "hrbp@example.com"),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": body.get("id"), "offerNumber": body.get("offerNumber"), "status": body.get("status")}

    elif action_name == "approve_offer":
        oid = str(args["offerId"])
        code, body = await call_internal_api(
            "POST",
            f"/offers/{oid}/approve",
            ctx,
            {"comment": args.get("comment", "同意")},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": oid, "status": body.get("status")}

    elif action_name == "remind_offer":
        oid = str(args["offerId"])
        code, body = await call_internal_api("POST", f"/offers/{oid}/remind", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": oid, "remindCount": body.get("remindCount")}

    elif action_name == "send_offer_email":
        oid = str(args["offerId"])
        code, body = await call_internal_api("POST", f"/offers/{oid}/send-email", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "override_score":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/candidates/{cid}/override",
            ctx,
            {
                "score": float(args["score"]),
                "tier": args["tier"],
                "reason": args.get("reason", "HR 管理员人工复核校准"),
                "highRiskAcknowledged": True,
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"candidateId": cid, "effectiveScore": body.get("effectiveScore"), "tier": body.get("tier")}

    elif action_name == "unlock_pii":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api("POST", f"/jobs/{jid}/candidates/{cid}/unlock-pii", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"candidateId": cid, "unlocked": True, "maskedNotice": "实名信息已解锁并记录审计，请在候选人核验抽屉查看"}

    elif action_name == "export_unmasked":
        jid = str(args["jobId"])
        cids = args.get("candidateIds") or []
        import httpx
        from main import app

        headers = {
            "X-Role-Mode": ctx.role_mode,
            "X-View-Epoch": str(ctx.view_epoch),
            "X-Admin-Scope": "true",
        }
        if ctx.bearer_token:
            headers["Authorization"] = f"Bearer {ctx.bearer_token}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as client:
            r = await client.post(
                f"/api/v1/jobs/{jid}/export",
                headers=headers,
                json={"candidateIds": cids, "includeUnmaskedPii": True},
            )
        if r.status_code >= 400:
            return {"ok": False, "statusCode": r.status_code, "error": r.text[:200]}
        fid = uuid4()
        export_dir = Path(get_settings().upload_dir) / "agent_exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        fpath = export_dir / f"{fid}_unmasked_export.xlsx"
        fpath.write_bytes(r.content)
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agent_files (id, stored_path, original_name, file_ext, mime, size_bytes, role_mode, owner_jti)
                VALUES ($1, $2, '解敏候选人导出.xlsx', 'xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', $3, 'hr_admin', $4)
                """,
                fid,
                str(fpath),
                max(1, len(r.content)),
                ctx.token_jti,
            )
        result = {"fileId": str(fid), "downloadUrl": f"/api/v1/agent/files/{fid}/download"}

    elif action_name == "ingest_kb_doc":
        kb_res = await ingest_kb_document_to_db(
            title=str(args["title"]),
            content_text=str(args["contentText"]),
            category=str(args.get("category") or "hr_policy"),
            uploaded_by=ctx.authenticated_user or "hr_admin",
        )
        compensation = {"type": "delete_kb_document", "documentId": kb_res["documentId"]}
        result = kb_res

    elif action_name == "memory_write":
        scope = str(args.get("scope") or "global")
        mkey = str(args["key"]).strip()
        mval = str(args["value"]).strip()
        ok, err_msg = validate_memory_bias_free(mkey, mval)
        if not ok:
            return {"ok": False, "error": err_msg}
        async with pool.acquire() as conn:
            prev_val = await conn.fetchval(
                "SELECT mem_value FROM agent_memories WHERE scope = $1 AND mem_key = $2",
                scope,
                mkey,
            )
            await conn.execute(
                """
                INSERT INTO agent_memories (scope, mem_key, mem_value, updated_by)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (scope, mem_key) DO UPDATE SET mem_value = EXCLUDED.mem_value, updated_by = EXCLUDED.updated_by
                """,
                scope,
                mkey,
                mval,
                ctx.authenticated_user or "hr_admin",
            )
        compensation = {
            "type": "delete_or_restore_memory",
            "scope": scope,
            "key": mkey,
            "previousValue": prev_val,
        }
        result = {"scope": scope, "key": mkey, "saved": True}

    elif action_name == "personal_todo_create":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        from datetime import date as _date, datetime as _dt, timedelta as _td, timezone as _tz
        sdate = None
        if args.get("scheduledDate"):
            try:
                sdate = _date.fromisoformat(str(args["scheduledDate"])[:10])
            except ValueError:
                sdate = None
        rat = None
        if args.get("remindAt"):
            try:
                rat = _dt.fromisoformat(str(args["remindAt"]).replace("Z", "+00:00"))
                if rat.tzinfo is None:
                    rat = rat.replace(tzinfo=_tz(_td(hours=8)))
            except ValueError:
                rat = None
        gid = None
        if args.get("goalId"):
            try:
                gid = UUID(str(args["goalId"]))
            except ValueError:
                gid = None
        item_type = str(args.get("itemType") or "task")
        if item_type not in ("idea", "task", "plan"):
            item_type = "task"
        bucket = str(args.get("bucket") or "now")
        if bucket not in ("inbox", "now", "scheduled", "anytime"):
            bucket = "now"
        prio = max(1, min(3, int(args.get("priority") or 2)))
        energy = int(args["energyMinutes"]) if isinstance(args.get("energyMinutes"), (int, float)) else None
        async with pool.acquire() as conn:
            tid = await conn.fetchval(
                """
                INSERT INTO personal_todos (
                    user_id, goal_id, title, notes, item_type, bucket, priority,
                    energy_minutes, scheduled_date, remind_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                RETURNING id
                """,
                uid,
                gid,
                str(args["title"]).strip()[:220],
                str(args.get("notes") or "").strip()[:1000],
                item_type,
                bucket,
                prio,
                energy,
                sdate,
                rat,
            )
        compensation = {"type": "delete_personal_todo", "todoId": str(tid), "userId": str(uid)}
        result = {"todoId": str(tid), "title": str(args["title"]).strip(), "bucket": bucket}

    elif action_name == "personal_todo_complete":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        tid = UUID(str(args["todoId"]))
        async with pool.acquire() as conn:
            prev_status = await conn.fetchval(
                "SELECT status FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid
            )
            if not prev_status:
                return {"ok": False, "error": "待办事项不存在"}
            await conn.execute(
                "UPDATE personal_todos SET status = 'done', completed_at = NOW() WHERE id = $1 AND user_id = $2",
                tid,
                uid,
            )
        compensation = {
            "type": "restore_personal_todo_status",
            "todoId": str(tid),
            "userId": str(uid),
            "previousStatus": str(prev_status),
        }
        result = {"todoId": str(tid), "status": "done"}

    elif action_name == "personal_habit_save":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        content_md = str(args.get("contentMd") or args.get("content") or "").strip()
        if len(content_md) < 4:
            return {"ok": False, "error": "习惯内容过短"}
        h_name = str(args.get("name") or content_md[:28]).strip()
        src = str(args.get("source") or "explicit_chat")
        if src not in ("manual", "template", "imported", "explicit_chat", "suggested_accepted"):
            src = "explicit_chat"
        async with pool.acquire() as conn:
            rid = await conn.fetchval(
                """
                INSERT INTO personal_rules (
                    user_id, kind, name, slug, description, content_md,
                    apply_mode, source, priority, enabled
                )
                VALUES ($1, 'habit', $2, '', $3, $4, 'always', $5, 60, TRUE)
                RETURNING id
                """,
                uid,
                h_name[:120],
                "对话中直接记住的个人习惯",
                content_md[:1000],
                src,
            )
        compensation = {"type": "delete_personal_rule", "ruleId": str(rid), "userId": str(uid)}
        result = {"ruleId": str(rid), "name": h_name, "contentMd": content_md}

    elif action_name == "personal_rule_toggle":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        rid = UUID(str(args["ruleId"]))
        enabled = bool(args.get("enabled", True))
        async with pool.acquire() as conn:
            prev_en = await conn.fetchval(
                "SELECT enabled FROM personal_rules WHERE id = $1 AND user_id = $2", rid, uid
            )
            if prev_en is None:
                return {"ok": False, "error": "规则项不存在"}
            await conn.execute(
                "UPDATE personal_rules SET enabled = $3 WHERE id = $1 AND user_id = $2",
                rid,
                uid,
                enabled,
            )
        compensation = {
            "type": "restore_personal_rule_enabled",
            "ruleId": str(rid),
            "userId": str(uid),
            "previousEnabled": bool(prev_en),
        }
        result = {"ruleId": str(rid), "enabled": enabled}

    elif action_name == "lark_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行飞书个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_lark_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_lark_cli_args(argv)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_lark_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "飞书命令执行失败", "details": cli_res}
        result = cli_res

    elif action_name == "dingtalk_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行钉钉个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_dingtalk_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_dingtalk_cli_args(argv, allow_yes=False)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_dingtalk_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
            allow_yes=True,
            auto_inject_yes=True,
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "钉钉命令执行失败", "details": cli_res}
        result = cli_res

    elif action_name == "wecom_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行企业微信个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_wecom_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_wecom_cli_args(argv)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_wecom_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "企业微信命令执行失败", "details": cli_res}
        result = cli_res

    else:
        return {"ok": False, "error": f"未实现的动作处理器: {action_name}"}

    ledger_meta = await record_action_to_ledger(
        ctx=ctx,
        action_name=action_name,
        args=args,
        result=result,
        compensation=compensation,
        job_id=job_id_for_audit,
        candidate_code=cand_code_for_audit,
    )
    record_item = {
        "action": action_name,
        "label": ACTION_CATALOG[action_name].label,
        "result": result,
        **ledger_meta,
    }
    ctx.executed_actions.append(record_item)
    return {"ok": True, **record_item}
