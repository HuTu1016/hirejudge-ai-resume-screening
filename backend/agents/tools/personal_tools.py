"""
PersonalAgent 专属工具集（domain='personal'）：
- 仅在高瑞杰的工作台（workspace_id='grj'）且 admin 专属身份下开放；
- 严格遵守能力隔离断言 R2：只读查询个人待办/目标/学习资料/规则，写操作仅产出 ActionProposal 交由总控 submit_action 落库并进 10 分钟撤销账本！
"""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.registry import ADMIN_ONLY, Risk, ToolResult, register_tool
from db.pool import get_db_pool
from pipeline.embedder import embed_text_512


def _resolve_owner_uuid(ctx: RunContext) -> UUID | None:
    if not ctx.operator_user_id:
        return None
    try:
        return UUID(ctx.operator_user_id)
    except ValueError:
        return None


class PersonalListTodosArgs(BaseModel):
    bucket: Literal["all", "inbox", "now", "scheduled", "anytime"] = Field(
        default="all",
        description="按时机桶筛选：all / inbox(灵感池) / now(立马要做) / scheduled(特定时间) / anytime(有空要做)",
    )


@register_tool(
    name="personal_list_todos_goals",
    description="查询高瑞杰工作台当前的待办清单、到期事项以及活跃的短期/长期目标进度",
    args_model=PersonalListTodosArgs,
    risk=Risk.READ,
    roles=ADMIN_ONLY,
    domain="personal",
)
async def tool_personal_list_todos_goals(args: PersonalListTodosArgs, ctx: RunContext) -> ToolResult:
    uid = _resolve_owner_uuid(ctx)
    if uid is None:
        return ToolResult(ok=False, summary="无法识别当前个人工作台账号身份")
    today = date.today()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        todo_rows = await conn.fetch(
            """
            SELECT t.id::text AS id, t.title, t.item_type, t.bucket, t.priority,
                   t.energy_minutes, t.scheduled_date, t.remind_at, t.defer_count,
                   g.title AS goal_title
            FROM personal_todos t
            LEFT JOIN personal_goals g ON g.id = t.goal_id
            WHERE t.user_id = $1
              AND t.status = 'todo'
              AND ($2::text = 'all' OR t.bucket = $2 OR ($2 = 'now' AND t.bucket = 'scheduled' AND t.scheduled_date <= $3))
            ORDER BY t.priority ASC, t.scheduled_date ASC NULLS LAST, t.created_at DESC
            LIMIT 25
            """,
            uid,
            args.bucket,
            today,
        )
        goal_rows = await conn.fetch(
            """
            SELECT g.id::text AS id, g.horizon, g.title, g.target_date,
                   COUNT(t.id) FILTER (WHERE t.status <> 'dropped') AS total_cnt,
                   COUNT(t.id) FILTER (WHERE t.status = 'done') AS done_cnt
            FROM personal_goals g
            LEFT JOIN personal_todos t ON t.goal_id = g.id AND t.user_id = g.user_id
            WHERE g.user_id = $1 AND g.status = 'active'
            GROUP BY g.id
            ORDER BY g.horizon DESC, g.target_date ASC NULLS LAST
            LIMIT 12
            """,
            uid,
        )
    todos = [
        {
            "id": r["id"],
            "title": r["title"],
            "itemType": r["item_type"],
            "bucket": r["bucket"],
            "priority": int(r["priority"] or 2),
            "energyMinutes": r["energy_minutes"],
            "scheduledDate": r["scheduled_date"].isoformat() if r["scheduled_date"] else None,
            "goalTitle": r["goal_title"],
            "deferCount": int(r["defer_count"] or 0),
        }
        for r in todo_rows
    ]
    goals = [
        {
            "id": r["id"],
            "horizon": r["horizon"],
            "title": r["title"],
            "targetDate": r["target_date"].isoformat() if r["target_date"] else None,
            "doneTodos": int(r["done_cnt"] or 0),
            "totalTodos": int(r["total_cnt"] or 0),
        }
        for r in goal_rows
    ]
    return ToolResult(
        ok=True,
        summary=f"查到 {len(todos)} 条未完成待办与 {len(goals)} 个活跃短/长期目标",
        data={"todos": todos, "goals": goals, "today": today.isoformat()},
    )


class PersonalSearchStudyArgs(BaseModel):
    query: str = Field(..., min_length=2, max_length=300, description="要检索的知识点、概念或资料关键词")
    top_k: int = Field(default=4, ge=1, le=8)


