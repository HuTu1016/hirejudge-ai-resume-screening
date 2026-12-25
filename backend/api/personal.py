"""
高瑞杰的工作台（grj）全量后端 API 路由（/api/v1/personal/*）：
- 所有端点统一经 require_personal_workbench_owner 做物理鉴权（仅 admin 专属账号可访问，其他角色一律 403）；
- 所有查询与写操作强制绑定当前登录 user_id，杜绝越权与跨账号数据泄露；
- 涵盖：今日聚焦聚合、个性化 .md 与 Dot 规则中心、极简心流待办与短长期目标、Markdown/PDF 举一反三学习工坊。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import tempfile
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Path as ApiPath, Query, Response, UploadFile
from pydantic import Field

from agents.llm_client import call_llm_json
from api.personal_deps import require_personal_workbench_owner
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_PERSONAL, build_error_responses
from core.security import RequestContext
from db.pool import get_db_pool
from pipeline.embedder import embed_text_512
from pipeline.personal_rules_engine import (
    STARTER_TEMPLATES,
    PersonalScene,
    assemble_personal_prompt_context,
    ensure_personal_profile,
    export_personal_dot_zip,
    generate_constitution_draft,
    parse_imported_dot_file,
    preview_chat_with_constitution,
    sanitize_rule_slug,
)
from pipeline.study_coach import (
    compute_sm2_schedule,
    evaluate_drill_answer,
    evaluate_feynman_explanation,
    generate_learning_roadmap,
    generate_transfer_drills,
    quick_selection_assist,
    synthesize_mastery_notes_md,
)
from pipeline.study_parser import find_cross_document_bridges, parse_study_material
from schemas.common import CamelModel

router = APIRouter(prefix="/personal", tags=[TAG_PERSONAL])

_MAX_STUDY_FILE_BYTES = 20 * 1024 * 1024


def _parse_jsonb(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


def _parse_uuid(raw: str, label: str = "ID") -> UUID:
    try:
        return UUID(str(raw).strip())
    except ValueError as exc:
        raise HireJudgeError(422, f"非法的 {label} 格式", "INVALID_UUID") from exc


def _parse_optional_uuid(raw: str | None, label: str = "ID") -> UUID | None:
    if not raw or not str(raw).strip():
        return None
    return _parse_uuid(raw, label)


def _parse_optional_date(raw: str | None) -> date | None:
    if not raw or not str(raw).strip():
        return None
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise HireJudgeError(422, f"日期格式无效：{raw}，请使用 YYYY-MM-DD", "INVALID_DATE") from exc


def _parse_optional_datetime(raw: str | None) -> datetime | None:
    if not raw or not str(raw).strip():
        return None
    txt = str(raw).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
        return dt
    except ValueError as exc:
        raise HireJudgeError(422, f"提醒时间格式无效：{raw}", "INVALID_DATETIME") from exc


def _serialize_rule(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "kind": str(row["kind"]),
        "name": str(row["name"]),
        "slug": str(row["slug"] or ""),
        "description": str(row["description"] or ""),
        "contentMd": str(row["content_md"] or ""),
        "applyMode": str(row["apply_mode"] or "always"),
        "scenes": list(row["scenes"] or []),
        "aliases": list(row["aliases"] or []),
        "source": str(row["source"] or "manual"),
        "priority": int(row["priority"] or 50),
        "enabled": bool(row["enabled"]),
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
    }


def _serialize_todo(row: Any, today: date | None = None) -> dict[str, Any]:
    today_d = today or date.today()
    sched: date | None = row["scheduled_date"]
    bucket = str(row["bucket"])
    auto_surfaced = bool(
        row["status"] == "todo" and bucket == "scheduled" and sched is not None and sched <= today_d
    )
    return {
        "id": str(row["id"]),
        "goalId": str(row["goal_id"]) if row["goal_id"] else None,
        "goalTitle": str(row["goal_title"]) if "goal_title" in row and row["goal_title"] else None,
        "title": str(row["title"]),
        "notes": str(row["notes"] or ""),
        "itemType": str(row["item_type"]),
        "bucket": bucket,
        "autoSurfaced": auto_surfaced,
        "status": str(row["status"]),
        "priority": int(row["priority"] or 2),
        "energyMinutes": int(row["energy_minutes"]) if row["energy_minutes"] is not None else None,
        "subtasks": _parse_jsonb(row["subtasks"], []),
        "scheduledDate": sched.isoformat() if sched else None,
        "remindAt": row["remind_at"].isoformat() if row["remind_at"] else None,
        "repeatRule": str(row["repeat_rule"] or "none"),
        "reminderNotifiedAt": row["reminder_notified_at"].isoformat() if row["reminder_notified_at"] else None,
        "reminderAckedAt": row["reminder_acked_at"].isoformat() if row["reminder_acked_at"] else None,
        "snoozedUntil": row["snoozed_until"].isoformat() if row["snoozed_until"] else None,
        "deferCount": int(row["defer_count"] or 0),
        "sourceStudyDocId": str(row["source_study_doc_id"]) if row["source_study_doc_id"] else None,
        "sourceStudyNodeId": str(row["source_study_node_id"]) if row["source_study_node_id"] else None,
        "completedAt": row["completed_at"].isoformat() if row["completed_at"] else None,
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
    }


def _serialize_node(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "documentId": str(row["document_id"]),
        "orderIndex": int(row["order_index"]),
        "dayIndex": int(row["day_index"]),
        "title": str(row["title"]),
        "keyConcept": str(row["key_concept"] or ""),
        "learningObjective": str(row["learning_objective"] or ""),
        "sourceSectionIds": _parse_jsonb(row["source_section_ids"], []),
        "sourcePageHint": str(row["source_page_hint"] or ""),
        "status": str(row["status"] or "pending"),
        "feynmanAttempts": _parse_jsonb(row["feynman_attempts"], []),
        "transferDrills": _parse_jsonb(row["transfer_drills"], []),
        "crossDocLinks": _parse_jsonb(row["cross_doc_links"], []),
        "linkedTodoId": str(row["linked_todo_id"]) if row["linked_todo_id"] else None,
        "updatedAt": row["updated_at"].isoformat(),
    }


def _serialize_card(row: Any) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    nxt = row["next_review_at"]
    return {
        "id": str(row["id"]),
        "documentId": str(row["document_id"]),
        "documentTitle": str(row["doc_title"]) if "doc_title" in row and row["doc_title"] else None,
        "nodeId": str(row["node_id"]) if row["node_id"] else None,
        "cardType": str(row["card_type"] or "transfer"),
        "frontPrompt": str(row["front_prompt"]),
        "backAnswer": str(row["back_answer"]),
        "sourceQuote": str(row["source_quote"] or ""),
        "sourceSectionId": str(row["source_section_id"] or ""),
        "intervalDays": int(row["interval_days"] or 1),
        "easeFactor": float(row["ease_factor"] or 2.5),
        "reviewCount": int(row["review_count"] or 0),
        "nextReviewAt": nxt.isoformat() if nxt else now.isoformat(),
        "isDue": bool(nxt is None or nxt <= now),
        "lastReviewedAt": row["last_reviewed_at"].isoformat() if row["last_reviewed_at"] else None,
        "createdAt": row["created_at"].isoformat(),
    }


async def _load_goals_with_progress(conn: Any, user_id: UUID, include_archived: bool = False) -> list[dict[str, Any]]:
    """单次聚合查询目标列表与真实关联待办完成进度（零 N+1）。"""
    rows = await conn.fetch(
        """
        SELECT g.id, g.parent_goal_id, g.horizon, g.title, g.description, g.target_date,
               g.status, g.progress_mode, g.manual_progress, g.created_at, g.updated_at,
               COUNT(t.id) FILTER (WHERE t.status <> 'dropped') AS total_todos,
               COUNT(t.id) FILTER (WHERE t.status = 'done') AS done_todos,
               MAX(t.updated_at) FILTER (WHERE t.status = 'done') AS last_done_at
        FROM personal_goals g
        LEFT JOIN personal_todos t ON t.goal_id = g.id AND t.user_id = g.user_id
        WHERE g.user_id = $1
          AND ($2::boolean OR g.status <> 'archived')
        GROUP BY g.id
        ORDER BY g.horizon DESC, g.status ASC, g.target_date ASC NULLS LAST, g.created_at DESC
        """,
        user_id,
        include_archived,
    )
    now = datetime.now(timezone.utc)
    result: list[dict[str, Any]] = []
    for r in rows:
        total = int(r["total_todos"] or 0)
        done = int(r["done_todos"] or 0)
        if str(r["progress_mode"]) == "manual":
            progress = int(r["manual_progress"] or 0)
        elif total > 0:
            progress = round(done * 100 / total)
        else:
            progress = 100 if str(r["status"]) == "completed" else 0
        last_activity = r["last_done_at"] or r["created_at"]
        stalled_days = max(0, (now - last_activity).days) if (r["status"] == "active" and progress < 100) else 0
        result.append(
            {
                "id": str(r["id"]),
                "parentGoalId": str(r["parent_goal_id"]) if r["parent_goal_id"] else None,
                "horizon": str(r["horizon"]),
                "title": str(r["title"]),
                "description": str(r["description"] or ""),
                "targetDate": r["target_date"].isoformat() if r["target_date"] else None,
                "status": str(r["status"]),
                "progressMode": str(r["progress_mode"]),
                "manualProgress": int(r["manual_progress"] or 0),
                "progress": progress,
                "totalTodos": total,
                "doneTodos": done,
                "stalledDays": stalled_days,
                "createdAt": r["created_at"].isoformat(),
                "updatedAt": r["updated_at"].isoformat(),
            }
        )
    return result


# =============================================================================
# 1. 今日聚焦默认首屏总览聚合
# =============================================================================


@router.get(
    "/overview",
    summary="获取高瑞杰工作台「今日聚焦」默认首屏聚合数据", description="获取高瑞杰工作台「今日聚焦」默认首屏聚合数据",
    responses=build_error_responses(401, 403),
)
async def get_personal_overview(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    today = date.today()
    now = datetime.now(timezone.utc)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        profile = await ensure_personal_profile(conn, uid)
        today_rows = await conn.fetch(
            """
            SELECT t.*, g.title AS goal_title
            FROM personal_todos t
            LEFT JOIN personal_goals g ON g.id = t.goal_id
            WHERE t.user_id = $1
              AND t.status = 'todo'
              AND (t.bucket = 'now' OR (t.bucket = 'scheduled' AND t.scheduled_date <= $2))
            ORDER BY t.priority ASC, t.remind_at ASC NULLS LAST, t.created_at DESC
            LIMIT 30
            """,
            uid,
            today,
        )
        due_remind_rows = await conn.fetch(
            """
            SELECT t.*, g.title AS goal_title
            FROM personal_todos t
            LEFT JOIN personal_goals g ON g.id = t.goal_id
            WHERE t.user_id = $1
              AND t.status = 'todo'
              AND t.remind_at IS NOT NULL
              AND t.reminder_acked_at IS NULL
              AND COALESCE(t.snoozed_until, t.remind_at) <= $2
            ORDER BY COALESCE(t.snoozed_until, t.remind_at) ASC
            LIMIT 10
            """,
            uid,
            now,
        )
        anytime_rows = await conn.fetch(
            """
            SELECT t.*, g.title AS goal_title
            FROM personal_todos t
            LEFT JOIN personal_goals g ON g.id = t.goal_id
            WHERE t.user_id = $1 AND t.status = 'todo' AND t.bucket = 'anytime'
            ORDER BY t.priority ASC, t.energy_minutes ASC NULLS LAST, t.updated_at DESC
            LIMIT 8
            """,
            uid,
        )
        counts_row = await conn.fetchrow(
            """
            SELECT
                COUNT(*) FILTER (WHERE status = 'todo' AND (bucket = 'now' OR (bucket = 'scheduled' AND scheduled_date <= $2))) AS now_cnt,
                COUNT(*) FILTER (WHERE status = 'todo' AND bucket = 'scheduled' AND (scheduled_date IS NULL OR scheduled_date > $2)) AS sched_cnt,
                COUNT(*) FILTER (WHERE status = 'todo' AND bucket = 'anytime') AS anytime_cnt,
                COUNT(*) FILTER (WHERE status = 'todo' AND bucket = 'inbox') AS inbox_cnt,
                COUNT(*) FILTER (WHERE status = 'done' AND completed_at >= date_trunc('day', NOW())) AS done_today_cnt
            FROM personal_todos
            WHERE user_id = $1
            """,
            uid,
            today,
        )
        goals = await _load_goals_with_progress(conn, uid, include_archived=False)
        study_rows = await conn.fetch(
            """
            SELECT d.id, d.title, d.file_type, d.estimated_minutes, d.mastery_target, d.status, d.updated_at,
                   COUNT(n.id) AS total_nodes,
                   COUNT(n.id) FILTER (WHERE n.status = 'mastered') AS mastered_nodes
            FROM study_documents d
            LEFT JOIN study_nodes n ON n.document_id = d.id
            WHERE d.user_id = $1 AND d.status <> 'archived'
            GROUP BY d.id
            ORDER BY d.updated_at DESC
            LIMIT 4
            """,
            uid,
        )
        due_reviews_cnt = int(
            await conn.fetchval(
                "SELECT COUNT(*) FROM study_review_cards WHERE user_id = $1 AND next_review_at <= NOW()",
                uid,
            )
            or 0
        )

    assembled = await assemble_personal_prompt_context(uid, scene="chat")
    return {
        "todayDate": today.isoformat(),
        "prefs": profile["prefs"],
        "counts": {
            "now": int(counts_row["now_cnt"] or 0),
            "scheduled": int(counts_row["sched_cnt"] or 0),
            "anytime": int(counts_row["anytime_cnt"] or 0),
            "inbox": int(counts_row["inbox_cnt"] or 0),
            "doneToday": int(counts_row["done_today_cnt"] or 0),
            "dueReviews": due_reviews_cnt,
            "activeStudyDocs": len(study_rows),
        },
        "todayTodos": [_serialize_todo(r, today) for r in today_rows],
        "dueReminders": [_serialize_todo(r, today) for r in due_remind_rows],
        "anytimeSuggestions": [_serialize_todo(r, today) for r in anytime_rows],
        "goals": goals[:8],
        "recentStudyDocs": [
            {
                "id": str(r["id"]),
                "title": str(r["title"]),
                "fileType": str(r["file_type"]),
                "estimatedMinutes": int(r["estimated_minutes"] or 20),
                "masteryTarget": str(r["mastery_target"]),
                "status": str(r["status"]),
                "totalNodes": int(r["total_nodes"] or 0),
                "masteredNodes": int(r["mastered_nodes"] or 0),
                "updatedAt": r["updated_at"].isoformat(),
            }
            for r in study_rows
        ],
        "activeRules": assembled.to_summary_dict(),
    }


# =============================================================================
# 2. 我的规则（ME.md 宪章 + Dot 场景规则包 + /技能 + 个人习惯 + 导入导出）
# =============================================================================


class UpdateProfileRequest(CamelModel):
    constitution_md: str | None = Field(default=None, max_length=20000)
    constitution_enabled: bool | None = Field(default=None)
    version_note: str | None = Field(default=None, max_length=120)
    prefs: dict[str, Any] | None = Field(default=None)


class RollbackProfileRequest(CamelModel):
    target_version: int = Field(..., ge=1)


class GenerateConstitutionRequest(CamelModel):
    role_background: str = Field(..., min_length=2, max_length=600)
    communication_style: str = Field(..., min_length=2, max_length=600)
    taboos_and_goals: str = Field(..., min_length=2, max_length=600)


class PreviewChatRequest(CamelModel):
    draft_constitution_md: str = Field(default="", max_length=20000)
    test_prompt: str = Field(..., min_length=1, max_length=1500)
    scene: PersonalScene = Field(default="chat")


class PersonalRuleCreateRequest(CamelModel):
    kind: Literal["rule", "command", "habit"]
    name: str = Field(..., min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=80)
    description: str = Field(default="", max_length=300)
    content_md: str = Field(..., min_length=2, max_length=12000)
    apply_mode: Literal["always", "scene", "manual"] = Field(default="always")
    scenes: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    source: Literal["manual", "template", "imported", "explicit_chat", "suggested_accepted"] = Field(default="manual")
    priority: int = Field(default=50, ge=0, le=100)
    enabled: bool = Field(default=True)


class PersonalRuleUpdateRequest(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    content_md: str | None = Field(default=None, min_length=2, max_length=12000)
    apply_mode: Literal["always", "scene", "manual"] | None = Field(default=None)
    scenes: list[str] | None = Field(default=None)
    aliases: list[str] | None = Field(default=None)
    priority: int | None = Field(default=None, ge=0, le=100)
    enabled: bool | None = Field(default=None)


class ImportDotTextRequest(CamelModel):
    filename: str = Field(default="custom.mdc", max_length=160)
    content_md: str = Field(..., min_length=4, max_length=20000)
    target_kind: Literal["auto", "constitution", "rule", "command"] = Field(default="auto")


@router.get("/rules/profile", summary="获取个人宪章 ME.md、版本快照与偏好", description="获取个人宪章 ME.md、版本快照与偏好")
async def get_personal_profile_endpoint(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        return await ensure_personal_profile(conn, uid)


@router.put("/rules/profile", summary="保存个人宪章 ME.md 与偏好（自动记录历史快照）", description="保存个人宪章 ME.md 与偏好（自动记录历史快照）")
async def update_personal_profile_endpoint(
    body: UpdateProfileRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await ensure_personal_profile(conn, uid)
        next_md = cur["constitutionMd"] if body.constitution_md is None else body.constitution_md
        next_enabled = cur["constitutionEnabled"] if body.constitution_enabled is None else body.constitution_enabled
        next_prefs = {**cur["prefs"], **(body.prefs or {})}
        next_ver = cur["version"]
        history = list(cur["versionHistory"] or [])

        if body.constitution_md is not None and body.constitution_md.strip() != cur["constitutionMd"].strip():
            if cur["constitutionMd"].strip():
                history.insert(
                    0,
                    {
                        "version": cur["version"],
                        "contentMd": cur["constitutionMd"],
                        "savedAt": cur["updatedAt"],
                        "note": (body.version_note or "自动保存前快照")[:100],
                    },
                )
                history = history[:15]
            next_ver = cur["version"] + 1

        await conn.execute(
            """
            UPDATE personal_profiles
            SET constitution_md = $2,
                constitution_enabled = $3,
                version = $4,
                version_history = $5::jsonb,
                prefs = $6::jsonb
            WHERE user_id = $1
            """,
            uid,
            next_md,
            next_enabled,
            next_ver,
            json.dumps(history, ensure_ascii=False),
            json.dumps(next_prefs, ensure_ascii=False),
        )
        return await ensure_personal_profile(conn, uid)


@router.post("/rules/profile/rollback", summary="一键回滚 ME.md 个人宪章至指定历史版本", description="一键回滚 ME.md 个人宪章至指定历史版本")
async def rollback_personal_profile_endpoint(
    body: RollbackProfileRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await ensure_personal_profile(conn, uid)
        history = list(cur["versionHistory"] or [])
        target = next((h for h in history if int(h.get("version", -1)) == body.target_version), None)
        if target is None:
            raise HireJudgeError(404, f"未找到第 v{body.target_version} 版历史快照", "SNAPSHOT_NOT_FOUND")
        if cur["constitutionMd"].strip():
            history.insert(
                0,
                {
                    "version": cur["version"],
                    "contentMd": cur["constitutionMd"],
                    "savedAt": cur["updatedAt"],
                    "note": f"回滚至 v{body.target_version} 前备份",
                },
            )
            history = history[:15]
        next_ver = cur["version"] + 1
        await conn.execute(
            """
            UPDATE personal_profiles
            SET constitution_md = $2,
                version = $3,
                version_history = $4::jsonb
            WHERE user_id = $1
            """,
            uid,
            str(target.get("contentMd") or ""),
            next_ver,
            json.dumps(history, ensure_ascii=False),
        )
        return await ensure_personal_profile(conn, uid)


@router.post("/rules/profile/generate", summary="3 句话向导生成个性化 ME.md 草案", description="3 句话向导生成个性化 ME.md 草案")
async def generate_constitution_endpoint(
    body: GenerateConstitutionRequest,
    _auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    draft = await generate_constitution_draft(
        role_background=body.role_background,
        communication_style=body.communication_style,
        taboos_and_goals=body.taboos_and_goals,
    )
    return {"constitutionMd": draft}


@router.post("/rules/preview-chat", summary="ME.md 实时试聊验证舱（用草稿即时测 AI 是否严格听话）", description="ME.md 实时试聊验证舱（用草稿即时测 AI 是否严格听话）")
async def preview_chat_endpoint(
    body: PreviewChatRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    return await preview_chat_with_constitution(
        user_id=uid,
        draft_constitution_md=body.draft_constitution_md,
        test_prompt=body.test_prompt,
        scene=body.scene,
    )


@router.get("/rules/templates", summary="获取精选开箱 .md / .mdc / 快捷技能模板库", description="获取精选开箱 .md / .mdc / 快捷技能模板库")
async def list_rule_templates_endpoint(
    _auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    return list(STARTER_TEMPLATES)


@router.get("/rules/active-context", summary="查看指定场景下当前实际生效的约束胶囊摘要", description="查看指定场景下当前实际生效的约束胶囊摘要")
async def get_active_rules_context_endpoint(
    scene: PersonalScene = Query(default="chat"),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    assembled = await assemble_personal_prompt_context(uid, scene=scene)
    return assembled.to_summary_dict()


@router.get("/rules/items", summary="列出个人规则包、快捷指令与习惯记忆", description="列出个人规则包、快捷指令与习惯记忆")
async def list_personal_rules_endpoint(
    kind: Literal["rule", "command", "habit"] | None = Query(default=None),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT * FROM personal_rules
            WHERE user_id = $1 AND ($2::text IS NULL OR kind = $2)
            ORDER BY enabled DESC, priority DESC, updated_at DESC
            """,
            uid,
            kind,
        )
    return [_serialize_rule(r) for r in rows]


