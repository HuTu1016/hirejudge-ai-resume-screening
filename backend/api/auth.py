import time
from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, Field

from core.config import get_settings
from core.exceptions import HireJudgeError
from core.security import (
    create_admin_access_token,
    extract_bearer_token,
    revoke_admin_token,
    verify_admin_access_token,
    verify_admin_credentials,
)
from db.cache import cache_client

router = APIRouter(prefix="/auth", tags=["auth"])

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
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class AdminLoginResponse(BaseModel):
    accessToken: str
    tokenType: str = "Bearer"
    expiresIn: int
    username: str
    role: str = "hr_admin"


@router.post("/login", response_model=AdminLoginResponse)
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


@router.get("/me")
async def get_auth_me(
    authorization: str | None = Header(default=None, alias="Authorization"),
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


@router.post("/logout")
async def admin_logout(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, object]:
    """注销并立即将当前管理员 JWT 写入 Redis + 内存黑名单使其作废。"""
    token = extract_bearer_token(authorization)
    revoked = await revoke_admin_token(token)
    return {"status": "ok", "revoked": revoked}
