"""
对抗式测试：lark_cli 飞书工具的每用户强隔离架构、安全命令拦截、读写分流、
AES-256-GCM(AAD) 数据库加密持久化、跨用户审批防劫持、R5 污点剥离、
009 审计枚举真实落库与 REST API 全链路验证。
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
    verify_and_resolve_pending_action,
)
from agents.runtime.registry import ALL_ROLES, REGISTRY, Risk, get_allowed_domain_tools
from agents.supervisor import LarkCliArgs, _ApprovalInterruptSignal, tool_lark_cli
from agents.tools.dingtalk_tools import decrypt_user_cli_bundle, encrypt_user_cli_bundle
from agents.tools.lark_tools import (
    _pack_lark_sandbox_sync,
    _unpack_lark_sandbox_sync,
    build_lark_subprocess_env,
    generate_lark_qr_png,
    get_lark_qr_png_bytes,
    get_user_lark_sandbox_dir,
    hydrate_user_lark_sandbox,
    is_lark_cli_readonly,
    logout_lark_user,
    normalize_lark_argv,
    persist_user_lark_sandbox,
    purge_user_lark_qr_codes,
    resolve_lark_cli_command,
    validate_lark_cli_args,
)
from core.exceptions import HireJudgeError
from core.security import RequestContext, create_access_token, hash_password
from db.pool import get_db_pool
from main import app


async def _create_temp_user(role: str = "member") -> tuple[str, str, str, str]:
    uname = f"lark_iso_{uuid4().hex[:10]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '飞书隔离测试部', $4, TRUE)
            RETURNING id::text
            """,
            uname,
            hash_password("TestPass#123456"),
            f"测试用户_{uname[-4:]}",
            role,
        )
    token, _, jti = create_access_token(
        user_id=uid,
        username=uname,
        display_name=f"测试用户_{uname[-4:]}",
        department="飞书隔离测试部",
        system_role=role,  # type: ignore[arg-type]
    )
    return uid, uname, token, jti


async def _cleanup_temp_users(user_ids: list[str]) -> None:
    for uid in user_ids:
        try:
            await logout_lark_user(uid)
        except Exception:
            pass
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if user_ids:
            await conn.execute(
                "DELETE FROM agent_pending_actions WHERE run_id IN (SELECT id FROM agent_runs WHERE user_id = ANY($1::uuid[]))",
                user_ids,
            )
            await conn.execute("DELETE FROM agent_runs WHERE user_id = ANY($1::uuid[])", user_ids)
            await conn.execute("DELETE FROM user_cli_bindings WHERE user_id = ANY($1::uuid[])", user_ids)
            await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", user_ids)
        # 顺带清理本测试前缀遗留的临时账号
        await conn.execute("DELETE FROM users WHERE username LIKE 'lark_iso_%'")


def test_lark_cli_registered_with_per_user_isolation_and_r5_network_flag():
    assert "lark_cli" in REGISTRY
    spec = REGISTRY["lark_cli"]
    assert spec.domain == "supervisor"
    assert spec.risk == Risk.COMPUTE
    assert spec.roles == ALL_ROLES
    assert spec.touches_external_network is True

    assert "lark_cli_exec" in ACTION_CATALOG
    assert ACTION_CATALOG["lark_cli_exec"].risk == Risk.WRITE_EXTERNAL
    assert "lark_cli_exec" in SELF_SCOPED_USER_ACTIONS


def test_lark_cli_visible_for_all_roles_and_stripped_by_r5_candidate_taint():
    """升级为每用户独立沙箱后全员可用本人飞书，但一旦触碰候选人简历数据必须被 R5 物理剥离。"""
    ctx = RunContext(
        thread_id="t_r5_lark",
        role_mode="interviewer_blind",
        view_epoch=1,
        workspace_id="general",
        authenticated_user="member_user",
        operator_user_id=str(uuid4()),
        token_jti="jti_member",
    )
    before = {s.name for s in get_allowed_domain_tools("supervisor", ctx)}
    assert "lark_cli" in before

    ctx.taint.candidate_data = True
    after = {s.name for s in get_allowed_domain_tools("supervisor", ctx)}
    assert "lark_cli" not in after


