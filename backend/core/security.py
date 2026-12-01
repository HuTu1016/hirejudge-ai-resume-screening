import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Header

from core.config import get_settings
from core.exceptions import HireJudgeError
from db.cache import cache_client

RoleMode = Literal["interviewer_blind", "hr_admin"]

# 进程级 JWT 吊销黑名单（与 Redis 双写，保障登出或切回盲筛后 Token 立即失效）
_REVOKED_JTIS: dict[str, int] = {}
_REDIS_REVOKED_PREFIX = "hirejudge:auth:revoked:"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def verify_admin_credentials(username: str, password: str) -> bool:
    """恒定时间比对 HR 管理员账号密码。"""
    settings = get_settings()
    u_ok = hmac.compare_digest((username or "").strip(), settings.admin_username.strip())
    p_ok = hmac.compare_digest(password or "", settings.admin_password)
    return u_ok and p_ok


def create_admin_access_token(username: str) -> tuple[str, int, str]:
    """
    签发标准 RFC 7519 HS256 JWT（仅限通过凭证校验的 HR 管理员）。
    返回 (access_token, expires_in_seconds, jti)。
    """
    settings = get_settings()
    now = int(time.time())
    expires_in = max(60, int(settings.jwt_expire_minutes) * 60)
    jti = uuid4().hex

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": username,
        "role": "hr_admin",
        "jti": jti,
        "iat": now,
        "exp": now + expires_in,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    token = f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"
    return token, expires_in, jti


def _decode_jwt_unrevoked(token: str) -> dict[str, Any]:
    settings = get_settings()
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HireJudgeError(401, "访问令牌格式非法，请重新登录 HR 管理员账号", "TOKEN_INVALID")

    h_b64, p_b64, s_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        provided_sig = _b64url_decode(s_b64)
    except Exception as exc:
        raise HireJudgeError(401, "访问令牌解析失败，请重新登录 HR 管理员账号", "TOKEN_INVALID") from exc

    if header.get("alg") != "HS256":
        raise HireJudgeError(401, "不支持的令牌签名算法", "TOKEN_INVALID")

    expected_sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"{h_b64}.{p_b64}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HireJudgeError(401, "访问令牌签名校验失败", "TOKEN_INVALID")

    now = int(time.time())
    exp = int(payload.get("exp") or 0)
    if exp <= now:
        raise HireJudgeError(401, "管理员登录会话已过期，请重新登录", "TOKEN_EXPIRED")

    if payload.get("role") != "hr_admin" or not payload.get("jti"):
        raise HireJudgeError(403, "当前令牌不具备 HR 管理员权限", "FORBIDDEN_ROLE")

    return payload


async def verify_admin_access_token(token: str) -> dict[str, Any]:
    """严格验证 HS256 JWT 签名、有效期与吊销黑名单。"""
    payload = _decode_jwt_unrevoked(token)
    jti = str(payload["jti"])
    now = int(time.time())

    # 清理过期内存黑名单
    expired_keys = [k for k, exp_ts in _REVOKED_JTIS.items() if exp_ts <= now]
    for k in expired_keys:
        _REVOKED_JTIS.pop(k, None)

    if jti in _REVOKED_JTIS or await cache_client.exists(f"{_REDIS_REVOKED_PREFIX}{jti}"):
        raise HireJudgeError(401, "管理员登录令牌已注销失效，请重新登录", "TOKEN_REVOKED")
    return payload


async def revoke_admin_token(token: str | None) -> bool:
    """将指定 Bearer Token 写入进程与 Redis 黑名单使其立即失效。"""
    if not token:
        return False
    try:
        payload = _decode_jwt_unrevoked(token)
    except HireJudgeError:
        return False
    jti = str(payload["jti"])
    exp = int(payload.get("exp") or 0)
    ttl = max(1, exp - int(time.time()))
    _REVOKED_JTIS[jti] = exp
    await cache_client.set_flag(f"{_REDIS_REVOKED_PREFIX}{jti}", ttl_seconds=ttl)
    return True


def extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


@dataclass(frozen=True)
class RequestContext:
    role_mode: RoleMode
    view_epoch: int
    admin_scope: bool
    authenticated_user: str | None = None
    token_jti: str | None = None

    @property
    def is_admin(self) -> bool:
        return (
            self.role_mode == "hr_admin"
            and self.admin_scope
            and self.authenticated_user is not None
        )


