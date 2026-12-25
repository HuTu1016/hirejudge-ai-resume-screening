import base64
import hashlib
import hmac
import json
import logging
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Header

from core.config import get_settings
from core.exceptions import HireJudgeError
from db.cache import cache_client

logger = logging.getLogger(__name__)

RoleMode = Literal["interviewer_blind", "hr_admin"]
SystemRole = Literal["admin", "hr", "interviewer", "approver", "member"]

VALID_SYSTEM_ROLES: frozenset[str] = frozenset({"admin", "hr", "interviewer", "approver", "member"})
_PBKDF2_ITERATIONS = 260_000

# 进程级 JWT 吊销黑名单（与 Redis 双写，保障登出/停用/降级后 Token 立即失效）
_REVOKED_JTIS: dict[str, int] = {}
_REDIS_REVOKED_PREFIX = "hirejudge:auth:revoked:"
_USER_REVOKED_BEFORE: dict[str, int] = {}
_REDIS_USER_REVOKED_PREFIX = "hirejudge:auth:user_revoked_before:"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def hash_password(password: str) -> str:
    """使用 OWASP 推荐的 PBKDF2-HMAC-SHA256 + 16 字节随机盐计算密码摘要。"""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(password: str, stored_hash: str) -> bool:
    """恒定时间校验明文口令与数据库存储的 PBKDF2-HMAC-SHA256 哈希。"""
    try:
        scheme, iter_s, salt_b64, dk_b64 = (stored_hash or "").split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = _b64url_decode(salt_b64)
        expected_dk = _b64url_decode(dk_b64)
    except Exception:
        return False
    computed_dk = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt, iterations)
    return hmac.compare_digest(computed_dk, expected_dk)


def verify_admin_credentials(username: str, password: str) -> bool:
    """兼容兜底校验环境变量中的初始管理员凭据。"""
    settings = get_settings()
    u_ok = hmac.compare_digest((username or "").strip(), settings.admin_username.strip())
    p_ok = hmac.compare_digest(password or "", settings.admin_password)
    return u_ok and p_ok


