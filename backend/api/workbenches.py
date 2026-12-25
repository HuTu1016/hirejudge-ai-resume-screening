"""
OmniWork 多工作台目录与个人偏好路由：
- GET /api/v1/workbenches：按当前登录账号角色返回可用工作台、个人钉选、上次落点与只读规划预览；
- PUT /api/v1/workbenches/preferences：持久化当前用户的钉选工作台列表与最近活跃工作台。
"""

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import Field

from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AUTH, build_error_responses
from core.security import RequestContext, require_authenticated_user
from core.workbenches import (
    UPCOMING_WORKBENCHES,
    WORKBENCH_CATALOG,
    WORKBENCH_ORDER,
    WorkbenchId,
    can_role_access_workbench,
    default_pinned_for_role,
    default_workbench_for_role,
    get_accessible_workbenches,
    sanitize_pinned_list,
)
from db.pool import get_db_pool
from schemas.common import CamelModel

router = APIRouter(prefix="/workbenches", tags=[TAG_AUTH])


class WorkbenchCatalogItem(CamelModel):
    id: WorkbenchId
    name: str
    short_name: str
    subtitle: str
    description: str
    icon: str
    badge: str = ""
    is_default: bool
    removable: bool
    public_entry: bool = False
    accessible: bool
    pinned: bool


class UpcomingWorkbenchItem(CamelModel):
    id: str
    name: str
    description: str
    category: str
    icon: str


class WorkbenchesResponse(CamelModel):
    available: list[WorkbenchCatalogItem]
    catalog: list[WorkbenchCatalogItem]
    pinned: list[WorkbenchId]
    last_workbench: WorkbenchId
    recommended_workbench: WorkbenchId
    upcoming: list[UpcomingWorkbenchItem]


class UpdateWorkbenchPrefsRequest(CamelModel):
    pinned_workbenches: list[str] | None = Field(
        default=None,
        description="更新后的个人钉选工作台 ID 列表（默认台 general 不可移除）",
    )
    last_workbench: str | None = Field(
        default=None,
        description="最近切换进入的工作台 ID",
    )


def _parse_json_list(val: Any) -> list[str] | None:
    if val is None:
        return None
    if isinstance(val, list):
        return [str(x) for x in val]
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except Exception:
            return None
    return None


async def _load_user_workbench_state(ctx: RequestContext) -> tuple[list[WorkbenchId], WorkbenchId]:
    role = ctx.system_role
    fallback_pinned = default_pinned_for_role(role)
    fallback_last = default_workbench_for_role(role)
    uid = ctx.operator_uuid
    if uid is None:
        return fallback_pinned, fallback_last

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT pinned_workbenches, last_workbench FROM user_workbench_prefs WHERE user_id = $1",
            uid,
        )
    if row is None:
        return fallback_pinned, fallback_last

    raw_pinned = _parse_json_list(row["pinned_workbenches"])
    pinned = sanitize_pinned_list(raw_pinned if raw_pinned is not None else fallback_pinned, role)
    raw_last = str(row["last_workbench"] or "").strip().lower()
    if raw_last in pinned and can_role_access_workbench(role, raw_last):
        last_wb: WorkbenchId = raw_last  # type: ignore[assignment]
    elif raw_last in WORKBENCH_CATALOG and can_role_access_workbench(role, raw_last):
        last_wb = raw_last  # type: ignore[assignment]
    else:
        last_wb = fallback_last if fallback_last in pinned else "general"
    return pinned, last_wb


