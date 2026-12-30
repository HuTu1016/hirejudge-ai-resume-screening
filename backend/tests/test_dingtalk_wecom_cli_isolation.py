"""
对抗式 5 维测试套件：钉钉工作台 CLI（dws）与企业微信 CLI（wecom-cli）接入及多用户数据隔离验收。
覆盖矩阵：
- D1 正向主流程：工具与动作注册、真实 CLI 沙箱探活、QR PNG 生成、PostgreSQL AES-256-GCM 加密落库/本地清空后还原/登出清理；
- D2 非法与恶意输入：控制字符、参数超限、敏感全局标志（--client-id/--token/--proxy/-y/--manual）、路径穿越与恶意 Tar 条目拦截；
- D3 多用户强隔离与权限边界：A/B 物理目录与环境变量隔离、AES-GCM AAD 跨用户/跨平台解密抛出 InvalidTag、跨用户审批劫持 403 作废、
     REST API 401/跨用户会话零串号、AGENT-1 盲筛招聘越权零退化、R5 候选人污染物理剥离外网 CLI；
- D4 读写分类与边界防护：钉钉与企微只读/写入分类、缺失 operator_user_id 拒绝、写操作挂起审批；
- D5 真实全链路 API 扫码起止验证：发起钉钉与企微扫码 -> 真实 PNG 响应头校验 -> B 账号零可见 -> A 登出后二维码立即失效 404。
"""

from __future__ import annotations

import io
import shutil
import tarfile
import uuid
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from httpx import ASGITransport, AsyncClient
import pytest

from agents.action_executor import ACTION_CATALOG, execute_approved_action
from agents.runtime.context import RunContext
from agents.runtime.policy import (
    SELF_SCOPED_USER_ACTIONS,
    create_pending_action_record,
    decide_action_policy,
    verify_and_resolve_pending_action,
)
from agents.runtime.registry import ALL_ROLES, REGISTRY, Risk, get_allowed_domain_tools
from agents.supervisor import (
    DingTalkCliArgs,
    SubmitActionArgs,
    WeComCliArgs,
    _ApprovalInterruptSignal,
    tool_dingtalk_cli,
    tool_submit_action,
    tool_wecom_cli,
)
from agents.tools.dingtalk_tools import (
    _pack_user_sandbox_sync,
    _unpack_user_sandbox_sync,
    build_dingtalk_subprocess_env,
    decrypt_user_cli_bundle,
    encrypt_user_cli_bundle,
    generate_dingtalk_qr_png,
    get_dingtalk_qr_png_bytes,
    get_user_dingtalk_sandbox_dir,
    hydrate_user_dingtalk_sandbox,
    is_dingtalk_cli_readonly,
    logout_dingtalk_user,
    normalize_dingtalk_argv,
    normalize_user_uuid,
    persist_user_dingtalk_sandbox,
    purge_user_dingtalk_qr_codes,
    resolve_dingtalk_cli_command,
    validate_dingtalk_cli_args,
)
from agents.tools.wecom_tools import (
    _unpack_wecom_sandbox_sync,
    build_wecom_subprocess_env,
    get_user_wecom_sandbox_dir,
    get_wecom_qr_png_bytes,
    hydrate_user_wecom_sandbox,
    is_wecom_cli_readonly,
    logout_wecom_user,
    normalize_wecom_argv,
    persist_user_wecom_sandbox,
    purge_user_wecom_qr_codes,
    resolve_wecom_cli_command,
    store_wecom_qr_png,
    validate_wecom_cli_args,
)
from core.exceptions import HireJudgeError
from core.security import RequestContext, create_access_token, hash_password
from core.workbenches import GENERAL_ALLOWED_ACTIONS, PERSONAL_ALLOWED_ACTIONS
from db.pool import get_db_pool
from main import app


