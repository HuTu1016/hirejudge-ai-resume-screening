"""
高瑞杰的工作台（grj）专属鉴权依赖：
- 入口全员可见，但进入工作台与访问所有 /api/v1/personal/* 接口必须持有合法 admin 专属账号 JWT；
- 严禁信任前端传入的 user_id，统一从 JWT 解析出的 RequestContext.operator_uuid 隔离个人数据。
"""

from uuid import UUID

from fastapi import Depends

from core.exceptions import HireJudgeError
from core.security import RequestContext, require_authenticated_user
from core.workbenches import assert_workbench_accessible


async def require_personal_workbench_owner(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> tuple[RequestContext, UUID]:
    """校验当前已登录账号拥有「高瑞杰的工作台（grj）」专属访问权并返回 (ctx, user_uuid)。"""
    assert_workbench_accessible(ctx, "grj")
    uid = ctx.operator_uuid
    if uid is None:
        raise HireJudgeError(
            status_code=401,
            detail="无法确认当前账号身份，请重新登录管理员账号",
            code="AUTH_REQUIRED",
        )
    return ctx, uid