def _build_response(
    ctx: RequestContext,
    pinned: list[WorkbenchId],
    last_wb: WorkbenchId,
) -> WorkbenchesResponse:
    role = ctx.system_role
    accessible_ids = {spec.id for spec in get_accessible_workbenches(role)}
    catalog_items: list[WorkbenchCatalogItem] = []
    available_items: list[WorkbenchCatalogItem] = []
    for wid in WORKBENCH_ORDER:
        spec = WORKBENCH_CATALOG[wid]
        is_ok = wid in accessible_ids
        item = WorkbenchCatalogItem(
            id=spec.id,
            name=spec.name,
            short_name=spec.short_name,
            subtitle=spec.subtitle,
            description=spec.description,
            icon=spec.icon,
            badge=spec.badge,
            is_default=spec.is_default,
            removable=spec.removable,
            public_entry=spec.public_entry,
            accessible=is_ok,
            pinned=wid in pinned,
        )
        catalog_items.append(item)
        if is_ok:
            available_items.append(item)

    return WorkbenchesResponse(
        available=available_items,
        catalog=catalog_items,
        pinned=pinned,
        last_workbench=last_wb,
        recommended_workbench=default_workbench_for_role(role),
        upcoming=[
            UpcomingWorkbenchItem(
                id=u.id,
                name=u.name,
                description=u.description,
                category=u.category,
                icon=u.icon,
            )
            for u in UPCOMING_WORKBENCHES
        ],
    )


@router.get(
    "",
    summary="查询当前账号的工作台目录、个人钉选与落点偏好",
    description="按当前登录账号的真实 RBAC 角色返回可用工作台、全员可见专属入口（publicEntry）、个人钉选列表、上次落点及规划中预览。",
    response_model=WorkbenchesResponse,
    responses=build_error_responses(401),
)
async def list_workbenches_endpoint(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> WorkbenchesResponse:
    pinned, last_wb = await _load_user_workbench_state(ctx)
    return _build_response(ctx, pinned, last_wb)


@router.put(
    "/preferences",
    summary="保存当前账号的工作台钉选列表与上次停留工作台",
    description="持久化当前账号的个人工作台钉选顺序与最近活跃工作台；后端严格校验角色准入权限，越权钉选返回 403。",
    response_model=WorkbenchesResponse,
    responses=build_error_responses(401, 403, 422),
)
async def update_workbench_prefs_endpoint(
    body: UpdateWorkbenchPrefsRequest,
    ctx: RequestContext = Depends(require_authenticated_user),
) -> WorkbenchesResponse:
    role = ctx.system_role
    cur_pinned, cur_last = await _load_user_workbench_state(ctx)

    next_pinned = cur_pinned
    if body.pinned_workbenches is not None:
        for raw_id in body.pinned_workbenches:
            wid = str(raw_id or "").strip().lower()
            if wid not in WORKBENCH_CATALOG:
                raise HireJudgeError(422, f"未知的工作台标识：{wid}", "INVALID_WORKBENCH_ID")
            if not can_role_access_workbench(role, wid):
                raise HireJudgeError(
                    403,
                    f"当前账号未开通「{WORKBENCH_CATALOG[wid].name}」访问权限",  # type: ignore[index]
                    "FORBIDDEN_WORKBENCH_ACCESS",
                )
        next_pinned = sanitize_pinned_list(body.pinned_workbenches, role)

    next_last = cur_last
    if body.last_workbench is not None:
        target = body.last_workbench.strip().lower()
        if target not in WORKBENCH_CATALOG:
            raise HireJudgeError(422, f"未知的工作台标识：{target}", "INVALID_WORKBENCH_ID")
        if not can_role_access_workbench(role, target):
            raise HireJudgeError(
                403,
                f"当前账号未开通「{WORKBENCH_CATALOG[target].name}」访问权限",  # type: ignore[index]
                "FORBIDDEN_WORKBENCH_ACCESS",
            )
        next_last = target  # type: ignore[assignment]
        if next_last not in next_pinned:
            next_pinned = sanitize_pinned_list([*next_pinned, next_last], role)
    elif next_last not in next_pinned:
        next_last = "general"

    uid = ctx.operator_uuid
    if uid is not None:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO user_workbench_prefs (user_id, pinned_workbenches, last_workbench)
                VALUES ($1, $2::jsonb, $3)
                ON CONFLICT (user_id)
                DO UPDATE SET
                    pinned_workbenches = EXCLUDED.pinned_workbenches,
                    last_workbench = EXCLUDED.last_workbench,
                    updated_at = NOW()
                """,
                uid,
                json.dumps(next_pinned),
                next_last,
            )

    return _build_response(ctx, next_pinned, next_last)