async def get_request_context(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="可选，格式 Bearer {HS256_JWT}。仅当同时携带合法未吊销 JWT 且 X-Role-Mode: hr_admin 时才会授予管理员视角，否则自动降级为面试官盲筛视角。",
        examples=["Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    ),
    x_role_mode: str = Header(
        default="interviewer_blind",
        alias="X-Role-Mode",
        description="当前界面视角：`interviewer_blind`（面试官盲筛，默认）或 `hr_admin`（HR 管理员，须配合有效 Bearer JWT 生效）。",
        examples=["interviewer_blind"],
    ),
    x_view_epoch: int = Header(
        default=1,
        alias="X-View-Epoch",
        description="前端视角切换代次号（正整数，每次切回盲筛递增，用于审计溯源与防止旧异步请求回流）。",
        examples=[1],
    ),
    x_admin_scope: str | None = Header(
        default=None,
        alias="X-Admin-Scope",
        description="管理员显式操作域声明：`true` 表示已确认处于管理员域（须与合法 JWT 和 `X-Role-Mode: hr_admin` 共同生效）。",
        examples=["false"],
    ),
) -> RequestContext:
    """
    解析请求上下文（适用于匿名/盲筛也可读取的接口）：
    - 严禁仅凭客户端伪造的 X-Role-Mode: hr_admin 提权；
    - 仅当附带合法且未吊销的 Bearer JWT 时，才承认其管理员身份，否则安全降级为面试官盲筛视角。
    """
    token = extract_bearer_token(authorization)
    auth_user: str | None = None
    token_jti: str | None = None
    if token:
        try:
            payload = await verify_admin_access_token(token)
            auth_user = str(payload.get("sub") or "hr_admin")
            token_jti = str(payload.get("jti"))
        except HireJudgeError:
            auth_user = None
            token_jti = None

    wants_admin = x_role_mode == "hr_admin"
    role: RoleMode = "hr_admin" if (wants_admin and auth_user is not None) else "interviewer_blind"
    admin_scope = str(x_admin_scope).lower() == "true" and auth_user is not None
    return RequestContext(
        role_mode=role,
        view_epoch=max(1, x_view_epoch),
        admin_scope=admin_scope,
        authenticated_user=auth_user,
        token_jti=token_jti,
    )


async def require_hr_admin(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="必填，格式 Bearer {HS256_JWT}。通过 POST /api/v1/auth/login 获取，缺失/过期/已注销返回 HTTP 401。",
        examples=["Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    ),
    x_role_mode: str = Header(
        default="interviewer_blind",
        alias="X-Role-Mode",
        description="管理员写操作必填 `hr_admin`（若保持默认 `interviewer_blind` 将被拦截并返回 HTTP 403 `FORBIDDEN_BLIND_ROLE`）。",
        examples=["hr_admin"],
    ),
    x_view_epoch: int = Header(
        default=1,
        alias="X-View-Epoch",
        description="前端视角切换代次号（正整数，默认 1，将记录至不可篡改审计日志 `pii_audit_logs`）。",
        examples=[2],
    ),
    x_admin_scope: str | None = Header(
        default=None,
        alias="X-Admin-Scope",
        description="管理员操作域二次防误触开关，管理员操作必填 `true`（否则返回 HTTP 403 `FORBIDDEN_BLIND_ROLE`）。",
        examples=["true"],
    ),
) -> RequestContext:
    """
    生产级 HR 管理员权限守卫（双层校验）：
    1. 强制校验 Authorization: Bearer <JWT> 签名、有效期与吊销状态（无合法 JWT 一律返回 HTTP 401）；
    2. 强制要求当前处于管理员视角（X-Role-Mode: hr_admin 且 X-Admin-Scope: true），防盲筛态误操作（否则返回 HTTP 403）。
    """
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(
            status_code=401,
            detail="请先登录 HR 管理员账号（缺少有效 Bearer JWT 认证令牌）",
            code="AUTH_REQUIRED",
        )
    payload = await verify_admin_access_token(token)
    auth_user = str(payload.get("sub") or "hr_admin")
    token_jti = str(payload.get("jti"))

    if x_role_mode != "hr_admin" or str(x_admin_scope).lower() != "true":
        raise HireJudgeError(
            status_code=403,
            detail="仅 HR 管理员视角（需切入管理员视角并携带 X-Admin-Scope: true）可执行该操作",
            code="FORBIDDEN_BLIND_ROLE",
        )

    return RequestContext(
        role_mode="hr_admin",
        view_epoch=max(1, x_view_epoch),
        admin_scope=True,
        authenticated_user=auth_user,
        token_jti=token_jti,
    )


def encrypt_pii(plaintext: str, key: bytes | None = None) -> tuple[bytes, bytes]:
    """使用 AES-GCM 12字节随机 Nonce 加密敏感 PII，返回 (nonce, ciphertext)。"""
    aes_key = key if key is not None else get_settings().aes_key_bytes
    nonce = os.urandom(12)
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce, ciphertext


def decrypt_pii(nonce: bytes, ciphertext: bytes, key: bytes | None = None) -> str:
    """解密 candidate_pii_vault 中存储的 AES-GCM 密文。"""
    aes_key = key if key is not None else get_settings().aes_key_bytes
    plaintext_bytes = AESGCM(aes_key).decrypt(nonce, ciphertext, None)
    return plaintext_bytes.decode("utf-8")