@register_tool(
    name="personal_search_study",
    description="在个人学习工坊已上传的 Markdown / PDF 学习资料切片中做 512 维语义检索，用于举一反三与跨资料问答",
    args_model=PersonalSearchStudyArgs,
    risk=Risk.READ,
    roles=ADMIN_ONLY,
    domain="personal",
)
async def tool_personal_search_study(args: PersonalSearchStudyArgs, ctx: RunContext) -> ToolResult:
    uid = _resolve_owner_uuid(ctx)
    if uid is None:
        return ToolResult(ok=False, summary="无法识别当前个人工作台账号身份")
    vec, _ = embed_text_512(args.query)
    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.document_id::text AS doc_id, d.title AS doc_title,
                   c.section_id, c.heading, c.page_number, c.chunk_text,
                   (1.0 - (c.embedding <=> $1::vector)) AS sim
            FROM study_chunks c
            JOIN study_documents d ON d.id = c.document_id
            WHERE c.user_id = $2 AND d.status <> 'archived' AND c.embedding IS NOT NULL
            ORDER BY c.embedding <=> $1::vector ASC
            LIMIT $3
            """,
            vec_str,
            uid,
            args.top_k,
        )
    hits = [
        {
            "docId": r["doc_id"],
            "docTitle": r["doc_title"],
            "heading": r["heading"],
            "pageNumber": int(r["page_number"] or 1),
            "similarity": round(float(r["sim"] or 0.0), 3),
            "excerpt": str(r["chunk_text"] or "")[:360],
        }
        for r in rows
    ]
    return ToolResult(
        ok=True,
        summary=f"在个人学习资料库中检索到 {len(hits)} 条相关知识片段",
        data={"hits": hits},
    )


class ProposePersonalTodoArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=220, description="待办/想法/计划标题")
    item_type: Literal["idea", "task", "plan"] = Field(default="task")
    bucket: Literal["inbox", "now", "scheduled", "anytime"] = Field(default="now")
    priority: int = Field(default=2, ge=1, le=3)
    scheduled_date: str | None = Field(default=None, description="可选 YYYY-MM-DD")
    remind_at: str | None = Field(default=None, description="可选 ISO8601 提醒时间")
    energy_minutes: int | None = Field(default=None, ge=5, le=240)
    goal_id: str | None = Field(default=None)
    notes: str = Field(default="", max_length=1000)


@register_tool(
    name="propose_personal_todo_create",
    description="为高瑞杰创建一条新的待办、想法或计划提案（提交总控后自动执行且支持 10 分钟撤销）",
    args_model=ProposePersonalTodoArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="personal",
)
async def tool_propose_personal_todo_create(args: ProposePersonalTodoArgs, ctx: RunContext) -> ToolResult:
    payload = {
        "title": args.title.strip(),
        "itemType": args.item_type,
        "bucket": args.bucket,
        "priority": args.priority,
        "scheduledDate": args.scheduled_date,
        "remindAt": args.remind_at,
        "energyMinutes": args.energy_minutes,
        "goalId": args.goal_id,
        "notes": args.notes.strip(),
    }
    prop = ActionProposal(
        action_name="personal_todo_create",
        args=payload,
        summary=f"新增个人待办：{args.title.strip()}",
        preview={"标题": args.title.strip(), "时机桶": args.bucket, "形态": args.item_type},
        editable_fields=["title"],
    )
    return ToolResult(ok=True, summary=f"已准备创建待办提案「{args.title.strip()}」", proposals=[prop])


class ProposePersonalTodoCompleteArgs(BaseModel):
    todo_id: str = Field(..., description="要标记完成的待办 UUID")
    title: str = Field(default="", description="待办标题预览")


@register_tool(
    name="propose_personal_todo_complete",
    description="将指定个人待办标记为已完成（提交总控执行，支持 10 分钟撤销）",
    args_model=ProposePersonalTodoCompleteArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="personal",
)
async def tool_propose_personal_todo_complete(args: ProposePersonalTodoCompleteArgs, ctx: RunContext) -> ToolResult:
    prop = ActionProposal(
        action_name="personal_todo_complete",
        args={"todoId": args.todo_id.strip(), "title": args.title.strip()},
        summary=f"标记待办完成：{args.title.strip() or args.todo_id}",
        preview={"待办": args.title.strip() or args.todo_id},
    )
    return ToolResult(ok=True, summary="已准备完成待办提案", proposals=[prop])


class ProposePersonalHabitArgs(BaseModel):
    content: str = Field(..., min_length=4, max_length=400, description="用户明确要求记住的个人习惯或协作偏好")
    name: str = Field(default="", max_length=80, description="简短习惯标题")


@register_tool(
    name="propose_personal_habit_save",
    description="当用户明确说“记住…”“以后按这个习惯来”时，生成保存个人习惯记忆提案（直存且 10 分钟可撤回，严禁擅自篡改 ME.md）",
    args_model=ProposePersonalHabitArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="personal",
)
async def tool_propose_personal_habit_save(args: ProposePersonalHabitArgs, ctx: RunContext) -> ToolResult:
    short_name = args.name.strip() or args.content.strip()[:28]
    prop = ActionProposal(
        action_name="personal_habit_save",
        args={"name": short_name, "contentMd": args.content.strip(), "source": "explicit_chat"},
        summary=f"记住个人习惯：{short_name}",
        preview={"习惯内容": args.content.strip()},
        editable_fields=["contentMd"],
    )
    return ToolResult(ok=True, summary=f"已准备保存个人习惯提案：{short_name}", proposals=[prop])