@pytest.mark.parametrize(
    "argv,expected_ok",
    [
        (["auth", "status"], True),
        (["calendar", "+agenda"], True),
        (["im", "+messages-send", "--chat-id", "oc_123", "--text", "你好"], True),
        ([], False),
        (["x"] * 65, False),
        (["auth", "login"], False),
        (["auth", "logout"], False),
        (["auth", "qrcode", "https://example.com"], False),
        (["config", "set", "foo", "bar"], False),
        (["profile", "use", "other"], False),
        (["event", "consume", "im.message.receive_v1"], False),
        (["upgrade"], False),
        (["im", "+chat-search", "bad\x00arg"], False),
        (["im", "+chat-search", "bad\narg"], False),
        (["calendar", "+agenda", "--profile", "corp"], False),
        (["calendar", "+agenda", "--app-secret", "leak"], False),
        (["calendar", "+agenda", "--proxy", "http://evil:8080"], False),
        (["calendar", "+agenda", "--user-access-token=steal"], False),
    ],
)
def test_lark_cli_arg_validation(argv, expected_ok):
    ok, _err = validate_lark_cli_args(argv)
    assert ok is expected_ok


@pytest.mark.parametrize(
    "argv,expected_ro",
    [
        (["--version"], True),
        (["im", "--help"], True),
        (["whoami"], True),
        (["doctor"], True),
        (["auth", "status"], True),
        (["calendar", "+agenda"], True),
        (["im", "+chat-search", "--query", "招聘"], True),
        (["docs", "+search", "--query", "create"], True),
        (["docs", "+fetch", "--doc", "doxcn123"], True),
        (["task", "+get-my-tasks"], True),
        (["base", "+url-resolve", "--url", "https://example.feishu.cn/wiki/abc", "--as", "user"], True),
        (["base", "+record-search", "--base-token", "CUI123", "--table-id", "tbl1", "--keyword", "高瑞杰"], True),
        (["base", "+base-get", "--base-token", "CUI123", "--as", "user"], True),
        (["api", "GET", "/open-apis/calendar/v4/calendars"], True),
        (["api", "POST", "/open-apis/im/v1/messages"], False),
        (["im", "+messages-send", "--chat-id", "oc_1", "--text", "hi"], False),
        (["calendar", "+event-create", "--summary", "面试"], False),
        (["docs", "+create", "--title", "纪要"], False),
        (["api", "/open-apis/im/v1/messages", "--method", "POST"], False),
    ],
)
def test_lark_cli_readonly_classification(argv, expected_ro):
    assert is_lark_cli_readonly(argv) is expected_ro


def test_normalize_lark_argv_strips_leading_binary():
    assert normalize_lark_argv(command="lark-cli calendar +agenda") == ["calendar", "+agenda"]
    assert normalize_lark_argv(args=["lark-cli", "auth", "status"]) == ["auth", "status"]


