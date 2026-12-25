"""
测试：lark_cli 飞书工具的注册合规性、安全命令拦截、读写分流、权限闸门与真实只读连通性。
"""

from uuid import uuid4

import pytest

from agents.action_executor import ACTION_CATALOG
from agents.runtime.context import RunContext
from agents.runtime.registry import ADMIN_ONLY, REGISTRY, Risk, get_allowed_domain_tools
from agents.supervisor import LarkCliArgs, _ApprovalInterruptSignal, tool_lark_cli
from agents.tools.lark_tools import (
    is_lark_cli_readonly,
    normalize_lark_argv,
    resolve_lark_cli_command,
    validate_lark_cli_args,
)


def test_lark_cli_registered_in_registry_and_action_catalog():
    assert "lark_cli" in REGISTRY
    spec = REGISTRY["lark_cli"]
    assert spec.domain == "supervisor"
    assert spec.risk == Risk.COMPUTE
    assert spec.roles == ADMIN_ONLY

    assert "lark_cli_exec" in ACTION_CATALOG
    assert ACTION_CATALOG["lark_cli_exec"].risk == Risk.WRITE_EXTERNAL


def test_lark_cli_hidden_for_blind_role_and_visible_for_hr_admin():
    blind_ctx = RunContext(thread_id="t_blind", role_mode="interviewer_blind", view_epoch=1)
    blind_names = {s.name for s in get_allowed_domain_tools("supervisor", blind_ctx)}
    assert "lark_cli" not in blind_names

    admin_ctx = RunContext(
        thread_id="t_admin",
        role_mode="hr_admin",
        view_epoch=1,
        authenticated_user="hr_admin",
        token_jti="jti_test",
    )
    admin_names = {s.name for s in get_allowed_domain_tools("supervisor", admin_ctx)}
    assert "lark_cli" in admin_names


@pytest.mark.parametrize(
    "argv,expected_ok",
    [
        (["auth", "status"], True),
        (["calendar", "+agenda"], True),
        (["im", "+messages-send", "--chat-id", "oc_123", "--text", "你好"], True),
        ([], False),
        (["auth", "login"], False),
        (["auth", "logout"], False),
        (["config", "set", "foo", "bar"], False),
        (["upgrade"], False),
        (["im", "+chat-search", "bad\x00arg"], False),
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
        (["auth", "status"], True),
        (["calendar", "+agenda"], True),
        (["im", "+chat-search", "--query", "招聘"], True),
        (["docs", "+fetch", "--doc", "doxcn123"], True),
        (["task", "+get-my-tasks"], True),
        (["base", "+url-resolve", "--url", "https://example.feishu.cn/wiki/abc", "--as", "user"], True),
        (["base", "+record-search", "--base-token", "CUI123", "--table-id", "tbl1", "--keyword", "高瑞杰"], True),
        (["base", "+base-get", "--base-token", "CUI123", "--as", "user"], True),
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


@pytest.mark.asyncio
async def test_lark_cli_write_triggers_approval_interrupt_in_review_mode(monkeypatch):
    """HR 管理员在 Review 模式下调用飞书写操作，必须触发人工审批挂起，不得直接执行外部写入。"""

    async def _fake_create_pending(**_kwargs):
        return uuid4()

    monkeypatch.setattr("agents.supervisor.create_pending_action_record", _fake_create_pending)

    ctx = RunContext(
        thread_id="t_review_lark",
        role_mode="hr_admin",
        view_epoch=1,
        execution_mode="review",
        authenticated_user="hr_admin",
        token_jti="jti_review",
        run_id=uuid4(),
    )

    with pytest.raises(_ApprovalInterruptSignal) as exc_info:
        await tool_lark_cli(
            LarkCliArgs(
                args=["im", "+messages-send", "--chat-id", "oc_demo", "--text", "测试通知"],
                intent_summary="向测试群发送通知",
            ),
            ctx,
        )

    payload = exc_info.value.pending_payload
    assert payload["action"] == "lark_cli_exec"
    assert payload["risk"] == Risk.WRITE_EXTERNAL.value
    assert payload["args"]["args"][0] == "im"


@pytest.mark.asyncio
async def test_lark_cli_live_auth_status_when_installed(monkeypatch):
    """若当前环境已安装 lark-cli，验证只读命令 auth status 能真实跑通并返回结构化 JSON。"""
    if resolve_lark_cli_command() is None:
        pytest.skip("lark-cli not installed on host")

    async def _noop_audit(**_kwargs):
        return None

    monkeypatch.setattr("agents.supervisor.write_agent_audit_log", _noop_audit)

    ctx = RunContext(
        thread_id="t_live_lark",
        role_mode="hr_admin",
        view_epoch=1,
        authenticated_user="hr_admin",
        token_jti="jti_live",
    )
    res = await tool_lark_cli(LarkCliArgs(args=["auth", "status"], intent_summary="检查飞书登录状态"), ctx)
    assert res.ok is True
    assert res.data.get("exitCode") == 0
    assert isinstance(res.data.get("json"), dict)
    assert "identities" in res.data["json"]


def test_lark_qr_png_generation_and_safe_lookup():
    """验证真实调用 lark-cli auth qrcode 生成 PNG 二维码并可按 UUID 读取，同时拦截路径穿越。"""
    from agents.tools.lark_tools import (
        _build_lark_subprocess_env,
        _generate_qr_png_sync,
        get_lark_qr_png_bytes,
    )

    assert get_lark_qr_png_bytes("../secret") is None
    assert get_lark_qr_png_bytes("nonexistent-id") is None

    exec_prefix = resolve_lark_cli_command()
    if exec_prefix is None:
        pytest.skip("lark-cli not installed on host")

    meta = _generate_qr_png_sync(exec_prefix, _build_lark_subprocess_env(), "https://open.feishu.cn/device?user_code=TEST")
    assert meta.get("qrId")
    assert meta.get("qrImageUrl", "").startswith("/api/v1/agent/lark-qr/")
    assert meta.get("markdownQr", "").startswith("![")
    png = get_lark_qr_png_bytes(meta["qrId"])
    assert png is not None and png.startswith(b"\x89PNG")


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
        token_jti="jti_gen",
    )
    prompt = _build_supervisor_system_prompt(gen_ctx)
    assert "+url-resolve" in prompt
    assert "+record-list" in prompt
    assert "--base-token" in prompt
    assert "wiki" in prompt
