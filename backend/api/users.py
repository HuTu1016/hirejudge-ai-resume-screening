from uuid import UUID
from fastapi import APIRouter, Depends, Path as ApiPath

from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AUTH, build_error_responses
from core.security import (
    RequestContext,
    hash_password,
    require_authenticated_user,
    require_hr_admin,
    require_sys_admin,
    revoke_user_tokens,
)
from db.pool import get_db_pool
from schemas.hirejudge import (
    CreateUserRequest,
    JobMemberItem,
    UpdateJobMembersRequest,
    UpdateUserRequest,
    UserItem,
)

router = APIRouter(tags=[TAG_AUTH])


def _parse_uuid(raw: str, label: str = "id") -> UUID:
    try:
        return UUID(raw.strip())
    except ValueError as exc:
        raise HireJudgeError(404, f"无效的 {label}", "NOT_FOUND") from exc


def _row_to_user_item(r: dict) -> UserItem:
    return UserItem(
        id=str(r["id"]),
        username=r["username"],
        display_name=r["display_name"],
        department=r.get("department") or "",
        role=r["role"],
        is_active=bool(r["is_active"]),
        last_login_at=r["last_login_at"].isoformat() if r.get("last_login_at") else None,
        created_at=r["created_at"].isoformat() if r.get("created_at") else "",
    )


@router.get(
    "/users",
    summary="查询企业用户列表",
    description="系统管理员返回全部账号；招聘 HR 仅返回在职可分配的协作账号（用于岗位分配面试官与审批主管）。",
    response_model=list[UserItem],
    responses=build_error_responses(401, 403),
)
async def list_users(
    ctx: RequestContext = Depends(require_authenticated_user),
) -> list[UserItem]:
    if not ctx.is_hr_or_admin:
        raise HireJudgeError(
            status_code=403,
            detail="当前角色无权查看企业账号列表（仅限招聘 HR 或系统管理员）",
            code="FORBIDDEN_ROLE",
        )
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if ctx.is_sys_admin:
            rows = await conn.fetch(
                """
                SELECT id, username, display_name, department, role, is_active, last_login_at, created_at
                FROM users
                ORDER BY
                    CASE role WHEN 'admin' THEN 1 WHEN 'hr' THEN 2 WHEN 'approver' THEN 3 WHEN 'interviewer' THEN 4 ELSE 5 END,
                    created_at ASC
                """
            )
        else:
            rows = await conn.fetch(
                """
                SELECT id, username, display_name, department, role, is_active, last_login_at, created_at
                FROM users
                WHERE is_active = TRUE AND role IN ('interviewer', 'approver')
                ORDER BY role ASC, display_name ASC
                """
            )
    return [_row_to_user_item(dict(r)) for r in rows]