async def ensure_default_users(pool: Any) -> None:
    """
    幂等初始化四角色基础账号：
    1. 始终确保环境变量 ADMIN_USERNAME（默认 hr_admin）作为系统管理员存在；
    2. 仅当 users 表首次初始化为空/仅含主管理员时，预置 3 个最小角色演示账号便于四角色协作；
    3. 仅当 job_members 表为空时，将存量在招岗位默认分配给预置的面试官与审批主管，便于开箱即用。
    """
    settings = get_settings()
    admin_user = settings.admin_username.strip() or "hr_admin"
    admin_pwd_hash = hash_password(settings.admin_password)

    async with pool.acquire() as conn:
        table_exists = await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'users')"
        )
        if not table_exists:
            return

        total_before = int(await conn.fetchval("SELECT COUNT(*) FROM users") or 0)
        await conn.execute(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, '系统管理员', '人力资源与管理中心', 'admin', TRUE)
            ON CONFLICT (username) DO NOTHING
            """,
            admin_user,
            admin_pwd_hash,
        )

        if total_before == 0:
            starter_accounts = [
                ("hr_recruiter", "招聘 HR", "人力资源部", "hr"),
                ("interviewer_tech", "技术面试官", "技术研发部", "interviewer"),
                ("approver_lead", "部门审批主管", "业务管理部", "approver"),
                ("member_staff", "普通办公成员", "综合业务部", "member"),
            ]
            for uname, dname, dept, srole in starter_accounts:
                if uname.lower() == admin_user.lower():
                    continue
                await conn.execute(
                    """
                    INSERT INTO users (username, password_hash, display_name, department, role, is_active)
                    VALUES ($1, $2, $3, $4, $5, TRUE)
                    ON CONFLICT (username) DO NOTHING
                    """,
                    uname,
                    hash_password(settings.admin_password),
                    dname,
                    dept,
                    srole,
                )

            jm_count = int(await conn.fetchval("SELECT COUNT(*) FROM job_members") or 0)
            if jm_count == 0:
                job_rows = await conn.fetch("SELECT id FROM jobs WHERE status != 'archived'")
                member_rows = await conn.fetch(
                    "SELECT id, role FROM users WHERE role IN ('interviewer', 'approver') AND is_active = TRUE"
                )
                for jr in job_rows:
                    for mr in member_rows:
                        await conn.execute(
                            """
                            INSERT INTO job_members (job_id, user_id, member_role)
                            VALUES ($1, $2, $3)
                            ON CONFLICT (job_id, user_id) DO NOTHING
                            """,
                            jr["id"],
                            mr["id"],
                            mr["role"],
                        )
            logger.info("Seeded default 4-role RBAC accounts (admin/hr/interviewer/approver).")


def create_access_token(
    *,
    user_id: str,
    username: str,
    display_name: str,
    department: str,
    system_role: SystemRole,
) -> tuple[str, int, str]:
    """
    签发标准 RFC 7519 HS256 JWT（覆盖全部 4 类企业角色）。
    返回 (access_token, expires_in_seconds, jti)。
    """
    settings = get_settings()
    now_ms = int(time.time() * 1000)
    now = now_ms // 1000
    expires_in = max(60, int(settings.jwt_expire_minutes) * 60)
    jti = uuid4().hex
    legacy_role = "hr_admin" if system_role in ("admin", "hr") else "interviewer_blind"

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "uid": str(user_id),
        "sub": username,
        "name": display_name,
        "dept": department,
        "srole": system_role,
        "role": legacy_role,
        "jti": jti,
        "iat": now,
        "iat_ms": now_ms,
        "exp": now + expires_in,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    token = f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"
    return token, expires_in, jti


def create_admin_access_token(username: str) -> tuple[str, int, str]:
    """向后兼容签名：供既有单元测试快速签发管理员 JWT。"""
    return create_access_token(
        user_id="00000000-0000-0000-0000-000000000001",
        username=username,
        display_name="系统管理员",
        department="人力资源与管理中心",
        system_role="admin",
    )


def _decode_jwt_unrevoked(token: str) -> dict[str, Any]:
    settings = get_settings()
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HireJudgeError(401, "访问令牌格式非法，请重新登录", "TOKEN_INVALID")

    h_b64, p_b64, s_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        provided_sig = _b64url_decode(s_b64)
    except Exception as exc:
        raise HireJudgeError(401, "访问令牌解析失败，请重新登录", "TOKEN_INVALID") from exc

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
        raise HireJudgeError(401, "登录会话已过期，请重新登录", "TOKEN_EXPIRED")

    srole = payload.get("srole")
    if srole is None and payload.get("role") == "hr_admin":
        srole = "admin"
        payload["srole"] = "admin"
    if srole not in VALID_SYSTEM_ROLES or not payload.get("jti"):
        raise HireJudgeError(403, "当前令牌角色无效", "FORBIDDEN_ROLE")

    return payload


async def verify_access_token(token: str) -> dict[str, Any]:
    """严格验证 HS256 JWT 签名、有效期与内存/Redis 双写吊销黑名单。"""
    payload = _decode_jwt_unrevoked(token)
    jti = str(payload["jti"])
    now = int(time.time())

    expired_keys = [k for k, exp_ts in _REVOKED_JTIS.items() if exp_ts <= now]
    for k in expired_keys:
        _REVOKED_JTIS.pop(k, None)

    if jti in _REVOKED_JTIS or await cache_client.exists(f"{_REDIS_REVOKED_PREFIX}{jti}"):
        raise HireJudgeError(401, "登录令牌已注销失效，请重新登录", "TOKEN_REVOKED")

    uid = str(payload.get("uid") or "")
    iat_ms = int(payload.get("iat_ms") or (int(payload.get("iat") or 0) * 1000))
    if uid:
        cutoff = _USER_REVOKED_BEFORE.get(uid)
        if cutoff is None:
            rec = await cache_client.get_json(f"{_REDIS_USER_REVOKED_PREFIX}{uid}")
            if isinstance(rec, dict) and rec.get("cutoff"):
                cutoff = int(rec["cutoff"])
                _USER_REVOKED_BEFORE[uid] = cutoff
        if cutoff is not None and iat_ms <= cutoff:
            raise HireJudgeError(401, "账号权限或状态已变更，请重新登录", "TOKEN_REVOKED")

    return payload


async def revoke_user_tokens(user_id: str) -> None:
    """吊销指定用户在此之前签发的全部 JWT（用于停用、降级、删号或重置密码后即时生效）。"""
    uid = str(user_id or "").strip()
    if not uid:
        return
    cutoff = int(time.time() * 1000)
    _USER_REVOKED_BEFORE[uid] = cutoff
    ttl = max(300, int(get_settings().jwt_expire_minutes) * 60 + 60)
    await cache_client.set_json(
        f"{_REDIS_USER_REVOKED_PREFIX}{uid}",
        {"cutoff": cutoff},
        ttl_seconds=ttl,
    )


async def verify_admin_access_token(token: str) -> dict[str, Any]:
    """向后兼容别名：校验有效访问令牌并要求角色属于 admin/hr。"""
    payload = await verify_access_token(token)
    if payload.get("srole") not in ("admin", "hr"):
        raise HireJudgeError(403, "当前账号不具备 HR 或管理员权限", "FORBIDDEN_ROLE")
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
    user_id: str | None = None
    display_name: str | None = None
    department: str | None = None
    system_role: SystemRole | None = None
    blind_view: bool = False
    token_jti: str | None = None

    @property
    def is_authenticated(self) -> bool:
        return self.authenticated_user is not None and self.system_role is not None

    @property
    def is_sys_admin(self) -> bool:
        return self.system_role == "admin"

    @property
    def is_hr_or_admin(self) -> bool:
        return self.system_role in ("admin", "hr")

    @property
    def is_admin(self) -> bool:
        return (
            self.system_role in ("admin", "hr")
            and not self.blind_view
            and self.role_mode == "hr_admin"
            and self.admin_scope
            and self.authenticated_user is not None
        )

    @property
    def can_view_all_jobs(self) -> bool:
        return self.system_role in ("admin", "hr")

    @property
    def can_approve_offers(self) -> bool:
        return self.system_role in ("admin", "approver")

    @property
    def can_view_offers(self) -> bool:
        return self.system_role in ("admin", "hr", "approver")

    @property
    def can_interview(self) -> bool:
        return self.system_role in ("admin", "hr", "interviewer")

    @property
    def can_access_hiring(self) -> bool:
        return self.system_role in ("admin", "hr", "interviewer", "approver")

    @property
    def operator_uuid(self) -> UUID | None:
        if not self.user_id:
            return None
        try:
            return UUID(self.user_id)
        except ValueError:
            return None

    @property
    def operator_label(self) -> str:
        if self.display_name and self.authenticated_user:
            return f"{self.display_name} ({self.authenticated_user})"
        return self.display_name or self.authenticated_user or "system"


def _build_context_from_payload(
    payload: dict[str, Any],
    *,
    x_role_mode: str,
    x_view_epoch: int,
    x_admin_scope: str | None,
) -> RequestContext:
    srole: SystemRole = payload["srole"]
    # 已移除人工盲筛：所有已登录企业成员均直接查看候选人实名信息（仅保留送入大模型前自动脱敏），同时严格保持四角色操作权限边界
    blind_view = False
    if srole in ("admin", "hr"):
        role_mode: RoleMode = "hr_admin"
        admin_scope = True
    else:
        role_mode = "interviewer_blind"
        admin_scope = False

    return RequestContext(
        role_mode=role_mode,
        view_epoch=max(1, x_view_epoch),
        admin_scope=admin_scope,
        authenticated_user=str(payload.get("sub") or ""),
        user_id=str(payload.get("uid") or "") or None,
        display_name=str(payload.get("name") or payload.get("sub") or ""),
        department=str(payload.get("dept") or ""),
        system_role=srole,
        blind_view=blind_view,
        token_jti=str(payload.get("jti") or "") or None,
    )


async def require_authenticated_user(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="必填，格式 Bearer {HS256_JWT}。通过 POST /api/v1/auth/login 获取。",
    ),
    x_role_mode: str = Header(
        default="hr_admin",
        alias="X-Role-Mode",
        description="兼容保留头字段；实际操作权限完全由已登录账号的 RBAC 角色决定。",
    ),
    x_view_epoch: int = Header(
        default=1,
        alias="X-View-Epoch",
        description="前端视图切换代次号（正整数）。",
    ),
    x_admin_scope: str | None = Header(
        default=None,
        alias="X-Admin-Scope",
        description="管理员显式操作域声明。",
    ),
) -> RequestContext:
    """所有工作台业务接口的统一强制登录守卫。"""
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(
            status_code=401,
            detail="请先登录智能工作台账号",
            code="AUTH_REQUIRED",
        )
    payload = await verify_access_token(token)
    return _build_context_from_payload(
        payload,
        x_role_mode=x_role_mode,
        x_view_epoch=x_view_epoch,
        x_admin_scope=x_admin_scope,
    )


async def require_hiring_access(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="必填，格式 Bearer {HS256_JWT}。通过 POST /api/v1/auth/login 获取。",
    ),
    x_role_mode: str = Header(
        default="hr_admin",
        alias="X-Role-Mode",
    ),
    x_view_epoch: int = Header(
        default=1,
        alias="X-View-Epoch",
    ),
    x_admin_scope: str | None = Header(
        default=None,
        alias="X-Admin-Scope",
    ),
) -> RequestContext:
    """招聘工作台业务接口守卫：仅允许拥有招聘权限的角色（admin / hr / interviewer / approver），物理拦截普通成员 member。"""
    ctx = await require_authenticated_user(
        authorization=authorization,
        x_role_mode=x_role_mode,
        x_view_epoch=x_view_epoch,
        x_admin_scope=x_admin_scope,
    )
    if not ctx.can_access_hiring:
        raise HireJudgeError(
            status_code=403,
            detail="当前账号未开通「智筛 · 简历筛选工作台」访问权限，请联系系统管理员配置",
            code="FORBIDDEN_WORKBENCH_ACCESS",
        )
    return ctx


# 所有历史路由注入 get_request_context 均升级为强制登录态
get_request_context = require_authenticated_user


async def require_hr_admin(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_role_mode: str = Header(default="hr_admin", alias="X-Role-Mode"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
    x_admin_scope: str | None = Header(default=None, alias="X-Admin-Scope"),
) -> RequestContext:
    """
    HR / 系统管理员写操作守卫：
    强制校验有效未吊销 Bearer JWT 且角色属于 admin 或 hr。
    """
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(
            status_code=401,
            detail="请先登录 HR 或管理员账号",
            code="AUTH_REQUIRED",
        )
    payload = await verify_access_token(token)
    srole = payload.get("srole")
    if srole not in ("admin", "hr"):
        raise HireJudgeError(
            status_code=403,
            detail="当前角色无权执行该操作（仅限招聘 HR 或系统管理员）",
            code="FORBIDDEN_ROLE",
        )
    return _build_context_from_payload(
        payload,
        x_role_mode="hr_admin",
        x_view_epoch=x_view_epoch,
        x_admin_scope="true",
    )


async def require_sys_admin(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
) -> RequestContext:
    """仅限系统管理员（admin）：账号权限管理、安全脱敏词库、系统评测与额度管理。"""
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(401, "请先登录系统管理员账号", "AUTH_REQUIRED")
    payload = await verify_access_token(token)
    if payload.get("srole") != "admin":
        raise HireJudgeError(403, "仅系统管理员可执行该操作", "FORBIDDEN_ADMIN_ONLY")
    return _build_context_from_payload(
        payload,
        x_role_mode="hr_admin",
        x_view_epoch=x_view_epoch,
        x_admin_scope="true",
    )


async def require_offer_approver(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
) -> RequestContext:
    """Offer 审批专责守卫（职责分离：仅审批主管 approver 或系统管理员 admin 可执行审批通过/驳回）。"""
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(401, "请先登录审批主管或系统管理员账号", "AUTH_REQUIRED")
    payload = await verify_access_token(token)
    if payload.get("srole") not in ("admin", "approver"):
        raise HireJudgeError(
            403,
            "Offer 审批需由审批主管或系统管理员执行（HR 仅可发起与发送，遵循职责分离）",
            "FORBIDDEN_APPROVER_ONLY",
        )
    return _build_context_from_payload(
        payload,
        x_role_mode="hr_admin" if payload.get("srole") == "admin" else "interviewer_blind",
        x_view_epoch=x_view_epoch,
        x_admin_scope="true" if payload.get("srole") == "admin" else "false",
    )


async def require_offer_viewer(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_role_mode: str = Header(default="hr_admin", alias="X-Role-Mode"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
    x_admin_scope: str | None = Header(default=None, alias="X-Admin-Scope"),
) -> RequestContext:
    """Offer 查看权限守卫（admin / hr / approver 可查看，interviewer 禁止接触薪酬与 Offer）。"""
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(401, "请先登录账号", "AUTH_REQUIRED")
    payload = await verify_access_token(token)
    if payload.get("srole") not in ("admin", "hr", "approver"):
        raise HireJudgeError(403, "面试官无权查看定薪与 Offer 信息", "FORBIDDEN_OFFER_ACCESS")
    return _build_context_from_payload(
        payload,
        x_role_mode=x_role_mode,
        x_view_epoch=x_view_epoch,
        x_admin_scope=x_admin_scope,
    )


async def require_interviewer_or_hr(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_role_mode: str = Header(default="hr_admin", alias="X-Role-Mode"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
    x_admin_scope: str | None = Header(default=None, alias="X-Admin-Scope"),
) -> RequestContext:
    """面试出题与面评提交守卫（admin / hr / interviewer 可执行，需叠加岗位成员校验）。"""
    token = extract_bearer_token(authorization)
    if not token:
        raise HireJudgeError(401, "请先登录账号", "AUTH_REQUIRED")
    payload = await verify_access_token(token)
    if payload.get("srole") not in ("admin", "hr", "interviewer"):
        raise HireJudgeError(403, "当前角色无权执行面试评价操作", "FORBIDDEN_INTERVIEW_ROLE")
    return _build_context_from_payload(
        payload,
        x_role_mode=x_role_mode,
        x_view_epoch=x_view_epoch,
        x_admin_scope=x_admin_scope,
    )


async def assert_job_accessible(conn: Any, ctx: RequestContext, job_id: UUID) -> None:
    """
    岗位级数据权限校验（防横向越权与资源枚举）：
    - admin / hr 可访问全部岗位；
    - interviewer / approver 仅可访问在 job_members 中被分配给自己的岗位；未授权统一返回 404。
    """
    if ctx.can_view_all_jobs:
        return
    uid = ctx.operator_uuid
    if uid is None:
        raise HireJudgeError(404, "岗位不存在或无权访问", "JOB_NOT_FOUND")
    allowed = await conn.fetchval(
        "SELECT EXISTS(SELECT 1 FROM job_members WHERE job_id = $1 AND user_id = $2)",
        job_id,
        uid,
    )
    if not allowed:
        raise HireJudgeError(404, "岗位不存在或无权访问", "JOB_NOT_FOUND")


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


async def load_candidates_pii_map(
    conn: Any,
    resume_ids: Sequence[UUID | str | None],
) -> dict[str, dict[str, str]]:
    """
    批量从 AES-GCM 隐私金库加载候选人主联系信息（单次 SQL，无 N+1）：
    - 仅提取 is_primary_contact = TRUE 的实名与联系方式（PERSON / PHONE / EMAIL / WECHAT / QQ / URL）；
    - 永久排除身份证号（ID_CARD），严禁明文展示或导出。
    """
    normalized: list[UUID] = []
    seen: set[UUID] = set()
    for raw in resume_ids:
        if raw is None:
            continue
        try:
            uid = raw if isinstance(raw, UUID) else UUID(str(raw))
        except ValueError:
            continue
        if uid not in seen:
            seen.add(uid)
            normalized.append(uid)

    if not normalized:
        return {}

    vault_rows = await conn.fetch(
        """
        SELECT resume_id, entity_type, nonce, ciphertext
        FROM candidate_pii_vault
        WHERE resume_id = ANY($1::uuid[])
          AND is_primary_contact = TRUE
          AND entity_type != 'ID_CARD'
        """,
        normalized,
    )
    result: dict[str, dict[str, str]] = {}
    for vr in vault_rows:
        rid = str(vr["resume_id"])
        etype = str(vr["entity_type"])
        bucket = result.setdefault(rid, {})
        if etype in bucket:
            continue
        try:
            val = decrypt_pii(bytes(vr["nonce"]), bytes(vr["ciphertext"])).strip()
            if val:
                bucket[etype] = val
        except Exception as exc:
            logger.warning("Failed to decrypt PII entry (%s) for resume %s: %s", etype, rid, exc)

    # 兼容历史存量简历：若旧版本入库时未捕获无标签姓名或带连字符手机号，单次批量从 resumes.sanitized_full_text 前部兜底提取（零 N+1）
    missing_ids = [
        uid
        for uid in normalized
        if not result.get(str(uid), {}).get("PERSON") or not result.get(str(uid), {}).get("PHONE")
    ]
    if missing_ids:
        from pipeline.pii_vault import extract_first_phone, infer_candidate_name_hint

        try:
            text_rows = await conn.fetch(
                """
                SELECT id, file_name, LEFT(sanitized_full_text, 1500) AS head_text
                FROM resumes
                WHERE id = ANY($1::uuid[])
                """,
                missing_ids,
            )
            for tr in text_rows:
                rid = str(tr["id"])
                head_text = str(tr["head_text"] or "")
                file_name = str(tr["file_name"] or "") or None
                if not head_text and not file_name:
                    continue
                bucket = result.setdefault(rid, {})
                if not bucket.get("PERSON"):
                    inferred_name = infer_candidate_name_hint(head_text, file_name)
                    if inferred_name:
                        bucket["PERSON"] = inferred_name
                if not bucket.get("PHONE"):
                    inferred_phone = extract_first_phone(head_text)
                    if inferred_phone:
                        bucket["PHONE"] = inferred_phone
        except Exception as exc:
            logger.warning("Fallback PII inference from resumes failed: %s", exc)

    return result
