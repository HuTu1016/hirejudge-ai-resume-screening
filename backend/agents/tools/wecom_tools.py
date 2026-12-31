"""
企业微信官方命令行工具（wecom-cli — @wecom/cli）按用户强隔离受控执行器：
1. 身份与文件系统多维隔离：
   - 所有操作强制绑定已验签 JWT 的 user_id（users.id UUID），严禁跨账号共享登录态；
   - 每位用户独占 <cli_vault_root>/wecom/<user_uuid>/{config,home,logs} 隔离目录，
     注入 WECOM_CLI_CONFIG_DIR / WECOM_CLI_LOG_DIR / HOME / USERPROFILE / XDG_CONFIG_HOME，
     剥离宿主机可能残留的 WECOM_CLI_ACCESS_TOKEN / WECOM_CLI_ADDITIONAL_HEADERS；
   - 凭据目录（含 credentials.enc 与容器无头模式自动回退的 .encryption_key）经 AES-256-GCM +
     用户绑定 AAD（cli_vault:wecom:<user_uuid>）加密落库 user_cli_bindings，防跨用户解密并支持容器重启恢复。
2. 零 Shell 注入与安全命令校验：
   - Windows 下直连原生 Rust 二进制 @wecom/cli-win32-x64/bin/wecom-cli.exe，彻底规避 cmd.exe 注入；
   - 阻断自由对话直接触发 auth init / --manual / 控制字符，认证与解绑统一走受控流程。
3. 保守读写分流：
   - 仅明确命中帮助/文档/Schema/自检/状态查询与白名单只读动作的命令直接执行；
   - 凡发消息、发邮件、创建/编辑/取消日程会议文档待办、上传文件及未知动作一律归类为 WRITE_EXTERNAL 走人工审批卡。
4. 非阻塞企业微信扫码绑定：
   - 后台运行 `wecom-cli auth init --noninteractive --no-browser --output-qrcode <tmp>`；
   - 挂起会话按 (user_id, session_id) 严格隔离（无全局 __latest__），优先读取官方生成的 PNG 二维码（缺失时由 segno 兜底），
     扫码完成后自动加密持久化入库并销毁临时二维码。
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

import segno

from agents.tools.dingtalk_tools import (
    decrypt_user_cli_bundle,
    encrypt_user_cli_bundle,
    get_cli_vault_root,
    has_standalone_dry_run_flag,
    normalize_user_uuid,
)
from core.config import get_settings
from db.pool import get_db_pool

logger = logging.getLogger(__name__)

_PROVIDER = "wecom"
_MAX_OUTPUT_CHARS = 12000
_MAX_BUNDLE_BYTES = 4 * 1024 * 1024
_MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024
_QR_TTL_SECONDS = 600.0
_LOGIN_POLL_TIMEOUT_SECONDS = 330.0

_BLOCKED_TOP_COMMANDS: frozenset[str] = frozenset({"init", "login", "logout", "config", "upgrade", "update"})
_BLOCKED_FLAGS: frozenset[str] = frozenset({"--manual", "--output-qrcode"})

_READONLY_TOP_COMMANDS: frozenset[str] = frozenset({"doctor", "help"})
_READONLY_LEAF_VERBS: frozenset[str] = frozenset(
    {
        "list",
        "get",
        "search",
        "read",
        "show",
        "info",
        "detail",
        "details",
        "query",
        "status",
        "free",
        "freebusy",
        "get_userlist",
        "get-userlist",
        "members",
        "meta",
        "view",
        "inspect",
        "count",
        "stats",
        "summary",
        "minutes",
        "record",
        "records",
        "download",
        "fetch",
    }
)

_WRITE_HINTS: tuple[str, ...] = (
    "create",
    "add",
    "send",
    "reply",
    "forward",
    "update",
    "edit",
    "patch",
    "put",
    "post",
    "delete",
    "remove",
    "del",
    "cancel",
    "recall",
    "upload",
    "import",
    "rename",
    "move",
    "copy",
    "append",
    "overwrite",
    "write",
    "insert",
    "complete",
    "finish",
    "set",
    "grant",
    "revoke",
    "approve",
    "reject",
    "archive",
    "close",
    "start",
    "stop",
    "bind",
    "unbind",
    "clear",
    "reset",
    "init",
)

# 按用户严格隔离的并发锁、登录会话与短时效二维码表（严禁全局共享键）
_USER_LOCKS: dict[str, asyncio.Lock] = {}
_USER_LOCKS_GUARD = threading.Lock()
_PENDING_LOGIN_SESSIONS: dict[str, dict[str, Any]] = {}  # f"{uid}:{sid}" -> state
_USER_ACTIVE_SESSION: dict[str, str] = {}  # uid -> sid
_LOGIN_SESSIONS_LOCK = threading.Lock()

_QR_STORE: dict[str, tuple[bytes, float, str]] = {}  # qr_id -> (png_bytes, exp, uid)
_QR_STORE_LOCK = threading.Lock()

_URL_EXTRACT_RE = re.compile(r"https://[^\s\"'<>)\]]+")
_QR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _get_user_lock(user_id: str) -> asyncio.Lock:
    uid = normalize_user_uuid(user_id)
    with _USER_LOCKS_GUARD:
        lock = _USER_LOCKS.get(uid)
        if lock is None:
            lock = asyncio.Lock()
            _USER_LOCKS[uid] = lock
        return lock


def get_user_wecom_sandbox_dir(user_id: str | UUID) -> Path:
    """返回指定用户独占的企业微信 CLI 物理隔离目录，确保不越出 cli_vault/wecom 根目录。"""
    uid = normalize_user_uuid(user_id)
    base = (get_cli_vault_root() / _PROVIDER).resolve()
    base.mkdir(parents=True, exist_ok=True)
    user_dir = (base / uid).resolve()
    if base not in user_dir.parents:
        raise ValueError("企业微信沙箱路径校验失败")
    for sub in ("config", "home", "logs"):
        sub_dir = user_dir / sub
        sub_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(user_dir, 0o700)
                os.chmod(sub_dir, 0o700)
            except OSError:
                pass
    return user_dir


def build_wecom_subprocess_env(user_id: str | UUID) -> dict[str, str]:
    """
    构建指定用户独占的 wecom-cli 子进程环境变量：
    - 强制隔离 WECOM_CLI_CONFIG_DIR / WECOM_CLI_LOG_DIR / HOME / USERPROFILE / XDG_CONFIG_HOME；
    - 清除宿主机环境可能注入的 WECOM_CLI_ACCESS_TOKEN / WECOM_CLI_ADDITIONAL_HEADERS 防止跨用户泄露。
    """
    user_dir = get_user_wecom_sandbox_dir(user_id)
    env = dict(os.environ)
    for k in (
        "WECOM_CLI_ACCESS_TOKEN",
        "WECOM_CLI_ADDITIONAL_HEADERS",
    ):
        env.pop(k, None)

    cfg_dir = str(user_dir / "config")
    home_dir = str(user_dir / "home")
    log_dir = str(user_dir / "logs")

    env["WECOM_CLI_CONFIG_DIR"] = cfg_dir
    env["WECOM_CLI_LOG_DIR"] = log_dir
    env["HOME"] = home_dir
    env["USERPROFILE"] = home_dir
    env["XDG_CONFIG_HOME"] = cfg_dir
    env["NO_COLOR"] = "1"
    env["FORCE_COLOR"] = "0"
    return env


def _pack_wecom_sandbox_sync(user_dir: Path) -> bytes:
    """将用户沙箱内 config/ 目录的加密凭据文件（credentials.enc / .encryption_key 等）打包为 tar.gz。"""
    cfg_dir = user_dir / "config"
    if not cfg_dir.exists():
        return b""
    buf = io.BytesIO()
    total_written = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for fpath in sorted(cfg_dir.rglob("*")):
            if not fpath.is_file() or fpath.is_symlink():
                continue
            rel_in_cfg = fpath.relative_to(cfg_dir)
            if rel_in_cfg.parts and rel_in_cfg.parts[0] == "config":
                continue
            if fpath.name.endswith(".lock") or fpath.name.endswith(".tmp") or fpath.name.startswith(".doctor"):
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


def _unpack_wecom_sandbox_sync(user_dir: Path, raw_tar_gz: bytes) -> None:
    """安全解压企业微信加密凭据包至 config/（严防路径穿越、符号链接与 Windows 目录锁嵌套）。"""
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
                if ".." in parts or not norm_name.startswith("config/"):
                    continue
                if len(parts) >= 2 and parts[0] == parts[1]:
                    continue
                target = (staging / norm_name).resolve()
                if staging.resolve() not in target.parents:
                    raise ValueError(f"企业微信凭据包条目越出隔离目录: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is not None:
                    target.write_bytes(extracted.read())
                    if sys.platform != "win32":
                        try:
                            os.chmod(target, 0o600)
                        except OSError:
                            pass
        dst = base_resolved / "config"
        src = staging / "config"
        dst.mkdir(parents=True, exist_ok=True)
        nested_dup = dst / "config"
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


def _parse_wecom_auth_show(stdout_text: str) -> dict[str, Any]:
    """解析 `wecom-cli auth show` / `auth show --status` 输出（兼容纯文本与 JSON）。"""
    cleaned = (stdout_text or "").strip()
    lowered = cleaned.lower()
    if not cleaned:
        return {"authenticated": False, "accountLabel": "", "orgName": "", "corpId": "", "externalUserId": ""}

    if cleaned.startswith("{"):
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                status_str = str(obj.get("status") or "").lower()
                authed = bool(
                    obj.get("authenticated")
                    or obj.get("authorized")
                    or (status_str in ("authorized", "authenticated", "connected", "valid", "ok"))
                )
                bot_id = str(obj.get("bot_id") or obj.get("botId") or obj.get("aibot_id") or "").strip()
                corp_id = str(obj.get("corp_id") or obj.get("corpId") or "").strip()
                org_name = str(obj.get("corp_name") or obj.get("corpName") or "").strip()
                label = " · ".join(p for p in (org_name, f"Bot {bot_id[:8]}…" if len(bot_id) > 8 else bot_id) if p)
                return {
                    "authenticated": authed,
                    "accountLabel": label[:160],
                    "orgName": org_name[:160],
                    "corpId": corp_id[:128],
                    "externalUserId": bot_id[:128],
                }
        except json.JSONDecodeError:
            pass

    if "unauthorized" in lowered or "未授权" in cleaned or "未配置" in cleaned:
        return {"authenticated": False, "accountLabel": "", "orgName": "", "corpId": "", "externalUserId": ""}

    authed = any(k in lowered for k in ("authorized", "authenticated", "bot_id", "bot id", "已授权", "已配置"))
    m_bot = re.search(r"bot[_\s-]*id\s*[:：=]\s*([A-Za-z0-9_.-]+)", cleaned, re.IGNORECASE)
    m_corp = re.search(r"corp[_\s-]*id\s*[:：=]\s*([A-Za-z0-9_.-]+)", cleaned, re.IGNORECASE)
    bot_id = m_bot.group(1).strip() if m_bot else ""
    corp_id = m_corp.group(1).strip() if m_corp else ""
    label = f"企微智能机器人 ({bot_id[:10]}…)" if len(bot_id) > 10 else (f"企微智能机器人 ({bot_id})" if bot_id else ("已授权企业微信" if authed else ""))
    return {
        "authenticated": authed,
        "accountLabel": label[:160],
        "orgName": "",
        "corpId": corp_id[:128],
        "externalUserId": bot_id[:128],
    }


async def hydrate_user_wecom_sandbox(user_id: str | UUID) -> dict[str, Any] | None:
    """若数据库存在该用户的加密企业微信凭据包且本地缺失/过期，按用户 AAD 解密还原至其专属目录。"""
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_wecom_sandbox_dir(uid)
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
        logger.debug("hydrate_user_wecom_sandbox skipped (DB unavailable): %s", exc)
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
            await asyncio.to_thread(_unpack_wecom_sandbox_sync, user_dir, raw_tar)
            marker_file.write_text(db_sha, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to hydrate WeCom sandbox for user %s: %s", uid[:8], exc)

    return {
        "status": str(row["status"] or "disconnected"),
        "accountLabel": str(row["account_label"] or ""),
        "orgName": str(row["org_name"] or ""),
        "corpId": str(row["corp_id"] or ""),
        "externalUserId": str(row["external_user_id"] or ""),
        "lastVerifiedAt": row["last_verified_at"].isoformat() if row["last_verified_at"] else None,
        "updatedAt": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


async def persist_user_wecom_sandbox(
    user_id: str | UUID,
    *,
    auth_show_text: str | None = None,
    force_status: str | None = None,
) -> dict[str, Any]:
    """将用户隔离沙箱内的企业微信凭据目录加密压缩并幂等写入 user_cli_bindings。"""
    uid = normalize_user_uuid(user_id)
    user_dir = get_user_wecom_sandbox_dir(uid)
    marker_file = user_dir / ".bundle_sha256"

    raw_tar = await asyncio.to_thread(_pack_wecom_sandbox_sync, user_dir)
    identity = _parse_wecom_auth_show(auth_show_text or "") if auth_show_text is not None else None
    status_val = force_status or (
        "connected" if (identity and identity["authenticated"]) else ("disconnected" if not raw_tar else "pending")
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
        logger.warning("persist_user_wecom_sandbox skipped (DB error): %s", exc)

    return {"status": status_val, "bundleSha256": digest, **(identity or {})}


def _expand_wecom_shim(bin_path: Path) -> list[str]:
    """Windows 下优先从 npm shim 解析直连原生 Rust 二进制 wecom-cli.exe，避开 cmd.exe 批处理注入。"""
    suffix = bin_path.suffix.lower()
    if suffix in (".cmd", ".bat", ".ps1"):
        pkg_root = bin_path.parent / "node_modules" / "@wecom" / "cli"
        for native in (
            pkg_root / "node_modules" / "@wecom" / "cli-win32-x64" / "bin" / "wecom-cli.exe",
            bin_path.parent / "node_modules" / "@wecom" / "cli-win32-x64" / "bin" / "wecom-cli.exe",
        ):
            if native.exists():
                return [str(native)]
        js_entry = pkg_root / "bin" / "wecom.js"
        if js_entry.exists():
            node_bin = shutil.which("node") or "node"
            return [node_bin, str(js_entry)]
    return [str(bin_path)]


def resolve_wecom_cli_command() -> list[str] | None:
    """跨平台解析本机 wecom-cli 原生可执行文件路径（绝不使用 shell=True）。"""
    settings = get_settings()
    configured = (settings.wecom_cli_bin or "").strip()
    if configured:
        p = Path(configured)
        if p.exists():
            return _expand_wecom_shim(p)

    # Windows 优先直接定位 npm 安装的原生 Rust 可执行文件
    appdata = os.environ.get("APPDATA")
    if sys.platform == "win32" and appdata:
        for native in (
            Path(appdata) / "npm" / "node_modules" / "@wecom" / "cli" / "node_modules" / "@wecom" / "cli-win32-x64" / "bin" / "wecom-cli.exe",
            Path(appdata) / "npm" / "node_modules" / "@wecom" / "cli-win32-x64" / "bin" / "wecom-cli.exe",
        ):
            if native.exists():
                return [str(native)]

    for candidate in ("wecom-cli", "wecom-cli.exe", "wecom-cli.cmd"):
        found = shutil.which(candidate)
        if found:
            return _expand_wecom_shim(Path(found))

    for fp in (
        Path("/usr/local/bin/wecom-cli"),
        Path("/usr/bin/wecom-cli"),
        Path.home() / ".local" / "bin" / ("wecom-cli.exe" if sys.platform == "win32" else "wecom-cli"),
    ):
        if fp.exists():
            return [str(fp)]
    return None


def normalize_wecom_argv(args: list[str] | None = None, command: str | None = None) -> list[str]:
    """将结构化 args 数组或命令字符串规范化为纯净参数列表（自动剔除前缀 wecom-cli）。"""
    tokens: list[str] = []
    if args:
        tokens = [str(a).strip() for a in args if str(a).strip() != ""]
    elif command and command.strip():
        tokens = shlex.split(command.strip(), posix=True)

    if tokens and tokens[0].lower() in ("wecom-cli", "wecom-cli.exe", "wecom-cli.cmd", "wecom"):
        tokens = tokens[1:]
    return tokens


def validate_wecom_cli_args(argv: list[str]) -> tuple[bool, str | None]:
    """严格校验 wecom-cli 参数安全性，阻断交互式认证修改、非法控制字符及超长参数。"""
    if not argv:
        return False, "缺少企业微信命令参数，例如 ['auth', 'show'] 或 ['calendar', 'schedules', 'list']。"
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
        return False, f"安全策略禁止通过智能体执行 `wecom-cli {first}` 管理或凭据类命令。"

    if first == "auth":
        if len(argv) == 1:
            return False, "请明确指定 auth 子命令，普通命令仅支持 `auth show` 或 `auth --help`。"
        sub = argv[1].lower()
        if sub not in ("show", "--help", "-h"):
            return False, f"安全策略禁止直接执行 `auth {sub}`，请通过受控扫码授权流程绑定或解绑企业微信。"

    return True, None


def is_wecom_cli_readonly(argv: list[str]) -> bool:
    """保守判定 wecom-cli 命令是否只读；任何写入/发消息/编辑/删除及未知命令一律返回 False 走审批闸门。"""
    if not argv:
        return False

    lower_tokens = [t.lower() for t in argv]
    if any(t in ("--help", "-h", "--version", "-V", "--doc", "--schema") for t in argv):
        return True
    if has_standalone_dry_run_flag(argv):
        return True

    first = lower_tokens[0]
    if first in _READONLY_TOP_COMMANDS:
        return True
    if first == "auth" and len(lower_tokens) >= 2 and lower_tokens[1] == "show":
        return True

    positional: list[str] = []
    for tok in lower_tokens:
        if tok.startswith("-") or tok.startswith("{") or tok.startswith("["):
            if len(positional) >= 2:
                break
            continue
        positional.append(tok)
        if len(positional) >= 4:
            break
    if len(positional) < 2:
        return False

    for seg in positional[1:4]:
        parts = re.split(r"[-_.]", seg)
        if any(seg == h or h in parts for h in _WRITE_HINTS):
            return False

    leaf = positional[-1]
    if leaf in _READONLY_LEAF_VERBS:
        return True
    if any(leaf.endswith(suf) for suf in ("_list", "-list", "_get", "-get", "_search", "-search", "_info", "-info", "_detail", "-detail")):
        return True
    return False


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


async def run_wecom_cli_subprocess(
    user_id: str | UUID,
    argv: list[str],
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """在指定用户独占隔离沙箱内安全执行 wecom-cli 子进程（shell=False）。"""
    try:
        uid = normalize_user_uuid(user_id)
    except ValueError as exc:
        return {"ok": False, "exitCode": -1, "argv": argv, "error": str(exc)}

    ok_args, err_msg = validate_wecom_cli_args(argv)
    if not ok_args:
        return {"ok": False, "exitCode": -1, "argv": argv, "error": err_msg}

    exec_prefix = resolve_wecom_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "exitCode": -1,
            "argv": argv,
            "error": "当前服务环境尚未安装企业微信命令行工具（wecom-cli），请联系管理员启用后再试。",
        }

    settings = get_settings()
    timeout = float(timeout_seconds if timeout_seconds is not None else settings.wecom_cli_timeout_seconds)
    timeout = max(5.0, min(timeout, 60.0))

    lock = _get_user_lock(uid)
    async with lock:
        await hydrate_user_wecom_sandbox(uid)
        user_dir = get_user_wecom_sandbox_dir(uid)
        env = build_wecom_subprocess_env(uid)
        before_marker = (user_dir / ".bundle_sha256").read_text(encoding="utf-8").strip() if (user_dir / ".bundle_sha256").exists() else ""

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
                "error": f"企业微信命令执行超时（>{timeout:.0f}s），请缩小查询范围或稍后重试。",
            }
        except Exception as exc:
            return {
                "ok": False,
                "exitCode": -1,
                "argv": argv,
                "error": f"启动企业微信命令失败: {type(exc).__name__}: {exc}",
            }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        stdout_text = (completed.stdout or b"").decode("utf-8", errors="replace")
        stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        parsed_json, raw_out = _parse_cli_output(stdout_text)
        exit_code = int(completed.returncode)

        # 凭据文件变化时同步加密回写数据库
        try:
            after_tar = await asyncio.to_thread(_pack_wecom_sandbox_sync, user_dir)
            after_sha = hashlib.sha256(after_tar).hexdigest() if after_tar else ""
            if after_sha and after_sha != before_marker:
                show_hint = stdout_text if (len(argv) >= 2 and argv[0].lower() == "auth" and argv[1].lower() == "show") else None
                await persist_user_wecom_sandbox(uid, auth_show_text=show_hint)
        except Exception as exc:
            logger.debug("Post-exec WeCom sandbox sync skipped: %s", exc)

    combined = (stdout_text + "\n" + stderr_text).lower()
    needs_login = any(
        k in combined
        for k in ("unauthorized", "未授权", "未配置", "credentials.enc", "auth init", "not configured", "access_token")
    ) and (exit_code != 0 or "unauthorized" in combined)

    result: dict[str, Any] = {
        "ok": exit_code == 0,
        "exitCode": exit_code,
        "argv": argv,
        "readonly": is_wecom_cli_readonly(argv),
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
        err_msg_str = (
            (parsed_json.get("errmsg") or parsed_json.get("error") or parsed_json.get("message"))
            if isinstance(parsed_json, dict)
            else None
        )
        result["error"] = (
            (str(err_msg_str) if err_msg_str else None)
            or stderr_text[:400]
            or raw_out[:400]
            or f"企业微信命令退出码 {exit_code}"
        )
    return result


# =============================================================================
# 企业微信二维码 PNG 存储（优先使用 wecom-cli 原生输出，缺失时 segno 兜底）
# =============================================================================


def _purge_expired_qr_codes() -> None:
    now = time.time()
    with _QR_STORE_LOCK:
        expired = [k for k, (_b, exp, _uid) in _QR_STORE.items() if exp <= now]
        for k in expired:
            _QR_STORE.pop(k, None)


def purge_user_wecom_qr_codes(user_id: str | UUID) -> None:
    uid = normalize_user_uuid(user_id)
    with _QR_STORE_LOCK:
        targets = [k for k, (_b, _exp, owner) in _QR_STORE.items() if owner == uid]
        for k in targets:
            _QR_STORE.pop(k, None)


def store_wecom_qr_png(user_id: str | UUID, *, png_bytes: bytes | None = None, url: str = "") -> dict[str, str]:
    uid = normalize_user_uuid(user_id)
    _purge_expired_qr_codes()
    final_png = png_bytes if (png_bytes and png_bytes.startswith(b"\x89PNG")) else None
    if final_png is None and url.strip():
        qr = segno.make(url.strip(), error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=6, border=3, dark="#111827", light="#ffffff")
        final_png = buf.getvalue()
    if final_png is None:
        return {}
    qr_id = secrets.token_urlsafe(24)
    with _QR_STORE_LOCK:
        _QR_STORE[qr_id] = (final_png, time.time() + _QR_TTL_SECONDS, uid)
    qr_url = f"/api/v1/agent/wecom-qr/{qr_id}.png"
    return {
        "qrId": qr_id,
        "qrImageUrl": qr_url,
        "markdownQr": f"![企业微信扫码授权二维码]({qr_url})",
    }


def get_wecom_qr_png_bytes(qr_id: str) -> bytes | None:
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
# 非阻塞按用户隔离的企业微信扫码授权、状态查询与彻底解绑
# =============================================================================


def _terminate_existing_user_login(user_id: str) -> None:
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


def _snapshot_public_login_session(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not state:
        return None
    return {
        "sessionId": state.get("sessionId"),
        "status": state.get("status"),
        "verificationUrl": state.get("verificationUrl"),
        "expiresIn": state.get("expiresIn"),
        "qrImageUrl": state.get("qrImageUrl"),
        "markdownQr": state.get("markdownQr"),
        "startedAt": state.get("startedAt"),
        "exitCode": state.get("exitCode"),
        "error": state.get("error"),
    }


async def start_wecom_user_login(user_id: str | UUID) -> dict[str, Any]:
    """
    为当前已登录用户发起非阻塞企业微信扫码授权：
    - 运行在用户独占沙箱（WECOM_CLI_CONFIG_DIR + WECOM_CLI_LOG_DIR + HOME）；
    - 执行 `wecom-cli auth init --noninteractive --no-browser --output-qrcode <tmp>`；
    - 捕获官方二维码 PNG 与扫码链接返回前端；后台持续等待扫码并在确认后自动加密入库。
    """
    uid = normalize_user_uuid(user_id)
    exec_prefix = resolve_wecom_cli_command()
    if not exec_prefix:
        return {
            "ok": False,
            "error": "当前服务环境尚未安装企业微信命令行工具（wecom-cli），无法发起扫码授权。",
        }

    loop = asyncio.get_running_loop()
    _terminate_existing_user_login(uid)
    purge_user_wecom_qr_codes(uid)

    env = build_wecom_subprocess_env(uid)
    session_id = secrets.token_hex(8)
    tmp_qr_dir = Path(tempfile.mkdtemp(prefix=f"hirejudge_wecom_qr_{session_id}_"))
    qr_file = tmp_qr_dir / "qr.png"
    cmd = [
        *exec_prefix,
        "auth",
        "init",
        "--noninteractive",
        "--no-browser",
        "--output-qrcode",
        "qr.png",
    ]

    def _launch_and_capture() -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
            "cwd": str(tmp_qr_dir),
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

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    collected_lines.append(line)
                    state["outputTail"] = "\n".join(collected_lines[-20:])[:1500]
                    if state["verificationUrl"] is None:
                        m = _URL_EXTRACT_RE.search(line)
                        if m:
                            state["verificationUrl"] = m.group(0).rstrip(".,;)")
                    if qr_file.exists() and qr_file.stat().st_size > 100:
                        ready_ev.set()
                    elif state["verificationUrl"] and "等待扫码" in line:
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
                        purge_user_wecom_qr_codes(uid)
                        show_out = ""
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
                            st_proc = subprocess.run([*exec_prefix, "auth", "show"], **st_kwargs)
                            show_out = (st_proc.stdout or b"").decode("utf-8", errors="replace")
                        except Exception:
                            show_out = ""
                        try:
                            fut = asyncio.run_coroutine_threadsafe(
                                persist_user_wecom_sandbox(uid, auth_show_text=show_out, force_status="connected"),
                                loop,
                            )
                            fut.result(timeout=15)
                        except Exception as exc:
                            logger.warning("Background WeCom credential persist failed for %s: %s", uid[:8], exc)
                    else:
                        state["status"] = "failed"
                        state["error"] = state["outputTail"][-300:] or f"授权未完成（退出码 {proc.returncode}）"
                shutil.rmtree(tmp_qr_dir, ignore_errors=True)
                ready_ev.set()

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        ready_ev.wait(timeout=15.0)

        png_bytes = qr_file.read_bytes() if qr_file.exists() else None
        v_url = state.get("verificationUrl") or ""
        if not png_bytes and not v_url:
            _terminate_existing_user_login(uid)
            shutil.rmtree(tmp_qr_dir, ignore_errors=True)
            return {
                "ok": False,
                "sessionId": session_id,
                "status": state["status"],
                "error": "未能在 15 秒内获取到企业微信授权二维码，请检查服务器外网连通性或稍后重试。",
                "outputTail": state["outputTail"],
            }

        qr_meta = store_wecom_qr_png(uid, png_bytes=png_bytes, url=v_url)
        state["qrImageUrl"] = qr_meta.get("qrImageUrl")
        state["markdownQr"] = qr_meta.get("markdownQr")
        return {
            "ok": True,
            "mode": "login_start",
            "sessionId": session_id,
            "verificationUrl": v_url,
            "expiresIn": 300,
            **qr_meta,
            "instructions": (
                "请使用手机企业微信扫描上方二维码（或点击授权链接完成机器人创建与授权）；"
                "确认后几秒内即自动生效，可回复「已扫码」查看绑定状态并继续操作。"
            ),
        }

    return await asyncio.to_thread(_launch_and_capture)


async def get_wecom_user_status(
    user_id: str | UUID,
    *,
    session_id: str = "",
) -> dict[str, Any]:
    """查询指定用户的企业微信独立绑定状态与挂起扫码进度（严格按 user_id 隔离）。"""
    uid = normalize_user_uuid(user_id)
    installed = resolve_wecom_cli_command() is not None
    db_meta = await hydrate_user_wecom_sandbox(uid)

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

    show_res = await run_wecom_cli_subprocess(uid, ["auth", "show"], timeout_seconds=12)
    raw_out = str(show_res.get("stdout") or "")
    identity = _parse_wecom_auth_show(raw_out)
    connected = bool(show_res.get("ok") and identity["authenticated"])

    if connected:
        await persist_user_wecom_sandbox(uid, auth_show_text=raw_out, force_status="connected")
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
        "authStatus": show_res.get("json") if show_res.get("json") is not None else raw_out,
    }


async def logout_wecom_user(user_id: str | UUID) -> dict[str, Any]:
    """彻底解绑并清空当前用户的企业微信独立沙箱与数据库加密凭据（不影响任何其他用户）。"""
    uid = normalize_user_uuid(user_id)
    _terminate_existing_user_login(uid)
    purge_user_wecom_qr_codes(uid)

    with _LOGIN_SESSIONS_LOCK:
        stale_keys = [k for k in _PENDING_LOGIN_SESSIONS if k.startswith(f"{uid}:")]
        for k in stale_keys:
            _PENDING_LOGIN_SESSIONS.pop(k, None)

    lock = _get_user_lock(uid)
    async with lock:
        user_dir = get_user_wecom_sandbox_dir(uid)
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
            logger.warning("logout_wecom_user DB cleanup failed for %s: %s", uid[:8], exc)

    return {
        "ok": True,
        "disconnected": True,
        "message": "已断开当前账号的企业微信连接并彻底清除个人凭据缓存。",
    }
