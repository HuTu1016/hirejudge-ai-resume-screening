import os
from dataclasses import dataclass
from typing import Literal
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Header
from core.config import get_settings
from core.exceptions import HireJudgeError

RoleMode = Literal["interviewer_blind", "hr_admin"]


@dataclass(frozen=True)
class RequestContext:
    role_mode: RoleMode
    view_epoch: int
    admin_scope: bool

    @property
    def is_admin(self) -> bool:
        return self.role_mode == "hr_admin" and self.admin_scope


def get_request_context(
    x_role_mode: str = Header(default="interviewer_blind", alias="X-Role-Mode"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
    x_admin_scope: str | None = Header(default=None, alias="X-Admin-Scope"),
) -> RequestContext:
    role: RoleMode = "hr_admin" if x_role_mode == "hr_admin" else "interviewer_blind"
    admin_scope = str(x_admin_scope).lower() == "true"
    return RequestContext(
        role_mode=role,
        view_epoch=max(1, x_view_epoch),
        admin_scope=admin_scope,
    )


def require_hr_admin(
    x_role_mode: str = Header(default="interviewer_blind", alias="X-Role-Mode"),
    x_view_epoch: int = Header(default=1, alias="X-View-Epoch"),
    x_admin_scope: str | None = Header(default=None, alias="X-Admin-Scope"),
) -> RequestContext:
    ctx = get_request_context(x_role_mode, x_view_epoch, x_admin_scope)
    if not ctx.is_admin:
        raise HireJudgeError(
            status_code=403,
            detail="仅 HR 管理员视角（需携带 X-Role-Mode: hr_admin 与 X-Admin-Scope: true）可执行该操作",
            code="FORBIDDEN_BLIND_ROLE",
        )
    return ctx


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