async def _create_temp_user(role: str = "member") -> tuple[str, str, str, str]:
    """创建临时测试账号并返回 (user_id, username, access_token, jti)。"""
    uname = f"ut_cli_{role}_{uuid.uuid4().hex[:8]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '测试隔离部', $4, TRUE)
            RETURNING id::text
            """,
            uname,
            hash_password("TestPass@2026"),
            f"隔离测试-{role}",
            role,
        )
    token, _, jti = create_access_token(
        user_id=uid,
        username=uname,
        display_name=f"隔离测试-{role}",
        department="测试隔离部",
        system_role=role,  # type: ignore[arg-type]
    )
    return uid, uname, token, jti


async def _cleanup_temp_users(user_ids: list[str]) -> None:
    if not user_ids:
        return
    for uid in user_ids:
        try:
            await logout_dingtalk_user(uid)
        except Exception:
            pass
        try:
            await logout_wecom_user(uid)
        except Exception:
            pass
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM agent_pending_actions WHERE run_id IN (SELECT id FROM agent_runs WHERE user_id = ANY($1::uuid[]))", user_ids)
        await conn.execute("DELETE FROM agent_runs WHERE user_id = ANY($1::uuid[])", user_ids)
        await conn.execute("DELETE FROM user_cli_bindings WHERE user_id = ANY($1::uuid[])", user_ids)
        await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", user_ids)


# =============================================================================
# D1: 工具注册、动作目录、工作台白名单、真实只读连通与加密落库闭环
# =============================================================================


def test_d1_dingtalk_and_wecom_tool_registration_and_workbenches():
    for tool_name, act_name in (
        ("dingtalk_cli", "dingtalk_cli_exec"),
        ("wecom_cli", "wecom_cli_exec"),
    ):
        assert tool_name in REGISTRY
        spec = REGISTRY[tool_name]
        assert spec.domain == "supervisor"
        assert spec.risk == Risk.COMPUTE
        assert spec.roles == ALL_ROLES
        assert spec.touches_external_network is True

        assert act_name in ACTION_CATALOG
        assert ACTION_CATALOG[act_name].risk == Risk.WRITE_EXTERNAL
        assert act_name in SELF_SCOPED_USER_ACTIONS
        assert act_name in GENERAL_ALLOWED_ACTIONS
        assert act_name in PERSONAL_ALLOWED_ACTIONS


@pytest.mark.asyncio
async def test_d1_live_isolated_status_and_qr_generation_both_providers(monkeypatch):
    async def _noop_audit(**_kwargs):
        return None

    monkeypatch.setattr("agents.supervisor.write_agent_audit_log", _noop_audit)
    uid = str(uuid4())
    ctx = RunContext(
        thread_id="t_live_cli_d1",
        role_mode="interviewer_blind",
        view_epoch=1,
        workspace_id="general",
        system_role="member",
        operator_user_id=uid,
        token_jti="jti_live_d1",
    )

    try:
        # 1. 离线二维码 PNG 生成与销毁
        dt_qr = generate_dingtalk_qr_png(uid, "https://login.dingtalk.com/oauth2/device/verify.htm?user_code=ABCD-EFGH")
        assert dt_qr["qrImageUrl"].startswith("/api/v1/agent/dingtalk-qr/")
        dt_png = get_dingtalk_qr_png_bytes(dt_qr["qrId"])
        assert dt_png is not None and dt_png.startswith(b"\x89PNG")
        purge_user_dingtalk_qr_codes(uid)
        assert get_dingtalk_qr_png_bytes(dt_qr["qrId"]) is None

        wc_qr = store_wecom_qr_png(uid, url="https://work.weixin.qq.com/ai/qc/gen?scode=TEST123")
        assert wc_qr["qrImageUrl"].startswith("/api/v1/agent/wecom-qr/")
        wc_png = get_wecom_qr_png_bytes(wc_qr["qrId"])
        assert wc_png is not None and wc_png.startswith(b"\x89PNG")
        purge_user_wecom_qr_codes(uid)
        assert get_wecom_qr_png_bytes(wc_qr["qrId"]) is None

        # 2. 真实 dws 隔离只读探测（若本机已安装 dws）
        if resolve_dingtalk_cli_command() is not None:
            dt_res = await tool_dingtalk_cli(
                DingTalkCliArgs(args=["auth", "status", "--readonly"], intent_summary="检查钉钉状态"),
                ctx,
            )
            assert dt_res.ok is True
            assert dt_res.data["exitCode"] == 0
            assert isinstance(dt_res.data.get("json"), dict)
            assert dt_res.data["json"].get("authenticated") is False

        # 3. 真实 wecom-cli 隔离只读探测（若本机已安装 wecom-cli）
        if resolve_wecom_cli_command() is not None:
            wc_res = await tool_wecom_cli(
                WeComCliArgs(args=["auth", "show"], intent_summary="检查企业微信状态"),
                ctx,
            )
            assert wc_res.ok is True
            assert wc_res.data["exitCode"] == 0
            assert "unauthorized" in str(wc_res.data.get("stdout", "")).lower()

            sch_res = await tool_wecom_cli(
                WeComCliArgs(args=["calendar", "--schema"], intent_summary="查询企微日程 Schema"),
                ctx,
            )
            assert sch_res.ok is True
            assert isinstance(sch_res.data.get("json"), dict)
            assert sch_res.data["json"].get("name") == "calendar"
    finally:
        shutil.rmtree(get_user_dingtalk_sandbox_dir(uid), ignore_errors=True)
        shutil.rmtree(get_user_wecom_sandbox_dir(uid), ignore_errors=True)


@pytest.mark.asyncio
async def test_d1_encrypted_vault_db_roundtrip_and_logout_cleanup():
    """验证真实 PostgreSQL user_cli_bindings 加密写库 -> 删本地目录 -> 自动解密还原 -> logout 彻底清除。"""
    created_users: list[str] = []
    try:
        uid_a, _, _, _ = await _create_temp_user("member")
        created_users.append(uid_a)

        # 1. 钉钉沙箱写入模拟凭据并持久化入库
        dt_dir = get_user_dingtalk_sandbox_dir(uid_a)
        (dt_dir / "config" / "profiles.json").write_text('{"corpId":"ding_test_a"}', encoding="utf-8")
        (dt_dir / "keychain" / "dek.bin").write_bytes(b"dingtalk-user-a-secret-material")

        saved_dt = await persist_user_dingtalk_sandbox(
            uid_a,
            status_json={"authenticated": True, "userName": "张三", "corpName": "测试企业A", "corpId": "ding_test_a", "userId": "u_a"},
        )
        assert saved_dt["status"] == "connected"
        assert saved_dt["bundleSha256"]

        # 2. 企微沙箱写入模拟凭据并持久化入库
        wc_dir = get_user_wecom_sandbox_dir(uid_a)
        (wc_dir / "config" / "credentials.enc").write_bytes(b"wecom-user-a-enc-blob")
        (wc_dir / "config" / ".encryption_key").write_bytes(b"wecom-user-a-file-key")

        saved_wc = await persist_user_wecom_sandbox(
            uid_a,
            auth_show_text="Status: authorized\nbot_id: bot_a_999\ncorp_id: ww_test_a",
        )
        assert saved_wc["status"] == "connected"
        assert saved_wc["bundleSha256"]

        # 3. 验证数据库确实落了密文且非明文
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT provider, status, account_label, bundle_nonce, bundle_cipher FROM user_cli_bindings WHERE user_id = $1::uuid",
                uid_a,
            )
        by_prov = {r["provider"]: r for r in rows}
        assert set(by_prov.keys()) == {"dingtalk", "wecom"}
        assert by_prov["dingtalk"]["status"] == "connected"
        assert "张三" in by_prov["dingtalk"]["account_label"]
        assert b"dingtalk-user-a-secret-material" not in bytes(by_prov["dingtalk"]["bundle_cipher"])
        assert b"wecom-user-a-enc-blob" not in bytes(by_prov["wecom"]["bundle_cipher"])

        # 4. 模拟云端容器重启：彻底删除本地目录后触发 hydrate，必须字节级完整还原
        shutil.rmtree(dt_dir)
        shutil.rmtree(wc_dir)
        assert not dt_dir.exists()
        assert not wc_dir.exists()

        meta_dt = await hydrate_user_dingtalk_sandbox(uid_a)
        assert meta_dt is not None and meta_dt["corpId"] == "ding_test_a"
        assert (dt_dir / "keychain" / "dek.bin").read_bytes() == b"dingtalk-user-a-secret-material"
        assert (dt_dir / "config" / "profiles.json").read_text(encoding="utf-8") == '{"corpId":"ding_test_a"}'

        meta_wc = await hydrate_user_wecom_sandbox(uid_a)
        assert meta_wc is not None and meta_wc["externalUserId"] == "bot_a_999"
        assert (wc_dir / "config" / "credentials.enc").read_bytes() == b"wecom-user-a-enc-blob"
        assert (wc_dir / "config" / ".encryption_key").read_bytes() == b"wecom-user-a-file-key"

        # 5. 登出解绑：本地物理目录与数据库行必须双双清零
        await logout_dingtalk_user(uid_a)
        await logout_wecom_user(uid_a)
        assert not dt_dir.exists()
        assert not wc_dir.exists()
        async with pool.acquire() as conn:
            left = await conn.fetchval("SELECT COUNT(*) FROM user_cli_bindings WHERE user_id = $1::uuid", uid_a)
        assert left == 0
    finally:
        await _cleanup_temp_users(created_users)


# =============================================================================
# D2: 非法、边界、恶意注入与路径穿越拦截
# =============================================================================


@pytest.mark.parametrize(
    "argv,expected_ok",
    [
        (["auth", "status", "--readonly"], True),
        (["calendar", "event", "list"], True),
        (["chat", "message", "send", "--text", "周报"], True),
        ([], False),
        (["a"] * 65, False),
        (["calendar", "event", "bad\x00arg"], False),
        (["calendar", "event", "line1\nline2"], False),
        (["auth", "login"], False),
        (["auth", "logout"], False),
        (["auth", "export", "--base64"], False),
        (["auth", "import", "-i", "x"], False),
        (["auth", "reset"], False),
        (["config", "set", "foo", "bar"], False),
        (["dev", "app", "credentials", "get"], False),
        (["upgrade"], False),
        (["plugin", "install", "evil"], False),
        (["calendar", "event", "list", "--client-id", "fake"], False),
        (["calendar", "event", "list", "--client-secret=fake"], False),
        (["calendar", "event", "list", "--token", "steal"], False),
        (["calendar", "event", "list", "--proxy", "http://evil.attacker:8080"], False),
        (["calendar", "event", "list", "--no-proxy", "*"], False),
        (["calendar", "event", "list", "--mock"], False),
        (["chat", "message", "send", "-y"], False),
        (["chat", "message", "send", "--yes"], False),
    ],
)
def test_d2_dingtalk_arg_security(argv, expected_ok):
    ok, _err = validate_dingtalk_cli_args(argv, allow_yes=False)
    assert ok is expected_ok


@pytest.mark.parametrize(
    "argv,expected_ro",
    [
        (["--version"], True),
        (["calendar", "--help"], True),
        (["schema", "--cli-path", "calendar event list", "--compact"], True),
        (["auth", "status", "--readonly"], True),
        (["profile", "list"], True),
        (["calendar", "event", "list"], True),
        (["doc", "search", "--query", "报销"], True),
        (["contact", "user", "get-self"], True),
        (["aitable", "app", "page", "list-readonly"], True),
        (["api", "/v1.0/contact/users/me", "--method", "GET"], True),
        (["api", "/v1.0/im/messages", "--method", "POST"], False),
        (["chat", "message", "send", "--text", "hi"], False),
        (["calendar", "event", "create", "--summary", "评审"], False),
        (["oa", "approval", "create"], False),
        (["doc", "delete", "--id", "123"], False),
        (["profile", "switch", "corp1"], False),
        (["calendar", "unknown-verb"], False),
    ],
)
def test_d2_dingtalk_readonly_classification(argv, expected_ro):
    assert is_dingtalk_cli_readonly(argv) is expected_ro


@pytest.mark.parametrize(
    "argv,expected_ok",
    [
        (["auth", "show"], True),
        (["calendar", "--schema"], True),
        (["calendar", "schedules", "list"], True),
        (["message", "send", "--text", "hello"], True),
        ([], False),
        (["x"] * 65, False),
        (["doc", "list", "bad\x00"], False),
        (["auth", "init"], False),
        (["auth", "init", "--manual"], False),
        (["calendar", "schedules", "list", "--manual"], False),
        (["calendar", "schedules", "list", "--output-qrcode", "/tmp/x.png"], False),
        (["config", "set", "x"], False),
        (["upgrade"], False),
    ],
)
def test_d2_wecom_arg_security(argv, expected_ok):
    ok, _err = validate_wecom_cli_args(argv)
    assert ok is expected_ok


@pytest.mark.parametrize(
    "argv,expected_ro",
    [
        (["--version"], True),
        (["calendar", "--help"], True),
        (["calendar", "--schema"], True),
        (["doc", "--doc"], True),
        (["doctor"], True),
        (["auth", "show"], True),
        (["calendar", "schedules", "list"], True),
        (["calendar", "schedules", "get"], True),
        (["calendar", "schedules", "search"], True),
        (["calendar", "schedules", "free", "list"], True),
        (["contact", "get_userlist", "{}"], True),
        (["message", "send"], False),
        (["mail", "send"], False),
        (["calendar", "schedules", "create"], False),
        (["calendar", "schedules", "cancel"], False),
        (["doc", "create"], False),
        (["smartsheet", "records", "delete"], False),
        (["todo", "complete"], False),
        (["doc", "mysterious_op"], False),
    ],
)
def test_d2_wecom_readonly_classification(argv, expected_ro):
    assert is_wecom_cli_readonly(argv) is expected_ro


def test_d2_path_traversal_bad_uuid_and_malicious_tar_blocked():
    assert get_dingtalk_qr_png_bytes("../secret") is None
    assert get_wecom_qr_png_bytes("../../etc/passwd") is None
    assert normalize_dingtalk_argv(command="dws calendar event list") == ["calendar", "event", "list"]
    assert normalize_wecom_argv(command="wecom-cli calendar schedules list") == ["calendar", "schedules", "list"]

    for bad_uid in ("", "not-a-uuid", "../other-user", "00000000-0000-0000-0000-00000000000g"):
        with pytest.raises(ValueError):
            normalize_user_uuid(bad_uid)

    # 恶意构造包含 ../ 越界路径的 Tar 包，必须被安全解压器拒绝
    uid = str(uuid4())
    dt_dir = get_user_dingtalk_sandbox_dir(uid)
    wc_dir = get_user_wecom_sandbox_dir(uid)
    try:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo(name="config/../../escaped.txt")
            data = b"pwned"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        bad_tar = buf.getvalue()
        with pytest.raises(ValueError):
            _unpack_user_sandbox_sync(dt_dir, bad_tar)
        # 企微解压器跳过越界路径，不落地任何越界文件
        _unpack_wecom_sandbox_sync(wc_dir, bad_tar)
        assert not (wc_dir.parent / "escaped.txt").exists()
    finally:
        shutil.rmtree(dt_dir, ignore_errors=True)
        shutil.rmtree(wc_dir, ignore_errors=True)


def test_d2_windows_locked_dir_no_config_nesting():
    """回归防线：当目标 config/ 存在遗留 .data.lock 或旧嵌套目录时，解压绝不能产生 config/config 嵌套。"""
    from agents.tools.wecom_tools import _pack_wecom_sandbox_sync

    uid = str(uuid4())
    dt_dir = get_user_dingtalk_sandbox_dir(uid)
    wc_dir = get_user_wecom_sandbox_dir(uid)
    try:
        # 1. 构造含正常文件 + 遗留嵌套 config/config 的钉钉沙箱，验证打包自动忽略嵌套目录
        (dt_dir / "config" / "config").mkdir(parents=True, exist_ok=True)
        (dt_dir / "config" / "token.json").write_text('{"v":1}', encoding="utf-8")
        (dt_dir / "config" / "config" / "stale.json").write_text('{"bad":true}', encoding="utf-8")
        (dt_dir / "config" / ".data.lock").write_bytes(b"lock")
        dt_tar = _pack_user_sandbox_sync(dt_dir)
        assert dt_tar

        # 解压到仍保留 .data.lock 与旧嵌套目录的目录，必须零嵌套且保留新文件
        (dt_dir / "config" / "token.json").write_text('{"v":0}', encoding="utf-8")
        _unpack_user_sandbox_sync(dt_dir, dt_tar)
        assert (dt_dir / "config" / "token.json").read_text(encoding="utf-8") == '{"v":1}'
        assert not (dt_dir / "config" / "config").exists()
        assert (dt_dir / "config" / ".data.lock").exists()

        # 2. 同理验证企微沙箱解压零嵌套
        (wc_dir / "config" / "config").mkdir(parents=True, exist_ok=True)
        (wc_dir / "config" / "credentials.enc").write_bytes(b"enc-v2")
        (wc_dir / "config" / "config" / "junk.enc").write_bytes(b"junk")
        (wc_dir / "config" / ".lock").write_bytes(b"lock")
        wc_tar = _pack_wecom_sandbox_sync(wc_dir)
        assert wc_tar

        (wc_dir / "config" / "credentials.enc").write_bytes(b"enc-old")
        _unpack_wecom_sandbox_sync(wc_dir, wc_tar)
        assert (wc_dir / "config" / "credentials.enc").read_bytes() == b"enc-v2"
        assert not (wc_dir / "config" / "config").exists()
    finally:
        shutil.rmtree(dt_dir, ignore_errors=True)
        shutil.rmtree(wc_dir, ignore_errors=True)


# =============================================================================
# D3: 多用户强隔离、密码学 AAD 防串号、跨用户审批防劫持、AGENT-1 & R5
# =============================================================================


@pytest.mark.asyncio
async def test_d3_two_users_physical_and_cryptographic_aad_isolation(monkeypatch):
    """核心隔离断言：A 与 B 物理目录完全隔离、环境变量不继承宿主机 Token、A 的密文绝不能用 B 解密。"""
    monkeypatch.setenv("DWS_TOKEN", "host-leaked-dingtalk-token")
    monkeypatch.setenv("DWS_CLIENT_SECRET", "host-leaked-secret")
    monkeypatch.setenv("WECOM_CLI_ACCESS_TOKEN", "host-leaked-wecom-token")

    created_users: list[str] = []
    try:
        uid_a, _, _, _ = await _create_temp_user("member")
        uid_b, _, _, _ = await _create_temp_user("member")
        created_users.extend([uid_a, uid_b])

        env_dt_a = build_dingtalk_subprocess_env(uid_a)
        env_dt_b = build_dingtalk_subprocess_env(uid_b)
        assert env_dt_a["DWS_CONFIG_DIR"] != env_dt_b["DWS_CONFIG_DIR"]
        assert env_dt_a["DWS_KEYCHAIN_DIR"] != env_dt_b["DWS_KEYCHAIN_DIR"]
        assert env_dt_a["HOME"] != env_dt_b["HOME"]
        assert env_dt_a["DWS_DISABLE_KEYCHAIN"] == "1"
        assert env_dt_b["DWS_DISABLE_KEYCHAIN"] == "1"
        assert "DWS_TOKEN" not in env_dt_a
        assert "DWS_CLIENT_SECRET" not in env_dt_a

        env_wc_a = build_wecom_subprocess_env(uid_a)
        env_wc_b = build_wecom_subprocess_env(uid_b)
        assert env_wc_a["WECOM_CLI_CONFIG_DIR"] != env_wc_b["WECOM_CLI_CONFIG_DIR"]
        assert env_wc_a["WECOM_CLI_LOG_DIR"] != env_wc_b["WECOM_CLI_LOG_DIR"]
        assert env_wc_a["HOME"] != env_wc_b["HOME"]
        assert "WECOM_CLI_ACCESS_TOKEN" not in env_wc_a

        # 密码学 AAD 跨用户 / 跨平台防篡改测试
        nonce_dt, cipher_dt, _ = encrypt_user_cli_bundle(uid_a, b"secret-dingtalk-a", provider="dingtalk")
        assert decrypt_user_cli_bundle(uid_a, nonce_dt, cipher_dt, provider="dingtalk") == b"secret-dingtalk-a"
        with pytest.raises(InvalidTag):
            decrypt_user_cli_bundle(uid_b, nonce_dt, cipher_dt, provider="dingtalk")
        with pytest.raises(InvalidTag):
            decrypt_user_cli_bundle(uid_a, nonce_dt, cipher_dt, provider="wecom")

        nonce_wc, cipher_wc, _ = encrypt_user_cli_bundle(uid_a, b"secret-wecom-a", provider="wecom")
        assert decrypt_user_cli_bundle(uid_a, nonce_wc, cipher_wc, provider="wecom") == b"secret-wecom-a"
        with pytest.raises(InvalidTag):
            decrypt_user_cli_bundle(uid_b, nonce_wc, cipher_wc, provider="wecom")

        # 数据库持久化后，用户 B 调用 hydrate 绝不会拿到用户 A 的任何凭据
        dt_dir_a = get_user_dingtalk_sandbox_dir(uid_a)
        (dt_dir_a / "keychain" / "only_a.bin").write_bytes(b"only-for-a")
        await persist_user_dingtalk_sandbox(uid_a, force_status="connected")

        meta_b = await hydrate_user_dingtalk_sandbox(uid_b)
        assert meta_b is None
        assert not (get_user_dingtalk_sandbox_dir(uid_b) / "keychain" / "only_a.bin").exists()
    finally:
        await _cleanup_temp_users(created_users)


@pytest.mark.asyncio
async def test_d3_cross_user_pending_approval_hijack_blocked_and_member_rbac():
    """
    核心越权防御测试：
    1. 普通 member 角色发起钉钉/企微写操作 -> 强制 interrupt 挂起本人审批（不自动执行）；
    2. 同一普通 member 试图调用招聘写操作 create_job -> 仍被 100% 拒绝（AGENT-1 零退化）；
    3. 用户 B 试图审批恢复用户 A 挂起的 dingtalk_cli_exec -> 强制抛出 403 APPROVAL_VOIDED 并作废原挂起记录。
    """
    created_users: list[str] = []
    try:
        uid_a, uname_a, _, jti_a = await _create_temp_user("member")
        uid_b, uname_b, _, jti_b = await _create_temp_user("member")
        created_users.extend([uid_a, uid_b])

        ctx_a = RunContext(
            thread_id=f"th_iso_{uuid4().hex[:8]}",
            role_mode="interviewer_blind",
            view_epoch=1,
            workspace_id="general",
            system_role="member",
            execution_mode="review",
            operator_user_id=uid_a,
            token_jti=jti_a,
        )

        # 普通成员发起个人钉钉/企微写动作 -> 必须挂起审批（绝不自动执行）
        assert decide_action_policy(Risk.WRITE_EXTERNAL, ctx_a, action_name="dingtalk_cli_exec") == "interrupt"
        assert decide_action_policy(Risk.WRITE_EXTERNAL, ctx_a, action_name="wecom_cli_exec") == "interrupt"
        # 普通成员发起招聘或平台写动作 -> 必须硬拒绝
        assert decide_action_policy(Risk.WRITE_INTERNAL, ctx_a, action_name="create_job") == "deny"
        assert decide_action_policy(Risk.WRITE_EXTERNAL, ctx_a, action_name="send_interview_invites") == "deny"
        sub_deny = await tool_submit_action(SubmitActionArgs(action_name="create_job", args={"title": "越权"}), ctx_a)
        assert sub_deny.ok is False

        # 在真实 DB 写入一条属于用户 A 的 agent_run 与挂起审批记录
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            run_id = await conn.fetchval(
                """
                INSERT INTO agent_runs (thread_id, workspace_id, role_mode, user_id, view_epoch, token_jti, execution_mode, user_message, status)
                VALUES ($1, 'general', 'interviewer_blind', $2::uuid, 1, $3, 'review', '发钉钉消息', 'running')
                RETURNING id
                """,
                ctx_a.thread_id,
                uid_a,
                jti_a,
            )
        ctx_a.run_id = run_id

        with pytest.raises(_ApprovalInterruptSignal) as exc_dt:
            await tool_dingtalk_cli(
                DingTalkCliArgs(args=["chat", "message", "send", "--text", "测试"], intent_summary="发钉钉消息"),
                ctx_a,
            )
        action_id = uuid.UUID(exc_dt.value.pending_payload["actionId"])

        # 用户 B 试图冒充审批恢复用户 A 的挂起动作 -> 必须 403 APPROVAL_VOIDED
        req_b = RequestContext(
            role_mode="interviewer_blind",
            view_epoch=1,
            admin_scope=False,
            authenticated_user=uname_b,
            user_id=uid_b,
            display_name="用户B",
            department="测试隔离部",
            system_role="member",
            token_jti=jti_b,
        )
        with pytest.raises(HireJudgeError) as err_b:
            await verify_and_resolve_pending_action(
                action_id=action_id,
                thread_id=ctx_a.thread_id,
                decision="approve",
                edited_args=None,
                req_ctx=req_b,
            )
        assert err_b.value.status_code == 403
        assert err_b.value.code == "APPROVAL_VOIDED"

        # 再次创建一条 A 的企微挂起动作，确认用户 A 本人凭同一会话 jti 可以正常审批通过
        action_id_wc = await create_pending_action_record(
            run_id=run_id,
            thread_id=ctx_a.thread_id,
            action_name="wecom_cli_exec",
            risk=Risk.WRITE_EXTERNAL,
            args={"args": ["message", "send"], "summary": "发企微消息"},
            preview={"动作类型": "执行企业微信写入操作"},
            editable_fields=["args", "summary"],
            ctx=ctx_a,
        )
        req_a = RequestContext(
            role_mode="interviewer_blind",
            view_epoch=1,
            admin_scope=False,
            authenticated_user=uname_a,
            user_id=uid_a,
            display_name="用户A",
            department="测试隔离部",
            system_role="member",
            token_jti=jti_a,
        )
        resolved = await verify_and_resolve_pending_action(
            action_id=action_id_wc,
            thread_id=ctx_a.thread_id,
            decision="approve",
            edited_args=None,
            req_ctx=req_a,
        )
        assert resolved["approved"] is True
        assert resolved["action_name"] == "wecom_cli_exec"
    finally:
        await _cleanup_temp_users(created_users)


def test_d3_r5_lethal_trifecta_strips_dingtalk_and_wecom_when_candidate_tainted():
    """R5 安全不变量：一旦上下文触碰候选人简历数据，钉钉与企微外网 CLI 工具必须同时被物理剥离。"""
    ctx = RunContext(
        thread_id="t_r5_cli",
        role_mode="hr_admin",
        view_epoch=1,
        workspace_id="hiring",
        authenticated_user="hr_admin",
        operator_user_id=str(uuid4()),
        token_jti="jti_r5_cli",
    )
    before = {s.name for s in get_allowed_domain_tools("supervisor", ctx)}
    assert "dingtalk_cli" in before
    assert "wecom_cli" in before

    ctx.taint.candidate_data = True
    after = {s.name for s in get_allowed_domain_tools("supervisor", ctx)}
    assert "dingtalk_cli" not in after
    assert "wecom_cli" not in after


# =============================================================================
# D4 & D5: 缺失用户身份拒绝、REST API 鉴权与真实多账号扫码零串号闭环
# =============================================================================


@pytest.mark.asyncio
async def test_d4_missing_operator_user_id_rejected_by_tools_and_executor():
    anon_ctx = RunContext(thread_id="t_anon", role_mode="interviewer_blind", view_epoch=1, operator_user_id=None)
    r1 = await tool_dingtalk_cli(DingTalkCliArgs(auth_action="status"), anon_ctx)
    assert r1.ok is False and r1.error == "MISSING_OPERATOR_USER_ID"

    r2 = await tool_wecom_cli(WeComCliArgs(auth_action="status"), anon_ctx)
    assert r2.ok is False and r2.error == "MISSING_OPERATOR_USER_ID"

    ex1 = await execute_approved_action("dingtalk_cli_exec", {"args": ["chat", "message", "send"]}, anon_ctx)
    assert ex1["ok"] is False

    ex2 = await execute_approved_action("wecom_cli_exec", {"args": ["message", "send"]}, anon_ctx)
    assert ex2["ok"] is False


@pytest.mark.asyncio
async def test_d5_live_rest_api_dual_provider_qr_and_cross_user_isolation():
    """真实 HTTP 全链路：未登录 401 -> A 发起钉钉与企微扫码并拉取 PNG -> B 查状态零串号 -> A 解绑后二维码立即 404。"""
    created_users: list[str] = []
    try:
        uid_a, _, tok_a, _ = await _create_temp_user("member")
        uid_b, _, tok_b, _ = await _create_temp_user("member")
        created_users.extend([uid_a, uid_b])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 未登录访问必返 401
            assert (await client.get("/api/v1/agent/dingtalk/status")).status_code == 401
            assert (await client.get("/api/v1/agent/wecom/status")).status_code == 401
            assert (await client.post("/api/v1/agent/dingtalk/login/start")).status_code == 401
            assert (await client.post("/api/v1/agent/wecom/login/start")).status_code == 401

            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            hdr_b = {"Authorization": f"Bearer {tok_b}"}

            # 2. 若本机安装了 dws，走真实钉钉 Device Flow 扫码发起 -> 二维码拉取 -> B 零可见 -> A 登出销毁
            if resolve_dingtalk_cli_command() is not None:
                st_a0 = await client.get("/api/v1/agent/dingtalk/status", headers=hdr_a)
                assert st_a0.status_code == 200
                assert st_a0.json()["connected"] is False

                start_dt = await client.post("/api/v1/agent/dingtalk/login/start", headers=hdr_a, json={"intl": False})
                assert start_dt.status_code == 200
                dt_body = start_dt.json()
                assert dt_body["verificationUrl"].startswith("https://")
                assert dt_body["userCode"]
                assert dt_body["qrImageUrl"].startswith("/api/v1/agent/dingtalk-qr/")

                qr_resp = await client.get(dt_body["qrImageUrl"])
                assert qr_resp.status_code == 200
                assert qr_resp.headers["content-type"] == "image/png"
                assert "no-store" in qr_resp.headers.get("cache-control", "")
                assert qr_resp.content.startswith(b"\x89PNG")

                # 关键隔离断言：B 查询状态绝不能看到 A 的 pendingLogin
                st_b = await client.get("/api/v1/agent/dingtalk/status", headers=hdr_b)
                assert st_b.status_code == 200
                assert st_b.json()["pendingLogin"] is None

                # A 登出后二维码立即销毁 (404)
                lo_dt = await client.post("/api/v1/agent/dingtalk/logout", headers=hdr_a)
                assert lo_dt.status_code == 200
                assert (await client.get(dt_body["qrImageUrl"])).status_code == 404

            # 3. 若本机安装了 wecom-cli，走真实企微扫码发起 -> 二维码拉取 -> B 零可见 -> A 登出销毁
            if resolve_wecom_cli_command() is not None:
                st_wa0 = await client.get("/api/v1/agent/wecom/status", headers=hdr_a)
                assert st_wa0.status_code == 200
                assert st_wa0.json()["connected"] is False

                start_wc = await client.post("/api/v1/agent/wecom/login/start", headers=hdr_a)
                assert start_wc.status_code == 200
                wc_body = start_wc.json()
                assert wc_body["verificationUrl"].startswith("https://")
                assert wc_body["qrImageUrl"].startswith("/api/v1/agent/wecom-qr/")

                wqr_resp = await client.get(wc_body["qrImageUrl"])
                assert wqr_resp.status_code == 200
                assert wqr_resp.headers["content-type"] == "image/png"
                assert "no-store" in wqr_resp.headers.get("cache-control", "")
                assert wqr_resp.content.startswith(b"\x89PNG")

                st_wb = await client.get("/api/v1/agent/wecom/status", headers=hdr_b)
                assert st_wb.status_code == 200
                assert st_wb.json()["pendingLogin"] is None

                lo_wc = await client.post("/api/v1/agent/wecom/logout", headers=hdr_a)
                assert lo_wc.status_code == 200
                assert (await client.get(wc_body["qrImageUrl"])).status_code == 404
    finally:
        await _cleanup_temp_users(created_users)