@router.post(
    "/users",
    summary="新增企业账号（仅系统管理员）",
    response_model=UserItem,
    status_code=201,
    responses=build_error_responses(401, 403, 409, 422),
)
async def create_user(
    body: CreateUserRequest,
    _ctx: RequestContext = Depends(require_sys_admin),
) -> UserItem:
    uname = body.username.strip()
    if not uname or " " in uname:
        raise HireJudgeError(422, "登录账号不能为空且不能包含空格", "INVALID_USERNAME")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        exists = await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM users WHERE LOWER(username) = LOWER($1))",
            uname,
        )
        if exists:
            raise HireJudgeError(409, f"账号「{uname}」已存在", "USERNAME_EXISTS")
        row = await conn.fetchrow(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, $4, $5, TRUE)
            RETURNING id, username, display_name, department, role, is_active, last_login_at, created_at
            """,
            uname,
            hash_password(body.password),
            body.display_name.strip(),
            body.department.strip() or "综合业务部",
            body.role,
        )
    return _row_to_user_item(dict(row))


@router.put(
    "/users/{user_id}",
    summary="更新企业账号信息、角色、启停态或重置密码（仅系统管理员）",
    response_model=UserItem,
    responses=build_error_responses(401, 403, 404, 409, 422),
)
async def update_user(
    body: UpdateUserRequest,
    user_id: str = ApiPath(..., description="目标用户 UUID"),
    ctx: RequestContext = Depends(require_sys_admin),
) -> UserItem:
    uid = _parse_uuid(user_id, "userId")
    if ctx.operator_uuid == uid:
        if body.is_active is False:
            raise HireJudgeError(409, "禁止停用当前正在登录的系统管理员账号", "CANNOT_DISABLE_SELF")
        if body.role is not None and body.role != "admin":
            raise HireJudgeError(409, "禁止降级当前正在登录的系统管理员角色", "CANNOT_DEMOTE_SELF")

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT * FROM users WHERE id = $1", uid)
        if existing is None:
            raise HireJudgeError(404, "用户不存在", "USER_NOT_FOUND")

        next_name = body.display_name.strip() if body.display_name is not None else existing["display_name"]
        next_dept = body.department.strip() if body.department is not None else (existing["department"] or "")
        next_role = body.role if body.role is not None else existing["role"]
        next_active = body.is_active if body.is_active is not None else bool(existing["is_active"])
        next_hash = hash_password(body.password) if body.password else existing["password_hash"]

        row = await conn.fetchrow(
            """
            UPDATE users
            SET display_name = $2,
                department = $3,
                role = $4,
                is_active = $5,
                password_hash = $6,
                updated_at = NOW()
            WHERE id = $1
            RETURNING id, username, display_name, department, role, is_active, last_login_at, created_at
            """,
            uid,
            next_name,
            next_dept,
            next_role,
            next_active,
            next_hash,
        )
    if (not next_active) or (next_role != existing["role"]) or bool(body.password):
        await revoke_user_tokens(str(uid))
    return _row_to_user_item(dict(row))


@router.delete(
    "/users/{user_id}",
    summary="删除企业账号（仅系统管理员，禁止删除自身）",
    responses=build_error_responses(401, 403, 404, 409),
)
async def delete_user(
    user_id: str = ApiPath(..., description="目标用户 UUID"),
    ctx: RequestContext = Depends(require_sys_admin),
) -> dict[str, str]:
    uid = _parse_uuid(user_id, "userId")
    if ctx.operator_uuid == uid:
        raise HireJudgeError(409, "禁止删除当前正在登录的管理员账号", "CANNOT_DELETE_SELF")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("DELETE FROM users WHERE id = $1 RETURNING id::text AS id, username", uid)
    if row is None:
        raise HireJudgeError(404, "用户不存在", "USER_NOT_FOUND")
    await revoke_user_tokens(str(uid))
    return {"status": "ok", "id": row["id"], "username": row["username"]}


@router.get(
    "/jobs/{job_id}/members",
    summary="查询岗位已授权的面试官与审批主管列表",
    response_model=list[JobMemberItem],
    responses=build_error_responses(401, 403, 404),
)
async def list_job_members(
    job_id: str = ApiPath(..., description="岗位 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[JobMemberItem]:
    jid = _parse_uuid(job_id, "jobId")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        exists = await conn.fetchval("SELECT EXISTS(SELECT 1 FROM jobs WHERE id = $1)", jid)
        if not exists:
            raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
        rows = await conn.fetch(
            """
            SELECT u.id::text AS user_id, u.username, u.display_name, u.department, u.role, jm.member_role
            FROM job_members jm
            JOIN users u ON u.id = jm.user_id
            WHERE jm.job_id = $1 AND u.is_active = TRUE
            ORDER BY u.role ASC, u.display_name ASC
            """,
            jid,
        )
    return [
        JobMemberItem(
            user_id=r["user_id"],
            username=r["username"],
            display_name=r["display_name"],
            department=r["department"] or "",
            role=r["role"],
            member_role=r["member_role"],
        )
        for r in rows
    ]


@router.put(
    "/jobs/{job_id}/members",
    summary="更新岗位可见协作成员（分配面试官与审批主管）",
    response_model=list[JobMemberItem],
    responses=build_error_responses(401, 403, 404, 422),
)
async def update_job_members(
    body: UpdateJobMembersRequest,
    job_id: str = ApiPath(..., description="岗位 UUID"),
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[JobMemberItem]:
    jid = _parse_uuid(job_id, "jobId")
    parsed_uids: list[UUID] = []
    for raw_uid in body.user_ids:
        uid = _parse_uuid(raw_uid, "userId")
        if uid not in parsed_uids:
            parsed_uids.append(uid)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            exists = await conn.fetchval("SELECT EXISTS(SELECT 1 FROM jobs WHERE id = $1)", jid)
            if not exists:
                raise HireJudgeError(404, "岗位不存在", "JOB_NOT_FOUND")
            await conn.execute("DELETE FROM job_members WHERE job_id = $1", jid)
            if parsed_uids:
                user_rows = await conn.fetch(
                    "SELECT id, role FROM users WHERE id = ANY($1::uuid[]) AND is_active = TRUE",
                    parsed_uids,
                )
                for ur in user_rows:
                    mrole = "approver" if ur["role"] == "approver" else ("interviewer" if ur["role"] == "interviewer" else "owner")
                    await conn.execute(
                        """
                        INSERT INTO job_members (job_id, user_id, member_role)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (job_id, user_id) DO NOTHING
                        """,
                        jid,
                        ur["id"],
                        mrole,
                    )
    return await list_job_members(job_id=job_id, _ctx=_ctx)
