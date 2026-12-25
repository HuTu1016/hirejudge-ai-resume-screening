"""
飞书命令行工具（lark-cli）受控执行器：
1. 跨平台解析本机 lark-cli 可执行入口（Windows 下优先直连 node + @larksuite/cli/scripts/run.js，
   彻底避免 cmd.exe 批处理注入与中文参数编码异常）；
2. 严禁 shell=True，所有参数以 argv 列表安全传递；
3. 拦截危险认证/配置变更命令（如 auth login / auth logout / config / upgrade），允许 auth status 与业务命令；
4. 精确区分只读查询与写入操作：只读命令直接执行，写操作统一交由 OmniSupervisor 的 submit_action 权限闸门审批。
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from uuid import uuid4

from core.config import get_settings

# 严禁通过智能体对话触发的交互式或凭据篡改子命令
_BLOCKED_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "config",
        "upgrade",
        "update",
        "uninstall",
        "login",
        "logout",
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
    }
)

# 明确属于只读操作的子命令关键词（保守白名单；未命中一律按 WRITE_EXTERNAL 走审批闸门）
_READONLY_TOP_COMMANDS: frozenset[str] = frozenset(
    {
        "schema",
        "version",
        "help",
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
        "describe",
        "inspect",
        "view",
        "check",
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
    "+diff",
    "+check",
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
)

_MAX_OUTPUT_CHARS = 12000
_HEADLESS_INIT_DONE = False

# 短时效二维码 PNG 内存缓存：{qr_id: (png_bytes, expires_at)}，默认 10 分钟过期
_QR_STORE: dict[str, tuple[bytes, float]] = {}
_QR_TTL_SECONDS = 600.0

# 挂起的 Device Flow 登录：{thread_id: {"device_code": ..., "created_at": ...}}
_PENDING_DEVICE_CODES: dict[str, dict[str, Any]] = {}

# 后台正在等待扫码建应用的 config init --new 会话：{session_id: {...}}
_INIT_SESSIONS: dict[str, dict[str, Any]] = {}

_URL_EXTRACT_RE = re.compile(r"https://[^\s\"'<>)\]]+")
_QR_ID_RE = re.compile(r"^[a-f0-9-]{8,64}$", re.IGNORECASE)


def _build_lark_subprocess_env() -> dict[str, str]:
    """构建 lark-cli 子进程环境变量，确保云端非 root 容器 HOME 可写。"""
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    env.setdefault("FORCE_COLOR", "0")
    home_dir = env.get("HOME") or ""
    if sys.platform != "win32" and (not home_dir or not os.access(home_dir, os.W_OK)):
        fallback_home = Path("/tmp/lark-cli-home")
        fallback_home.mkdir(parents=True, exist_ok=True)
        env["HOME"] = str(fallback_home)
    return env


def _ensure_headless_lark_config_sync(exec_prefix: list[str], env: dict[str, str]) -> None:
    """
    云端无头容器（如魔搭创空间）自动初始化飞书 Bot 身份：
    若环境变量配置了 LARK_APP_ID 与 LARK_APP_SECRET，且本机尚未初始化配置，
    通过 stdin 安全注入 App Secret（绝不暴露在命令行参数或日志中）。
    """
    global _HEADLESS_INIT_DONE
    if _HEADLESS_INIT_DONE:
        return

    settings = get_settings()
    app_id = (settings.lark_app_id or "").strip()
    app_secret = (settings.lark_app_secret or "").strip()
    brand = (settings.lark_brand or "feishu").strip() or "feishu"
    if not app_id or not app_secret:
        _HEADLESS_INIT_DONE = True
        return

    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "timeout": 15,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        status_proc = subprocess.run([*exec_prefix, "auth", "status"], **kwargs)
        if status_proc.returncode == 0 and app_id in (status_proc.stdout or b"").decode("utf-8", errors="ignore"):
            _HEADLESS_INIT_DONE = True
            return

        init_proc = subprocess.run(
            [*exec_prefix, "config", "init", "--app-id", app_id, "--app-secret-stdin", "--brand", brand, "--force-init"],
            input=(app_secret + "\n").encode("utf-8"),
            **kwargs,
        )
        if init_proc.returncode == 0:
            _HEADLESS_INIT_DONE = True
    except Exception:
        # 初始化失败不抛出未捕获异常，交由后续实际命令返回明确错误提示
        pass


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
    """校验 lark-cli 参数安全性，阻断交互式登录、登出、配置修改与非法控制字符。"""
    if not argv:
        return False, "缺少 lark-cli 命令参数，例如 ['auth', 'status'] 或 ['calendar', '+agenda']。"
    if len(argv) > 64:
        return False, "命令参数数量超过安全上限（64）。"

    for tok in argv:
        if "\x00" in tok:
            return False, "命令参数包含非法空字节。"

    first = argv[0].lower()
    if first in _BLOCKED_TOP_COMMANDS:
        return False, f"安全策略禁止通过智能体执行 `lark-cli {first}` 管理/凭据类命令。"

    if first == "auth":
        if len(argv) == 1:
            return False, "请明确指定 auth 子命令，仅允许 `auth status` 或 `auth --help`。"
        sub = argv[1].lower()
        if sub in _BLOCKED_AUTH_SUBCOMMANDS or (sub not in ("status", "--help", "-h")):
            return False, f"安全策略仅允许 `lark-cli auth status` 查询认证状态，禁止执行 `auth {sub}`。"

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

    first = lower_tokens[0]
    if first in _READONLY_TOP_COMMANDS:
        return True
    if first == "auth" and len(lower_tokens) >= 2 and lower_tokens[1] == "status":
        return True

    # 显式 HTTP Method 指定非 GET（如 lark-cli api ... --method POST）一律判为写操作
    for idx, tok in enumerate(lower_tokens):
        if tok in ("-x", "--method") and idx + 1 < len(lower_tokens):
            if lower_tokens[idx + 1] not in ("get", "head", "options"):
                return False
        if tok.startswith("--method="):
            if tok.split("=", 1)[1] not in ("get", "head", "options"):
                return False

    # 检查位置子命令（忽略以 - 开头的选项及紧随选项的值）
    positional = [t for t in lower_tokens[1:] if not t.startswith("-")]
    if not positional:
        return False

    # 如果任何位置子命令包含明显的写操作语义，立即判为写操作
    for p in positional[:3]:
        clean = p.lstrip("+")
        if any(clean == h or clean.startswith(f"{h}-") or clean.endswith(f"-{h}") or f"-{h}-" in clean for h in _WRITE_HINTS):
            return False

    # 命中只读 + 快捷命令或常规只读动词
    for p in positional[:3]:
        if p.startswith("+") and any(p == pref or p.startswith(f"{pref}-") for pref in _READONLY_PLUS_PREFIXES):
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

    # 优先查找可执行文件或 npm 全局 shim
    for candidate in ("lark-cli", "lark-cli.cmd", "lark-cli.exe"):
        found = shutil.which(candidate)
        if found:
            return _expand_shim_to_exec(Path(found))

    # 兜底检查 Windows 默认 npm 全局安装目录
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
    argv: list[str],
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """安全异步执行 lark-cli 子进程（shell=False），返回结构化执行结果。"""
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
            "error": "未在当前服务器环境中检测到 lark-cli，请确认已全局安装 @larksuite/cli 或配置 LARK_CLI_BIN。",
        }

    settings = get_settings()
    timeout = float(timeout_seconds if timeout_seconds is not None else settings.lark_cli_timeout_seconds)
    timeout = max(5.0, min(timeout, 60.0))

    env = _build_lark_subprocess_env()

    def _exec_sync() -> subprocess.CompletedProcess[bytes]:
        _ensure_headless_lark_config_sync(exec_prefix, env)
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": env,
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
            "error": f"lark-cli 执行超时（>{timeout:.0f}s），请缩小查询范围或检查网络连接。",
        }
    except Exception as exc:
        return {
            "ok": False,
            "exitCode": -1,
            "argv": argv,
            "error": f"启动 lark-cli 进程失败: {type(exc).__name__}: {exc}",
        }

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    stdout_text = (completed.stdout or b"").decode("utf-8", errors="replace")
    stderr_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
    parsed_json, raw_out = _parse_cli_output(stdout_text)
    exit_code = int(completed.returncode)

    result: dict[str, Any] = {
        "ok": exit_code == 0,
        "exitCode": exit_code,
        "argv": argv,
        "readonly": is_lark_cli_readonly(argv),
        "latencyMs": latency_ms,
    }
    if parsed_json is not None:
        result["json"] = parsed_json
    if raw_out:
        result["stdout"] = raw_out
    if stderr_text:
        result["stderr"] = stderr_text[:2000]
    if exit_code != 0:
        result["error"] = (
            (parsed_json.get("error") if isinstance(parsed_json, dict) and parsed_json.get("error") else None)
            or stderr_text[:400]
            or raw_out[:400]
            or f"lark-cli 退出码 {exit_code}"
        )
    return result


def _purge_expired_qr_codes() -> None:
    now = time.time()
    expired = [k for k, (_b, exp) in _QR_STORE.items() if exp <= now]
    for k in expired:
        _QR_STORE.pop(k, None)


def get_lark_qr_png_bytes(qr_id: str) -> bytes | None:
    """按 UUID 读取短时效飞书授权二维码 PNG 字节（过期或非法 ID 返回 None）。"""
    cleaned = (qr_id or "").strip().lower()
    if not _QR_ID_RE.match(cleaned):
        return None
    _purge_expired_qr_codes()
    entry = _QR_STORE.get(cleaned)
    if entry is None:
        return None
    png_bytes, exp = entry
    if exp <= time.time():
        _QR_STORE.pop(cleaned, None)
        return None
    return png_bytes


def _generate_qr_png_sync(exec_prefix: list[str], env: dict[str, str], url: str) -> dict[str, str]:
    """调用 lark-cli auth qrcode 将授权链接渲染为 PNG 存入短时效内存，返回 URL 与 Markdown。"""
    _purge_expired_qr_codes()
    qr_id = uuid4().hex
    tmp_dir = Path(tempfile.gettempdir())
    tmp_file = tmp_dir / f"hirejudge_lark_qr_{qr_id}.png"
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "timeout": 15,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run(
            [*exec_prefix, "auth", "qrcode", url, "--output", str(tmp_file), "--size", "280"],
            **kwargs,
        )
        if proc.returncode == 0 and tmp_file.exists():
            png_bytes = tmp_file.read_bytes()
            if png_bytes.startswith(b"\x89PNG"):
                _QR_STORE[qr_id] = (png_bytes, time.time() + _QR_TTL_SECONDS)
                qr_url = f"/api/v1/agent/lark-qr/{qr_id}.png"
                return {
                    "qrId": qr_id,
                    "qrImageUrl": qr_url,
                    "markdownQr": f"![飞书扫码授权二维码]({qr_url})",
                }
    except Exception:
        pass
    finally:
        try:
            tmp_file.unlink(missing_ok=True)
        except Exception:
            pass
    return {}


async def start_lark_init_new() -> dict[str, Any]:
    """
    后台启动 `lark-cli config init --new --force-init`：
    无需手动配置 App ID / App Secret，捕获飞书扫码创建应用链接并生成二维码供用户在对话中扫码。
    """
    exec_prefix = resolve_lark_cli_command()
    if not exec_prefix:
        return {"ok": False, "error": "未在当前服务器环境中检测到 lark-cli。"}

    global _HEADLESS_INIT_DONE
    _HEADLESS_INIT_DONE = True

    env = _build_lark_subprocess_env()
    session_id = uuid4().hex[:12]

    def _launch_and_capture() -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen([*exec_prefix, "config", "init", "--new", "--force-init"], **kwargs)
        collected_lines: list[str] = []
        found_url: dict[str, str | None] = {"url": None}
        url_ready = threading.Event()
        state: dict[str, Any] = {
            "sessionId": session_id,
            "status": "awaiting_scan",
            "startedAt": time.time(),
            "verificationUrl": None,
            "exitCode": None,
            "outputTail": "",
        }
        _INIT_SESSIONS[session_id] = state

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    collected_lines.append(line)
                    state["outputTail"] = "\n".join(collected_lines[-20:])[:1500]
                    if found_url["url"] is None:
                        m = _URL_EXTRACT_RE.search(line)
                        if m:
                            found_url["url"] = m.group(0).rstrip(".,;)")
                            state["verificationUrl"] = found_url["url"]
                            url_ready.set()
            finally:
                try:
                    proc.wait(timeout=300)
                except subprocess.TimeoutExpired:
                    proc.kill()
                state["exitCode"] = proc.returncode
                state["status"] = "completed" if proc.returncode == 0 else "failed"
                if proc.returncode == 0:
                    global _HEADLESS_INIT_DONE
                    _HEADLESS_INIT_DONE = True
                url_ready.set()

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        url_ready.wait(timeout=15.0)

        url = found_url["url"]
        if not url:
            return {
                "ok": False,
                "sessionId": session_id,
                "status": state["status"],
                "error": "未能在 15 秒内获取到飞书扫码建应用链接，请检查服务器外网连通性或重试。",
                "outputTail": state["outputTail"],
            }

        qr_meta = _generate_qr_png_sync(exec_prefix, env, url)
        return {
            "ok": True,
            "mode": "init_new",
            "sessionId": session_id,
            "verificationUrl": url,
            **qr_meta,
            "instructions": (
                "请使用手机飞书扫描上方二维码（或直接点击授权链接）创建并绑定应用；"
                "完成后在对话中回复“已扫码”即可继续检查状态并登录个人账号。"
            ),
        }

    return await asyncio.to_thread(_launch_and_capture)


async def get_lark_init_status(session_id: str = "") -> dict[str, Any]:
    """查询后台扫码创建应用（init_new）的进度与当前 lark-cli auth status。"""
    sid = (session_id or "").strip()
    session_info = _INIT_SESSIONS.get(sid) if sid else (
        list(_INIT_SESSIONS.values())[-1] if _INIT_SESSIONS else None
    )
    status_res = await run_lark_cli_subprocess(["auth", "status"], timeout_seconds=15)
    return {
        "ok": True,
        "initSession": session_info,
        "authStatus": status_res.get("json") or status_res.get("stdout") or status_res.get("error"),
    }


async def start_lark_user_login(thread_id: str, domains: str = "all") -> dict[str, Any]:
    """
    非阻塞发起飞书个人账号 Device Flow 扫码授权：
    调用 `lark-cli auth login --no-wait --json --domain <domains>`，生成二维码并返回。
    """
    exec_prefix = resolve_lark_cli_command()
    if not exec_prefix:
        return {"ok": False, "error": "未在当前服务器环境中检测到 lark-cli。"}

    dom = (domains or "all").strip() or "all"
    env = _build_lark_subprocess_env()

    def _run_start() -> dict[str, Any]:
        _ensure_headless_lark_config_sync(exec_prefix, env)
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": env,
            "timeout": 20,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.run(
            [*exec_prefix, "auth", "login", "--no-wait", "--json", "--domain", dom],
            **kwargs,
        )
        stdout_text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        stderr_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        parsed, _ = _parse_cli_output(stdout_text)

        if proc.returncode != 0:
            err_msg = stderr_text or stdout_text or f"退出码 {proc.returncode}"
            needs_init = any(
                k in err_msg.lower()
                for k in ("20002", "invalid_client", "not configured", "no app", "config init")
            )
            return {
                "ok": False,
                "needsInitNew": needs_init,
                "error": err_msg[:500],
                "hint": (
                    "检测到当前飞书应用凭证无效或尚未初始化，请立即调用 lark_cli(auth_action='init_new') 扫码创建并绑定新应用。"
                    if needs_init
                    else "请检查网络连接或重试。"
                ),
            }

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
        if device_code:
            _PENDING_DEVICE_CODES[thread_id] = {
                "device_code": device_code,
                "domains": dom,
                "created_at": time.time(),
            }
            _PENDING_DEVICE_CODES["__latest__"] = _PENDING_DEVICE_CODES[thread_id]

        qr_meta = _generate_qr_png_sync(exec_prefix, env, url) if url else {}
        return {
            "ok": True,
            "mode": "login_start",
            "domains": dom,
            "verificationUrl": url,
            "userCode": data.get("user_code") or data.get("userCode"),
            "expiresIn": data.get("expires_in") or data.get("expiresIn"),
            "hasDeviceCode": bool(device_code),
            **qr_meta,
            "instructions": (
                "请使用手机飞书扫描上方二维码（或点击链接完成授权），授权确认后在对话中回复“已扫码”即可完成登录。"
            ),
        }

    return await asyncio.to_thread(_run_start)


async def complete_lark_user_login(thread_id: str, device_code: str = "") -> dict[str, Any]:
    """完成之前发起的 Device Flow 扫码授权并校验最新登录状态。"""
    exec_prefix = resolve_lark_cli_command()
    if not exec_prefix:
        return {"ok": False, "error": "未在当前服务器环境中检测到 lark-cli。"}

    code = (device_code or "").strip()
    if not code:
        pending = _PENDING_DEVICE_CODES.get(thread_id) or _PENDING_DEVICE_CODES.get("__latest__")
        if pending:
            code = str(pending.get("device_code") or "").strip()

    if not code:
        # 若没有 device_code（例如用户刚扫完 init_new），直接返回当前 auth status
        status_res = await run_lark_cli_subprocess(["auth", "status"], timeout_seconds=15)
        return {
            "ok": bool(status_res.get("ok")),
            "mode": "status_check",
            "authStatus": status_res.get("json") or status_res.get("stdout"),
            "hint": "未找到待完成的个人登录 device_code，已为您查询当前认证状态；如需登录个人账号请调用 auth_action='login_start'。",
        }

    env = _build_lark_subprocess_env()

    def _run_complete() -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": env,
            "timeout": 25,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.run(
            [*exec_prefix, "auth", "login", "--device-code", code, "--json"],
            **kwargs,
        )
        stdout_text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        stderr_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        parsed, _ = _parse_cli_output(stdout_text)
        if proc.returncode != 0:
            return {
                "ok": False,
                "mode": "login_complete",
                "error": (stderr_text or stdout_text or f"退出码 {proc.returncode}")[:500],
                "hint": "如果您尚未在手机飞书点击“确认授权”，请先完成确认后再回复“已扫码”；若二维码已过期请重新发起扫码登录。",
            }
        _PENDING_DEVICE_CODES.pop(thread_id, None)
        return {
            "ok": True,
            "mode": "login_complete",
            "result": parsed if parsed is not None else stdout_text[:1000],
        }

    done = await asyncio.to_thread(_run_complete)
    if done.get("ok"):
        status_res = await run_lark_cli_subprocess(["auth", "status"], timeout_seconds=15)
        done["authStatus"] = status_res.get("json") or status_res.get("stdout")
    return done
