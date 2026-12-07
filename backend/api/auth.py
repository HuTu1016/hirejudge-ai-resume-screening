import time
from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, Field

from agents.runtime.policy import revoke_agent_state_for_jti
from core.config import get_settings
from core.exceptions import HireJudgeError
from core.openapi_docs import TAG_AUTH, build_error_responses
from core.security import (
    _decode_jwt_unrevoked,
    create_admin_access_token,
    extract_bearer_token,
    revoke_admin_token,
    verify_admin_access_token,
    verify_admin_credentials,
)
from db.cache import cache_client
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
    """HR 管理员账号密码登录请求体。"""

    username: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="HR 管理员登录账号（配置于 `backend/.env` 的 `ADMIN_USERNAME`，默认 `hr_admin`）",
        examples=["hr_admin"],
    )
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="HR 管理员登录口令（配置于 `backend/.env` 的 `ADMIN_PASSWORD`）",
        examples=["HireJudge@2026"],
    )


class AdminLoginResponse(BaseModel):
    """HR 管理员登录成功返回的 JWT 凭据信息（前端须仅保存于内存，禁止持久化至 localStorage）。"""

    accessToken: str = Field(
        ...,
        description="RFC 7519 HS256 JWT 访问令牌，调用受保护接口时以 Authorization: Bearer {accessToken} 携带",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJocl9hZG1pbiIsInJvbGUiOiJocl9hZG1pbiJ9.signature"],
    )
    tokenType: str = Field(default="Bearer", description="令牌类型，固定为 `Bearer`", examples=["Bearer"])
    expiresIn: int = Field(..., description="访问令牌有效时长（单位：秒，默认 28800 秒即 8 小时）", examples=[28800])
    username: str = Field(..., description="已认证管理员用户名", examples=["hr_admin"])
    role: str = Field(default="hr_admin", description="签发角色标识，固定为 `hr_admin`", examples=["hr_admin"])


@router.post(
    "/login",
    summary="HR 管理员登录签发 JWT",
    description=(
        "校验管理员账号与口令，通过后签发标准 **HS256 JWT** 访问令牌。\n\n"
        "### 安全与限流机制\n"
        "- 使用恒定时间比对（`hmac.compare_digest`）防时序侧信道攻击；\n"
        "- 内置 **IP + 账号滑动窗口防爆破限流**：同一来源在 300 秒窗口内连续失败 5 次即触发 `HTTP 429`；\n"
        "- 登录成功后自动清空该账号的失败计数；前端应仅在内存中保存令牌并在切回盲筛时主动调用 `/api/v1/auth/logout` 吊销。"
    ),
    response_model=AdminLoginResponse,
    response_description="签发成功，返回 HS256 Bearer JWT 及有效期",
    responses=build_error_responses(
        401,
        429,
        overrides={
            401: ("管理员账号或密码错误", "管理员账号或密码错误，请核对后重试", "INVALID_CREDENTIALS"),
            429: ("连续登录失败次数超过阈值触发限流", "登录失败次数过多，请 300 秒后再试", "TOO_MANY_LOGIN_ATTEMPTS"),
        },
    ),
)
async def admin_login(body: AdminLoginRequest, request: Request) -> AdminLoginResponse:
    """校验 HR 管理员账号密码并签发 HS256 JWT 访问令牌（带防暴力撞库限流）。"""
    ip = _client_ip(request)
    await _check_login_rate_limit(ip, body.username)

    if not verify_admin_credentials(body.username, body.password):
        await _record_login_failure(ip, body.username)
        raise HireJudgeError(
            status_code=401,
            detail="管理员账号或密码错误，请核对后重试",
            code="INVALID_CREDENTIALS",
        )

    await _clear_login_failures(ip, body.username)
    token, expires_in, _jti = create_admin_access_token(body.username.strip())
    return AdminLoginResponse(
        accessToken=token,
        expiresIn=expires_in,
        username=body.username.strip(),
        role="hr_admin",
    )


@router.get(
    "/me",
    summary="探测当前请求 JWT 认证状态",
    description=(
        "无副作用的会话探测接口：解析请求头中的 `Authorization: Bearer <JWT>` 并校验签名、有效期与吊销黑名单。\n\n"
        "- 若未携带 Token 或 Token 已失效/已注销，不会抛出 401/500，而是安全返回 `authenticated: false, role: 'interviewer_blind'`；\n"
        "- 适用于前端页面初始化时确认管理员登录态。"
    ),
    response_model=AuthMeResponse,
    response_description="当前请求的认证状态、生效角色与过期时间戳",
)
async def get_auth_me(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="可选，格式 Bearer {HS256_JWT}",
        examples=["Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    ),
) -> dict[str, object]:
    """查询当前请求携带的 JWT 认证状态（无 Token 或失效返回未认证，不抛 500）。"""
    token = extract_bearer_token(authorization)
    if not token:
        return {"authenticated": False, "role": "interviewer_blind", "username": None}
    try:
        payload = await verify_admin_access_token(token)
        return {
            "authenticated": True,
            "role": str(payload.get("role") or "hr_admin"),
            "username": str(payload.get("sub") or "hr_admin"),
            "exp": int(payload.get("exp") or 0),
        }
    except HireJudgeError:
        return {"authenticated": False, "role": "interviewer_blind", "username": None}


@router.post(
    "/logout",
    summary="管理员注销并立即吊销 JWT",
    description=(
        "将请求头中携带的合法管理员 JWT 的 `jti` 同步写入 **进程内存 + Redis 吊销黑名单**（TTL 与原令牌剩余有效期对齐）。\n\n"
        "- 调用成功后，原令牌即刻作废，后续携带该令牌访问任何管理员接口都会被拒绝并返回 `HTTP 401 TOKEN_REVOKED`；\n"
        "- 前端从 HR 管理员视角切回「面试官盲筛视角」时也会自动调用本接口。"
    ),
    response_model=AdminLogoutResponse,
    response_description="注销状态及是否成功拉黑原令牌",
)
async def admin_logout(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="待吊销的管理员令牌，格式 Bearer {HS256_JWT}",
        examples=["Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    ),
) -> dict[str, object]:
    """注销并立即将当前管理员 JWT 写入 Redis + 内存黑名单使其作废。"""
    token = extract_bearer_token(authorization)
    jti: str | None = None
    if token:
        try:
            jti = str(_decode_jwt_unrevoked(token).get("jti") or "") or None
        except HireJudgeError:
            jti = None
    revoked = await revoke_admin_token(token)
    if jti:
        await revoke_agent_state_for_jti(jti)
    return {"status": "ok", "revoked": revoked}
