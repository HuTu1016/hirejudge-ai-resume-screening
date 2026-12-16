import time
from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from agents.runtime.policy import revoke_agent_state_for_jti
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AUTH, build_error_responses
from core.security import (
    RequestContext,
    SystemRole,
    _decode_jwt_unrevoked,
    create_access_token,
    extract_bearer_token,
    hash_password,
    require_authenticated_user,
    revoke_admin_token,
    verify_access_token,
    verify_password,
)
from db.cache import cache_client
from db.pool import get_db_pool
from schemas.hirejudge import AdminLogoutResponse, AuthMeResponse

router = APIRouter(prefix="/auth", tags=[TAG_AUTH])

# 进程级登录失败滑动窗口计数器（配合 Redis 防止公网暴力撞库）
_LOGIN_FAIL_LOG: dict[str, list[float]] = {}
_REDIS_LOGIN_FAIL_PREFIX = "hirejudge:auth:login_fail:"


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").strip()
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _check_login_rate_limit(ip: str, username: str) -> None:
    settings = get_settings()
    max_attempts = max(1, int(settings.login_rate_limit_max_attempts))
    window = max(30, int(settings.login_rate_limit_window_seconds))
    key = f"{ip}:{username.strip().lower()}"

    now = time.time()
    recent = [ts for ts in _LOGIN_FAIL_LOG.get(key, []) if now - ts < window]
    _LOGIN_FAIL_LOG[key] = recent
    if len(recent) >= max_attempts:
        raise HireJudgeError(
            status_code=429,
            detail=f"登录失败次数过多，请 {window} 秒后再试",
            code="TOO_MANY_LOGIN_ATTEMPTS",
        )

    redis_rec = await cache_client.get_json(f"{_REDIS_LOGIN_FAIL_PREFIX}{key}")
    if isinstance(redis_rec, dict) and int(redis_rec.get("count", 0)) >= max_attempts:
        raise HireJudgeError(
            status_code=429,
            detail=f"登录失败次数过多，请 {window} 秒后再试",
            code="TOO_MANY_LOGIN_ATTEMPTS",
        )


async def _record_login_failure(ip: str, username: str) -> None:
    settings = get_settings()
    window = max(30, int(settings.login_rate_limit_window_seconds))
    key = f"{ip}:{username.strip().lower()}"
    now = time.time()
    recent = [ts for ts in _LOGIN_FAIL_LOG.get(key, []) if now - ts < window]
    recent.append(now)
    _LOGIN_FAIL_LOG[key] = recent
    await cache_client.set_json(
        f"{_REDIS_LOGIN_FAIL_PREFIX}{key}",
        {"count": len(recent)},
        ttl_seconds=window,
    )


async def _clear_login_failures(ip: str, username: str) -> None:
    key = f"{ip}:{username.strip().lower()}"
    _LOGIN_FAIL_LOG.pop(key, None)
    await cache_client.delete(f"{_REDIS_LOGIN_FAIL_PREFIX}{key}")


def reset_login_rate_limit_memory() -> None:
    """仅供自动化测试清理限流计数器。"""
    _LOGIN_FAIL_LOG.clear()


class AdminLoginRequest(BaseModel):
    """企业统一账号密码登录请求体（按账号角色自动匹配工作台权限）。"""

    username: str = Field(..., min_length=1, max_length=64, description="企业登录账号")
    password: str = Field(..., min_length=1, max_length=128, description="账号口令")


class AdminLoginResponse(BaseModel):
    """登录成功返回的 JWT 凭据与企业用户档案。"""

    accessToken: str = Field(..., description="RFC 7519 HS256 JWT 访问令牌")
    tokenType: str = Field(default="Bearer", description="令牌类型")
    expiresIn: int = Field(..., description="访问令牌有效时长（秒）")
    userId: str = Field(..., description="用户 UUID")
    username: str = Field(..., description="登录账号")
    displayName: str = Field(..., description="用户展示姓名")
    department: str = Field(default="", description="所属部门")
    systemRole: SystemRole = Field(..., description="真实 RBAC 角色：admin / hr / interviewer / approver")
    role: str = Field(..., description="兼容视图角色：hr_admin 或 interviewer_blind")
    blindView: bool = Field(..., description="初始盲筛态（面试官/审批主管默认为 true）")


class ChangePasswordRequest(BaseModel):
    """当前登录用户修改个人口令。"""

    currentPassword: str = Field(..., min_length=1, max_length=128)
    newPassword: str = Field(..., min_length=6, max_length=128)


