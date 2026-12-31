"""
钉钉工作台命令行工具（dws — DingTalk Workspace CLI）按用户强隔离受控执行器：
1. 身份与文件系统六层强隔离：
   - 所有操作强制绑定已验签 JWT 的 user_id（users.id UUID），严禁全局共享登录态；
   - 每位用户独占 <cli_vault_root>/dingtalk/<user_uuid>/{config,keychain,home} 沙箱，
     注入 DWS_CONFIG_DIR / DWS_KEYCHAIN_DIR / DWS_DISABLE_KEYCHAIN=1 / HOME / USERPROFILE，
     彻底规避 Windows Credential Manager / macOS Keychain / Linux Secret Service 跨用户碰撞；
   - 凭据包经 AES-256-GCM + 用户绑定 AAD（cli_vault:dingtalk:<user_uuid>）加密落库 user_cli_bindings，
     既防跨用户密文替换，又支持云端无状态容器重启后秒级透明恢复。
2. 零 Shell 注入与严格安全拦截：
   - 全程 shell=False 以 argv 列表执行；
   - 阻断危险管理命令（config/upgrade/plugin/dev/auth export/import/reset）及敏感全局参数
     （--client-id/--client-secret/--token/--proxy/--no-proxy/--mock/-y/--yes）。
3. 读写双保险分流：
   - 优先结合 dws schema --cli-path "<path>" --compact -f json 的官方 effect/confirmation 契约，
     叠加静态保守白名单/黑名单；仅明确为只读的命令直接执行，其余一律交由 WRITE_EXTERNAL 审批闸门。
4. 对话内与账号弹窗无缝 Device Flow 扫码授权：
   - 挂起会话按 (user_id, session_id) 严格隔离（无全局 __latest__）；
   - 纯 Python segno 离线生成高对比度 PNG 二维码（256-bit 随机 ID，10 分钟自动失效）。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from typing import Any
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import segno

from core.config import get_settings
from db.pool import get_db_pool

logger = logging.getLogger(__name__)

_PROVIDER = "dingtalk"
_MAX_OUTPUT_CHARS = 12000
_MAX_BUNDLE_BYTES = 4 * 1024 * 1024
_MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024
_QR_TTL_SECONDS = 600.0
_LOGIN_POLL_TIMEOUT_SECONDS = 920.0

# 严禁通过智能体自由参数执行的管理/凭据篡改/代码执行顶层命令
_BLOCKED_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "config",
        "upgrade",
        "update",
        "uninstall",
        "plugin",
        "dev",
        "devapp",
        "skill",
        "completion",
        "cache",
        "recovery",
        "audit",
        "event",
        "login",
        "logout",
    }
)

_BLOCKED_AUTH_SUBCOMMANDS: frozenset[str] = frozenset(
    {
        "login",
        "logout",
        "export",
        "import",
        "reset",
        "exchange",
        "migrate-keychain",
        "token",
    }
)

# 严禁 LLM 在参数中注入的全局凭据/代理/绕过确认标志（allow_yes 仅在审批通过后的执行器中放行）
_BLOCKED_FLAGS: frozenset[str] = frozenset(
    {
        "--client-id",
        "--client-secret",
        "--token",
        "--proxy",
        "--no-proxy",
        "--mock",
        "--pre-url",
        "--mcp-url",
    }
)

_YES_FLAGS: frozenset[str] = frozenset({"-y", "--yes"})

_DRY_RUN_SAFE_PREV_BOOL_FLAGS: frozenset[str] = frozenset(
    {
        "--json",
        "--readonly",
        "--quiet",
        "--verbose",
        "-v",
        "--debug",
        "--compact",
        "--all",
        "--page-all",
        "--is-all-day",
        "--intl",
        "--international",
        "--no-browser",
    }
)

_DRY_RUN_BLOCKED_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "auth",
        "config",
        "profile",
        "plugin",
        "upgrade",
        "update",
        "uninstall",
        "init",
        "login",
        "logout",
        "skill",
        "skills",
    }
)

_DRY_RUN_CONFLICT_FLAGS: frozenset[str] = frozenset(
    {
        "-y",
        "--yes",
        "--force",
        "-o",
        "--output",
        "--output-dir",
        "--dry-run=false",
        "--dry-run=0",
    }
)


def has_standalone_dry_run_flag(argv: list[str]) -> bool:
    """
    安全判定命令是否为纯本地无副作用的 `--dry-run` 预演校验（适用于 lark-cli / dws / wecom-cli）：
    1. 严禁对 auth/config/profile/init 等管理或凭据类顶层命令放行；
    2. 若出现 `--yes` / `-y` / `--force` / `-o` / `--output` / `--output-dir` / `--dry-run=false` 一律拒绝按只读放行；
    3. 遇 `--` 立即停止扫描，且要求 `--dry-run` 前一个 token 不能是未知的带值 flag（防止 `--text --dry-run` 将正文伪装成标志位绕过审批）。
    """
    if len(argv) < 2:
        return False
    first = argv[0].strip().lower()
    if first in _DRY_RUN_BLOCKED_TOP_COMMANDS:
        return False

    found_dry_run = False
    for idx, raw_tok in enumerate(argv):
        tok = raw_tok.strip().lower()
        if tok == "--":
            break
        flag_name = tok.split("=", 1)[0]
        if tok in _DRY_RUN_CONFLICT_FLAGS or flag_name in ("-y", "--yes", "--force", "-o", "--output", "--output-dir"):
            return False
        if tok in ("--dry-run", "--dry-run=true", "--dry-run=1"):
            if idx == 0:
                return False
            prev = argv[idx - 1].strip().lower()
            if prev.startswith("-") and "=" not in prev and prev not in _DRY_RUN_SAFE_PREV_BOOL_FLAGS:
                continue
            found_dry_run = True
    return found_dry_run

_READONLY_TOP_COMMANDS: frozenset[str] = frozenset({"schema", "version", "help", "doctor"})

_READONLY_LEAF_VERBS: frozenset[str] = frozenset(
    {
        "status",
        "list",
        "list-readonly",
        "get",
        "get-self",
        "read",
        "search",
        "query",
        "fetch",
        "info",
        "meta",
        "show",
        "describe",
        "inspect",
        "view",
        "check",
        "count",
        "stats",
        "stat",
        "detail",
        "details",
        "freebusy",
        "free-busy",
        "members",
        "tree",
        "children",
        "history",
        "diff",
        "preview",
        "ask",
        "download-url",
        "whoami",
    }
)

_WRITE_HINTS: tuple[str, ...] = (
    "create",
    "add",
    "update",
    "edit",
    "patch",
    "put",
    "post",
    "delete",
    "remove",
    "del",
    "send",
    "reply",
    "forward",
    "recall",
    "upload",
    "import",
    "move",
    "copy",
    "set",
    "approve",
    "reject",
    "cancel",
    "revoke",
    "complete",
    "finish",
    "terminate",
    "kick",
    "mute",
    "unmute",
    "pin",
    "unpin",
    "book",
    "reserve",
    "sign",
    "submit",
    "publish",
    "archive",
    "dismiss",
    "transfer",
    "assign",
    "start",
    "stop",
    "close",
    "reopen",
    "write",
    "append",
    "insert",
    "clear",
    "reset",
    "switch",
    "use",
    "sync",
    "trigger",
    "execute",
    "run",
    "grant",
    "unbind",
    "bind",
    "leave",
    "join",
)

# 按用户严格隔离的并发锁与登录挂起会话（严禁使用全局共享 __latest__）
_USER_LOCKS: dict[str, asyncio.Lock] = {}
_USER_LOCKS_GUARD = threading.Lock()
_PENDING_LOGIN_SESSIONS: dict[str, dict[str, Any]] = {}  # key = f"{user_id}:{session_id}"
_USER_ACTIVE_SESSION: dict[str, str] = {}  # key = user_id -> session_id
_LOGIN_SESSIONS_LOCK = threading.Lock()

# 短时效二维码内存表：{qr_id: (png_bytes, expires_at, user_id)}
_QR_STORE: dict[str, tuple[bytes, float, str]] = {}
_QR_STORE_LOCK = threading.Lock()

# dws schema 契约只读缓存：{cli_path: (is_readonly, cached_at)}
_SCHEMA_RO_CACHE: dict[str, tuple[bool, float]] = {}
_SCHEMA_CACHE_TTL = 1800.0

_URL_EXTRACT_RE = re.compile(r"https://[^\s\"'<>)\]]+")
_USER_CODE_RE = re.compile(r"(?:授权码|code)\s*[:：]\s*([A-Z0-9]{3,8}-[A-Z0-9]{3,8}|[A-Z0-9]{6,16})", re.IGNORECASE)
_URL_USER_CODE_RE = re.compile(r"[?&]user_code=([A-Z0-9-]+)", re.IGNORECASE)
_EXPIRES_SEC_RE = re.compile(r"(\d{2,5})\s*(?:秒|seconds?)", re.IGNORECASE)
_QR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def normalize_user_uuid(user_id: str | UUID | None) -> str:
    """将用户标识规范化为合法 UUID 字符串；非法或为空时直接抛出 ValueError 阻断越权/路径穿越。"""
    raw = str(user_id or "").strip()
    if not raw:
        raise ValueError("缺少已登录用户标识（user_id），拒绝访问钉钉个人隔离沙箱")
    try:
        return str(UUID(raw))
    except ValueError as exc:
        raise ValueError("非法的用户标识格式，拒绝访问钉钉个人隔离沙箱") from exc


def _get_user_lock(user_id: str) -> asyncio.Lock:
    uid = normalize_user_uuid(user_id)
    with _USER_LOCKS_GUARD:
        lock = _USER_LOCKS.get(uid)
        if lock is None:
            lock = asyncio.Lock()
            _USER_LOCKS[uid] = lock
        return lock


def get_cli_vault_root() -> Path:
    """返回外部 CLI 个人沙箱物理根目录（优先 CLI_VAULT_DIR，其次 <UPLOAD_DIR>/cli_vault）。"""
    settings = get_settings()
    configured = (settings.cli_vault_dir or "").strip()
    if configured:
        root = Path(configured)
    else:
        up = (settings.upload_dir or "uploads").strip() or "uploads"
        p = Path(up)
        if not p.is_absolute():
            p = Path(__file__).resolve().parents[2] / p
        root = p / "cli_vault"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_user_dingtalk_sandbox_dir(user_id: str | UUID) -> Path:
    """返回指定用户独占的钉钉 CLI 物理隔离目录，确保绝对不会越出 cli_vault/dingtalk 根目录。"""
    uid = normalize_user_uuid(user_id)
    base = (get_cli_vault_root() / _PROVIDER).resolve()
    base.mkdir(parents=True, exist_ok=True)
    user_dir = (base / uid).resolve()
    if base not in user_dir.parents:
        raise ValueError("沙箱路径校验失败")
    for sub in ("config", "keychain", "home"):
        sub_dir = user_dir / sub
        sub_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(user_dir, 0o700)
                os.chmod(sub_dir, 0o700)
            except OSError:
                pass
    return user_dir


def build_dingtalk_subprocess_env(user_id: str | UUID) -> dict[str, str]:
    """
    构建指定用户独占的 dws 子进程环境变量：
    - 强制隔离 DWS_CONFIG_DIR、DWS_KEYCHAIN_DIR、HOME、USERPROFILE、XDG_*；
    - 强制开启 DWS_DISABLE_KEYCHAIN=1，禁止读写宿主机共享系统钥匙串/Windows 凭据管理器；
    - 剥离宿主机可能残留的 DWS_CLIENT_ID / DWS_CLIENT_SECRET / DWS_TOKEN / DWS_PROFILE。
    """
    user_dir = get_user_dingtalk_sandbox_dir(user_id)
    env = dict(os.environ)
    for k in (
        "DWS_CLIENT_ID",
        "DWS_CLIENT_SECRET",
        "DWS_TOKEN",
        "DWS_PROFILE",
        "DWS_MOCK",
    ):
        env.pop(k, None)

    cfg_dir = str(user_dir / "config")
    kc_dir = str(user_dir / "keychain")
    home_dir = str(user_dir / "home")

    env["DWS_CONFIG_DIR"] = cfg_dir
    env["DWS_KEYCHAIN_DIR"] = kc_dir
    env["DWS_DISABLE_KEYCHAIN"] = "1"
    env["DWS_LANG"] = "zh"
    env["DWS_AGENT_PRODUCT"] = "omniwork"
    env["DWS_AGENT_HOST"] = "desktop" if sys.platform == "win32" else "cloud"
    env["HOME"] = home_dir
    env["USERPROFILE"] = home_dir
    env["XDG_CONFIG_HOME"] = cfg_dir
    env["XDG_DATA_HOME"] = kc_dir
    env["NO_COLOR"] = "1"
    env["FORCE_COLOR"] = "0"
    return env


def _aad_for_user(user_id: str, provider: str = _PROVIDER) -> bytes:
    uid = normalize_user_uuid(user_id)
    return f"cli_vault:{provider}:{uid}".encode("utf-8")


def encrypt_user_cli_bundle(
    user_id: str | UUID,
    raw_bytes: bytes,
    *,
    provider: str = _PROVIDER,
    key: bytes | None = None,
) -> tuple[bytes, bytes, str]:
    """使用 AES-256-GCM + 用户绑定 AAD 加密沙箱凭据包，返回 (nonce, ciphertext, sha256_hex)。"""
    uid = normalize_user_uuid(user_id)
    aes_key = key if key is not None else get_settings().aes_key_bytes
    nonce = os.urandom(12)
    aad = _aad_for_user(uid, provider)
    ciphertext = AESGCM(aes_key).encrypt(nonce, raw_bytes, aad)
    digest = hashlib.sha256(raw_bytes).hexdigest()
    return nonce, ciphertext, digest


def decrypt_user_cli_bundle(
    user_id: str | UUID,
    nonce: bytes,
    ciphertext: bytes,
    *,
    provider: str = _PROVIDER,
    key: bytes | None = None,
) -> bytes:
    """按用户绑定 AAD 解密沙箱凭据包；若跨用户误用密文将抛出 InvalidTag。"""
    uid = normalize_user_uuid(user_id)
    aes_key = key if key is not None else get_settings().aes_key_bytes
    aad = _aad_for_user(uid, provider)
    return AESGCM(aes_key).decrypt(bytes(nonce), bytes(ciphertext), aad)


def _pack_user_sandbox_sync(user_dir: Path) -> bytes:
    """将用户沙箱内的 config/ 与 keychain/ 普通文件打包为确定性顺序的 tar.gz 字节流。"""
    buf = io.BytesIO()
    total_written = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for area in ("config", "keychain"):
            area_dir = user_dir / area
            if not area_dir.exists():
                continue
            for fpath in sorted(area_dir.rglob("*")):
                if not fpath.is_file() or fpath.is_symlink():
                    continue
                rel_in_area = fpath.relative_to(area_dir)
                if rel_in_area.parts and rel_in_area.parts[0] == area:
                    continue
                if fpath.name.endswith(".lock") or fpath.name.endswith(".tmp"):
                    continue
                size = fpath.stat().st_size
                if size > _MAX_SINGLE_FILE_BYTES or total_written + size > _MAX_BUNDLE_BYTES:
                    continue
                rel = fpath.relative_to(user_dir).as_posix()
                info = tarfile.TarInfo(name=rel)
                info.size = size
                info.mtime = 0
                info.mode = 0o600
                data = fpath.read_bytes()
                tf.addfile(info, io.BytesIO(data))
                total_written += size
    return buf.getvalue() if total_written > 0 else b""


def _unpack_user_sandbox_sync(user_dir: Path, raw_tar_gz: bytes) -> None:
    """安全解压用户凭据包到 config/ 与 keychain/（严格拦截路径穿越、符号链接与 Windows 目录锁嵌套）。"""
    if not raw_tar_gz:
        return
    base_resolved = user_dir.resolve()
    staging = user_dir / f".restore_{secrets.token_hex(6)}"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(raw_tar_gz), mode="r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile() or member.issym() or member.islnk():
                    continue
                if member.size > _MAX_SINGLE_FILE_BYTES:
                    continue
                norm_name = member.name.replace("\\", "/").lstrip("/")
                parts = Path(norm_name).parts
                if ".." in parts:
                    raise ValueError(f"凭据包存在非法路径穿越条目: {member.name}")
                if not (norm_name.startswith("config/") or norm_name.startswith("keychain/")):
                    continue
                if len(parts) >= 2 and parts[0] == parts[1]:
                    continue
                target = (staging / norm_name).resolve()
                if staging.resolve() not in target.parents:
                    raise ValueError(f"凭据包条目越出隔离目录: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is not None:
                    target.write_bytes(extracted.read())
                    if sys.platform != "win32":
                        try:
                            os.chmod(target, 0o600)
                        except OSError:
                            pass

        for area in ("config", "keychain"):
            dst = base_resolved / area
            src = staging / area
            dst.mkdir(parents=True, exist_ok=True)
            nested_dup = dst / area
            if nested_dup.is_dir():
                shutil.rmtree(nested_dup, ignore_errors=True)
            src_rels: set[str] = set()
            if src.exists():
                for sf in sorted(src.rglob("*")):
                    if not sf.is_file() or sf.is_symlink():
                        continue
                    rel = sf.relative_to(src)
                    src_rels.add(rel.as_posix())
                    target_file = dst / rel
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.copy2(sf, target_file)
                        if sys.platform != "win32":
                            try:
                                os.chmod(target_file, 0o600)
                            except OSError:
                                pass
                    except PermissionError:
                        pass
            for existing in sorted(dst.rglob("*")):
                if not existing.is_file() or existing.is_symlink():
                    continue
                if existing.name.endswith(".lock") or existing.name.endswith(".tmp"):
                    continue
                if existing.relative_to(dst).as_posix() not in src_rels:
                    try:
                        existing.unlink()
                    except OSError:
                        pass
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _extract_identity_from_status(status_json: Any) -> dict[str, Any]:
    """兼容解析 dws auth status --format json 的常见字段，提取可读账号与组织摘要。"""
    if not isinstance(status_json, dict):
        return {
            "authenticated": False,
            "accountLabel": "",
            "orgName": "",
            "corpId": "",
            "externalUserId": "",
        }

    authed = bool(
        status_json.get("authenticated")
        or status_json.get("loggedIn")
        or status_json.get("logged_in")
    )
    profile = status_json.get("profile") if isinstance(status_json.get("profile"), dict) else {}
    user_obj = status_json.get("user") if isinstance(status_json.get("user"), dict) else {}
    current = (
        status_json.get("currentProfile")
        if isinstance(status_json.get("currentProfile"), dict)
        else (status_json.get("current_profile") if isinstance(status_json.get("current_profile"), dict) else {})
    )

    def _pick(*keys: str) -> str:
        for container in (status_json, current, profile, user_obj):
            if not isinstance(container, dict):
                continue
            for k in keys:
                val = container.get(k)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return ""

    user_name = _pick("userName", "user_name", "name", "nick", "nickname", "displayName")
    org_name = _pick("corpName", "corp_name", "orgName", "org_name", "organization")
    corp_id = _pick("corpId", "corp_id")
    ext_uid = _pick("userId", "user_id", "unionId", "union_id", "openId", "open_id")

    if not user_name and isinstance(status_json.get("profiles"), list) and status_json["profiles"]:
        first_p = status_json["profiles"][0]
        if isinstance(first_p, dict):
            user_name = str(first_p.get("userName") or first_p.get("user_name") or first_p.get("name") or "").strip()
            org_name = org_name or str(first_p.get("corpName") or first_p.get("corp_name") or "").strip()
            corp_id = corp_id or str(first_p.get("corpId") or first_p.get("corp_id") or "").strip()
            ext_uid = ext_uid or str(first_p.get("userId") or first_p.get("user_id") or "").strip()
            if not authed and (corp_id or ext_uid):
                authed = bool(first_p.get("authenticated", True))

    label_parts = [p for p in (user_name, org_name) if p]
    account_label = " · ".join(label_parts) if label_parts else (ext_uid or corp_id)

    return {
        "authenticated": authed,
        "accountLabel": account_label[:160],
        "orgName": org_name[:160],
        "corpId": corp_id[:128],
        "externalUserId": ext_uid[:128],
    }


async def hydrate_user_dingtalk_sandbox(user_id: str | UUID) -> dict[str, Any] | None:
    """
    若数据库中存在该用户的加密钉钉凭据包且本地沙箱缺失或版本过期，自动按用户 AAD 解密还原至该用户专属目录。
    返回数据库绑定元信息（不含密文）；若无记录或数据库不可达返回 None。
    """
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_dingtalk_sandbox_dir(uid)
    marker_file = user_dir / ".bundle_sha256"

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT status, account_label, org_name, corp_id, external_user_id,
                       bundle_nonce, bundle_cipher, bundle_sha256, last_verified_at, updated_at
                FROM user_cli_bindings
                WHERE user_id = $1::uuid AND provider = $2
                """,
                uid,
                _PROVIDER,
            )
    except Exception as exc:
        logger.debug("hydrate_user_dingtalk_sandbox skipped (DB unavailable): %s", exc)
        return None

    if row is None:
        return None

    db_sha = str(row["bundle_sha256"] or "")
    local_sha = marker_file.read_text(encoding="utf-8").strip() if marker_file.exists() else ""
    if row["bundle_nonce"] and row["bundle_cipher"] and db_sha and db_sha != local_sha:
        try:
            raw_tar = decrypt_user_cli_bundle(uid, bytes(row["bundle_nonce"]), bytes(row["bundle_cipher"]))
            await asyncio.to_thread(_unpack_user_sandbox_sync, user_dir, raw_tar)
            marker_file.write_text(db_sha, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to hydrate DingTalk sandbox for user %s: %s", uid[:8], exc)

    return {
        "status": str(row["status"] or "disconnected"),
        "accountLabel": str(row["account_label"] or ""),
        "orgName": str(row["org_name"] or ""),
        "corpId": str(row["corp_id"] or ""),
        "externalUserId": str(row["external_user_id"] or ""),
        "lastVerifiedAt": row["last_verified_at"].isoformat() if row["last_verified_at"] else None,
        "updatedAt": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


async def persist_user_dingtalk_sandbox(
    user_id: str | UUID,
    *,
    status_json: Any = None,
    force_status: str | None = None,
) -> dict[str, Any]:
    """将用户隔离沙箱内的 config + keychain 加密压缩后幂等写入 PostgreSQL user_cli_bindings。"""
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_dingtalk_sandbox_dir(uid)
    marker_file = user_dir / ".bundle_sha256"

    raw_tar = await asyncio.to_thread(_pack_user_sandbox_sync, user_dir)
    identity = _extract_identity_from_status(status_json) if status_json is not None else None
    status_val = force_status or (
        "connected" if (identity and identity["authenticated"]) else ("disconnected" if not raw_tar else "pending")
    )

    nonce: bytes | None = None
    cipher: bytes | None = None
    digest = ""
    if raw_tar:
        nonce, cipher, digest = encrypt_user_cli_bundle(uid, raw_tar)
        marker_file.write_text(digest, encoding="utf-8")

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO user_cli_bindings (
                    user_id, provider, status, account_label, org_name, corp_id, external_user_id,
                    bundle_nonce, bundle_cipher, bundle_sha256, last_verified_at
                )
                VALUES (
                    $1::uuid, $2::varchar, $3::varchar, $4, $5, $6, $7,
                    $8, $9, $10, CASE WHEN $3::varchar = 'connected' THEN NOW() ELSE NULL END
                )
                ON CONFLICT (user_id, provider) DO UPDATE SET
                    status = EXCLUDED.status,
                    account_label = CASE WHEN EXCLUDED.account_label <> '' THEN EXCLUDED.account_label ELSE user_cli_bindings.account_label END,
                    org_name = CASE WHEN EXCLUDED.org_name <> '' THEN EXCLUDED.org_name ELSE user_cli_bindings.org_name END,
                    corp_id = CASE WHEN EXCLUDED.corp_id <> '' THEN EXCLUDED.corp_id ELSE user_cli_bindings.corp_id END,
                    external_user_id = CASE WHEN EXCLUDED.external_user_id <> '' THEN EXCLUDED.external_user_id ELSE user_cli_bindings.external_user_id END,
                    bundle_nonce = COALESCE(EXCLUDED.bundle_nonce, user_cli_bindings.bundle_nonce),
                    bundle_cipher = COALESCE(EXCLUDED.bundle_cipher, user_cli_bindings.bundle_cipher),
                    bundle_sha256 = CASE WHEN EXCLUDED.bundle_sha256 <> '' THEN EXCLUDED.bundle_sha256 ELSE user_cli_bindings.bundle_sha256 END,
                    last_verified_at = CASE WHEN EXCLUDED.status = 'connected' THEN NOW() ELSE user_cli_bindings.last_verified_at END,
                    updated_at = NOW()
                """,
                uid,
                _PROVIDER,
                status_val,
                (identity or {}).get("accountLabel", ""),
                (identity or {}).get("orgName", ""),
                (identity or {}).get("corpId", ""),
                (identity or {}).get("externalUserId", ""),
                nonce,
                cipher,
                digest,
            )
    except Exception as exc:
        logger.warning("persist_user_dingtalk_sandbox skipped (DB error): %s", exc)

    return {
        "status": status_val,
        "bundleSha256": digest,
        **(identity or {}),
    }


def resolve_dingtalk_cli_command() -> list[str] | None:
    """跨平台解析本机 dws 可执行文件路径（绝不依赖 shell）。"""
    settings = get_settings()
    configured = (settings.dingtalk_cli_bin or "").strip()
    if configured:
        p = Path(configured)
        if p.exists():
            return [str(p)]

    for candidate in ("dws", "dws.exe"):
        found = shutil.which(candidate)
        if found:
            return [found]

    home = Path.home()
    fallback_paths = [
        home / ".local" / "bin" / ("dws.exe" if sys.platform == "win32" else "dws"),
        Path("/usr/local/bin/dws"),
        Path("/usr/bin/dws"),
    ]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        localappdata = os.environ.get("LOCALAPPDATA")
        if appdata:
            fallback_paths.append(Path(appdata) / "npm" / "dws.cmd")
        if localappdata:
            fallback_paths.append(Path(localappdata) / "Programs" / "dws" / "dws.exe")

    for fp in fallback_paths:
        if fp.exists():
            return [str(fp)]
    return None


def normalize_dingtalk_argv(args: list[str] | None = None, command: str | None = None) -> list[str]:
    """将结构化 args 数组或命令行字符串规范化为纯净参数列表（自动剔除前缀 dws）。"""
    tokens: list[str] = []
    if args:
        tokens = [str(a).strip() for a in args if str(a).strip() != ""]
    elif command and command.strip():
        tokens = shlex.split(command.strip(), posix=True)

    if tokens and tokens[0].lower() in ("dws", "dws.exe", "dws.cmd", "dingtalk", "dingtalk-cli"):
        tokens = tokens[1:]
    return tokens


def validate_dingtalk_cli_args(
    argv: list[str],
    *,
    allow_yes: bool = False,
) -> tuple[bool, str | None]:
    """严格校验 dws 参数安全性，拦截凭据篡改、代理劫持、未审批自动确认及非法控制字符。"""
    if not argv:
        return False, "缺少钉钉命令参数，例如 ['auth', 'status'] 或 ['calendar', 'event', 'list']。"
    if len(argv) > 64:
        return False, "命令参数数量超过安全上限（64）。"

    for tok in argv:
        if "\x00" in tok or "\r" in tok or "\n" in tok:
            return False, "命令参数包含非法控制字符。"
        low = tok.lower()
        flag_name = low.split("=", 1)[0]
        if flag_name in _BLOCKED_FLAGS:
            return False, f"安全策略禁止在智能体命令中传入敏感参数 `{flag_name}`。"
        if not allow_yes and flag_name in _YES_FLAGS:
            return False, "安全策略禁止绕过审批确认直接传入 `-y/--yes`，写操作将自动弹出人工确认卡片。"

    first = argv[0].lower()
    if first in _BLOCKED_TOP_COMMANDS:
        return False, f"安全策略禁止通过智能体执行 `dws {first}` 管理或凭据类命令。"

    if first == "auth":
        if len(argv) == 1:
            return False, "请明确指定 auth 子命令，仅允许 `auth status` 或 `auth --help`。"
        sub = argv[1].lower()
        if sub in _BLOCKED_AUTH_SUBCOMMANDS or sub not in ("status", "--help", "-h"):
            return False, f"安全策略仅允许通过受控扫码流程登录/退出，普通命令仅支持 `auth status`，禁止 `auth {sub}`。"

    return True, None


def _extract_positional_cli_path(argv: list[str]) -> list[str]:
    """提取命令前段的位置路径词（忽略全局 flags 及其取值），用于读写分类与 dws schema 查询。"""
    boolean_flags = {
        "-h",
        "--help",
        "-v",
        "--verbose",
        "--version",
        "--debug",
        "--dry-run",
        "--quiet",
        "--readonly",
        "--compact",
        "--intl",
        "--international",
        "--force",
        "--no-browser",
        "--device",
        "-y",
        "--yes",
        "--mock",
    }
    pos: list[str] = []
    skip_next = False
    for tok in argv:
        if skip_next:
            skip_next = False
            continue
        low = tok.lower()
        if low.startswith("-"):
            # 一旦已收集至少 2 段子命令后遇到任意业务 flag（如 --query 报销），后续均属于参数而非子命令路径
            if len(pos) >= 2:
                break
            if "=" not in low and low not in boolean_flags:
                skip_next = True
            continue
        pos.append(low)
        if len(pos) >= 4:
            break
    return pos


def is_dingtalk_cli_readonly(argv: list[str]) -> bool:
    """
    纯静态保守判定 dws 命令是否只读（同步、零 I/O）：
    - 凡包含任何写/删除/外发/修改语义词或非 GET HTTP Method 一律返回 False；
    - 仅当明确命中只读帮助/查询/状态检查或明确只读叶子动词时返回 True。
    """
    if not argv:
        return False

    lower_tokens = [t.lower() for t in argv]
    if any(t in ("--help", "-h", "--version") for t in lower_tokens):
        return True
    if has_standalone_dry_run_flag(argv):
        return True

    first = lower_tokens[0]
    if first in _READONLY_TOP_COMMANDS:
        return True
    if first == "auth" and len(lower_tokens) >= 2 and lower_tokens[1] == "status":
        return True
    if first == "profile" and len(lower_tokens) >= 2 and lower_tokens[1] == "list":
        return True

    # raw OpenAPI 调用：仅显式 GET/HEAD/OPTIONS 允许按只读处理，默认按写操作拦截
    if first == "api":
        method = "get"
        for idx, tok in enumerate(lower_tokens):
            if tok in ("-x", "--method") and idx + 1 < len(lower_tokens):
                method = lower_tokens[idx + 1]
            elif tok.startswith("--method="):
                method = tok.split("=", 1)[1]
        return method in ("get", "head", "options")

    positional = _extract_positional_cli_path(argv)
    if len(positional) < 2:
        return False

    # 任何位置段出现明显写语义立即判写
    for seg in positional[1:]:
        parts = seg.split("-")
        if any(seg == h or h in parts for h in _WRITE_HINTS):
            return False

    leaf = positional[-1]
    if leaf in _READONLY_LEAF_VERBS:
        return True
    if any(leaf.endswith(suf) for suf in ("-list", "-get", "-search", "-read", "-info", "-readonly", "-status", "-stats")):
        return True
    return False


async def is_dingtalk_cli_readonly_verified(argv: list[str], user_id: str | UUID) -> bool:
    """
    双保险只读判定：
    1. 先走快速静态检查，明显写命令或敏感操作直接返回 False；
    2. 对业务子命令额外查询 `dws schema --cli-path "<path>" --compact -f json`（带 30 分钟缓存）：
       - 若官方 schema 明确标注 effect == "read" 且 confirmation != "user_required" -> True；
       - 若官方 schema 标注 effect in ("write", "destructive") 或 confirmation == "user_required" -> False；
       - 若 schema 未命中（如自定义/旧版），保守回退到静态判定结果。
    """
    if not argv:
        return False
    lower_tokens = [t.lower() for t in argv]
    if any(t in ("--help", "-h", "--version") for t in lower_tokens):
        return True
    if has_standalone_dry_run_flag(argv):
        return True
    if lower_tokens[0] in _READONLY_TOP_COMMANDS or (lower_tokens[0] == "auth" and len(lower_tokens) >= 2 and lower_tokens[1] == "status"):
        return True
    if lower_tokens[0] == "profile":
        return len(lower_tokens) >= 2 and lower_tokens[1] == "list"

    static_ro = is_dingtalk_cli_readonly(argv)
    positional = _extract_positional_cli_path(argv)
    if len(positional) < 2 or positional[0] == "api":
        return static_ro

    # 若静态检查已命中明确写动词，直接判写，不放行
    if not static_ro:
        for seg in positional[1:]:
            parts = seg.split("-")
            if any(seg == h or h in parts for h in _WRITE_HINTS):
                return False

    cli_path = " ".join(positional[:3])
    now = time.time()
    cached = _SCHEMA_RO_CACHE.get(cli_path)
    if cached is not None and (now - cached[1]) < _SCHEMA_CACHE_TTL:
        return cached[0]

    exec_prefix = resolve_dingtalk_cli_command()
    if not exec_prefix:
        return static_ro

    env = build_dingtalk_subprocess_env(user_id)

    def _query_schema() -> bool | None:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": env,
            "timeout": 8,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        for candidate_path in (cli_path, " ".join(positional[:2])):
            if not candidate_path:
                continue
            proc = subprocess.run(
                [*exec_prefix, "schema", "--cli-path", candidate_path, "--compact", "-f", "json"],
                **kwargs,
            )
            if proc.returncode != 0:
                continue
            out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and data.get("effect"):
                effect = str(data.get("effect") or "").lower()
                confirm = str(data.get("confirmation") or "").lower()
                return effect == "read" and confirm != "user_required"
        return None

    try:
        schema_ro = await asyncio.to_thread(_query_schema)
    except Exception:
        schema_ro = None

    final_ro = schema_ro if schema_ro is not None else static_ro
    _SCHEMA_RO_CACHE[cli_path] = (final_ro, now)
    return final_ro


def _parse_cli_output(stdout_text: str) -> tuple[Any, str]:
    cleaned = stdout_text.strip()
    if not cleaned:
        return None, ""
    if cleaned[0] in ("{", "["):
        try:
            return json.loads(cleaned), cleaned[:_MAX_OUTPUT_CHARS]
        except json.JSONDecodeError:
            pass
    return None, cleaned[:_MAX_OUTPUT_CHARS]


def _ensure_json_format_flag(argv: list[str]) -> list[str]:
    """对非 help/version 命令自动附带 -f json，确保 AI Agent 收到稳定结构化数据。"""
    low = [t.lower() for t in argv]
    if any(t in ("--help", "-h", "--version", "-f", "--format") or t.startswith("--format=") for t in low):
        return list(argv)
    if low and low[0] in ("help", "version"):
        return list(argv)
    return [*argv, "-f", "json"]


async def run_dingtalk_cli_subprocess(
    user_id: str | UUID,
    argv: list[str],
    *,
    timeout_seconds: float | None = None,
    allow_yes: bool = False,
    auto_inject_yes: bool = False,
) -> dict[str, Any]:
    """
    在指定用户独占隔离沙箱内安全执行 dws 子进程（shell=False）：
    1. 获取按 user_id 隔离的异步锁，防止同用户并发刷新 token 竞争（不同用户完全并行）；
    2. 必要时从 PostgreSQL 解密还原该用户凭据沙箱；
    3. 执行 dws 并捕获结构化 JSON 输出；
    4. 若凭据目录发生变化（如 token 自动刷新），立即加密回写 PostgreSQL。
    """
    try:
        uid = normalize_user_uuid(user_id)
    except ValueError as exc:
        return {"ok": False, "exitCode": -1, "argv": argv, "error": str(exc)}

    ok_args, err_msg = validate_dingtalk_cli_args(argv, allow_yes=allow_yes)
    if not ok_args:
        return {"ok": False, "exitCode": -1, "argv": argv, "error": err_msg}

    exec_prefix = resolve_dingtalk_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "exitCode": -1,
            "argv": argv,
            "error": "当前服务环境尚未安装钉钉工作台工具（dws），请联系管理员安装或在部署镜像中启用钉钉 CLI。",
        }

    settings = get_settings()
    timeout = float(timeout_seconds if timeout_seconds is not None else settings.dingtalk_cli_timeout_seconds)
    timeout = max(5.0, min(timeout, 60.0))

    final_argv = _ensure_json_format_flag(argv)
    if auto_inject_yes and allow_yes and not any(t in _YES_FLAGS for t in final_argv):
        final_argv.append("-y")

    lock = _get_user_lock(uid)
    async with lock:
        await hydrate_user_dingtalk_sandbox(uid)
        user_dir = get_user_dingtalk_sandbox_dir(uid)
        env = build_dingtalk_subprocess_env(uid)
        before_marker = (user_dir / ".bundle_sha256").read_text(encoding="utf-8").strip() if (user_dir / ".bundle_sha256").exists() else ""

        def _exec_sync() -> subprocess.CompletedProcess[bytes]:
            kwargs: dict[str, Any] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "stdin": subprocess.DEVNULL,
                "env": env,
                "timeout": timeout,
                "check": False,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            return subprocess.run([*exec_prefix, *final_argv], **kwargs)

        t0 = time.perf_counter()
        try:
            completed = await asyncio.to_thread(_exec_sync)
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "exitCode": -1,
                "argv": argv,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
                "error": f"钉钉命令执行超时（>{timeout:.0f}s），请缩小查询范围或稍后重试。",
            }
        except Exception as exc:
            return {
                "ok": False,
                "exitCode": -1,
                "argv": argv,
                "error": f"启动钉钉命令失败: {type(exc).__name__}: {exc}",
            }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        stdout_text = (completed.stdout or b"").decode("utf-8", errors="replace")
        stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        parsed_json, raw_out = _parse_cli_output(stdout_text)
        exit_code = int(completed.returncode)

        # 若本次执行刷新了该用户沙箱凭据，增量同步加密包至数据库
        try:
            after_tar = await asyncio.to_thread(_pack_user_sandbox_sync, user_dir)
            after_sha = hashlib.sha256(after_tar).hexdigest() if after_tar else ""
            if after_sha and after_sha != before_marker:
                status_hint = parsed_json if (len(argv) >= 2 and argv[0].lower() == "auth" and argv[1].lower() == "status") else None
                await persist_user_dingtalk_sandbox(uid, status_json=status_hint)
        except Exception as exc:
            logger.debug("Post-exec DingTalk sandbox sync skipped: %s", exc)

    not_authed = False
    combined_lower = (stdout_text + "\n" + stderr_text).lower()
    if exit_code != 0 and any(
        k in combined_lower
        for k in ("未登录", "not authenticated", "unauthenticated", "please login", "dws auth login", "token expired", "invalid_grant")
    ):
        not_authed = True
    elif isinstance(parsed_json, dict) and parsed_json.get("authenticated") is False:
        not_authed = True

    result: dict[str, Any] = {
        "ok": exit_code == 0,
        "exitCode": exit_code,
        "argv": argv,
        "readonly": is_dingtalk_cli_readonly(argv),
        "latencyMs": latency_ms,
        "needsLogin": not_authed,
    }
    if parsed_json is not None:
        result["json"] = parsed_json
    if raw_out:
        result["stdout"] = raw_out
    if stderr_text:
        result["stderr"] = stderr_text[:2000]
    if exit_code != 0:
        err_obj = parsed_json.get("error") if isinstance(parsed_json, dict) else None
        err_msg_str = (
            err_obj.get("message") if isinstance(err_obj, dict) else (str(err_obj) if err_obj else None)
        )
        result["error"] = (
            err_msg_str
            or (parsed_json.get("message") if isinstance(parsed_json, dict) and parsed_json.get("message") else None)
            or stderr_text[:400]
            or raw_out[:400]
            or f"钉钉命令退出码 {exit_code}"
        )
    return result


# =============================================================================
# 纯 Python 离线二维码 PNG 生成与按用户清理
# =============================================================================


def _purge_expired_qr_codes() -> None:
    now = time.time()
    with _QR_STORE_LOCK:
        expired = [k for k, (_b, exp, _uid) in _QR_STORE.items() if exp <= now]
        for k in expired:
            _QR_STORE.pop(k, None)


def purge_user_dingtalk_qr_codes(user_id: str | UUID) -> None:
    """立即销毁指定用户名下的全部短时效扫码二维码（登录完成或解绑时调用）。"""
    uid = normalize_user_uuid(user_id)
    with _QR_STORE_LOCK:
        targets = [k for k, (_b, _exp, owner) in _QR_STORE.items() if owner == uid]
        for k in targets:
            _QR_STORE.pop(k, None)


def generate_dingtalk_qr_png(user_id: str | UUID, url: str) -> dict[str, str]:
    """使用 segno 离线将钉钉授权 URL 渲染为高对比度 PNG 字节并存入短时效内存表。"""
    uid = normalize_user_uuid(user_id)
    _purge_expired_qr_codes()
    qr = segno.make(url.strip(), error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=6, border=3, dark="#111827", light="#ffffff")
    png_bytes = buf.getvalue()
    qr_id = secrets.token_urlsafe(24)
    with _QR_STORE_LOCK:
        _QR_STORE[qr_id] = (png_bytes, time.time() + _QR_TTL_SECONDS, uid)
    qr_url = f"/api/v1/agent/dingtalk-qr/{qr_id}.png"
    return {
        "qrId": qr_id,
        "qrImageUrl": qr_url,
        "markdownQr": f"![钉钉扫码授权二维码]({qr_url})",
    }


def get_dingtalk_qr_png_bytes(qr_id: str) -> bytes | None:
    """按 192-bit 随机 ID 读取短时效钉钉授权二维码 PNG 字节（过期或非法 ID 返回 None）。"""
    cleaned = (qr_id or "").strip()
    if not _QR_ID_RE.match(cleaned):
        return None
    _purge_expired_qr_codes()
    with _QR_STORE_LOCK:
        entry = _QR_STORE.get(cleaned)
        if entry is None:
            return None
        png_bytes, exp, _uid = entry
        if exp <= time.time():
            _QR_STORE.pop(cleaned, None)
            return None
        return png_bytes


# =============================================================================
# 非阻塞按用户隔离的 OAuth Device Flow 扫码授权、状态查询与安全退出
# =============================================================================


def _terminate_existing_user_login(user_id: str) -> None:
    """终止同一用户此前未完成的后台扫码进程，避免僵尸进程与重复轮询。"""
    with _LOGIN_SESSIONS_LOCK:
        old_sid = _USER_ACTIVE_SESSION.pop(user_id, None)
        old_state = _PENDING_LOGIN_SESSIONS.get(f"{user_id}:{old_sid}") if old_sid else None
    if old_state is not None:
        proc = old_state.get("_proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if old_state.get("status") == "awaiting_scan":
            old_state["status"] = "cancelled"


def _parse_device_flow_lines(lines: list[str]) -> tuple[str | None, str | None, int]:
    """从 dws auth login --device 输出中精准提取预填授权码的完整链接、8 位授权码与过期秒数。"""
    joined = "\n".join(lines)
    urls = [u.rstrip(".,;)") for u in _URL_EXTRACT_RE.findall(joined)]
    best_url: str | None = None
    for u in urls:
        if "user_code=" in u:
            best_url = u
            break
    if best_url is None and urls:
        best_url = urls[0]

    user_code: str | None = None
    if best_url:
        m_u = _URL_USER_CODE_RE.search(best_url)
        if m_u:
            user_code = m_u.group(1).strip()
    if not user_code:
        m_c = _USER_CODE_RE.search(joined)
        if m_c:
            user_code = m_c.group(1).strip()

    expires_in = 900
    m_exp = _EXPIRES_SEC_RE.search(joined)
    if m_exp:
        try:
            expires_in = max(60, min(int(m_exp.group(1)), 3600))
        except ValueError:
            pass
    return best_url, user_code, expires_in


def _snapshot_public_login_session(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not state:
        return None
    return {
        "sessionId": state.get("sessionId"),
        "status": state.get("status"),
        "verificationUrl": state.get("verificationUrl"),
        "userCode": state.get("userCode"),
        "expiresIn": state.get("expiresIn"),
        "qrImageUrl": state.get("qrImageUrl"),
        "markdownQr": state.get("markdownQr"),
        "startedAt": state.get("startedAt"),
        "exitCode": state.get("exitCode"),
        "error": state.get("error"),
    }


async def start_dingtalk_user_login(
    user_id: str | UUID,
    *,
    intl: bool = False,
) -> dict[str, Any]:
    """
    为当前已登录用户发起非阻塞钉钉 OAuth Device Flow 扫码授权：
    - 严格运行在用户独占沙箱（DWS_CONFIG_DIR + DWS_KEYCHAIN_DIR + DWS_DISABLE_KEYCHAIN=1）；
    - 捕获预填授权码的 verificationUrl + userCode 并离线生成短时效二维码 PNG；
    - 后台线程持续轮询，用户手机钉钉确认后自动加密同步凭据至 PostgreSQL。
    """
    uid = normalize_user_uuid(user_id)
    exec_prefix = resolve_dingtalk_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "error": "当前服务环境尚未安装钉钉工作台工具（dws），无法发起扫码授权。",
        }

    loop = asyncio.get_running_loop()
    _terminate_existing_user_login(uid)
    purge_user_dingtalk_qr_codes(uid)

    env = build_dingtalk_subprocess_env(uid)
    session_id = secrets.token_hex(8)
    cmd = [*exec_prefix, "auth", "login", "--device", "--no-browser", "-f", "json"]
    if intl:
        cmd.append("--intl")

    def _launch_and_capture() -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen(cmd, **kwargs)
        collected_lines: list[str] = []
        ready_ev = threading.Event()
        state: dict[str, Any] = {
            "userId": uid,
            "sessionId": session_id,
            "status": "awaiting_scan",
            "startedAt": time.time(),
            "verificationUrl": None,
            "userCode": None,
            "expiresIn": 900,
            "qrImageUrl": None,
            "markdownQr": None,
            "exitCode": None,
            "error": None,
            "outputTail": "",
            "_proc": proc,
        }
        with _LOGIN_SESSIONS_LOCK:
            _PENDING_LOGIN_SESSIONS[f"{uid}:{session_id}"] = state
            _USER_ACTIVE_SESSION[uid] = session_id

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    collected_lines.append(line)
                    state["outputTail"] = "\n".join(collected_lines[-20:])[:1500]
                    if state["verificationUrl"] is None or state["userCode"] is None:
                        v_url, u_code, exp_s = _parse_device_flow_lines(collected_lines)
                        if v_url:
                            state["verificationUrl"] = v_url
                        if u_code:
                            state["userCode"] = u_code
                        state["expiresIn"] = exp_s
                        if state["verificationUrl"] and (state["userCode"] or "user_code=" in state["verificationUrl"]):
                            ready_ev.set()
            finally:
                try:
                    proc.wait(timeout=_LOGIN_POLL_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                state["exitCode"] = proc.returncode
                if state["status"] != "cancelled":
                    if proc.returncode == 0:
                        state["status"] = "completed"
                        purge_user_dingtalk_qr_codes(uid)
                        # 查询最新只读状态并立即加密持久化至 PostgreSQL
                        status_payload = None
                        try:
                            st_kwargs: dict[str, Any] = {
                                "stdout": subprocess.PIPE,
                                "stderr": subprocess.PIPE,
                                "stdin": subprocess.DEVNULL,
                                "env": env,
                                "timeout": 12,
                                "check": False,
                            }
                            if sys.platform == "win32":
                                st_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                            st_proc = subprocess.run(
                                [*exec_prefix, "auth", "status", "--readonly", "-f", "json"],
                                **st_kwargs,
                            )
                            st_out = (st_proc.stdout or b"").decode("utf-8", errors="replace")
                            status_payload, _ = _parse_cli_output(st_out)
                        except Exception:
                            status_payload = None
                        try:
                            fut = asyncio.run_coroutine_threadsafe(
                                persist_user_dingtalk_sandbox(uid, status_json=status_payload, force_status="connected"),
                                loop,
                            )
                            fut.result(timeout=15)
                        except Exception as exc:
                            logger.warning("Background DingTalk credential persist failed for %s: %s", uid[:8], exc)
                    else:
                        state["status"] = "failed"
                        state["error"] = state["outputTail"][-300:] or f"授权未完成（退出码 {proc.returncode}）"
                ready_ev.set()

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        ready_ev.wait(timeout=15.0)

        v_url = state.get("verificationUrl")
        if not v_url:
            _terminate_existing_user_login(uid)
            return {
                "ok": False,
                "sessionId": session_id,
                "status": state["status"],
                "error": "未能在 15 秒内获取到钉钉授权链接，请检查服务器外网连通性或稍后重试。",
                "outputTail": state["outputTail"],
            }

        qr_meta = generate_dingtalk_qr_png(uid, v_url)
        state["qrImageUrl"] = qr_meta.get("qrImageUrl")
        state["markdownQr"] = qr_meta.get("markdownQr")
        return {
            "ok": True,
            "mode": "login_start",
            "sessionId": session_id,
            "verificationUrl": v_url,
            "userCode": state.get("userCode"),
            "expiresIn": state.get("expiresIn", 900),
            **qr_meta,
            "instructions": (
                "请使用手机钉钉扫描上方二维码（或点击授权链接在浏览器中确认授权，如页面提示手动输入授权码请填写上方 8 位码）；"
                "确认后几秒内即自动生效，可回复「已扫码」查看绑定状态并继续操作。"
            ),
        }

    return await asyncio.to_thread(_launch_and_capture)


async def get_dingtalk_user_status(
    user_id: str | UUID,
    *,
    session_id: str = "",
) -> dict[str, Any]:
    """查询指定用户的钉钉独立绑定状态与挂起扫码进度（严格按 user_id 隔离）。"""
    uid = normalize_user_uuid(user_id)
    installed = resolve_dingtalk_cli_command() is not None
    db_meta = await hydrate_user_dingtalk_sandbox(uid)

    with _LOGIN_SESSIONS_LOCK:
        target_sid = (session_id or "").strip() or _USER_ACTIVE_SESSION.get(uid, "")
        pending_state = _PENDING_LOGIN_SESSIONS.get(f"{uid}:{target_sid}") if target_sid else None
        pending_public = _snapshot_public_login_session(pending_state)

    if not installed:
        return {
            "ok": True,
            "installed": False,
            "connected": False,
            "status": "cli_not_installed",
            "accountLabel": (db_meta or {}).get("accountLabel", ""),
            "orgName": (db_meta or {}).get("orgName", ""),
            "corpId": (db_meta or {}).get("corpId", ""),
            "externalUserId": (db_meta or {}).get("externalUserId", ""),
            "pendingLogin": None,
            "authStatus": None,
        }

    status_res = await run_dingtalk_cli_subprocess(
        uid,
        ["auth", "status", "--readonly", "-f", "json"],
        timeout_seconds=15,
    )
    status_json = status_res.get("json")
    identity = _extract_identity_from_status(status_json)
    connected = bool(status_res.get("ok") and identity["authenticated"])

    if connected:
        await persist_user_dingtalk_sandbox(uid, status_json=status_json, force_status="connected")
        # 登录后清除过期的 pending 卡片展示
        if pending_public and pending_public.get("status") == "awaiting_scan":
            pending_public["status"] = "completed"

    final_status = (
        "connected"
        if connected
        else ("pending" if (pending_public and pending_public.get("status") == "awaiting_scan") else "disconnected")
    )

    return {
        "ok": True,
        "installed": True,
        "connected": connected,
        "status": final_status,
        "accountLabel": identity["accountLabel"] or (db_meta or {}).get("accountLabel", ""),
        "orgName": identity["orgName"] or (db_meta or {}).get("orgName", ""),
        "corpId": identity["corpId"] or (db_meta or {}).get("corpId", ""),
        "externalUserId": identity["externalUserId"] or (db_meta or {}).get("externalUserId", ""),
        "lastVerifiedAt": (db_meta or {}).get("lastVerifiedAt"),
        "pendingLogin": pending_public if (pending_public and pending_public.get("status") == "awaiting_scan") else None,
        "authStatus": status_json if status_json is not None else status_res.get("stdout"),
    }


async def logout_dingtalk_user(user_id: str | UUID) -> dict[str, Any]:
    """彻底解绑并清空当前用户的钉钉独立沙箱与数据库加密凭据（不影响任何其他用户）。"""
    uid = normalize_user_uuid(user_id)
    _terminate_existing_user_login(uid)
    purge_user_dingtalk_qr_codes(uid)

    with _LOGIN_SESSIONS_LOCK:
        stale_keys = [k for k in _PENDING_LOGIN_SESSIONS if k.startswith(f"{uid}:")]
        for k in stale_keys:
            _PENDING_LOGIN_SESSIONS.pop(k, None)

    lock = _get_user_lock(uid)
    async with lock:
        user_dir = get_user_dingtalk_sandbox_dir(uid)
        exec_prefix = resolve_dingtalk_cli_command()
        if exec_prefix:
            env = build_dingtalk_subprocess_env(uid)

            def _best_effort_logout() -> None:
                kwargs: dict[str, Any] = {
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.PIPE,
                    "stdin": subprocess.DEVNULL,
                    "env": env,
                    "timeout": 10,
                    "check": False,
                }
                if sys.platform == "win32":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    subprocess.run([*exec_prefix, "auth", "logout", "-f", "json"], **kwargs)
                except Exception:
                    pass

            await asyncio.to_thread(_best_effort_logout)

        # 物理清空该用户的本地沙箱目录
        if user_dir.exists():
            await asyncio.to_thread(shutil.rmtree, user_dir, True)

        # 清除数据库中的该用户钉钉加密记录
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM user_cli_bindings WHERE user_id = $1::uuid AND provider = $2",
                    uid,
                    _PROVIDER,
                )
        except Exception as exc:
            logger.warning("logout_dingtalk_user DB cleanup failed for %s: %s", uid[:8], exc)

    return {
        "ok": True,
        "disconnected": True,
        "message": "已断开当前账号的钉钉连接并彻底清除个人凭据缓存。",
    }