def test_lark_env_isolation_aad_crypto_and_windows_no_nesting(monkeypatch):
    """验证 A/B 物理目录与环境变量彻底剥离宿主机飞书凭据、AAD 跨用户防串号、Tar 越界与 Windows 锁嵌套防护。"""
    monkeypatch.setenv("LARKSUITE_CLI_USER_ACCESS_TOKEN", "host-leaked-uat")
    monkeypatch.setenv("LARKSUITE_CLI_TENANT_ACCESS_TOKEN", "host-leaked-tat")
    monkeypatch.setenv("LARK_APP_SECRET", "host-leaked-app-secret")
    monkeypatch.setenv("LARKSUITE_CLI_PROFILE", "corp")

    uid_a, uid_b = str(uuid4()), str(uuid4())
    dir_a = get_user_lark_sandbox_dir(uid_a)
    dir_b = get_user_lark_sandbox_dir(uid_b)
    try:
        assert dir_a != dir_b
        env_a = build_lark_subprocess_env(uid_a)
        env_b = build_lark_subprocess_env(uid_b)
        assert env_a["LARKSUITE_CLI_CONFIG_DIR"] != env_b["LARKSUITE_CLI_CONFIG_DIR"]
        assert env_a["LARKSUITE_CLI_DATA_DIR"] != env_b["LARKSUITE_CLI_DATA_DIR"]
        for leaked in (
            "LARKSUITE_CLI_USER_ACCESS_TOKEN",
            "LARKSUITE_CLI_TENANT_ACCESS_TOKEN",
            "LARK_APP_SECRET",
            "LARKSUITE_CLI_PROFILE",
        ):
            assert leaked not in env_a
            assert leaked not in env_b

        # AAD 密码学防串号：A 的飞书密文不能用 B 解密，也不能伪装为 dingtalk 解密
        nonce, cipher, _ = encrypt_user_cli_bundle(uid_a, b"lark-user-a-bundle", provider="lark")
        assert decrypt_user_cli_bundle(uid_a, nonce, cipher, provider="lark") == b"lark-user-a-bundle"
        with pytest.raises(InvalidTag):
            decrypt_user_cli_bundle(uid_b, nonce, cipher, provider="lark")
        with pytest.raises(InvalidTag):
            decrypt_user_cli_bundle(uid_a, nonce, cipher, provider="dingtalk")

        # 恶意 ../ Tar 越界必须抛错
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo(name="config/../../escaped.txt")
            data = b"pwned"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        with pytest.raises(ValueError):
            _unpack_lark_sandbox_sync(dir_a, buf.getvalue())

        # Windows 锁文件 + 旧嵌套 config/config 防回归
        (dir_a / "config" / "config").mkdir(parents=True, exist_ok=True)
        (dir_a / "config" / "config.json").write_text('{"currentApp":"a"}', encoding="utf-8")
        (dir_a / "config" / "config" / "junk.json").write_text("{}", encoding="utf-8")
        (dir_a / "config" / ".data.lock").write_bytes(b"lock")
        raw_tar = _pack_lark_sandbox_sync(dir_a)
        assert raw_tar
        (dir_a / "config" / "config.json").write_text('{"currentApp":"stale"}', encoding="utf-8")
        _unpack_lark_sandbox_sync(dir_a, raw_tar)
        assert (dir_a / "config" / "config.json").read_text(encoding="utf-8") == '{"currentApp":"a"}'
        assert not (dir_a / "config" / "config").exists()
        assert (dir_a / "config" / ".data.lock").exists()
    finally:
        shutil.rmtree(dir_a, ignore_errors=True)
        shutil.rmtree(dir_b, ignore_errors=True)