@router.post(
    "/login",
    summary="统一账号登录并签发 RBAC JWT",
    description=(
        "面向全部 4 类企业角色（系统管理员 `admin`、招聘专员 `hr`、业务面试官 `interviewer`、审批主管 `approver`）的唯一登录入口。"
        "校验数据库 PBKDF2 口令哈希与账号启停态，附带 IP+账号级防暴力破解滑动限流。"
    ),
    response_model=AdminLoginResponse,
    responses=build_error_responses(401, 403, 422, 429),
)
async def login_user(body: AdminLoginRequest, request: Request) -> AdminLoginResponse:
    """统一账号登录并签发带真实用户 ID 与 RBAC 角色的 HS256 JWT。"""
    ip = _client_ip(request)
    username = body.username.strip()
    await _check_login_rate_limit(ip, username)

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id::text AS id, username, password_hash, display_name, department, role, is_active
            FROM users
            WHERE LOWER(username) = LOWER($1)
            """,
            username,
        )

    if row is None or not verify_password(body.password, str(row["password_hash"] or "")):
        await _record_login_failure(ip, username)
        raise HireJudgeError(
            status_code=401,
            detail="账号或密码错误，请核对后重试",
            code="INVALID_CREDENTIALS",
        )

    if not row["is_active"]:
        raise HireJudgeError(
            status_code=403,
            detail="该账号已被管理员停用，请联系系统管理员处理",
            code="ACCOUNT_DISABLED",
        )

    await _clear_login_failures(ip, username)
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET last_login_at = NOW() WHERE id = $1::uuid", row["id"])

    srole: SystemRole = row["role"]
    token, expires_in, _jti = create_access_token(
        user_id=row["id"],
        username=row["username"],
        display_name=row["display_name"],
        department=row["department"] or "",
        system_role=srole,
    )
    legacy_role = "hr_admin" if srole in ("admin", "hr") else "interviewer_blind"
    blind_view = srole not in ("admin", "hr")
    return AdminLoginResponse(
        accessToken=token,
        expiresIn=expires_in,
        userId=row["id"],
        username=row["username"],
        displayName=row["display_name"],
        department=row["department"] or "",
        systemRole=srole,
        role=legacy_role,
        blindView=blind_view,
    )


@router.get(
    "/me",
    summary="查询当前登录会话与角色权限状态",
    response_model=AuthMeResponse,
    responses=build_error_responses(401),
)
async def auth_me(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_role_mode: str = Header(default="hr_admin", alias="X-Role-Mode"),
) -> AuthMeResponse:
    """校验 Bearer JWT 并返回实时数据库中的账号状态与角色信息。"""
    token = extract_bearer_token(authorization)
    if not token:
        return AuthMeResponse(authenticated=False, role="interviewer_blind")
    try:
        payload = await verify_access_token(token)
    except HireJudgeError:
        return AuthMeResponse(authenticated=False, role="interviewer_blind")

    uid = str(payload.get("uid") or "")
    srole: SystemRole = payload["srole"]
    display_name = str(payload.get("name") or payload.get("sub") or "")
    department = str(payload.get("dept") or "")
    username = str(payload.get("sub") or "")

    # 二次核验账号未在签发后被管理员停用或改角色
    if uid:
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT username, display_name, department, role, is_active FROM users WHERE id = $1::uuid",
                    uid,
                )
            if row is not None:
                if not row["is_active"]:
                    return AuthMeResponse(authenticated=False, role="interviewer_blind")
                username = row["username"]
                display_name = row["display_name"]
                department = row["department"] or ""
                srole = row["role"]
        except Exception:
            pass

    if srole in ("admin", "hr"):
        blind_view = x_role_mode == "interviewer_blind"
        legacy_role = "interviewer_blind" if blind_view else "hr_admin"
    else:
        blind_view = True
        legacy_role = "interviewer_blind"

    return AuthMeResponse(
        authenticated=True,
        role=legacy_role,
        system_role=srole,
        user_id=uid or None,
        username=username,
        display_name=display_name,
        department=department,
        blind_view=blind_view,
        exp=int(payload.get("exp") or 0) or None,
    )


@router.post(
    "/logout",
    summary="退出登录并立即吊销当前 JWT",
    response_model=AdminLogoutResponse,
)
async def logout_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> AdminLogoutResponse:
    """立即吊销 Bearer Token（内存 + Redis 黑名单）并清理智能体自动执行态。"""
    token = extract_bearer_token(authorization)
    if token:
        try:
            payload = _decode_jwt_unrevoked(token)
            jti = str(payload.get("jti") or "")
            if jti:
                await revoke_agent_state_for_jti(jti)
        except HireJudgeError:
            pass
    revoked = await revoke_admin_token(token)
    return AdminLogoutResponse(status="ok", revoked=revoked)


@router.post(
    "/change-password",
    summary="修改当前登录用户口令",
    responses=build_error_responses(401, 422),
)
async def change_own_password(
    body: ChangePasswordRequest,
    ctx: RequestContext = Depends(require_authenticated_user),
) -> dict[str, str]:
    """校验原口令后更新当前用户的 PBKDF2 密码哈希。"""
    uid = ctx.operator_uuid
    if uid is None:
        raise HireJudgeError(401, "当前会话无效，请重新登录", "AUTH_REQUIRED")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT password_hash FROM users WHERE id = $1", uid)
        if row is None or not verify_password(body.currentPassword, str(row["password_hash"] or "")):
            raise HireJudgeError(401, "原密码不正确", "INVALID_CREDENTIALS")
        await conn.execute(
            "UPDATE users SET password_hash = $2, updated_at = NOW() WHERE id = $1",
            uid,
            hash_password(body.newPassword),
        )
    return {"status": "ok"}