@router.post("/rules/items", summary="新增个人规则包 / 快捷指令 / 习惯记忆", description="新增个人规则包 / 快捷指令 / 习惯记忆")
async def create_personal_rule_endpoint(
    body: PersonalRuleCreateRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    slug = (
        ""
        if body.kind == "habit"
        else sanitize_rule_slug(body.slug or body.name, fallback=f"{body.kind}-{uuid4().hex[:6]}")
    )
    scenes = [s for s in body.scenes if s in ("chat", "study", "todo")]
    aliases = [a.strip() for a in body.aliases if a.strip()][:8]
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if slug:
            exists = await conn.fetchval(
                "SELECT 1 FROM personal_rules WHERE user_id = $1 AND kind = $2 AND LOWER(slug) = LOWER($3)",
                uid,
                body.kind,
                slug,
            )
            if exists:
                slug = f"{slug[:56]}-{uuid4().hex[:4]}"
        row = await conn.fetchrow(
            """
            INSERT INTO personal_rules (
                user_id, kind, name, slug, description, content_md,
                apply_mode, scenes, aliases, source, priority, enabled
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text[], $9::text[], $10, $11, $12)
            RETURNING *
            """,
            uid,
            body.kind,
            body.name.strip(),
            slug,
            body.description.strip(),
            body.content_md.strip(),
            "always" if body.kind == "habit" else ("manual" if body.kind == "command" else body.apply_mode),
            scenes,
            aliases,
            body.source,
            body.priority,
            body.enabled,
        )
    return _serialize_rule(row)


@router.put("/rules/items/{rule_id}", summary="更新个人规则包 / 快捷指令 / 习惯记忆（含一键开关）", description="更新个人规则包 / 快捷指令 / 习惯记忆（含一键开关）")
async def update_personal_rule_endpoint(
    body: PersonalRuleUpdateRequest,
    rule_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    rid = _parse_uuid(rule_id, "ruleId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_rules WHERE id = $1 AND user_id = $2", rid, uid)
        if cur is None:
            raise HireJudgeError(404, "规则项不存在", "RULE_NOT_FOUND")
        next_slug = cur["slug"]
        if body.slug is not None and cur["kind"] != "habit":
            next_slug = sanitize_rule_slug(body.slug, fallback=cur["slug"] or "rule")
            dup = await conn.fetchval(
                "SELECT 1 FROM personal_rules WHERE user_id = $1 AND kind = $2 AND LOWER(slug) = LOWER($3) AND id <> $4",
                uid,
                cur["kind"],
                next_slug,
                rid,
            )
            if dup:
                raise HireJudgeError(409, f"标识「{next_slug}」已存在，请更换一个名称", "DUPLICATE_RULE_SLUG")
        next_scenes = list(cur["scenes"] or []) if body.scenes is None else [s for s in body.scenes if s in ("chat", "study", "todo")]
        next_aliases = list(cur["aliases"] or []) if body.aliases is None else [a.strip() for a in body.aliases if a.strip()][:8]
        row = await conn.fetchrow(
            """
            UPDATE personal_rules
            SET name = $3,
                slug = $4,
                description = $5,
                content_md = $6,
                apply_mode = $7,
                scenes = $8::text[],
                aliases = $9::text[],
                priority = $10,
                enabled = $11
            WHERE id = $1 AND user_id = $2
            RETURNING *
            """,
            rid,
            uid,
            body.name.strip() if body.name is not None else cur["name"],
            next_slug,
            body.description.strip() if body.description is not None else cur["description"],
            body.content_md.strip() if body.content_md is not None else cur["content_md"],
            body.apply_mode if body.apply_mode is not None else cur["apply_mode"],
            next_scenes,
            next_aliases,
            body.priority if body.priority is not None else cur["priority"],
            body.enabled if body.enabled is not None else cur["enabled"],
        )
    return _serialize_rule(row)


@router.delete("/rules/items/{rule_id}", summary="删除个人规则包 / 快捷指令 / 习惯记忆", description="删除个人规则包 / 快捷指令 / 习惯记忆")
async def delete_personal_rule_endpoint(
    rule_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    rid = _parse_uuid(rule_id, "ruleId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM personal_rules WHERE id = $1 AND user_id = $2", rid, uid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "规则项不存在", "RULE_NOT_FOUND")
    return {"deleted": True, "id": str(rid)}


@router.post("/rules/import", summary="导入 .md / .mdc / .cursorrules / AGENTS.md 配置文件", description="导入 .md / .mdc / .cursorrules / AGENTS.md 配置文件")
async def import_dot_rule_endpoint(
    body: ImportDotTextRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    parsed = parse_imported_dot_file(body.filename, body.content_md)
    target_kind = parsed["targetKind"] if body.target_kind == "auto" else body.target_kind

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if target_kind == "constitution":
            cur = await ensure_personal_profile(conn, uid)
            history = list(cur["versionHistory"] or [])
            if cur["constitutionMd"].strip():
                history.insert(
                    0,
                    {
                        "version": cur["version"],
                        "contentMd": cur["constitutionMd"],
                        "savedAt": cur["updatedAt"],
                        "note": f"导入 {body.filename} 前自动备份",
                    },
                )
                history = history[:15]
            await conn.execute(
                """
                UPDATE personal_profiles
                SET constitution_md = $2, constitution_enabled = TRUE, version = $3, version_history = $4::jsonb
                WHERE user_id = $1
                """,
                uid,
                parsed["contentMd"],
                cur["version"] + 1,
                json.dumps(history, ensure_ascii=False),
            )
            profile = await ensure_personal_profile(conn, uid)
            return {"importedAs": "constitution", "profile": profile, "parsed": parsed}

        kind = "command" if target_kind == "command" else "rule"
        slug = sanitize_rule_slug(parsed["slug"], fallback=f"imp-{uuid4().hex[:6]}")
        exists = await conn.fetchval(
            "SELECT 1 FROM personal_rules WHERE user_id = $1 AND kind = $2 AND LOWER(slug) = LOWER($3)",
            uid,
            kind,
            slug,
        )
        if exists:
            slug = f"{slug[:56]}-{uuid4().hex[:4]}"
        row = await conn.fetchrow(
            """
            INSERT INTO personal_rules (
                user_id, kind, name, slug, description, content_md,
                apply_mode, scenes, aliases, source, priority, enabled
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text[], $9::text[], 'imported', 60, TRUE)
            RETURNING *
            """,
            uid,
            kind,
            parsed["name"],
            slug,
            parsed["description"],
            parsed["contentMd"],
            "manual" if kind == "command" else parsed["applyMode"],
            parsed["scenes"],
            parsed["aliases"],
        )
    return {"importedAs": kind, "item": _serialize_rule(row), "parsed": parsed}


@router.get("/rules/export", summary="一键导出标准 Cursor / Codex 兼容个人配置包 (.zip)", description="一键导出标准 Cursor / Codex 兼容个人配置包 (.zip)")
async def export_dot_zip_endpoint(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> Response:
    _ctx, uid = auth
    zip_bytes = await export_personal_dot_zip(uid)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="gaoruijie-dotfiles.zip"'},
    )


# =============================================================================
# 3. 极简心流待办与短期 / 长期目标系统
# =============================================================================


class GoalCreateRequest(CamelModel):
    parent_goal_id: str | None = Field(default=None)
    horizon: Literal["short_term", "long_term"] = Field(default="short_term")
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    target_date: str | None = Field(default=None)
    progress_mode: Literal["auto", "manual"] = Field(default="auto")
    manual_progress: int = Field(default=0, ge=0, le=100)


class GoalUpdateRequest(CamelModel):
    parent_goal_id: str | None = Field(default=None)
    horizon: Literal["short_term", "long_term"] | None = Field(default=None)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_date: str | None = Field(default=None)
    status: Literal["active", "completed", "archived"] | None = Field(default=None)
    progress_mode: Literal["auto", "manual"] | None = Field(default=None)
    manual_progress: int | None = Field(default=None, ge=0, le=100)


class SubtaskItem(CamelModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    title: str = Field(..., min_length=1, max_length=200)
    done: bool = Field(default=False)


class TodoCreateRequest(CamelModel):
    goal_id: str | None = Field(default=None)
    title: str = Field(..., min_length=1, max_length=240)
    notes: str = Field(default="", max_length=4000)
    item_type: Literal["idea", "task", "plan"] = Field(default="task")
    bucket: Literal["inbox", "now", "scheduled", "anytime"] = Field(default="now")
    priority: int = Field(default=2, ge=1, le=3)
    energy_minutes: int | None = Field(default=None, ge=5, le=480)
    subtasks: list[SubtaskItem] = Field(default_factory=list)
    scheduled_date: str | None = Field(default=None)
    remind_at: str | None = Field(default=None)
    repeat_rule: Literal["none", "daily", "weekdays", "weekly", "monthly"] = Field(default="none")


class TodoUpdateRequest(CamelModel):
    goal_id: str | None = Field(default=None)
    clear_goal: bool = Field(default=False)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    notes: str | None = Field(default=None, max_length=4000)
    item_type: Literal["idea", "task", "plan"] | None = Field(default=None)
    bucket: Literal["inbox", "now", "scheduled", "anytime"] | None = Field(default=None)
    status: Literal["todo", "done", "dropped"] | None = Field(default=None)
    priority: int | None = Field(default=None, ge=1, le=3)
    energy_minutes: int | None = Field(default=None, ge=5, le=480)
    subtasks: list[SubtaskItem] | None = Field(default=None)
    scheduled_date: str | None = Field(default=None)
    clear_schedule: bool = Field(default=False)
    remind_at: str | None = Field(default=None)
    clear_remind: bool = Field(default=False)
    repeat_rule: Literal["none", "daily", "weekdays", "weekly", "monthly"] | None = Field(default=None)


class TodoDeferRequest(CamelModel):
    target: Literal["tomorrow", "next_week", "anytime"] = Field(default="tomorrow")


class TodoAckReminderRequest(CamelModel):
    action: Literal["ack", "snooze_15m", "snooze_1h", "done"] = Field(default="ack")


class AiCaptureTodosRequest(CamelModel):
    text: str = Field(..., min_length=1, max_length=2000)
    default_goal_id: str | None = Field(default=None)


@router.get("/goals", summary="获取短期 / 长期目标列表及自动进度", description="获取短期 / 长期目标列表及自动进度")
async def list_personal_goals_endpoint(
    include_archived: bool = Query(default=False),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        return await _load_goals_with_progress(conn, uid, include_archived=include_archived)


@router.post("/goals", summary="新建短期 / 长期目标", description="新建短期 / 长期目标")
async def create_personal_goal_endpoint(
    body: GoalCreateRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    parent_uid = _parse_optional_uuid(body.parent_goal_id, "parentGoalId")
    tdate = _parse_optional_date(body.target_date)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if parent_uid is not None:
            ok_p = await conn.fetchval("SELECT 1 FROM personal_goals WHERE id = $1 AND user_id = $2", parent_uid, uid)
            if not ok_p:
                raise HireJudgeError(404, "关联的上级长期目标不存在", "GOAL_NOT_FOUND")
        gid = await conn.fetchval(
            """
            INSERT INTO personal_goals (
                user_id, parent_goal_id, horizon, title, description,
                target_date, progress_mode, manual_progress
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
            """,
            uid,
            parent_uid,
            body.horizon,
            body.title.strip(),
            body.description.strip(),
            tdate,
            body.progress_mode,
            body.manual_progress,
        )
        goals = await _load_goals_with_progress(conn, uid, include_archived=True)
    return next(g for g in goals if g["id"] == str(gid))


@router.put("/goals/{goal_id}", summary="更新短期 / 长期目标", description="更新短期 / 长期目标")
async def update_personal_goal_endpoint(
    body: GoalUpdateRequest,
    goal_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    gid = _parse_uuid(goal_id, "goalId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_goals WHERE id = $1 AND user_id = $2", gid, uid)
        if cur is None:
            raise HireJudgeError(404, "目标不存在", "GOAL_NOT_FOUND")
        next_parent = cur["parent_goal_id"]
        if body.parent_goal_id is not None:
            next_parent = _parse_optional_uuid(body.parent_goal_id, "parentGoalId")
            if next_parent == gid:
                raise HireJudgeError(422, "目标不能挂靠到自身", "INVALID_PARENT_GOAL")
        next_date = cur["target_date"] if body.target_date is None else _parse_optional_date(body.target_date)
        await conn.execute(
            """
            UPDATE personal_goals
            SET parent_goal_id = $3,
                horizon = $4,
                title = $5,
                description = $6,
                target_date = $7,
                status = $8,
                progress_mode = $9,
                manual_progress = $10
            WHERE id = $1 AND user_id = $2
            """,
            gid,
            uid,
            next_parent,
            body.horizon or cur["horizon"],
            body.title.strip() if body.title is not None else cur["title"],
            body.description.strip() if body.description is not None else cur["description"],
            next_date,
            body.status or cur["status"],
            body.progress_mode or cur["progress_mode"],
            body.manual_progress if body.manual_progress is not None else cur["manual_progress"],
        )
        goals = await _load_goals_with_progress(conn, uid, include_archived=True)
    return next(g for g in goals if g["id"] == str(gid))


@router.delete("/goals/{goal_id}", summary="删除目标（关联待办自动保留并解绑）", description="删除目标（关联待办自动保留并解绑）")
async def delete_personal_goal_endpoint(
    goal_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    gid = _parse_uuid(goal_id, "goalId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM personal_goals WHERE id = $1 AND user_id = $2", gid, uid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "目标不存在", "GOAL_NOT_FOUND")
    return {"deleted": True, "id": str(gid)}


@router.get("/todos", summary="按时机桶/状态/目标/空闲时长筛选待办事项", description="按时机桶/状态/目标/空闲时长筛选待办事项")
async def list_personal_todos_endpoint(
    bucket: Literal["all", "inbox", "now", "scheduled", "anytime"] = Query(default="all"),
    status: Literal["todo", "done", "all"] = Query(default="todo"),
    goal_id: str | None = Query(default=None),
    max_minutes: int | None = Query(default=None, ge=5, le=480),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    _ctx, uid = auth
    gid = _parse_optional_uuid(goal_id, "goalId")
    today = date.today()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if bucket == "now" and status == "todo":
            rows = await conn.fetch(
                """
                SELECT t.*, g.title AS goal_title
                FROM personal_todos t
                LEFT JOIN personal_goals g ON g.id = t.goal_id
                WHERE t.user_id = $1
                  AND t.status = 'todo'
                  AND (t.bucket = 'now' OR (t.bucket = 'scheduled' AND t.scheduled_date <= $2))
                  AND ($3::uuid IS NULL OR t.goal_id = $3)
                  AND ($4::int IS NULL OR COALESCE(t.energy_minutes, 30) <= $4)
                ORDER BY t.priority ASC, t.remind_at ASC NULLS LAST, t.created_at DESC
                """,
                uid,
                today,
                gid,
                max_minutes,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT t.*, g.title AS goal_title
                FROM personal_todos t
                LEFT JOIN personal_goals g ON g.id = t.goal_id
                WHERE t.user_id = $1
                  AND ($2::text = 'all' OR t.status = $2)
                  AND ($3::text = 'all' OR t.bucket = $3)
                  AND ($4::uuid IS NULL OR t.goal_id = $4)
                  AND ($5::int IS NULL OR COALESCE(t.energy_minutes, 30) <= $5)
                ORDER BY
                  CASE WHEN t.status = 'todo' THEN 0 ELSE 1 END,
                  t.priority ASC,
                  t.scheduled_date ASC NULLS LAST,
                  t.completed_at DESC NULLS LAST,
                  t.created_at DESC
                LIMIT 200
                """,
                uid,
                status,
                bucket,
                gid,
                max_minutes,
            )
    return [_serialize_todo(r, today) for r in rows]


@router.post("/todos", summary="新建待办 / 想法 / 计划", description="新建待办 / 想法 / 计划")
async def create_personal_todo_endpoint(
    body: TodoCreateRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    gid = _parse_optional_uuid(body.goal_id, "goalId")
    sdate = _parse_optional_date(body.scheduled_date)
    rat = _parse_optional_datetime(body.remind_at)
    bucket = body.bucket
    if sdate is not None and bucket == "now" and sdate > date.today():
        bucket = "scheduled"
    if rat is not None and sdate is None:
        sdate = rat.astimezone(timezone(timedelta(hours=8))).date()

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if gid is not None:
            ok_g = await conn.fetchval("SELECT 1 FROM personal_goals WHERE id = $1 AND user_id = $2", gid, uid)
            if not ok_g:
                raise HireJudgeError(404, "关联的目标不存在", "GOAL_NOT_FOUND")
        tid = await conn.fetchval(
            """
            INSERT INTO personal_todos (
                user_id, goal_id, title, notes, item_type, bucket, priority,
                energy_minutes, subtasks, scheduled_date, remind_at, repeat_rule
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12)
            RETURNING id
            """,
            uid,
            gid,
            body.title.strip(),
            body.notes.strip(),
            body.item_type,
            bucket,
            body.priority,
            body.energy_minutes,
            json.dumps([s.model_dump() for s in body.subtasks], ensure_ascii=False),
            sdate,
            rat,
            body.repeat_rule,
        )
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    return _serialize_todo(row)


@router.put("/todos/{todo_id}", summary="更新待办详情、时机桶、子步骤或提醒时间", description="更新待办详情、时机桶、子步骤或提醒时间")
async def update_personal_todo_endpoint(
    body: TodoUpdateRequest,
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
        if cur is None:
            raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")

        next_goal = None if body.clear_goal else (_parse_optional_uuid(body.goal_id, "goalId") if body.goal_id is not None else cur["goal_id"])
        next_sdate = None if body.clear_schedule else (_parse_optional_date(body.scheduled_date) if body.scheduled_date is not None else cur["scheduled_date"])
        next_rat = None if body.clear_remind else (_parse_optional_datetime(body.remind_at) if body.remind_at is not None else cur["remind_at"])
        reset_ack = body.remind_at is not None and next_rat != cur["remind_at"]
        next_status = body.status or cur["status"]
        next_completed_at = cur["completed_at"]
        if next_status == "done" and cur["status"] != "done":
            next_completed_at = datetime.now(timezone.utc)
        elif next_status == "todo" and cur["status"] != "todo":
            next_completed_at = None

        await conn.execute(
            """
            UPDATE personal_todos
            SET goal_id = $3,
                title = $4,
                notes = $5,
                item_type = $6,
                bucket = $7,
                status = $8,
                priority = $9,
                energy_minutes = $10,
                subtasks = $11::jsonb,
                scheduled_date = $12,
                remind_at = $13,
                repeat_rule = $14,
                reminder_acked_at = CASE WHEN $15::boolean THEN NULL ELSE reminder_acked_at END,
                snoozed_until = CASE WHEN $15::boolean THEN NULL ELSE snoozed_until END,
                completed_at = $16
            WHERE id = $1 AND user_id = $2
            """,
            tid,
            uid,
            next_goal,
            body.title.strip() if body.title is not None else cur["title"],
            body.notes.strip() if body.notes is not None else cur["notes"],
            body.item_type or cur["item_type"],
            body.bucket or cur["bucket"],
            next_status,
            body.priority if body.priority is not None else cur["priority"],
            body.energy_minutes if body.energy_minutes is not None else cur["energy_minutes"],
            json.dumps([s.model_dump() for s in body.subtasks], ensure_ascii=False)
            if body.subtasks is not None
            else json.dumps(_parse_jsonb(cur["subtasks"], []), ensure_ascii=False),
            next_sdate,
            next_rat,
            body.repeat_rule or cur["repeat_rule"],
            reset_ack,
            next_completed_at,
        )
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    return _serialize_todo(row)


def _compute_next_repeat_date(base: date, repeat_rule: str) -> date:
    if repeat_rule == "daily":
        return base + timedelta(days=1)
    if repeat_rule == "weekdays":
        nxt = base + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        return nxt
    if repeat_rule == "weekly":
        return base + timedelta(days=7)
    if repeat_rule == "monthly":
        m = base.month + 1
        y = base.year + (1 if m > 12 else 0)
        m = 1 if m > 12 else m
        d = min(base.day, 28)
        return date(y, m, d)
    return base + timedelta(days=1)


@router.post("/todos/{todo_id}/toggle", summary="切换待办完成状态（周期任务自动生成下期）", description="切换待办完成状态（周期任务自动生成下期）")
async def toggle_personal_todo_endpoint(
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    now = datetime.now(timezone.utc)
    pool = await get_db_pool()
    next_recurring_id: str | None = None
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
        if cur is None:
            raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")
        marking_done = cur["status"] != "done"
        next_status = "done" if marking_done else "todo"
        await conn.execute(
            """
            UPDATE personal_todos
            SET status = $3,
                completed_at = $4,
                reminder_acked_at = CASE WHEN $5::boolean THEN COALESCE(reminder_acked_at, NOW()) ELSE reminder_acked_at END
            WHERE id = $1 AND user_id = $2
            """,
            tid,
            uid,
            next_status,
            now if marking_done else None,
            marking_done,
        )
        if marking_done and str(cur["repeat_rule"] or "none") != "none":
            base_d = cur["scheduled_date"] or date.today()
            nxt_d = _compute_next_repeat_date(base_d, str(cur["repeat_rule"]))
            nxt_rat = None
            if cur["remind_at"] is not None:
                delta_days = (nxt_d - base_d).days
                nxt_rat = cur["remind_at"] + timedelta(days=max(1, delta_days))
            new_id = await conn.fetchval(
                """
                INSERT INTO personal_todos (
                    user_id, goal_id, title, notes, item_type, bucket, priority,
                    energy_minutes, subtasks, scheduled_date, remind_at, repeat_rule
                )
                VALUES ($1, $2, $3, $4, $5, 'scheduled', $6, $7, $8::jsonb, $9, $10, $11)
                RETURNING id
                """,
                uid,
                cur["goal_id"],
                cur["title"],
                cur["notes"],
                cur["item_type"],
                cur["priority"],
                cur["energy_minutes"],
                json.dumps(
                    [{**s, "done": False} for s in _parse_jsonb(cur["subtasks"], []) if isinstance(s, dict)],
                    ensure_ascii=False,
                ),
                nxt_d,
                nxt_rat,
                cur["repeat_rule"],
            )
            next_recurring_id = str(new_id)
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    data = _serialize_todo(row)
    data["nextRecurringTodoId"] = next_recurring_id
    return data


@router.post("/todos/{todo_id}/defer", summary="温和顺延待办（记录顺延次数并在反复卡壳时给拆解建议）", description="温和顺延待办（记录顺延次数并在反复卡壳时给拆解建议）")
async def defer_personal_todo_endpoint(
    body: TodoDeferRequest,
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    today = date.today()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
        if cur is None:
            raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")
        if body.target == "anytime":
            next_bucket = "anytime"
            next_date = None
        elif body.target == "next_week":
            next_bucket = "scheduled"
            next_date = today + timedelta(days=7)
        else:
            next_bucket = "scheduled"
            next_date = today + timedelta(days=1)
        await conn.execute(
            """
            UPDATE personal_todos
            SET bucket = $3,
                scheduled_date = $4,
                defer_count = defer_count + 1
            WHERE id = $1 AND user_id = $2
            """,
            tid,
            uid,
            next_bucket,
            next_date,
        )
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    out = _serialize_todo(row)
    if out["deferCount"] >= 3:
        out["gentleHint"] = "这件事已经顺延多次，建议点一下「AI 拆第一步」把它缩成一个 10 分钟就能启动的小动作。"
    return out


@router.post("/todos/{todo_id}/ack-reminder", summary="处理到期提醒（知道了 / 推迟 15 分钟 / 推迟 1 小时 / 标记完成）", description="处理到期提醒（知道了 / 推迟 15 分钟 / 推迟 1 小时 / 标记完成）")
async def ack_todo_reminder_endpoint(
    body: TodoAckReminderRequest,
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    now = datetime.now(timezone.utc)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
        if cur is None:
            raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")
        if body.action == "done":
            await conn.execute(
                """
                UPDATE personal_todos
                SET status = 'done', completed_at = $3, reminder_acked_at = $3, reminder_notified_at = COALESCE(reminder_notified_at, $3)
                WHERE id = $1 AND user_id = $2
                """,
                tid,
                uid,
                now,
            )
        elif body.action == "snooze_15m":
            await conn.execute(
                """
                UPDATE personal_todos
                SET snoozed_until = $3, reminder_notified_at = $4
                WHERE id = $1 AND user_id = $2
                """,
                tid,
                uid,
                now + timedelta(minutes=15),
                now,
            )
        elif body.action == "snooze_1h":
            await conn.execute(
                """
                UPDATE personal_todos
                SET snoozed_until = $3, reminder_notified_at = $4
                WHERE id = $1 AND user_id = $2
                """,
                tid,
                uid,
                now + timedelta(hours=1),
                now,
            )
        else:
            await conn.execute(
                """
                UPDATE personal_todos
                SET reminder_acked_at = $3, reminder_notified_at = COALESCE(reminder_notified_at, $3)
                WHERE id = $1 AND user_id = $2
                """,
                tid,
                uid,
                now,
            )
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    return _serialize_todo(row)


@router.delete("/todos/{todo_id}", summary="删除待办事项", description="删除待办事项")
async def delete_personal_todo_endpoint(
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")
    return {"deleted": True, "id": str(tid)}


def _heuristic_parse_capture_items(text: str, today: date) -> list[dict[str, Any]]:
    """无 LLM 时的精准中文自然语言速记拆解兜底（支持立马/今天/明天/有空/想法/计划分流）。"""
    segments = [s.strip(" ，。；;、") for s in re.split(r"[;\n；。]+|(?:\s+另外\s+)|(?:\s+还有\s+)", text) if s.strip(" ，。；;、")]
    if not segments:
        segments = [text.strip()]
    items: list[dict[str, Any]] = []
    for seg in segments[:8]:
        if len(seg) < 2:
            continue
        item_type = "idea" if any(k in seg for k in ("想法", "点子", "灵感", "构思", "以后想做")) else (
            "plan" if any(k in seg for k in ("计划", "规划", "阶段", "复习完", "系列", "拆解")) else "task"
        )
        sched_date: str | None = None
        if any(k in seg for k in ("有空", "闲着", "抽空", "不急", "随手")):
            bucket = "anytime"
        elif item_type == "idea" and not any(k in seg for k in ("立马", "马上", "今晚", "今天", "明天")):
            bucket = "inbox"
        elif any(k in seg for k in ("明天", "后天", "下周", "周", "号", "月底", "点前")):
            bucket = "scheduled"
            if "明天" in seg:
                sched_date = (today + timedelta(days=1)).isoformat()
            elif "后天" in seg:
                sched_date = (today + timedelta(days=2)).isoformat()
            elif "下周" in seg:
                sched_date = (today + timedelta(days=7)).isoformat()
            else:
                sched_date = (today + timedelta(days=1)).isoformat()
        else:
            bucket = "now"
        prio = 1 if any(k in seg for k in ("立马", "马上", "紧急", "必须", "今晚")) else 2
        energy = 15 if any(k in seg for k in ("发", "回", "看", "查", "整理")) else 45
        items.append(
            {
                "title": seg[:180],
                "itemType": item_type,
                "bucket": bucket,
                "priority": prio,
                "energyMinutes": energy,
                "scheduledDate": sched_date,
                "remindAt": None,
                "notes": "",
            }
        )
    return items


@router.post("/todos/ai-capture", summary="AI 自然语言一句速记拆解并自动分流落库", description="AI 自然语言一句速记拆解并自动分流落库")
async def ai_capture_todos_endpoint(
    body: AiCaptureTodosRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    today = date.today()
    default_gid = _parse_optional_uuid(body.default_goal_id, "defaultGoalId")
    personal_ctx = await assemble_personal_prompt_context(uid, scene="todo")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        goals = await _load_goals_with_progress(conn, uid, include_archived=False)

    goals_hint = "\n".join(f"- {g['id']}: [{g['horizon']}] {g['title']}" for g in goals[:10]) or "暂无目标"
    sys_prompt = (
        f"你是高瑞杰工作台的极速待办捕获助手。今天日期是 {today.isoformat()}（东八区 +08:00）。"
        "请把用户输入的一句或多句自然语言拆解为 1~6 条清晰待办/想法/计划，自动判断：\n"
        "- itemType: idea(想法灵感) / task(单步可执行) / plan(多步计划)\n"
        "- bucket: inbox(灵感池) / now(立马要做或今天必做) / scheduled(明确未来日期或具体时刻) / anytime(有空要做)\n"
        "- priority: 1(高) / 2(中) / 3(低)；energyMinutes: 预估耗时分钟(10/15/30/45/60)\n"
        "- scheduledDate: YYYY-MM-DD 或 null；remindAt: ISO8601带+08:00(仅明确说具体时刻如15:00时填写)或 null\n"
        "- goalId: 若明显属于下方某个活跃目标则填其 UUID，否则 null。\n"
        '严格输出 JSON：{"items": [{"title": "...", "itemType": "task", "bucket": "now", "priority": 2, "energyMinutes": 30, "scheduledDate": null, "remindAt": null, "goalId": null, "notes": ""}]}'
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    parsed_items: list[dict[str, Any]] = []
    try:
        res = await call_llm_json(
            sys_prompt,
            f"当前活跃目标：\n{goals_hint}\n\n用户速记原文：\n{body.text.strip()}",
            timeout_seconds=18.0,
        )
        if isinstance(res, dict) and isinstance(res.get("items"), list) and res["items"]:
            parsed_items = [x for x in res["items"] if isinstance(x, dict) and str(x.get("title") or "").strip()][:8]
    except Exception:
        pass

    if not parsed_items:
        parsed_items = _heuristic_parse_capture_items(body.text, today)

    valid_goal_ids = {g["id"] for g in goals}
    created: list[dict[str, Any]] = []
    async with pool.acquire() as conn:
        for it in parsed_items:
            raw_gid = str(it.get("goalId") or "").strip()
            resolved_gid = UUID(raw_gid) if raw_gid in valid_goal_ids else default_gid
            item_type = str(it.get("itemType") or "task")
            if item_type not in ("idea", "task", "plan"):
                item_type = "task"
            bucket = str(it.get("bucket") or "now")
            if bucket not in ("inbox", "now", "scheduled", "anytime"):
                bucket = "now"
            prio = max(1, min(3, int(it.get("priority") or 2)))
            energy_raw = it.get("energyMinutes")
            energy = max(5, min(240, int(energy_raw))) if isinstance(energy_raw, (int, float)) else None
            sdate = None
            try:
                sdate = _parse_optional_date(it.get("scheduledDate"))
            except HireJudgeError:
                sdate = None
            rat = None
            try:
                rat = _parse_optional_datetime(it.get("remindAt"))
            except HireJudgeError:
                rat = None
            if rat is not None and sdate is None:
                sdate = rat.astimezone(timezone(timedelta(hours=8))).date()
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
                resolved_gid,
                str(it["title"]).strip()[:220],
                str(it.get("notes") or "").strip()[:1000],
                item_type,
                bucket,
                prio,
                energy,
                sdate,
                rat,
            )
            row = await conn.fetchrow(
                "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
                tid,
            )
            created.append(_serialize_todo(row, today))

    return {"created": created, "count": len(created)}


@router.post("/todos/ai-plan-today", summary="AI 结合目标与个人约束生成克制可执行的今日聚焦规划", description="AI 结合目标与个人约束生成克制可执行的今日聚焦规划")
async def ai_plan_today_endpoint(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    today = date.today()
    personal_ctx = await assemble_personal_prompt_context(uid, scene="todo")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        profile = await ensure_personal_profile(conn, uid)
        todos = await conn.fetch(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.user_id = $1 AND t.status = 'todo' ORDER BY t.priority ASC, t.scheduled_date ASC NULLS LAST LIMIT 40",
            uid,
        )
        goals = await _load_goals_with_progress(conn, uid, include_archived=False)

    limit = int(profile["prefs"].get("dailyOverloadLimit", 5) or 5)
    todo_lines = "\n".join(
        f"- id={r['id']} | bucket={r['bucket']} | p={r['priority']} | min={r['energy_minutes'] or 30} | sched={r['scheduled_date']} | goal={r['goal_title'] or '无'} | {r['title']}"
        for r in todos
    ) or "当前暂无未完成待办"
    goal_lines = "\n".join(f"- [{g['horizon']}] {g['title']} (进度 {g['progress']}%，停滞 {g['stalledDays']} 天)" for g in goals[:8]) or "暂无目标"

    sys_prompt = (
        f"你是高瑞杰的理性防过载排期官。今天是 {today.isoformat()}，今日核心任务上限为 {limit} 件。"
        "请从当前待办中挑选最应该在今天拿下的核心清单，给出克制的安排建议与砍掉/顺延理由。严禁使用表情符号。"
        '输出严格 JSON：{"focusIds": ["todoUuid"], "planMarkdown": "清晰精炼的今日节奏建议(200字内)", "overloadWarning": "若超载则提示，否则空字符串"}'
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    valid_ids = {str(r["id"]) for r in todos}
    try:
        parsed = await call_llm_json(
            sys_prompt,
            f"活跃目标：\n{goal_lines}\n\n当前未完成待办：\n{todo_lines}",
            timeout_seconds=22.0,
        )
        if isinstance(parsed, dict) and str(parsed.get("planMarkdown") or "").strip():
            focus_ids = [str(x) for x in (parsed.get("focusIds") or []) if str(x) in valid_ids][:limit]
            return {
                "focusIds": focus_ids,
                "planMarkdown": str(parsed["planMarkdown"]).strip(),
                "overloadWarning": str(parsed.get("overloadWarning") or "").strip(),
            }
    except Exception:
        pass

    top_rows = [r for r in todos if r["bucket"] == "now" or (r["scheduled_date"] and r["scheduled_date"] <= today)][:limit]
    if not top_rows:
        top_rows = list(todos)[: min(3, limit)]
    summary_lines = [f"{i + 1}. **{r['title']}**（预估 {r['energy_minutes'] or 30} 分钟）" for i, r in enumerate(top_rows)]
    return {
        "focusIds": [str(r["id"]) for r in top_rows],
        "planMarkdown": (
            "建议先集中火力拿下以下核心事项，避免同时铺开太多支线：\n\n" + "\n".join(summary_lines)
            if summary_lines
            else "今日暂无积压待办，可以从「有空要做」或「学习工坊」挑 1 件推进短期目标。"
        ),
        "overloadWarning": f"当前今日焦点超过 {limit} 件，建议把非紧急项顺延或挪到「有空要做」。" if len(todos) > limit + 3 else "",
    }


@router.post("/todos/ai-weekly-review", summary="AI 结合近 7 天行动与目标进度生成务实周复盘", description="AI 结合近 7 天行动与目标进度生成务实周复盘")
async def ai_weekly_review_endpoint(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    personal_ctx = await assemble_personal_prompt_context(uid, scene="todo")
    since = datetime.now(timezone.utc) - timedelta(days=7)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        done_rows = await conn.fetch(
            "SELECT t.title, g.title AS goal_title, t.completed_at FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.user_id = $1 AND t.status = 'done' AND t.completed_at >= $2 ORDER BY t.completed_at DESC LIMIT 30",
            uid,
            since,
        )
        stuck_rows = await conn.fetch(
            "SELECT title, defer_count, bucket FROM personal_todos WHERE user_id = $1 AND status = 'todo' AND defer_count >= 2 ORDER BY defer_count DESC LIMIT 10",
            uid,
        )
        goals = await _load_goals_with_progress(conn, uid, include_archived=False)

    done_txt = "\n".join(f"- {r['title']}（目标：{r['goal_title'] or '日常'}）" for r in done_rows) or "近 7 天暂无已勾销任务"
    stuck_txt = "\n".join(f"- {r['title']}（已顺延 {r['defer_count']} 次）" for r in stuck_rows) or "暂无反复顺延任务"
    goal_txt = "\n".join(f"- [{g['horizon']}] {g['title']}：{g['progress']}%（{g['doneTodos']}/{g['totalTodos']}）" for g in goals[:8]) or "暂无目标"

    sys_prompt = (
        "你是高瑞杰的理性行动复盘搭档。请结合近 7 天真实完成情况、反复顺延卡点与目标进度，输出一份不灌鸡汤、切中要害的中文 Markdown 周复盘。"
        "严禁使用表情符号。输出严格 JSON：{\"reviewMd\": \"Markdown周复盘\", \"suggestedHabit\": \"可选：值得沉淀为个人习惯的一句话，无则空串\"}"
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    try:
        parsed = await call_llm_json(
            sys_prompt,
            f"近 7 天完成（共 {len(done_rows)} 件）：\n{done_txt}\n\n反复顺延卡点：\n{stuck_txt}\n\n目标进度：\n{goal_txt}",
            timeout_seconds=24.0,
        )
        if isinstance(parsed, dict) and str(parsed.get("reviewMd") or "").strip():
            return {
                "reviewMd": str(parsed["reviewMd"]).strip(),
                "suggestedHabit": str(parsed.get("suggestedHabit") or "").strip(),
                "doneCount": len(done_rows),
                "stuckCount": len(stuck_rows),
            }
    except Exception:
        pass

    md = (
        f"### 近 7 天行动复盘\n\n"
        f"- **已完成**：共完成 **{len(done_rows)}** 项任务。\n"
        f"- **反复顺延卡点**：{len(stuck_rows)} 项任务顺延超过 2 次，建议拆小为 15 分钟微步骤或果断降级。\n"
        f"- **下周建议**：挑选 1~2 个核心短期目标，每天优先推进至少 1 件直接关联的高价值动作。"
    )
    return {"reviewMd": md, "suggestedHabit": "", "doneCount": len(done_rows), "stuckCount": len(stuck_rows)}


@router.post("/todos/{todo_id}/ai-breakdown", summary="把大任务/灵感一键拆成可执行子步骤（高亮 15 分钟第一步）", description="把大任务/灵感一键拆成可执行子步骤（高亮 15 分钟第一步）")
async def ai_breakdown_todo_endpoint(
    todo_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    tid = _parse_uuid(todo_id, "todoId")
    personal_ctx = await assemble_personal_prompt_context(uid, scene="todo")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow("SELECT * FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid)
        if cur is None:
            raise HireJudgeError(404, "待办事项不存在", "TODO_NOT_FOUND")

    sys_prompt = (
        "你是防拖延任务拆解助手。请把这条任务/灵感拆成 3~5 个清晰具体、按顺序推进的子步骤，第 1 步必须是 15 分钟内立刻能动手的破冰动作。"
        '严禁使用表情符号。输出严格 JSON：{"subtasks": ["第1步（15分钟破冰）：...", "第2步：..."]}'
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    steps: list[str] = []
    try:
        parsed = await call_llm_json(
            sys_prompt,
            f"标题：{cur['title']}\n备注：{cur['notes'] or '无'}",
            timeout_seconds=18.0,
        )
        if isinstance(parsed, dict) and isinstance(parsed.get("subtasks"), list):
            steps = [str(s).strip()[:180] for s in parsed["subtasks"] if str(s).strip()][:6]
    except Exception:
        pass

    if not steps:
        title = str(cur["title"])
        steps = [
            f"15 分钟破冰：用 3 条要点写清「{title[:24]}」的最终交付标准",
            f"收集完成「{title[:24]}」所需的最小关键资料或依赖",
            "完成核心主干草稿 / 第一版可验证原型",
            "复核收尾并记录可复用的经验",
        ]

    subtask_objs = [{"id": uuid4().hex[:8], "title": s, "done": False} for s in steps]
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE personal_todos
            SET item_type = 'plan',
                subtasks = $3::jsonb
            WHERE id = $1 AND user_id = $2
            """,
            tid,
            uid,
            json.dumps(subtask_objs, ensure_ascii=False),
        )
        row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    return _serialize_todo(row)


# =============================================================================
# 4. AI 举一反三学习工坊（Markdown / PDF 上传、定制路线、费曼、一题三变、复习卡）
# =============================================================================


class CustomizeStudyRequest(CamelModel):
    mastery_target: Literal["overview", "practical", "transfer"] = Field(default="practical")
    pace_mode: Literal["single_session", "multi_day"] = Field(default="single_session")
    pace_days: int = Field(default=3, ge=1, le=14)
    goal_id: str | None = Field(default=None)


class FeynmanSubmitRequest(CamelModel):
    explanation: str = Field(..., min_length=6, max_length=4000)


class DrillAnswerRequest(CamelModel):
    answer: str = Field(..., min_length=2, max_length=4000)


class AddNodeToTodoRequest(CamelModel):
    bucket: Literal["now", "scheduled", "anytime"] = Field(default="now")
    scheduled_date: str | None = Field(default=None)
    goal_id: str | None = Field(default=None)
    energy_minutes: int = Field(default=25, ge=5, le=240)


class SelectionAssistRequest(CamelModel):
    selected_text: str = Field(..., min_length=2, max_length=2000)
    mode: Literal["analogy", "drill", "card"] = Field(default="analogy")
    section_id: str | None = Field(default=None)


class UpdateMasteryNotesRequest(CamelModel):
    mastery_notes_md: str = Field(..., max_length=60000)


class CreateReviewCardRequest(CamelModel):
    document_id: str
    node_id: str | None = Field(default=None)
    card_type: Literal["concept", "feynman_gap", "transfer", "counterexample"] = Field(default="transfer")
    front_prompt: str = Field(..., min_length=3, max_length=1500)
    back_answer: str = Field(..., min_length=2, max_length=3000)
    source_quote: str = Field(default="", max_length=1200)
    source_section_id: str = Field(default="", max_length=64)


class GradeReviewCardRequest(CamelModel):
    rating: Literal["forgot", "fuzzy", "mastered"]


@router.get("/study/documents", summary="列出学习工坊所有 Markdown / PDF 学习专题", description="列出学习工坊所有 Markdown / PDF 学习专题")
async def list_study_documents_endpoint(
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    _ctx, uid = auth
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id, d.goal_id, g.title AS goal_title, d.title, d.file_name, d.file_type,
                   d.file_size_bytes, d.parse_source, d.summary_brief, d.detected_kind,
                   d.estimated_minutes, d.mastery_target, d.pace_mode, d.pace_days,
                   d.status, d.created_at, d.updated_at,
                   COUNT(DISTINCT n.id) AS total_nodes,
                   COUNT(DISTINCT n.id) FILTER (WHERE n.status = 'mastered') AS mastered_nodes,
                   COUNT(DISTINCT c.id) FILTER (WHERE c.next_review_at <= NOW()) AS due_cards
            FROM study_documents d
            LEFT JOIN personal_goals g ON g.id = d.goal_id
            LEFT JOIN study_nodes n ON n.document_id = d.id
            LEFT JOIN study_review_cards c ON c.document_id = d.id
            WHERE d.user_id = $1 AND d.status <> 'archived'
            GROUP BY d.id, g.title
            ORDER BY d.updated_at DESC
            """,
            uid,
        )
    return [
        {
            "id": str(r["id"]),
            "goalId": str(r["goal_id"]) if r["goal_id"] else None,
            "goalTitle": str(r["goal_title"]) if r["goal_title"] else None,
            "title": str(r["title"]),
            "fileName": str(r["file_name"]),
            "fileType": str(r["file_type"]),
            "fileSizeBytes": int(r["file_size_bytes"] or 0),
            "parseSource": str(r["parse_source"]),
            "summaryBrief": str(r["summary_brief"] or ""),
            "detectedKind": str(r["detected_kind"] or "concept"),
            "estimatedMinutes": int(r["estimated_minutes"] or 20),
            "masteryTarget": str(r["mastery_target"]),
            "paceMode": str(r["pace_mode"]),
            "paceDays": int(r["pace_days"] or 1),
            "status": str(r["status"]),
            "totalNodes": int(r["total_nodes"] or 0),
            "masteredNodes": int(r["mastered_nodes"] or 0),
            "dueCards": int(r["due_cards"] or 0),
            "createdAt": r["created_at"].isoformat(),
            "updatedAt": r["updated_at"].isoformat(),
        }
        for r in rows
    ]


@router.post("/study/documents", summary="上传 Markdown / PDF 或粘贴 Markdown 文本创建学习专题", description="上传 Markdown / PDF 或粘贴 Markdown 文本创建学习专题")
async def upload_study_document_endpoint(
    file: UploadFile | None = File(default=None),
    title: str | None = Form(default=None),
    pasted_markdown: str | None = Form(default=None),
    goal_id: str | None = Form(default=None),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    gid = _parse_optional_uuid(goal_id, "goalId")
    temp_pdf_path: Path | None = None

    try:
        if file is not None and file.filename:
            raw_name = Path(file.filename).name
            ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else "md"
            if ext not in ("md", "markdown", "pdf", "txt"):
                raise HireJudgeError(422, "当前学习工坊支持上传 .md、.pdf 与 .txt 文件", "UNSUPPORTED_STUDY_FILE")
            ftype: Literal["md", "pdf", "txt"] = "md" if ext == "markdown" else ext  # type: ignore[assignment]
            raw_bytes = await file.read()
            if not raw_bytes or len(raw_bytes) > _MAX_STUDY_FILE_BYTES:
                raise HireJudgeError(422, "学习资料大小须在 1B ~ 20MB 之间", "INVALID_FILE_SIZE")
            if ftype == "pdf":
                with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                    tmp.write(raw_bytes)
                    temp_pdf_path = Path(tmp.name)
            parsed = await parse_study_material(
                file_name=raw_name,
                file_type=ftype,
                raw_bytes=raw_bytes,
                temp_path=temp_pdf_path,
                custom_title=title,
            )
            file_size = len(raw_bytes)
            stored_name = raw_name
        elif pasted_markdown and pasted_markdown.strip():
            raw_bytes = pasted_markdown.encode("utf-8")
            ftype = "md"
            stored_name = f"{(title or '粘贴笔记').strip()[:40]}.md"
            parsed = await parse_study_material(
                file_name=stored_name,
                file_type="md",
                pasted_text=pasted_markdown,
                custom_title=title,
            )
            file_size = len(raw_bytes)
        else:
            raise HireJudgeError(422, "请拖入 Markdown / PDF 文件，或直接粘贴 Markdown 学习内容", "EMPTY_STUDY_INPUT")
    except ValueError as exc:
        raise HireJudgeError(422, str(exc), "STUDY_PARSE_FAILED") from exc
    finally:
        if temp_pdf_path is not None and temp_pdf_path.exists():
            try:
                temp_pdf_path.unlink()
            except Exception:
                pass

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            doc_id: UUID = await conn.fetchval(
                """
                INSERT INTO study_documents (
                    user_id, goal_id, title, file_name, file_type, file_size_bytes,
                    parse_source, raw_text, toc_sections, summary_brief,
                    detected_kind, estimated_minutes, status
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, 'ready')
                RETURNING id
                """,
                uid,
                gid,
                parsed.title,
                stored_name,
                ftype,
                file_size,
                parsed.parse_source,
                parsed.raw_text,
                json.dumps([s.to_dict() for s in parsed.toc_sections], ensure_ascii=False),
                parsed.summary_brief,
                parsed.detected_kind,
                parsed.estimated_minutes,
            )
            if parsed.chunks:
                chunk_rows = []
                for ch in parsed.chunks:
                    vec, _ = embed_text_512(ch.chunk_text)
                    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
                    chunk_rows.append(
                        (doc_id, uid, ch.chunk_index, ch.section_id, ch.heading, ch.page_number, ch.chunk_text, vec_str)
                    )
                await conn.executemany(
                    """
                    INSERT INTO study_chunks (
                        document_id, user_id, chunk_index, section_id, heading, page_number, chunk_text, embedding
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::vector)
                    """,
                    chunk_rows,
                )

    return await get_study_document_detail_endpoint(str(doc_id), auth)


@router.get("/study/documents/{doc_id}", summary="获取学习专题详情（原文目录树、关卡、跨文档联想与复习卡）", description="获取学习专题详情（原文目录树、关卡、跨文档联想与复习卡）")
async def get_study_document_detail_endpoint(
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc = await conn.fetchrow(
            """
            SELECT d.*, g.title AS goal_title
            FROM study_documents d
            LEFT JOIN personal_goals g ON g.id = d.goal_id
            WHERE d.id = $1 AND d.user_id = $2
            """,
            did,
            uid,
        )
        if doc is None:
            raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
        node_rows = await conn.fetch(
            "SELECT * FROM study_nodes WHERE document_id = $1 AND user_id = $2 ORDER BY order_index ASC",
            did,
            uid,
        )
        card_rows = await conn.fetch(
            "SELECT c.*, $3::text AS doc_title FROM study_review_cards c WHERE c.document_id = $1 AND c.user_id = $2 ORDER BY c.next_review_at ASC",
            did,
            uid,
            str(doc["title"]),
        )
        bridges = await find_cross_document_bridges(
            conn,
            user_id=uid,
            exclude_doc_id=did,
            query_text=f"{doc['title']} {doc['summary_brief']}",
            top_k=3,
        )
    return {
        "id": str(doc["id"]),
        "goalId": str(doc["goal_id"]) if doc["goal_id"] else None,
        "goalTitle": str(doc["goal_title"]) if doc["goal_title"] else None,
        "title": str(doc["title"]),
        "fileName": str(doc["file_name"]),
        "fileType": str(doc["file_type"]),
        "fileSizeBytes": int(doc["file_size_bytes"] or 0),
        "parseSource": str(doc["parse_source"]),
        "summaryBrief": str(doc["summary_brief"] or ""),
        "detectedKind": str(doc["detected_kind"] or "concept"),
        "estimatedMinutes": int(doc["estimated_minutes"] or 20),
        "masteryTarget": str(doc["mastery_target"]),
        "paceMode": str(doc["pace_mode"]),
        "paceDays": int(doc["pace_days"] or 1),
        "status": str(doc["status"]),
        "tocSections": _parse_jsonb(doc["toc_sections"], []),
        "masteryNotesMd": str(doc["mastery_notes_md"] or ""),
        "nodes": [_serialize_node(n) for n in node_rows],
        "reviewCards": [_serialize_card(c) for c in card_rows],
        "crossDocBridges": bridges,
        "createdAt": doc["created_at"].isoformat(),
        "updatedAt": doc["updated_at"].isoformat(),
    }


@router.delete("/study/documents/{doc_id}", summary="删除学习专题及关联切片与关卡", description="删除学习专题及关联切片与关卡")
async def delete_study_document_endpoint(
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM study_documents WHERE id = $1 AND user_id = $2", did, uid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
    return {"deleted": True, "id": str(did)}


@router.post("/study/documents/{doc_id}/customize", summary="10 秒定制化学习路线：按掌握度与节奏生成学习关卡", description="10 秒定制化学习路线：按掌握度与节奏生成学习关卡")
async def customize_study_roadmap_endpoint(
    body: CustomizeStudyRequest,
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    gid = _parse_optional_uuid(body.goal_id, "goalId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc = await conn.fetchrow("SELECT * FROM study_documents WHERE id = $1 AND user_id = $2", did, uid)
        if doc is None:
            raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
        toc_sections = _parse_jsonb(doc["toc_sections"], [])

    roadmap = await generate_learning_roadmap(
        user_id=uid,
        doc_title=str(doc["title"]),
        toc_sections=toc_sections,
        mastery_target=body.mastery_target,
        pace_mode=body.pace_mode,
        pace_days=body.pace_days,
    )

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                UPDATE study_documents
                SET mastery_target = $3,
                    pace_mode = $4,
                    pace_days = $5,
                    goal_id = COALESCE($6, goal_id),
                    status = 'learning'
                WHERE id = $1 AND user_id = $2
                """,
                did,
                uid,
                body.mastery_target,
                body.pace_mode,
                1 if body.pace_mode == "single_session" else body.pace_days,
                gid,
            )
            await conn.execute("DELETE FROM study_nodes WHERE document_id = $1 AND user_id = $2", did, uid)
            for item in roadmap:
                bridges = await find_cross_document_bridges(
                    conn,
                    user_id=uid,
                    exclude_doc_id=did,
                    query_text=f"{item['title']} {item['keyConcept']}",
                    top_k=2,
                )
                await conn.execute(
                    """
                    INSERT INTO study_nodes (
                        document_id, user_id, order_index, day_index, title,
                        key_concept, learning_objective, source_section_ids,
                        source_page_hint, status, cross_doc_links
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, 'pending', $10::jsonb)
                    """,
                    did,
                    uid,
                    item["orderIndex"],
                    item["dayIndex"],
                    item["title"],
                    item["keyConcept"],
                    item["learningObjective"],
                    json.dumps(item["sourceSectionIds"], ensure_ascii=False),
                    item["sourcePageHint"],
                    json.dumps(bridges, ensure_ascii=False),
                )

    return await get_study_document_detail_endpoint(str(did), auth)


@router.post("/study/nodes/{node_id}/feynman", summary="提交费曼大白话复述并获取盲区与原文定位反馈", description="提交费曼大白话复述并获取盲区与原文定位反馈")
async def submit_feynman_endpoint(
    body: FeynmanSubmitRequest,
    node_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    nid = _parse_uuid(node_id, "nodeId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        node = await conn.fetchrow("SELECT * FROM study_nodes WHERE id = $1 AND user_id = $2", nid, uid)
        if node is None:
            raise HireJudgeError(404, "学习关卡不存在", "STUDY_NODE_NOT_FOUND")
        doc = await conn.fetchrow("SELECT title, toc_sections FROM study_documents WHERE id = $1", node["document_id"])

    node_dict = _serialize_node(node)
    evaluation = await evaluate_feynman_explanation(
        user_id=uid,
        doc_title=str(doc["title"]),
        node=node_dict,
        toc_sections=_parse_jsonb(doc["toc_sections"], []),
        user_explanation=body.explanation,
    )
    attempt = {
        "id": uuid4().hex[:8],
        "explanation": body.explanation.strip(),
        "createdAt": datetime.now(timezone.utc).isoformat(),
        **evaluation,
    }
    attempts = [*node_dict["feynmanAttempts"], attempt][-8:]
    next_status = "mastered" if evaluation["masteryScore"] >= 82 else "in_progress"

    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            """
            UPDATE study_nodes
            SET feynman_attempts = $3::jsonb,
                status = CASE WHEN status = 'mastered' THEN 'mastered' ELSE $4 END
            WHERE id = $1 AND user_id = $2
            RETURNING *
            """,
            nid,
            uid,
            json.dumps(attempts, ensure_ascii=False),
            next_status,
        )
    return {"attempt": attempt, "node": _serialize_node(updated)}


@router.post("/study/nodes/{node_id}/drills", summary="生成「一题三变 · 举一反三」三连击迁移练习", description="生成「一题三变 · 举一反三」三连击迁移练习")
async def generate_node_drills_endpoint(
    node_id: str = ApiPath(...),
    force_refresh: bool = Query(default=False),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    nid = _parse_uuid(node_id, "nodeId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        node = await conn.fetchrow("SELECT * FROM study_nodes WHERE id = $1 AND user_id = $2", nid, uid)
        if node is None:
            raise HireJudgeError(404, "学习关卡不存在", "STUDY_NODE_NOT_FOUND")
        node_dict = _serialize_node(node)
        if node_dict["transferDrills"] and not force_refresh:
            return {"drills": node_dict["transferDrills"], "node": node_dict}
        doc = await conn.fetchrow("SELECT title, toc_sections FROM study_documents WHERE id = $1", node["document_id"])
        bridges = await find_cross_document_bridges(
            conn,
            user_id=uid,
            exclude_doc_id=node["document_id"],
            query_text=f"{node['title']} {node['key_concept']}",
            top_k=3,
        )

    drills = await generate_transfer_drills(
        user_id=uid,
        doc_title=str(doc["title"]),
        node=node_dict,
        toc_sections=_parse_jsonb(doc["toc_sections"], []),
        cross_doc_hits=bridges,
    )
    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            """
            UPDATE study_nodes
            SET transfer_drills = $3::jsonb,
                cross_doc_links = $4::jsonb,
                status = CASE WHEN status = 'pending' THEN 'in_progress' ELSE status END
            WHERE id = $1 AND user_id = $2
            RETURNING *
            """,
            nid,
            uid,
            json.dumps(drills, ensure_ascii=False),
            json.dumps(bridges, ensure_ascii=False),
        )
    return {"drills": drills, "node": _serialize_node(updated)}


@router.post("/study/nodes/{node_id}/drills/{drill_id}/answer", summary="提交一题三变迁移题作答并获取教练点评", description="提交一题三变迁移题作答并获取教练点评")
async def answer_node_drill_endpoint(
    body: DrillAnswerRequest,
    node_id: str = ApiPath(...),
    drill_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    nid = _parse_uuid(node_id, "nodeId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        node = await conn.fetchrow("SELECT * FROM study_nodes WHERE id = $1 AND user_id = $2", nid, uid)
        if node is None:
            raise HireJudgeError(404, "学习关卡不存在", "STUDY_NODE_NOT_FOUND")
        doc_title = str(await conn.fetchval("SELECT title FROM study_documents WHERE id = $1", node["document_id"]) or "")

    drills = _parse_jsonb(node["transfer_drills"], [])
    target_idx = next((i for i, d in enumerate(drills) if str(d.get("id")) == drill_id), None)
    if target_idx is None:
        raise HireJudgeError(404, "对应迁移题不存在", "DRILL_NOT_FOUND")

    eval_res = await evaluate_drill_answer(
        user_id=uid,
        doc_title=doc_title,
        node_title=str(node["title"]),
        drill=drills[target_idx],
        user_answer=body.answer,
    )
    drills[target_idx] = {
        **drills[target_idx],
        "userAnswer": body.answer.strip(),
        "feedback": eval_res["feedback"],
        "score": eval_res["score"],
    }
    answered_cnt = sum(1 for d in drills if str(d.get("userAnswer") or "").strip())
    next_status = "mastered" if answered_cnt >= max(2, len(drills)) else "in_progress"

    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            """
            UPDATE study_nodes
            SET transfer_drills = $3::jsonb,
                status = CASE WHEN status = 'mastered' THEN 'mastered' ELSE $4 END
            WHERE id = $1 AND user_id = $2
            RETURNING *
            """,
            nid,
            uid,
            json.dumps(drills, ensure_ascii=False),
            next_status,
        )
    return {"drill": drills[target_idx], "node": _serialize_node(updated)}


@router.post("/study/nodes/{node_id}/add-to-todo", summary="松耦合按需同步：手动将指定学习关卡加入待办", description="松耦合按需同步：手动将指定学习关卡加入待办")
async def add_study_node_to_todo_endpoint(
    body: AddNodeToTodoRequest,
    node_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    nid = _parse_uuid(node_id, "nodeId")
    sdate = _parse_optional_date(body.scheduled_date)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        node = await conn.fetchrow("SELECT * FROM study_nodes WHERE id = $1 AND user_id = $2", nid, uid)
        if node is None:
            raise HireJudgeError(404, "学习关卡不存在", "STUDY_NODE_NOT_FOUND")
        doc = await conn.fetchrow("SELECT id, title, goal_id FROM study_documents WHERE id = $1", node["document_id"])
        gid = _parse_optional_uuid(body.goal_id, "goalId") or doc["goal_id"]

        todo_title = f"研学《{str(doc['title'])[:28]}》：{str(node['title'])[:60]}"
        todo_notes = f"核心目标：{node['learning_objective'] or node['key_concept']}\n原文定位：{node['source_page_hint'] or '学习工坊'}"

        async with conn.transaction():
            tid = await conn.fetchval(
                """
                INSERT INTO personal_todos (
                    user_id, goal_id, title, notes, item_type, bucket, priority,
                    energy_minutes, scheduled_date, source_study_doc_id, source_study_node_id
                )
                VALUES ($1, $2, $3, $4, 'task', $5, 2, $6, $7, $8, $9)
                RETURNING id
                """,
                uid,
                gid,
                todo_title[:220],
                todo_notes,
                body.bucket,
                body.energy_minutes,
                sdate,
                doc["id"],
                nid,
            )
            await conn.execute(
                "UPDATE study_nodes SET linked_todo_id = $3 WHERE id = $1 AND user_id = $2",
                nid,
                uid,
                tid,
            )
        todo_row = await conn.fetchrow(
            "SELECT t.*, g.title AS goal_title FROM personal_todos t LEFT JOIN personal_goals g ON g.id = t.goal_id WHERE t.id = $1",
            tid,
        )
    return {"todo": _serialize_todo(todo_row), "nodeId": str(nid)}


@router.post("/study/documents/{doc_id}/selection-assist", summary="左屏划词浮窗：生活类比 / 出迁移题 / 生成闪卡", description="左屏划词浮窗：生活类比 / 出迁移题 / 生成闪卡")
async def selection_assist_endpoint(
    body: SelectionAssistRequest,
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc_title = await conn.fetchval("SELECT title FROM study_documents WHERE id = $1 AND user_id = $2", did, uid)
    if not doc_title:
        raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
    return await quick_selection_assist(
        user_id=uid,
        doc_title=str(doc_title),
        selected_text=body.selected_text,
        mode=body.mode,
    )


@router.post("/study/documents/{doc_id}/export-notes", summary="一键汇总生成并保存《我的内化笔记.md》", description="一键汇总生成并保存《我的内化笔记.md》")
async def export_mastery_notes_endpoint(
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc = await conn.fetchrow("SELECT * FROM study_documents WHERE id = $1 AND user_id = $2", did, uid)
        if doc is None:
            raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
        nodes = [_serialize_node(r) for r in await conn.fetch("SELECT * FROM study_nodes WHERE document_id = $1 ORDER BY order_index ASC", did)]
        cards = [_serialize_card(r) for r in await conn.fetch("SELECT c.*, $2::text AS doc_title FROM study_review_cards c WHERE c.document_id = $1 ORDER BY c.created_at ASC", did, str(doc["title"]))]
        notes_md = synthesize_mastery_notes_md(
            doc_title=str(doc["title"]),
            summary_brief=str(doc["summary_brief"] or ""),
            nodes=nodes,
            cards=cards,
        )
        await conn.execute(
            "UPDATE study_documents SET mastery_notes_md = $3 WHERE id = $1 AND user_id = $2",
            did,
            uid,
            notes_md,
        )
    return {"masteryNotesMd": notes_md, "filename": f"{str(doc['title'])[:40]}-内化笔记.md"}


@router.put("/study/documents/{doc_id}/notes", summary="保存手动编辑的《我的内化笔记.md》", description="保存手动编辑的《我的内化笔记.md》")
async def update_mastery_notes_endpoint(
    body: UpdateMasteryNotesRequest,
    doc_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(doc_id, "docId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute(
            "UPDATE study_documents SET mastery_notes_md = $3 WHERE id = $1 AND user_id = $2",
            did,
            uid,
            body.mastery_notes_md,
        )
    if res == "UPDATE 0":
        raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
    return {"saved": True, "masteryNotesMd": body.mastery_notes_md}


@router.get("/study/review-cards", summary="获取学习工坊间隔复习微卡列表（支持仅看到期项）", description="获取学习工坊间隔复习微卡列表（支持仅看到期项）")
async def list_study_review_cards_endpoint(
    due_only: bool = Query(default=False),
    document_id: str | None = Query(default=None),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> list[dict[str, Any]]:
    _ctx, uid = auth
    did = _parse_optional_uuid(document_id, "documentId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.*, d.title AS doc_title
            FROM study_review_cards c
            JOIN study_documents d ON d.id = c.document_id
            WHERE c.user_id = $1
              AND ($2::uuid IS NULL OR c.document_id = $2)
              AND (NOT $3::boolean OR c.next_review_at <= NOW())
            ORDER BY c.next_review_at ASC
            LIMIT 100
            """,
            uid,
            did,
            due_only,
        )
    return [_serialize_card(r) for r in rows]


@router.post("/study/review-cards", summary="新增一张间隔复习微卡", description="新增一张间隔复习微卡")
async def create_study_review_card_endpoint(
    body: CreateReviewCardRequest,
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    did = _parse_uuid(body.document_id, "documentId")
    nid = _parse_optional_uuid(body.node_id, "nodeId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc_title = await conn.fetchval("SELECT title FROM study_documents WHERE id = $1 AND user_id = $2", did, uid)
        if not doc_title:
            raise HireJudgeError(404, "学习资料不存在", "STUDY_DOC_NOT_FOUND")
        row = await conn.fetchrow(
            """
            INSERT INTO study_review_cards (
                user_id, document_id, node_id, card_type, front_prompt, back_answer,
                source_quote, source_section_id, next_review_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW())
            RETURNING *, $9::text AS doc_title
            """,
            uid,
            did,
            nid,
            body.card_type,
            body.front_prompt.strip(),
            body.back_answer.strip(),
            body.source_quote.strip(),
            body.source_section_id.strip(),
            str(doc_title),
        )
    return _serialize_card(row)


@router.post("/study/review-cards/{card_id}/grade", summary="复习微卡自评打分（轻量 SM-2 调度下次复习时间）", description="复习微卡自评打分（轻量 SM-2 调度下次复习时间）")
async def grade_study_review_card_endpoint(
    body: GradeReviewCardRequest,
    card_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    cid = _parse_uuid(card_id, "cardId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cur = await conn.fetchrow(
            "SELECT c.*, d.title AS doc_title FROM study_review_cards c JOIN study_documents d ON d.id = c.document_id WHERE c.id = $1 AND c.user_id = $2",
            cid,
            uid,
        )
        if cur is None:
            raise HireJudgeError(404, "复习微卡不存在", "REVIEW_CARD_NOT_FOUND")
        nxt_int, nxt_ef, nxt_cnt, nxt_at = compute_sm2_schedule(
            interval_days=int(cur["interval_days"] or 1),
            ease_factor=float(cur["ease_factor"] or 2.5),
            review_count=int(cur["review_count"] or 0),
            rating=body.rating,
        )
        row = await conn.fetchrow(
            """
            UPDATE study_review_cards
            SET interval_days = $3,
                ease_factor = $4,
                review_count = $5,
                next_review_at = $6,
                last_reviewed_at = NOW()
            WHERE id = $1 AND user_id = $2
            RETURNING *, $7::text AS doc_title
            """,
            cid,
            uid,
            nxt_int,
            nxt_ef,
            nxt_cnt,
            nxt_at,
            str(cur["doc_title"]),
        )
    return _serialize_card(row)


@router.delete("/study/review-cards/{card_id}", summary="删除复习微卡", description="删除复习微卡")
async def delete_study_review_card_endpoint(
    card_id: str = ApiPath(...),
    auth: tuple[RequestContext, UUID] = Depends(require_personal_workbench_owner),
) -> dict[str, Any]:
    _ctx, uid = auth
    cid = _parse_uuid(card_id, "cardId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM study_review_cards WHERE id = $1 AND user_id = $2", cid, uid)
    if res == "DELETE 0":
        raise HireJudgeError(404, "复习微卡不存在", "REVIEW_CARD_NOT_FOUND")
    return {"deleted": True, "id": str(cid)}
