"""
飞书命令行工具（lark-cli）多用户强隔离受控执行器：
1. 物理沙箱隔离：按平台 users.id (UUID) 划分专属目录 `<cli_vault_dir>/lark/<user_id>/{config,data,logs,home}`，
   通过 `LARKSUITE_CLI_CONFIG_DIR` / `LARKSUITE_CLI_DATA_DIR` / `LARKSUITE_CLI_LOG_DIR` / `HOME` / `USERPROFILE`
   强绑定，并清空宿主机继承的 `LARK_*` / `LARKSUITE_CLI_*` / `FEISHU_*` 敏感凭据环境变量，杜绝跨账号串号；
2. 加密云端持久化：将用户沙箱内 `config/` 与 `data/` 凭据文件经 AES-256-GCM（AAD 绑定 `cli_vault:lark:<user_id>`）
   加密存入 PostgreSQL `user_cli_bindings` 表，支撑无状态云端容器重启后按需还原；
3. 受控扫码授权流：支持个人一键扫码（若已配置企业共享 `LARK_APP_ID`/`LARK_APP_SECRET` 则一次扫码即连；
   否则自动编排「第 1/2 步扫码建应用 → 第 2/2 步扫码授权个人权限」全自动流转，后台轮询无阻塞）；
4. 严格安全边界：禁止 shell=True，拦截 `config/profile/upgrade/auth login/logout` 及 `--profile/--app-secret/--proxy`
   等危险参数；只读查询直出，写操作交由 `SELF_SCOPED_USER_ACTIONS` + `WRITE_EXTERNAL` 强制本人审批确认。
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
import tempfile
import threading
import time
from typing import Any
from uuid import UUID

from agents.tools.dingtalk_tools import (
    decrypt_user_cli_bundle,
    encrypt_user_cli_bundle,
    has_standalone_dry_run_flag,
    normalize_user_uuid,
)
from core.config import get_settings
from db.pool import get_db_pool

logger = logging.getLogger(__name__)

_PROVIDER = "lark"

# 严禁通过智能体对话直接触发的交互式、配置管理或常驻流式子命令
_BLOCKED_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "config",
        "profile",
        "upgrade",
        "update",
        "uninstall",
        "login",
        "logout",
        "event",
    }
)

_BLOCKED_AUTH_SUBCOMMANDS: frozenset[str] = frozenset(
    {
        "login",
        "logout",
        "revoke",
        "switch",
        "init",
        "setup",
        "token",
        "export",
        "qrcode",
    }
)

_BLOCKED_FLAGS: frozenset[str] = frozenset(
    {
        "--profile",
        "--app-id",
        "--app-secret",
        "--app-secret-stdin",
        "--private-key-file",
        "--proxy",
        "--no-proxy",
        "--token",
        "--user-access-token",
        "--tenant-access-token",
    }
)

# 明确属于只读操作的顶层命令与子命令关键词（保守白名单；未命中一律按 WRITE_EXTERNAL 走审批闸门）
_READONLY_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "schema",
        "version",
        "help",
        "doctor",
        "whoami",
    }
)

_READONLY_SUBCOMMANDS: frozenset[str] = frozenset(
    {
        "status",
        "whoami",
        "list",
        "get",
        "read",
        "search",
        "query",
        "fetch",
        "retrieve",
        "info",
        "meta",
        "show",
        "initiated",
        "mine",
        "history",
        "describe",
        "inspect",
        "view",
        "check",
        "scopes",
        "agenda",
        "freebusy",
        "free-busy",
        "history",
        "diff",
        "preview",
    }
)

_READONLY_PLUS_PREFIXES: tuple[str, ...] = (
    "+get",
    "+list",
    "+search",
    "+fetch",
    "+read",
    "+query",
    "+info",
    "+meta",
    "+agenda",
    "+freebusy",
    "+free-busy",
    "+chat-search",
    "+chat-list",
    "+chat-info",
    "+chat-members",
    "+messages-search",
    "+messages-list",
    "+messages-get",
    "+message-get",
    "+record-list",
    "+record-get",
    "+record-search",
    "+table-list",
    "+table-get",
    "+field-list",
    "+field-get",
    "+field-search-options",
    "+view-list",
    "+base-get",
    "+base-block-list",
    "+url-resolve",
    "+title-resolve",
    "+template-categories",
    "+template-list",
    "+template-search",
    "+space-list",
    "+node-list",
    "+node-get",
    "+member-list",
    "+user-get",
    "+user-search",
    "+search-user",
    "+my-tasks",
    "+get-my-tasks",
    "+tasks-list",
    "+task-get",
    "+folder-list",
    "+file-info",
    "+events-list",
    "+event-get",
    "+meetings-list",
    "+meeting-get",
    "+minutes-get",
    "+approval-list",
    "+approval-get",
    "+instance-get",
    "+okr-list",
    "+cycle-list",
    "+cycle-detail",
    "+triage",
    "+diff",
    "+check",
    "+preview",
)

_WRITE_HINTS: tuple[str, ...] = (
    "create",
    "update",
    "delete",
    "remove",
    "send",
    "reply",
    "forward",
    "recall",
    "upload",
    "import",
    "move",
    "copy",
    "patch",
    "put",
    "post",
    "write",
    "append",
    "insert",
    "edit",
    "set",
    "add",
    "approve",
    "reject",
    "cancel",
    "transfer",
    "assign",
    "complete",
    "finish",
    "pin",
    "unpin",
    "react",
    "urgent",
    "book",
    "reserve",
    "overwrite",
    "revert",
    "drop",
    "publish",
)

# 必须从宿主机继承环境中彻底清除的飞书敏感凭据/目录变量
_STRIPPED_HOST_ENV_VARS: tuple[str, ...] = (
    "LARKSUITE_CLI_USER_ACCESS_TOKEN",
    "LARKSUITE_CLI_TENANT_ACCESS_TOKEN",
    "LARKSUITE_CLI_TENANT_ACCESS_TOKEN_SOURCE",
    "LARKSUITE_CLI_APP_ID",
    "LARKSUITE_CLI_APP_SECRET",
    "LARKSUITE_CLI_PROFILE",
    "LARKSUITE_CLI_AUTH_PROXY",
    "LARKSUITE_CLI_CONFIG_DIR",
    "LARKSUITE_CLI_DATA_DIR",
    "LARKSUITE_CLI_LOG_DIR",
    "LARK_APP_ID",
    "LARK_APP_SECRET",
    "FEISHU_APP_SECRET",
    "OPENCLAW_HOME",
    "HERMES_HOME",
)

_MAX_OUTPUT_CHARS = 12000
_MAX_BUNDLE_BYTES = 2 * 1024 * 1024
_MAX_SINGLE_FILE_BYTES = 256 * 1024
_QR_TTL_SECONDS = 600.0
_LOGIN_POLL_TIMEOUT_SECONDS = 300.0

_URL_EXTRACT_RE = re.compile(r"https://[^\s\"'<>)\]]+")
_QR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{12,64}$")

# 短时效二维码 PNG 内存缓存：{qr_id: (png_bytes, expires_at, owner_user_id)}
_QR_STORE: dict[str, tuple[bytes, float, str]] = {}
_QR_LOCK = threading.Lock()

# 每用户挂起登录会话（进程内）：{"<uid>:<session_id>": {...}} 与 {"<uid>": latest_session_id}
_LOGIN_SESSIONS_LOCK = threading.Lock()
_PENDING_LOGIN_SESSIONS: dict[str, dict[str, Any]] = {}
_USER_ACTIVE_SESSION: dict[str, str] = {}

# 每用户异步读写互斥锁，避免并发 hydrate / persist / 子进程写入互相踩踏
_USER_ASYNC_LOCKS: dict[str, asyncio.Lock] = {}


def _get_user_lock(uid: str) -> asyncio.Lock:
    lock = _USER_ASYNC_LOCKS.get(uid)
    if lock is None:
        lock = asyncio.Lock()
        _USER_ASYNC_LOCKS[uid] = lock
    return lock


def get_user_lark_sandbox_dir(user_id: str | UUID) -> Path:
    """获取指定平台用户的飞书独立沙箱根目录（物理强隔离，严防路径穿越）。"""
    uid = normalize_user_uuid(user_id)
    settings = get_settings()
    base_root = (Path(settings.cli_vault_dir) / _PROVIDER).resolve()
    user_dir = (base_root / uid).resolve()
    if base_root not in user_dir.parents:
        raise ValueError("飞书隔离目录路径校验失败")

    for sub in ("config", "data", "logs", "home"):
        p = user_dir / sub
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
    if sys.platform != "win32":
        try:
            os.chmod(user_dir, 0o700)
        except OSError:
            pass
    return user_dir


def build_lark_subprocess_env(user_id: str | UUID) -> dict[str, str]:
    """
    构建当前用户独占的 lark-cli 子进程环境变量：
    - 强制清空宿主机所有 LARK_* / LARKSUITE_CLI_* / FEISHU_* 敏感凭据与目录变量；
    - 显式绑定 LARKSUITE_CLI_CONFIG_DIR / DATA_DIR / LOG_DIR / HOME / USERPROFILE 至用户专属目录。
    """
    user_dir = get_user_lark_sandbox_dir(user_id)
    env = dict(os.environ)
    for k in _STRIPPED_HOST_ENV_VARS:
        env.pop(k, None)

    cfg_dir = str(user_dir / "config")
    data_dir = str(user_dir / "data")
    log_dir = str(user_dir / "logs")
    home_dir = str(user_dir / "home")

    env["LARKSUITE_CLI_CONFIG_DIR"] = cfg_dir
    env["LARKSUITE_CLI_DATA_DIR"] = data_dir
    env["LARKSUITE_CLI_LOG_DIR"] = log_dir
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    env["HOME"] = home_dir
    env["USERPROFILE"] = home_dir
    env["XDG_CONFIG_HOME"] = cfg_dir
    env["XDG_DATA_HOME"] = data_dir
    env["NO_COLOR"] = "1"
    env["FORCE_COLOR"] = "0"
    return env


def _pack_lark_sandbox_sync(user_dir: Path) -> bytes:
    """将用户沙箱内的 config/ 与 data/ 凭据与配置文件打包为确定性 tar.gz（自动跳过缓存/锁/日志/嵌套目录）。"""
    buf = io.BytesIO()
    total_written = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for area in ("config", "data"):
            area_dir = user_dir / area
            if not area_dir.exists():
                continue
            for fpath in sorted(area_dir.rglob("*")):
                if not fpath.is_file() or fpath.is_symlink():
                    continue
                rel_in_area = fpath.relative_to(area_dir)
                if rel_in_area.parts and rel_in_area.parts[0] in (area, "cache", "locks", "logs"):
                    continue
                if (
                    fpath.name.endswith(".lock")
                    or fpath.name.endswith(".tmp")
                    or fpath.name.endswith(".log")
                    or fpath.name in ("update-state.json", "skills-state.json")
                ):
                    continue
                size = fpath.stat().st_size
                if size > _MAX_SINGLE_FILE_BYTES or total_written + size > _MAX_BUNDLE_BYTES:
                    continue
                rel = fpath.relative_to(user_dir).as_posix()
                info = tarfile.TarInfo(name=rel)
                info.size = size
                info.mtime = 0
                info.mode = 0o600
                tf.addfile(info, io.BytesIO(fpath.read_bytes()))
                total_written += size
    return buf.getvalue() if total_written > 0 else b""


def _unpack_lark_sandbox_sync(user_dir: Path, raw_tar_gz: bytes) -> None:
    """安全解压用户飞书凭据包至 config/ 与 data/（严防路径穿越、符号链接与 Windows 目录锁嵌套）。"""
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
                    raise ValueError(f"飞书凭据包存在非法路径穿越条目: {member.name}")
                if not (norm_name.startswith("config/") or norm_name.startswith("data/")):
                    continue
                if len(parts) >= 2 and parts[0] == parts[1]:
                    continue
                target = (staging / norm_name).resolve()
                if staging.resolve() not in target.parents:
                    raise ValueError(f"飞书凭据包条目越出隔离目录: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is not None:
                    target.write_bytes(extracted.read())
                    if sys.platform != "win32":
                        try:
                            os.chmod(target, 0o600)
                        except OSError:
                            pass

        for area in ("config", "data"):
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
                rel_parts = existing.relative_to(dst).parts
                if rel_parts and rel_parts[0] in ("cache", "locks", "logs"):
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


def _extract_identity_from_lark_status(status_json: Any) -> dict[str, Any]:
    """解析 lark-cli auth status JSON，提取个人账号绑定状态、用户名、OpenID 与应用 ID。"""
    if not isinstance(status_json, dict):
        return {
            "authenticated": False,
            "appConfigured": False,
            "accountLabel": "",
            "orgName": "",
            "corpId": "",
            "externalUserId": "",
        }

    app_id = str(status_json.get("appId") or "").strip()
    brand = str(status_json.get("brand") or "feishu").strip().lower()
    org_name = "Lark" if brand == "lark" else "飞书"
    identities = status_json.get("identities") if isinstance(status_json.get("identities"), dict) else {}
    user_ident = identities.get("user") if isinstance(identities.get("user"), dict) else {}
    token_status = str(user_ident.get("tokenStatus") or "").strip().lower()
    user_avail = bool(user_ident.get("available")) and token_status in ("", "valid", "ok", "active")
    user_name = str(user_ident.get("userName") or "").strip()
    open_id = str(user_ident.get("openId") or "").strip()

    label = " · ".join(p for p in (user_name, org_name if user_name else "") if p)
    if not label and open_id:
        label = f"{org_name} ({open_id[:10]}…)" if len(open_id) > 10 else f"{org_name} ({open_id})"

    return {
        "authenticated": user_avail,
        "appConfigured": bool(app_id),
        "accountLabel": label[:160],
        "orgName": org_name[:160],
        "corpId": app_id[:128],
        "externalUserId": open_id[:128],
    }


async def hydrate_user_lark_sandbox(user_id: str | UUID) -> dict[str, Any] | None:
    """若数据库存在当前用户的加密飞书凭据包且本地缺失/变更，按用户 AAD 解密还原至其专属目录。"""
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_lark_sandbox_dir(uid)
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
        logger.debug("hydrate_user_lark_sandbox skipped (DB unavailable): %s", exc)
        return None

    if row is None:
        return None

    db_sha = str(row["bundle_sha256"] or "")
    local_sha = marker_file.read_text(encoding="utf-8").strip() if marker_file.exists() else ""
    if row["bundle_nonce"] and row["bundle_cipher"] and db_sha and db_sha != local_sha:
        try:
            raw_tar = decrypt_user_cli_bundle(
                uid, bytes(row["bundle_nonce"]), bytes(row["bundle_cipher"]), provider=_PROVIDER
            )
            await asyncio.to_thread(_unpack_lark_sandbox_sync, user_dir, raw_tar)
            marker_file.write_text(db_sha, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to hydrate Lark sandbox for user %s: %s", uid[:8], exc)

    return {
        "status": str(row["status"] or "disconnected"),
        "accountLabel": str(row["account_label"] or ""),
        "orgName": str(row["org_name"] or ""),
        "corpId": str(row["corp_id"] or ""),
        "externalUserId": str(row["external_user_id"] or ""),
        "lastVerifiedAt": row["last_verified_at"].isoformat() if row["last_verified_at"] else None,
        "updatedAt": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


async def persist_user_lark_sandbox(
    user_id: str | UUID,
    *,
    auth_status_json: Any = None,
    force_status: str | None = None,
) -> dict[str, Any]:
    """将用户隔离沙箱内的飞书凭据加密压缩并幂等落库至 user_cli_bindings。"""
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_lark_sandbox_dir(uid)
    marker_file = user_dir / ".bundle_sha256"

    raw_tar = await asyncio.to_thread(_pack_lark_sandbox_sync, user_dir)
    identity = _extract_identity_from_lark_status(auth_status_json) if auth_status_json is not None else None
    status_val = force_status or (
        "connected"
        if (identity and identity["authenticated"])
        else ("disconnected" if not raw_tar else "pending")
    )

    nonce: bytes | None = None
    cipher: bytes | None = None
    digest = ""
    if raw_tar:
        nonce, cipher, digest = encrypt_user_cli_bundle(uid, raw_tar, provider=_PROVIDER)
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
        logger.warning("persist_user_lark_sandbox DB write failed for user %s: %s", uid[:8], exc)

    return {
        "status": status_val,
        "accountLabel": (identity or {}).get("accountLabel", ""),
        "orgName": (identity or {}).get("orgName", ""),
        "corpId": (identity or {}).get("corpId", ""),
        "externalUserId": (identity or {}).get("externalUserId", ""),
        "bundleSha256": digest,
    }


def _ensure_shared_app_in_user_sandbox_sync(
    exec_prefix: list[str],
    user_dir: Path,
    env: dict[str, str],
) -> bool:
    """
    若服务端显式配置了企业共享 LARK_APP_ID + LARK_APP_SECRET 且用户沙箱尚未初始化 config.json，
    仅在当前用户发起绑定时通过 stdin 安全写入该用户专属沙箱（绝不越权读取宿主机全局目录）。
    """
    cfg_file = user_dir / "config" / "config.json"
    if cfg_file.exists() and cfg_file.stat().st_size > 20:
        return True

    settings = get_settings()
    app_id = (settings.lark_app_id or "").strip()
    app_secret = (settings.lark_app_secret or "").strip()
    brand = (settings.lark_brand or "feishu").strip() or "feishu"
    if not app_id or not app_secret:
        return False

    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "cwd": str(user_dir / "home"),
        "timeout": 15,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run(
            [*exec_prefix, "config", "init", "--app-id", app_id, "--app-secret-stdin", "--brand", brand, "--force-init"],
            input=(app_secret + "\n").encode("utf-8"),
            **kwargs,
        )
        return proc.returncode == 0
    except Exception:
        return False


def normalize_lark_argv(args: list[str] | None = None, command: str | None = None) -> list[str]:
    """将结构化 args 列表或命令行字符串规范化为纯净参数列表（自动剔除前缀 lark-cli）。"""
    tokens: list[str] = []
    if args:
        tokens = [str(a).strip() for a in args if str(a).strip() != ""]
    elif command and command.strip():
        tokens = shlex.split(command.strip(), posix=True)

    if tokens and tokens[0].lower() in ("lark-cli", "lark-cli.cmd", "lark-cli.exe", "lark-cli.ps1"):
        tokens = tokens[1:]
    return tokens


def validate_lark_cli_args(argv: list[str]) -> tuple[bool, str | None]:
    """校验 lark-cli 参数安全性，阻断交互式登录、登出、配置篡改、切档、代理重定向与非法控制字符。"""
    if not argv:
        return False, "缺少飞书命令参数，例如 ['auth', 'status'] 或 ['calendar', '+agenda']。"
    if len(argv) > 64:
        return False, "命令参数数量超过安全上限（64）。"

    for tok in argv:
        if "\x00" in tok or "\r" in tok or "\n" in tok:
            return False, "命令参数包含非法控制字符。"
        flag_name = tok.lower().split("=", 1)[0]
        if flag_name in _BLOCKED_FLAGS:
            return False, f"安全策略禁止在智能体命令中传入敏感参数 `{flag_name}`。"

    first = argv[0].lower()
    if first in _BLOCKED_TOP_COMMANDS:
        return False, f"安全策略禁止通过智能体执行 `lark-cli {first}` 管理或凭据类命令。"

    if first == "auth":
        if len(argv) == 1:
            return False, "请明确指定 auth 子命令，仅允许 `auth status`、`auth check`、`auth scopes` 或 `auth --help`。"
        sub = argv[1].lower()
        if sub in _BLOCKED_AUTH_SUBCOMMANDS or (sub not in ("status", "check", "scopes", "list", "--help", "-h")):
            return False, f"安全策略禁止直接执行 `auth {sub}`，请通过受控个人扫码授权流程绑定或解绑飞书。"

    return True, None


def is_lark_cli_readonly(argv: list[str]) -> bool:
    """
    判断 lark-cli 命令是否属于只读操作。
    采用保守策略：仅明确识别为只读查询/帮助/状态检查的命令返回 True，其余一律视为写操作走权限闸门。
    """
    if not argv:
        return False

    lower_tokens = [t.lower() for t in argv]
    if any(t in ("--help", "-h", "--version", "-v") for t in lower_tokens):
        return True
    if has_standalone_dry_run_flag(argv):
        return True

    first = lower_tokens[0]
    if first in _READONLY_TOP_COMMANDS:
        return True
    if first == "auth" and len(lower_tokens) >= 2 and lower_tokens[1] in ("status", "check", "scopes", "list"):
        return True

    # 显式 HTTP Method 指定非 GET（如 lark-cli api POST ... 或 --method POST）一律判为写操作
    if first == "api" and len(lower_tokens) >= 2:
        if lower_tokens[1] in ("get", "head", "options"):
            return True
        if lower_tokens[1] in ("post", "put", "patch", "delete"):
            return False
    for idx, tok in enumerate(lower_tokens):
        if tok in ("-x", "--method") and idx + 1 < len(lower_tokens):
            if lower_tokens[idx + 1] not in ("get", "head", "options"):
                return False
        if tok.startswith("--method="):
            if tok.split("=", 1)[1] not in ("get", "head", "options"):
                return False

    # 收集命令路径位置参数：遇首个 flag 前最多采集 3 段，遇到参数值立即停止避免误把查询关键词当子命令
    positional: list[str] = []
    for tok in lower_tokens[1:]:
        if tok.startswith("-") or tok.startswith("{") or tok.startswith("["):
            if positional:
                break
            continue
        positional.append(tok)
        if len(positional) >= 3:
            break
    if not positional:
        return False

    for p in positional:
        clean = p.lstrip("+")
        if any(clean == h or clean.startswith(f"{h}-") or clean.endswith(f"-{h}") or f"-{h}-" in clean for h in _WRITE_HINTS):
            return False

    for p in positional:
        if p.startswith("+") and any(p == pref or p.startswith(f"{pref}-") for pref in _READONLY_PLUS_PREFIXES):
            # +preview 带 -o/--output 会写本地文件，不按只读放行；--list-only 或无落盘输出属于纯只读
            if p == "+preview" and any(t in ("-o", "--output") or t.startswith("--output=") for t in lower_tokens):
                return False
            return True
        if p in _READONLY_SUBCOMMANDS:
            return True
        if p.endswith("-list") or p.endswith("-get") or p.endswith("-search") or p.endswith("-read") or p.endswith("-info"):
            return True

    return False


def resolve_lark_cli_command() -> list[str] | None:
    """
    解析本机 lark-cli 的安全执行前缀命令（不含用户 argv）。
    Windows 下优先将 npm shim (.cmd) 解析为 [node.exe, run.js]，完全避开 cmd.exe 参数转义与 shell 风险。
    """
    settings = get_settings()
    configured = (settings.lark_cli_bin or "").strip()
    if configured:
        p = Path(configured)
        if p.exists():
            return _expand_shim_to_exec(p)

    for candidate in ("lark-cli", "lark-cli.cmd", "lark-cli.exe"):
        found = shutil.which(candidate)
        if found:
            return _expand_shim_to_exec(Path(found))

    appdata = os.environ.get("APPDATA")
    if appdata:
        npm_cmd = Path(appdata) / "npm" / "lark-cli.cmd"
        if npm_cmd.exists():
            return _expand_shim_to_exec(npm_cmd)

    return None


def _expand_shim_to_exec(bin_path: Path) -> list[str]:
    """若目标为 npm 生成的 .cmd / .ps1 包装脚本，尝试直连 node + run.js；否则直接返回路径。"""
    suffix = bin_path.suffix.lower()
    if suffix in (".cmd", ".bat", ".ps1"):
        run_js = bin_path.parent / "node_modules" / "@larksuite" / "cli" / "scripts" / "run.js"
        if run_js.exists():
            local_node = bin_path.parent / "node.exe"
            node_bin = str(local_node) if local_node.exists() else (shutil.which("node") or "node")
            return [node_bin, str(run_js)]
    return [str(bin_path)]


def _parse_cli_output(stdout_text: str) -> tuple[Any, str]:
    """尝试将 lark-cli 输出解析为 JSON 对象，失败则返回截断后的原始文本。"""
    cleaned = stdout_text.strip()
    if not cleaned:
        return None, ""
    if cleaned[0] in ("{", "["):
        try:
            return json.loads(cleaned), cleaned[:_MAX_OUTPUT_CHARS]
        except json.JSONDecodeError:
            pass
    return None, cleaned[:_MAX_OUTPUT_CHARS]


async def run_lark_cli_subprocess(
    user_id: str | UUID,
    argv: list[str],
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """在指定平台用户独占隔离沙箱内安全执行 lark-cli 子进程（shell=False）。"""
    try:
        uid = normalize_user_uuid(user_id)
    except ValueError as exc:
        return {"ok": False, "exitCode": -1, "argv": argv, "error": str(exc)}

    ok_args, err_msg = validate_lark_cli_args(argv)
    if not ok_args:
        return {
            "ok": False,
            "exitCode": -1,
            "argv": argv,
            "error": err_msg,
        }

    exec_prefix = resolve_lark_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "exitCode": -1,
            "argv": argv,
            "error": "当前服务器环境尚未安装飞书命令行工具（lark-cli），请联系管理员启用后再试。",
        }

    settings = get_settings()
    timeout = float(timeout_seconds if timeout_seconds is not None else settings.lark_cli_timeout_seconds)
    timeout = max(5.0, min(timeout, 60.0))

    lock = _get_user_lock(uid)
    async with lock:
        await hydrate_user_lark_sandbox(uid)
        user_dir = get_user_lark_sandbox_dir(uid)
        env = build_lark_subprocess_env(uid)
        before_marker = (
            (user_dir / ".bundle_sha256").read_text(encoding="utf-8").strip()
            if (user_dir / ".bundle_sha256").exists()
            else ""
        )

        def _exec_sync() -> subprocess.CompletedProcess[bytes]:
            kwargs: dict[str, Any] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "stdin": subprocess.DEVNULL,
                "env": env,
                "cwd": str(user_dir / "home"),
                "timeout": timeout,
                "check": False,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            return subprocess.run([*exec_prefix, *argv], **kwargs)

        t0 = time.perf_counter()
        try:
            completed = await asyncio.to_thread(_exec_sync)
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "exitCode": -1,
                "argv": argv,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
                "error": f"飞书命令执行超时（>{timeout:.0f}s），请缩小查询范围或稍后重试。",
            }
        except Exception as exc:
            return {
                "ok": False,
                "exitCode": -1,
                "argv": argv,
                "error": f"启动飞书命令进程失败: {type(exc).__name__}: {exc}",
            }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        stdout_text = (completed.stdout or b"").decode("utf-8", errors="replace")
        stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        parsed_json, raw_out = _parse_cli_output(stdout_text)
        exit_code = int(completed.returncode)

        # 令牌刷新或配置更新后自动加密回写数据库
        try:
            after_tar = await asyncio.to_thread(_pack_lark_sandbox_sync, user_dir)
            after_sha = hashlib.sha256(after_tar).hexdigest() if after_tar else ""
            if after_sha and after_sha != before_marker:
                status_hint = (
                    parsed_json
                    if (len(argv) >= 2 and argv[0].lower() == "auth" and argv[1].lower() == "status" and isinstance(parsed_json, dict))
                    else None
                )
                await persist_user_lark_sandbox(uid, auth_status_json=status_hint)
        except Exception as exc:
            logger.debug("Post-exec Lark vault sync skipped for %s: %s", uid[:8], exc)

    combined_err_lower = (stderr_text + " " + raw_out).lower()
    needs_login = exit_code != 0 and any(
        kw in combined_err_lower
        for kw in (
            "not_configured",
            "not configured",
            "not logged in",
            "token_invalid",
            "user_access_token",
            "auth login",
            "20002",
            "invalid_client",
        )
    )

    result: dict[str, Any] = {
        "ok": exit_code == 0,
        "exitCode": exit_code,
        "argv": argv,
        "readonly": is_lark_cli_readonly(argv),
        "latencyMs": latency_ms,
        "needsLogin": needs_login,
    }
    if parsed_json is not None:
        result["json"] = parsed_json
    if raw_out:
        result["stdout"] = raw_out
    if stderr_text:
        result["stderr"] = stderr_text[:2000]
    if exit_code != 0:
        err_obj = parsed_json.get("error") if isinstance(parsed_json, dict) else None
        if isinstance(err_obj, dict):
            err_detail = str(err_obj.get("message") or err_obj.get("subtype") or err_obj)
        else:
            err_detail = str(err_obj) if err_obj else ""
        result["error"] = err_detail or stderr_text[:400] or raw_out[:400] or f"飞书命令执行失败（退出码 {exit_code}）"
    return result


# =============================================================================
# 短时效二维码 PNG 内存存储（按用户归属可精准销毁）
# =============================================================================


def _purge_expired_qr_codes_locked() -> None:
    now = time.time()
    expired = [k for k, (_b, exp, _u) in _QR_STORE.items() if exp <= now]
    for k in expired:
        _QR_STORE.pop(k, None)


def purge_user_lark_qr_codes(user_id: str | UUID) -> None:
    uid = normalize_user_uuid(user_id)
    with _QR_LOCK:
        dead = [k for k, (_b, _exp, owner) in _QR_STORE.items() if owner == uid]
        for k in dead:
            _QR_STORE.pop(k, None)


def get_lark_qr_png_bytes(qr_id: str) -> bytes | None:
    """按随机 ID 读取短时效飞书授权二维码 PNG 字节（过期或非法 ID 返回 None）。"""
    cleaned = (qr_id or "").strip()
    if not _QR_ID_RE.match(cleaned):
        return None
    with _QR_LOCK:
        _purge_expired_qr_codes_locked()
        entry = _QR_STORE.get(cleaned)
        if entry is None:
            return None
        png_bytes, exp, _owner = entry
        if exp <= time.time():
            _QR_STORE.pop(cleaned, None)
            return None
        return png_bytes


def generate_lark_qr_png(user_id: str | UUID, url: str) -> dict[str, str]:
    """为指定用户将飞书授权链接渲染为短时效 PNG 二维码（零落盘泄露），返回展示地址与 Markdown。"""
    uid = normalize_user_uuid(user_id)
    cleaned_url = (url or "").strip()
    if not cleaned_url:
        return {}

    png_bytes: bytes | None = None
    try:
        import segno

        buf = io.BytesIO()
        qr = segno.make(cleaned_url, error="m")
        qr.save(buf, kind="png", scale=7, border=3)
        raw = buf.getvalue()
        if raw.startswith(b"\x89PNG"):
            png_bytes = raw
    except Exception:
        png_bytes = None

    if not png_bytes:
        # 兜底调用 lark-cli auth qrcode
        exec_prefix = resolve_lark_cli_command()
        if exec_prefix:
            tmp_file = Path(tempfile.gettempdir()) / f"hirejudge_lark_qr_{secrets.token_hex(8)}.png"
            try:
                kwargs: dict[str, Any] = {
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.PIPE,
                    "env": build_lark_subprocess_env(uid),
                    "timeout": 15,
                    "check": False,
                }
                if sys.platform == "win32":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.run(
                    [*exec_prefix, "auth", "qrcode", cleaned_url, "--output", str(tmp_file), "--size", "280"],
                    **kwargs,
                )
                if proc.returncode == 0 and tmp_file.exists():
                    raw = tmp_file.read_bytes()
                    if raw.startswith(b"\x89PNG"):
                        png_bytes = raw
            except Exception:
                pass
            finally:
                try:
                    tmp_file.unlink(missing_ok=True)
                except OSError:
                    pass

    if not png_bytes:
        return {}

    qr_id = secrets.token_urlsafe(24)
    with _QR_LOCK:
        _purge_expired_qr_codes_locked()
        _QR_STORE[qr_id] = (png_bytes, time.time() + _QR_TTL_SECONDS, uid)

    qr_url = f"/api/v1/agent/lark-qr/{qr_id}.png"
    return {
        "qrId": qr_id,
        "qrImageUrl": qr_url,
        "markdownQr": f"![飞书扫码授权二维码]({qr_url})",
    }


# =============================================================================
# 非阻塞个人隔离扫码授权（支持单步 Device Flow 与无共享 App 时的 2 步自动衔接）
# =============================================================================


def _terminate_existing_user_login(uid: str) -> None:
    with _LOGIN_SESSIONS_LOCK:
        sid = _USER_ACTIVE_SESSION.pop(uid, None)
        if not sid:
            return
        state = _PENDING_LOGIN_SESSIONS.get(f"{uid}:{sid}")
        if not state:
            return
        proc = state.get("_proc")
        state["status"] = "cancelled"
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _snapshot_public_login_session(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not state:
        return None
    return {
        "sessionId": state.get("sessionId"),
        "mode": state.get("mode"),
        "status": state.get("status"),
        "stepHint": state.get("stepHint"),
        "verificationUrl": state.get("verificationUrl"),
        "userCode": state.get("userCode"),
        "expiresIn": state.get("expiresIn"),
        "qrImageUrl": state.get("qrImageUrl"),
        "markdownQr": state.get("markdownQr"),
        "startedAt": state.get("startedAt"),
        "exitCode": state.get("exitCode"),
        "error": state.get("error"),
    }


def _start_device_flow_sync(
    uid: str,
    exec_prefix: list[str],
    user_dir: Path,
    env: dict[str, str],
    domains: str,
) -> dict[str, Any]:
    """在指定用户沙箱内发起 `lark-cli auth login --no-wait --json --domain <dom>`，返回 URL/code/device_code。"""
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
        "env": env,
        "cwd": str(user_dir / "home"),
        "timeout": 20,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.run(
        [*exec_prefix, "auth", "login", "--no-wait", "--json", "--domain", domains],
        **kwargs,
    )
    stdout_text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    stderr_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
    parsed, _ = _parse_cli_output(stdout_text)

    if proc.returncode != 0:
        err_msg = stderr_text or stdout_text or f"退出码 {proc.returncode}"
        needs_init = any(
            k in err_msg.lower()
            for k in ("20002", "invalid_client", "not_configured", "not configured", "no app", "config init")
        )
        return {"ok": False, "needsInitNew": needs_init, "error": err_msg[:500]}

    data = parsed if isinstance(parsed, dict) else {}
    url = str(
        data.get("verification_uri_complete")
        or data.get("verificationUriComplete")
        or data.get("verification_uri")
        or data.get("verificationUri")
        or data.get("url")
        or ""
    ).strip()
    if not url:
        m = _URL_EXTRACT_RE.search(stdout_text + "\n" + stderr_text)
        url = m.group(0).rstrip(".,;)") if m else ""

    device_code = str(data.get("device_code") or data.get("deviceCode") or "").strip()
    user_code = str(data.get("user_code") or data.get("userCode") or "").strip() or None
    expires_in = int(data.get("expires_in") or data.get("expiresIn") or 300)
    qr_meta = generate_lark_qr_png(uid, url) if url else {}
    return {
        "ok": bool(url),
        "verificationUrl": url,
        "userCode": user_code,
        "deviceCode": device_code,
        "expiresIn": expires_in,
        **qr_meta,
    }


def _poll_device_code_and_persist_sync(
    uid: str,
    exec_prefix: list[str],
    user_dir: Path,
    env: dict[str, str],
    device_code: str,
    state: dict[str, Any],
    loop: asyncio.AbstractEventLoop,
) -> None:
    """后台阻塞等待用户扫码确认 `auth login --device-code`，成功后自动校验并加密入库。"""
    if not device_code or state.get("status") == "cancelled":
        return

    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
        "env": env,
        "cwd": str(user_dir / "home"),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.Popen(
        [*exec_prefix, "auth", "login", "--device-code", device_code, "--json"],
        **kwargs,
    )
    state["_proc"] = proc
    try:
        stdout_b, stderr_b = proc.communicate(timeout=_LOGIN_POLL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout_b, stderr_b = proc.communicate(timeout=5)

    if state.get("status") == "cancelled":
        return

    state["exitCode"] = proc.returncode
    if proc.returncode == 0:
        state["status"] = "completed"
        state["stepHint"] = None
        purge_user_lark_qr_codes(uid)
        status_json: Any = None
        try:
            st_kwargs: dict[str, Any] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "stdin": subprocess.DEVNULL,
                "env": env,
                "cwd": str(user_dir / "home"),
                "timeout": 12,
                "check": False,
            }
            if sys.platform == "win32":
                st_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            st_proc = subprocess.run([*exec_prefix, "auth", "status"], **st_kwargs)
            status_json, _ = _parse_cli_output((st_proc.stdout or b"").decode("utf-8", errors="replace"))
        except Exception:
            status_json = None
        try:
            fut = asyncio.run_coroutine_threadsafe(
                persist_user_lark_sandbox(uid, auth_status_json=status_json, force_status="connected"),
                loop,
            )
            fut.result(timeout=15)
        except Exception as exc:
            logger.warning("Background Lark credential persist failed for %s: %s", uid[:8], exc)
    else:
        err_out = (stderr_b or stdout_b or b"").decode("utf-8", errors="replace").strip()
        state["status"] = "failed"
        state["error"] = err_out[-300:] or f"飞书授权未完成（退出码 {proc.returncode}）"


async def start_lark_user_login(
    user_id: str | UUID,
    *,
    domains: str = "all",
    force_new_app: bool = False,
) -> dict[str, Any]:
    """
    为当前已登录用户发起非阻塞飞书个人隔离扫码绑定：
    - 若用户沙箱已有应用配置（或服务端配置了共享 LARK_APP_ID/LARK_APP_SECRET），直接发起单步 Device Flow；
    - 若无应用配置，则自动发起 2 步流水线：第 1 步扫码创建个人应用 → 后台自动衔接第 2 步个人账号授权。
    """
    uid = normalize_user_uuid(user_id)
    exec_prefix = resolve_lark_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "error": "当前服务器环境尚未安装飞书命令行工具（lark-cli），无法发起扫码授权。",
        }

    dom = (domains or "all").strip() or "all"
    loop = asyncio.get_running_loop()

    await hydrate_user_lark_sandbox(uid)
    _terminate_existing_user_login(uid)
    purge_user_lark_qr_codes(uid)

    user_dir = get_user_lark_sandbox_dir(uid)
    env = build_lark_subprocess_env(uid)
    session_id = secrets.token_hex(8)

    def _launch_sync() -> dict[str, Any]:
        # 1. 尝试直接走单步 Device Flow（若已有 config.json 或服务端配了共享企业 App）
        if not force_new_app:
            has_cfg = _ensure_shared_app_in_user_sandbox_sync(exec_prefix, user_dir, env)
            if has_cfg:
                df = _start_device_flow_sync(uid, exec_prefix, user_dir, env, dom)
                if df.get("ok"):
                    state: dict[str, Any] = {
                        "userId": uid,
                        "sessionId": session_id,
                        "mode": "login_start",
                        "status": "awaiting_scan",
                        "stepHint": "请用手机飞书扫码确认授权个人账号权限",
                        "startedAt": time.time(),
                        "verificationUrl": df.get("verificationUrl"),
                        "userCode": df.get("userCode"),
                        "deviceCode": df.get("deviceCode"),
                        "expiresIn": df.get("expiresIn", 300),
                        "qrImageUrl": df.get("qrImageUrl"),
                        "markdownQr": df.get("markdownQr"),
                        "exitCode": None,
                        "error": None,
                        "_proc": None,
                    }
                    with _LOGIN_SESSIONS_LOCK:
                        _PENDING_LOGIN_SESSIONS[f"{uid}:{session_id}"] = state
                        _USER_ACTIVE_SESSION[uid] = session_id

                    if df.get("deviceCode"):
                        t = threading.Thread(
                            target=_poll_device_code_and_persist_sync,
                            args=(uid, exec_prefix, user_dir, env, str(df["deviceCode"]), state, loop),
                            daemon=True,
                        )
                        t.start()

                    return {
                        "ok": True,
                        "mode": "login_start",
                        "sessionId": session_id,
                        "domains": dom,
                        "stepHint": state["stepHint"],
                        "verificationUrl": state["verificationUrl"],
                        "userCode": state["userCode"],
                        "expiresIn": state["expiresIn"],
                        "qrId": df.get("qrId"),
                        "qrImageUrl": state["qrImageUrl"],
                        "markdownQr": state["markdownQr"],
                        "hasDeviceCode": bool(df.get("deviceCode")),
                        "instructions": (
                            "请使用手机飞书扫描上方二维码（或点击链接完成授权）；"
                            "确认后几秒内自动生效，您也可以回复「已扫码」立即核验连接状态。"
                        ),
                    }
                if not df.get("needsInitNew"):
                    return {
                        "ok": False,
                        "error": df.get("error") or "发起飞书个人扫码授权失败，请稍后重试。",
                    }

        # 2. 尚无可用飞书应用 -> 启动第 1/2 步 `config init --new --force-init`，完成后自动切入第 2/2 步个人授权
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
            "cwd": str(user_dir / "home"),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen([*exec_prefix, "config", "init", "--new", "--force-init"], **kwargs)
        collected: list[str] = []
        ready_ev = threading.Event()
        state = {
            "userId": uid,
            "sessionId": session_id,
            "mode": "init_new",
            "status": "awaiting_scan",
            "stepHint": "第 1/2 步：请用手机飞书扫码创建个人应用（完成后将自动切换第 2 步）",
            "startedAt": time.time(),
            "verificationUrl": None,
            "userCode": None,
            "deviceCode": None,
            "expiresIn": 300,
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

        def _init_then_login_worker() -> None:
            try:
                assert proc.stdout is not None
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    collected.append(line)
                    state["outputTail"] = "\n".join(collected[-20:])[:1500]
                    if state["verificationUrl"] is None:
                        m = _URL_EXTRACT_RE.search(line)
                        if m:
                            state["verificationUrl"] = m.group(0).rstrip(".,;)")
                            ready_ev.set()
            finally:
                try:
                    proc.wait(timeout=_LOGIN_POLL_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                ready_ev.set()

            if state.get("status") == "cancelled":
                return

            if proc.returncode != 0:
                state["exitCode"] = proc.returncode
                state["status"] = "failed"
                state["error"] = state["outputTail"][-300:] or f"扫码创建飞书应用未完成（退出码 {proc.returncode}）"
                return

            # 第 1 步创建个人应用成功 -> 暂存 config.json 并自动发起第 2 步个人 OAuth 授权！
            try:
                fut = asyncio.run_coroutine_threadsafe(
                    persist_user_lark_sandbox(uid, force_status="pending"),
                    loop,
                )
                fut.result(timeout=10)
            except Exception:
                pass

            purge_user_lark_qr_codes(uid)
            df2 = _start_device_flow_sync(uid, exec_prefix, user_dir, env, dom)
            if state.get("status") == "cancelled":
                return
            if not df2.get("ok"):
                state["status"] = "failed"
                state["error"] = str(df2.get("error") or "个人应用已创建，但发起第 2 步个人账号授权失败，请点击刷新码重试。")
                return

            state["mode"] = "login_start"
            state["status"] = "awaiting_scan"
            state["stepHint"] = "第 2/2 步：个人应用已就绪，请再次用手机飞书扫码授权个人权限"
            state["verificationUrl"] = df2.get("verificationUrl")
            state["userCode"] = df2.get("userCode")
            state["deviceCode"] = df2.get("deviceCode")
            state["expiresIn"] = df2.get("expiresIn", 300)
            state["qrImageUrl"] = df2.get("qrImageUrl")
            state["markdownQr"] = df2.get("markdownQr")

            if df2.get("deviceCode"):
                _poll_device_code_and_persist_sync(
                    uid, exec_prefix, user_dir, env, str(df2["deviceCode"]), state, loop
                )

        t = threading.Thread(target=_init_then_login_worker, daemon=True)
        t.start()
        ready_ev.wait(timeout=15.0)

        v_url = str(state.get("verificationUrl") or "").strip()
        if not v_url:
            _terminate_existing_user_login(uid)
            return {
                "ok": False,
                "sessionId": session_id,
                "status": state["status"],
                "error": "未能在 15 秒内获取到飞书扫码链接，请检查服务器外网连通性或稍后重试。",
                "outputTail": state.get("outputTail", ""),
            }

        qr_meta = generate_lark_qr_png(uid, v_url)
        state["qrImageUrl"] = qr_meta.get("qrImageUrl")
        state["markdownQr"] = qr_meta.get("markdownQr")
        return {
            "ok": True,
            "mode": "init_new",
            "sessionId": session_id,
            "stepHint": state["stepHint"],
            "verificationUrl": v_url,
            "userCode": None,
            "expiresIn": 300,
            **qr_meta,
            "instructions": (
                "第 1/2 步：请使用手机飞书扫描上方二维码（或点击链接）创建并绑定您的个人飞书应用；"
                "完成后系统会自动生成第 2 步个人账号授权码，您也可回复「已扫码」继续。"
            ),
        }

    return await asyncio.to_thread(_launch_sync)


async def start_lark_init_new(user_id: str | UUID) -> dict[str, Any]:
    """显式在当前用户沙箱内发起扫码创建个人飞书应用（兼容旧 auth_action='init_new'）。"""
    return await start_lark_user_login(user_id, force_new_app=True)


async def get_lark_user_status(
    user_id: str | UUID,
    *,
    session_id: str = "",
) -> dict[str, Any]:
    """查询指定用户的飞书独立绑定状态与挂起扫码进度（严格按 user_id 隔离）。"""
    uid = normalize_user_uuid(user_id)
    installed = resolve_lark_cli_command() is not None
    db_meta = await hydrate_user_lark_sandbox(uid)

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

    st_res = await run_lark_cli_subprocess(uid, ["auth", "status"], timeout_seconds=12)
    status_json = st_res.get("json")
    identity = _extract_identity_from_lark_status(status_json)
    connected = bool(st_res.get("ok") and identity["authenticated"])

    if connected:
        await persist_user_lark_sandbox(uid, auth_status_json=status_json, force_status="connected")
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
        "authStatus": status_json if status_json is not None else st_res.get("stdout"),
    }


async def get_lark_init_status(user_id: str | UUID, session_id: str = "") -> dict[str, Any]:
    """兼容旧 auth_action='init_status'：查询当前用户飞书绑定与扫码进度。"""
    return await get_lark_user_status(user_id, session_id=session_id)


async def complete_lark_user_login(
    user_id: str | UUID,
    device_code: str = "",
) -> dict[str, Any]:
    """兼容旧 auth_action='login_complete'：核验当前用户扫码是否已由后台完成，必要时手动触发完成检查。"""
    uid = normalize_user_uuid(user_id)
    st = await get_lark_user_status(uid)
    if st.get("connected"):
        return {
            "ok": True,
            "mode": "login_complete",
            "connected": True,
            "accountLabel": st.get("accountLabel"),
            "authStatus": st.get("authStatus"),
        }

    # 若后台已自动切换至第 2 步待扫码，把新二维码返给对话
    pending = st.get("pendingLogin")
    if isinstance(pending, dict) and pending.get("status") == "awaiting_scan":
        return {
            "ok": True,
            "mode": pending.get("mode") or "login_start",
            "connected": False,
            "pendingLogin": pending,
            "verificationUrl": pending.get("verificationUrl"),
            "userCode": pending.get("userCode"),
            "qrImageUrl": pending.get("qrImageUrl"),
            "markdownQr": pending.get("markdownQr"),
            "instructions": pending.get("stepHint") or "请在手机飞书点击确认授权后再试。",
        }

    # 若显式传入了 device_code，尝试单次校验
    code = (device_code or "").strip()
    if code:
        exec_prefix = resolve_lark_cli_command()
        if exec_prefix:
            user_dir = get_user_lark_sandbox_dir(uid)
            env = build_lark_subprocess_env(uid)

            def _once() -> subprocess.CompletedProcess[bytes]:
                kwargs: dict[str, Any] = {
                    "stdout": subprocess.PIPE,
                    "stderr": subprocess.PIPE,
                    "stdin": subprocess.DEVNULL,
                    "env": env,
                    "cwd": str(user_dir / "home"),
                    "timeout": 20,
                    "check": False,
                }
                if sys.platform == "win32":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                return subprocess.run([*exec_prefix, "auth", "login", "--device-code", code, "--json"], **kwargs)

            proc = await asyncio.to_thread(_once)
            if proc.returncode == 0:
                refreshed = await get_lark_user_status(uid)
                return {
                    "ok": True,
                    "mode": "login_complete",
                    "connected": bool(refreshed.get("connected")),
                    "accountLabel": refreshed.get("accountLabel"),
                    "authStatus": refreshed.get("authStatus"),
                }

    return {
        "ok": False,
        "mode": "login_complete",
        "connected": False,
        "authStatus": st.get("authStatus"),
        "error": "当前账号尚未完成飞书个人授权确认，请重新扫码或调用 login_start 获取最新二维码。",
    }


async def logout_lark_user(user_id: str | UUID) -> dict[str, Any]:
    """彻底解绑并清空当前用户的飞书独立沙箱与数据库加密凭据（不影响平台任何其他账号）。"""
    uid = normalize_user_uuid(user_id)
    _terminate_existing_user_login(uid)
    purge_user_lark_qr_codes(uid)

    with _LOGIN_SESSIONS_LOCK:
        stale_keys = [k for k in _PENDING_LOGIN_SESSIONS if k.startswith(f"{uid}:")]
        for k in stale_keys:
            _PENDING_LOGIN_SESSIONS.pop(k, None)

    lock = _get_user_lock(uid)
    async with lock:
        user_dir = get_user_lark_sandbox_dir(uid)
        exec_prefix = resolve_lark_cli_command()
        if exec_prefix and (user_dir / "config" / "config.json").exists():
            env = build_lark_subprocess_env(uid)

            def _best_effort_logout() -> None:
                try:
                    kwargs: dict[str, Any] = {
                        "stdout": subprocess.PIPE,
                        "stderr": subprocess.PIPE,
                        "stdin": subprocess.DEVNULL,
                        "env": env,
                        "cwd": str(user_dir / "home"),
                        "timeout": 10,
                        "check": False,
                    }
                    if sys.platform == "win32":
                        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    # 仅注销当前用户的个人 OAuth Token（不执行 config remove 以免影响共享企业 AppSecret）
                    subprocess.run([*exec_prefix, "auth", "logout"], **kwargs)
                except Exception:
                    pass

            await asyncio.to_thread(_best_effort_logout)

        if user_dir.exists():
            await asyncio.to_thread(shutil.rmtree, user_dir, True)

        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM user_cli_bindings WHERE user_id = $1::uuid AND provider = $2",
                    uid,
                    _PROVIDER,
                )
        except Exception as exc:
            logger.warning("logout_lark_user DB cleanup failed for %s: %s", uid[:8], exc)

    return {
        "ok": True,
        "disconnected": True,
        "message": "已断开当前账号的飞书连接并彻底清除个人凭据缓存。",
    }