@pytest.mark.asyncio
async def test_lark_vault_db_roundtrip_cross_user_approval_and_009_audit_logs():
    """真实 DB 闭环：飞书加密落库/本地清空后还原/登出清零 + 跨用户审批劫持 403 + 009 审计枚举真实入库。"""
    created_users: list[str] = []
    try:
        uid_a, uname_a, _tok_a, jti_a = await _create_temp_user("member")
        uid_b, uname_b, _tok_b, jti_b = await _create_temp_user("member")
        created_users.extend([uid_a, uid_b])

        # 1. 加密落库 -> 本地清空 -> hydrate 字节级还原
        dir_a = get_user_lark_sandbox_dir(uid_a)
        (dir_a / "config" / "config.json").write_text('{"appId":"cli_user_a","brand":"feishu"}', encoding="utf-8")
        (dir_a / "data" / "secret.bin").write_bytes(b"lark-user-a-secret-material")

        saved = await persist_user_lark_sandbox(
            uid_a,
            auth_status_json={
                "appId": "cli_user_a",
                "brand": "feishu",
                "identities": {
                    "user": {
                        "available": True,
                        "tokenStatus": "valid",
                        "userName": "飞书测试甲",
                        "openId": "ou_test_a",
                    }
                },
            },
        )
        assert saved["status"] == "connected"
        assert "飞书测试甲" in saved["accountLabel"]

        pool = await get_db_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT status, account_label, bundle_cipher FROM user_cli_bindings WHERE user_id = $1::uuid AND provider = 'lark'",
                uid_a,
            )
        assert row is not None and row["status"] == "connected"
        assert b"lark-user-a-secret-material" not in bytes(row["bundle_cipher"])

        shutil.rmtree(dir_a)
        assert not dir_a.exists()
        meta = await hydrate_user_lark_sandbox(uid_a)
        assert meta is not None and meta["externalUserId"] == "ou_test_a"
        assert (dir_a / "data" / "secret.bin").read_bytes() == b"lark-user-a-secret-material"

        # 2. 用户 A 发起飞书写操作挂起 -> 用户 B 试图冒充审批必须 403 APPROVAL_VOIDED
        ctx_a = RunContext(
            thread_id=f"th_lark_a_{uid_a[:8]}",
            role_mode="interviewer_blind",
            view_epoch=1,
            workspace_id="general",
            system_role="member",
            execution_mode="review",
            authenticated_user=uname_a,
            operator_user_id=uid_a,
            token_jti=jti_a,
        )
        async with pool.acquire() as conn:
            run_id = await conn.fetchval(
                """
                INSERT INTO agent_runs (thread_id, workspace_id, role_mode, user_id, view_epoch, token_jti, execution_mode, user_message, status)
                VALUES ($1, 'general', 'interviewer_blind', $2::uuid, 1, $3, 'review', '发飞书消息', 'running')
                RETURNING id
                """,
                ctx_a.thread_id,
                uid_a,
                jti_a,
            )
        ctx_a.run_id = run_id
        with pytest.raises(_ApprovalInterruptSignal) as exc_info:
            await tool_lark_cli(
                LarkCliArgs(
                    args=["im", "+messages-send", "--chat-id", "oc_demo", "--text", "测试通知"],
                    intent_summary="向测试群发送通知",
                ),
                ctx_a,
            )
        payload = exc_info.value.pending_payload
        assert payload["action"] == "lark_cli_exec"
        assert payload["risk"] == Risk.WRITE_EXTERNAL.value
        assert payload["args"]["intentSummary"] == "向测试群发送通知"

        req_b = RequestContext(
            role_mode="interviewer_blind",
            view_epoch=1,
            admin_scope=False,
            authenticated_user=uname_b,
            user_id=uid_b,
            display_name="测试乙",
            department="飞书隔离测试部",
            system_role="member",
            token_jti=jti_b,
        )
        with pytest.raises(HireJudgeError) as err_b:
            await verify_and_resolve_pending_action(
                action_id=uuid.UUID(payload["actionId"]),
                thread_id=ctx_a.thread_id,
                decision="approve",
                edited_args=None,
                req_ctx=req_b,
            )
        assert err_b.value.status_code == 403
        assert err_b.value.code == "APPROVAL_VOIDED"

        # 3. 缺失 operator_user_id 必须拒绝
        anon_ctx = RunContext(thread_id="t_anon_lark", role_mode="hr_admin", view_epoch=1, operator_user_id=None)
        r_anon = await tool_lark_cli(LarkCliArgs(auth_action="status"), anon_ctx)
        assert r_anon.ok is False and r_anon.error == "MISSING_OPERATOR_USER_ID"
        ex_anon = await execute_approved_action("lark_cli_exec", {"args": ["im", "+messages-send"]}, anon_ctx)
        assert ex_anon["ok"] is False

        # 4. 009 迁移真实审计入库校验：在可回滚事务中验证全部 11 项三端 CLI 审计动作均满足 chk_pii_audit_logs_action 约束，且不污染不可变审计表
        cli_actions = (
            "lark_cli_read",
            "lark_cli_auth_init_new",
            "lark_cli_auth_login_start",
            "lark_cli_auth_login_complete",
            "lark_cli_auth_logout",
            "dingtalk_cli_read",
            "dingtalk_cli_auth_login_start",
            "dingtalk_cli_auth_logout",
            "wecom_cli_read",
            "wecom_cli_auth_login_start",
            "wecom_cli_auth_logout",
        )
        async with pool.acquire() as conn:
            sample_job_id = await conn.fetchval("SELECT id FROM jobs ORDER BY created_at DESC LIMIT 1")
            if sample_job_id is None:
                sample_job_id = uuid.UUID("00000000-0000-0000-0000-000000000000")
            tx = conn.transaction()
            await tx.start()
            try:
                for act in cli_actions:
                    await conn.execute(
                        """
                        INSERT INTO pii_audit_logs (job_id, action, role_mode, view_epoch, reason, details)
                        VALUES ($1, $2, 'hr_admin', 1, '009_tx_verify', '{"test":true}'::jsonb)
                        """,
                        sample_job_id,
                        act,
                    )
            finally:
                await tx.rollback()

        # 5. 登出解绑：本地与 DB 双清零
        await logout_lark_user(uid_a)
        assert not dir_a.exists()
        async with pool.acquire() as conn:
            left = await conn.fetchval(
                "SELECT COUNT(*) FROM user_cli_bindings WHERE user_id = $1::uuid AND provider = 'lark'",
                uid_a,
            )
        assert left == 0
    finally:
        await _cleanup_temp_users(created_users)


@pytest.mark.asyncio
async def test_lark_rest_api_isolation_and_qr_lifecycle():
    """真实 HTTP 全链路：未登录 401 -> 新用户零继承宿主机飞书 -> 发起扫码生成 PNG -> B 零可见 -> A 登出销毁 404。"""
    assert get_lark_qr_png_bytes("../secret") is None
    assert get_lark_qr_png_bytes("nonexistent-id") is None

    created_users: list[str] = []
    try:
        uid_a, _, tok_a, _ = await _create_temp_user("member")
        uid_b, _, tok_b, _ = await _create_temp_user("member")
        created_users.extend([uid_a, uid_b])

        # 验证 QR PNG 生成与按用户销毁
        qr_meta = generate_lark_qr_png(uid_a, "https://open.feishu.cn/device?user_code=TEST")
        assert qr_meta.get("qrId")
        png = get_lark_qr_png_bytes(qr_meta["qrId"])
        assert png is not None and png.startswith(b"\x89PNG")
        purge_user_lark_qr_codes(uid_a)
        assert get_lark_qr_png_bytes(qr_meta["qrId"]) is None

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/v1/agent/lark/status")).status_code == 401
            assert (await client.post("/api/v1/agent/lark/login/start")).status_code == 401

            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            hdr_b = {"Authorization": f"Bearer {tok_b}"}

            if resolve_lark_cli_command() is not None:
                # 新用户必须为 disconnected，绝不能泄漏宿主机 ~/.lark-cli 登录态！
                st_a0 = await client.get("/api/v1/agent/lark/status", headers=hdr_a)
                assert st_a0.status_code == 200
                assert st_a0.json()["connected"] is False

                start_res = await client.post("/api/v1/agent/lark/login/start", headers=hdr_a, json={"domains": "all"})
                assert start_res.status_code == 200
                body = start_res.json()
                assert body["verificationUrl"].startswith("https://")
                assert body["qrImageUrl"].startswith("/api/v1/agent/lark-qr/")

                qr_resp = await client.get(body["qrImageUrl"])
                assert qr_resp.status_code == 200
                assert qr_resp.headers["content-type"] == "image/png"
                assert "no-store" in qr_resp.headers.get("cache-control", "")
                assert qr_resp.content.startswith(b"\x89PNG")

                # 用户 B 查状态绝不能看到 A 的 pendingLogin
                st_b = await client.get("/api/v1/agent/lark/status", headers=hdr_b)
                assert st_b.status_code == 200
                assert st_b.json()["pendingLogin"] is None

                # A 登出后二维码立即销毁 (404)
                lo = await client.post("/api/v1/agent/lark/logout", headers=hdr_a)
                assert lo.status_code == 200
                assert (await client.get(body["qrImageUrl"])).status_code == 404
    finally:
        await _cleanup_temp_users(created_users)


def test_agent_budget_and_general_lark_prompt_cheatsheet():
    """验证放宽后的多轮预算参数及通用工作台内置飞书精准命令速查引导。"""
    from agents.supervisor import _build_supervisor_system_prompt
    from core.config import get_settings

    settings = get_settings()
    assert settings.agent_max_steps >= 12
    assert settings.agent_token_budget >= 64000

    gen_ctx = RunContext(
        thread_id="t_gen_lark",
        role_mode="hr_admin",
        view_epoch=1,
        workspace_id="general",
        authenticated_user="hr_admin",
        operator_user_id=str(uuid4()),
        token_jti="jti_gen",
    )
    prompt = _build_supervisor_system_prompt(gen_ctx)
    assert "+url-resolve" in prompt
    assert "+record-list" in prompt
    assert "--base-token" in prompt
    assert "wiki" in prompt
