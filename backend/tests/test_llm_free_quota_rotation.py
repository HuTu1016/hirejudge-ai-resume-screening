from types import SimpleNamespace
import pytest
from httpx import ASGITransport, AsyncClient

from agents import llm_client
from core.config import ModelSlot, get_settings
from core.exceptions import AllFreeModelsExhaustedError
from core.security import create_admin_access_token
from main import app

_admin_token, _, _ = create_admin_access_token("hr_admin")
ADMIN_HEADERS = {
    "Authorization": f"Bearer {_admin_token}",
    "X-Role-Mode": "hr_admin",
    "X-View-Epoch": "1",
    "X-Admin-Scope": "true",
}


class FakeTeleAIQuotaError(Exception):
    """模拟天翼 AI 开放平台额度耗尽（HTTP 402 / insufficient_quota）。"""

    def __init__(self, model: str):
        self.status_code = 402
        self.code = "insufficient_quota"
        self.body = {"code": "insufficient_quota", "message": f"模型 {model} 免费额度已用完"}
        super().__init__(f"Error code: 402 - {self.body}")


class FakeDashScopeQuotaError(Exception):
    """模拟阿里云百炼真实的 403 AllocationQuota.FreeTierOnly 异常结构。"""

    def __init__(self, model: str):
        self.status_code = 403
        self.code = "AllocationQuota.FreeTierOnly"
        self.body = {
            "message": (
                "Free quota exhausted. To continue accessing the model on a paid basis, "
                'please add funds or disable the "use free tier only" mode in the management console.'
            ),
            "type": "AllocationQuota.FreeTierOnly",
            "param": None,
            "code": "AllocationQuota.FreeTierOnly",
        }
        super().__init__(f"Error code: 403 - {self.body} (model={model})")


class FakeTransientRateLimitError(Exception):
    """模拟临时 RPM 限流（非免费额度耗尽，不应永久熔断）。"""

    def __init__(self):
        self.status_code = 429
        self.code = "Throttling.RateQuota"
        self.body = {"code": "Throttling.RateQuota", "message": "Requests rate limit exceeded."}
        super().__init__("Error code: 429 - Requests rate limit exceeded.")


def _make_fake_client_factory(handlers: dict[str, object], call_log: list[str]):
    def _factory(slot: ModelSlot, **_factory_kwargs):
        class _Completions:
            async def create(self, *, model: str, **_kwargs):
                call_log.append(slot.slot_id)
                action = handlers[slot.slot_id]
                if isinstance(action, Exception):
                    raise action
                if callable(action):
                    result = action()
                    if isinstance(result, Exception):
                        raise result
                    content = result
                else:
                    content = str(action)
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
                )

        return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    return _factory


@pytest.fixture(autouse=True)
async def _isolate_llm_state(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MODELSCOPE_API_KEY", "")
    monkeypatch.setenv("TELEAI_API_KEY", "sk-test-teleai-key-123456")
    monkeypatch.setenv("TELEAI_MODELS", "Xing4.1-Preview")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test-dashscope-key-123456")
    monkeypatch.setenv("FREE_MODEL_POOL", "qwen3.8-omni-flash,kimi-k3.1-pro,qwen4-max")
    get_settings.cache_clear()
    await llm_client.reset_exhausted_free_models()
    yield
    await llm_client.reset_exhausted_free_models()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_teleai_first_then_rotate_to_dashscope_when_exhausted(
    monkeypatch: pytest.MonkeyPatch,
):
    """第一优先调用天翼 AI Xing4.1-Preview；其耗尽后自动无缝切换至阿里云 qwen3.8-omni-flash 并记住熔断。"""
    call_log: list[str] = []
    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "teleai/Xing4.1-Preview": FakeTeleAIQuotaError("Xing4.1-Preview"),
                "dashscope/qwen3.8-omni-flash": '{"ok": true, "provider": "dashscope-omni"}',
                "dashscope/kimi-k3.1-pro": '{"ok": true}',
                "dashscope/qwen4-max": '{"ok": true}',
            },
            call_log,
        ),
    )

    slot1, data1 = await llm_client.call_llm_json_with_model("sys", "usr")
    assert slot1 == "dashscope/qwen3.8-omni-flash"
    assert data1 == {"ok": True, "provider": "dashscope-omni"}
    assert call_log == ["teleai/Xing4.1-Preview", "dashscope/qwen3.8-omni-flash"]

    # 第二次直接跳过已耗尽的天翼 AI，零撞墙
    slot2, _ = await llm_client.call_llm_json_with_model("sys", "usr")
    assert slot2 == "dashscope/qwen3.8-omni-flash"
    assert call_log == [
        "teleai/Xing4.1-Preview",
        "dashscope/qwen3.8-omni-flash",
        "dashscope/qwen3.8-omni-flash",
    ]


@pytest.mark.asyncio
async def test_rotate_all_four_slots_to_last_qwen4_max(monkeypatch: pytest.MonkeyPatch):
    """前 3 个跨平台模型全部耗尽 -> 自动切到最后一个 dashscope/qwen4-max 成功。"""
    call_log: list[str] = []
    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "teleai/Xing4.1-Preview": FakeTeleAIQuotaError("Xing4.1-Preview"),
                "dashscope/qwen3.8-omni-flash": FakeDashScopeQuotaError("qwen3.8-omni-flash"),
                "dashscope/kimi-k3.1-pro": FakeDashScopeQuotaError("kimi-k3.1-pro"),
                "dashscope/qwen4-max": '{"score": 94}',
            },
            call_log,
        ),
    )

    slot, data = await llm_client.call_llm_json_with_model("sys", "usr")
    assert slot == "dashscope/qwen4-max"
    assert data == {"score": 94}
    assert call_log == [
        "teleai/Xing4.1-Preview",
        "dashscope/qwen3.8-omni-flash",
        "dashscope/kimi-k3.1-pro",
        "dashscope/qwen4-max",
    ]


@pytest.mark.asyncio
async def test_raise_402_only_when_teleai_and_all_dashscope_exhausted(
    monkeypatch: pytest.MonkeyPatch,
):
    """天翼 AI + 阿里云全部 4 个免费模型均耗尽 -> 抛出 402 ALL_FREE_QUOTA_EXHAUSTED 报额度不够。"""
    call_log: list[str] = []
    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "teleai/Xing4.1-Preview": FakeTeleAIQuotaError("Xing4.1-Preview"),
                "dashscope/qwen3.8-omni-flash": FakeDashScopeQuotaError("qwen3.8-omni-flash"),
                "dashscope/kimi-k3.1-pro": FakeDashScopeQuotaError("kimi-k3.1-pro"),
                "dashscope/qwen4-max": FakeDashScopeQuotaError("qwen4-max"),
            },
            call_log,
        ),
    )

    with pytest.raises(AllFreeModelsExhaustedError) as exc_info:
        await llm_client.call_llm_json("sys", "usr")

    assert exc_info.value.status_code == 402
    assert exc_info.value.code == "ALL_FREE_QUOTA_EXHAUSTED"
    assert "额度不够" in exc_info.value.detail
    assert len(call_log) == 4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/jobs/parse-jd",
            headers=ADMIN_HEADERS,
            json={"title": "AI 工程师", "description": "熟悉 Python、FastAPI、LangGraph，本科及以上"},
        )
        assert resp.status_code == 402
        body = resp.json()
        assert body["code"] == "ALL_FREE_QUOTA_EXHAUSTED"
        assert "额度不够" in body["detail"]
        assert len(call_log) == 4

        reset_resp = await client.post("/api/v1/health/reset-quota-cache", headers=ADMIN_HEADERS)
        assert reset_resp.status_code == 200
        assert reset_resp.json()["availableFreeModels"] == [
            "teleai/Xing4.1-Preview",
            "dashscope/qwen3.8-omni-flash",
            "dashscope/kimi-k3.1-pro",
            "dashscope/qwen4-max",
        ]


@pytest.mark.asyncio
async def test_transient_rate_limit_does_not_permanently_block_teleai(
    monkeypatch: pytest.MonkeyPatch,
):
    """天翼 AI 遇临时 RPM 限流时本次顺延至阿里云，不永久熔断，下次恢复优先使用天翼 AI。"""
    attempts = {"teleai": 0}

    def teleai_behavior():
        attempts["teleai"] += 1
        if attempts["teleai"] == 1:
            return FakeTransientRateLimitError()
        return '{"recovered": "teleai"}'

    call_log: list[str] = []
    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "teleai/Xing4.1-Preview": teleai_behavior,
                "dashscope/qwen3.8-omni-flash": '{"fallback_once": true}',
                "dashscope/kimi-k3.1-pro": '{"unused": true}',
                "dashscope/qwen4-max": '{"unused": true}',
            },
            call_log,
        ),
    )

    s1, d1 = await llm_client.call_llm_json_with_model("sys", "usr")
    assert s1 == "dashscope/qwen3.8-omni-flash"
    assert d1 == {"fallback_once": True}

    s2, d2 = await llm_client.call_llm_json_with_model("sys", "usr")
    assert s2 == "teleai/Xing4.1-Preview"
    assert d2 == {"recovered": "teleai"}


@pytest.mark.asyncio
async def test_modelscope_slot_takes_priority_and_rotates_on_429(
    monkeypatch: pytest.MonkeyPatch,
):
    """配置 MODELSCOPE_API_KEY 时优先生效，关闭思考链使用 enable_thinking=False，且 429 临时限流无缝切下一模型不永久拉黑。"""
    monkeypatch.setenv("MODELSCOPE_API_KEY", "ms-test-token-123456")
    monkeypatch.setenv(
        "MODELSCOPE_MODELS",
        "deepseek-ai/DeepSeek-V4.1-Flash-1214:auto,Qwen/Qwen3.8-Flash-Next:auto",
    )
    get_settings.cache_clear()
    await llm_client.reset_exhausted_free_models()

    slots = get_settings().ordered_model_slots
    assert slots[0].slot_id == "modelscope/deepseek-ai/DeepSeek-V4.1-Flash-1214:auto"
    assert slots[0].thinking_extra_body == {"enable_thinking": False}
    assert slots[1].slot_id == "modelscope/Qwen/Qwen3.8-Flash-Next:auto"

    attempts = {"primary": 0}
    call_log: list[str] = []

    def primary_behavior():
        attempts["primary"] += 1
        if attempts["primary"] == 1:
            return FakeTransientRateLimitError()
        return '{"ok": "deepseek"}'

    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "modelscope/deepseek-ai/DeepSeek-V4.1-Flash-1214:auto": primary_behavior,
                "modelscope/Qwen/Qwen3.8-Flash-Next:auto": '{"ok": "qwen_backup"}',
                "teleai/Xing4.1-Preview": '{"unused": true}',
                "dashscope/qwen3.8-omni-flash": '{"unused": true}',
                "dashscope/kimi-k3.1-pro": '{"unused": true}',
                "dashscope/qwen4-max": '{"unused": true}',
            },
            call_log,
        ),
    )

    r1 = await llm_client.call_llm_json_with_model("sys", "u1")
    assert r1 is not None
    assert r1[0] == "modelscope/Qwen/Qwen3.8-Flash-Next:auto"

    r2 = await llm_client.call_llm_json_with_model("sys", "u2")
    assert r2 is not None
    assert r2[0] == "modelscope/deepseek-ai/DeepSeek-V4.1-Flash-1214:auto"
    assert r2[1] == {"ok": "deepseek"}


@pytest.mark.asyncio
async def test_modelscope_magicubes_409_detected_and_honest_fallback(
    monkeypatch: pytest.MonkeyPatch,
):
    """魔搭返回 HTTP 409 Magicubes are unavailable 时精准判定额度耗尽；总控诚实告知额度不足而不瞎答本地知识库统计。"""
    from agents.runtime.context import RunContext
    from agents.supervisor import _deterministic_supervisor_fallback

    class FakeModelScopeMagicubesError(Exception):
        def __init__(self):
            self.status_code = 409
            self.body = {
                "message": "Magicubes are unavailable (exhausted or not supported for this model), and no provider API key is configured for this model."
            }
            super().__init__(
                "Error code: 409 - Magicubes are unavailable (exhausted or not supported for this model), and no provider API key is configured for this model."
            )

    assert llm_client.is_quota_exhausted_error(FakeModelScopeMagicubesError()) is True

    monkeypatch.setenv("MODELSCOPE_API_KEY", "ms-test-token-123456")
    monkeypatch.setenv(
        "MODELSCOPE_MODELS",
        "deepseek-ai/DeepSeek-V4.1-Flash-1214:auto,Qwen/Qwen3.8-Flash-Next:auto",
    )
    monkeypatch.setenv("TELEAI_API_KEY", "")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "")
    get_settings.cache_clear()
    await llm_client.reset_exhausted_free_models()

    call_log: list[str] = []
    monkeypatch.setattr(
        llm_client,
        "_get_openai_client",
        _make_fake_client_factory(
            {
                "modelscope/deepseek-ai/DeepSeek-V4.1-Flash-1214:auto": FakeModelScopeMagicubesError(),
                "modelscope/Qwen/Qwen3.8-Flash-Next:auto": FakeModelScopeMagicubesError(),
            },
            call_log,
        ),
    )

    with pytest.raises(AllFreeModelsExhaustedError):
        await llm_client.call_llm_json("sys", "usr")
    status = await llm_client.get_free_quota_status()
    assert status["allFreeQuotaExhausted"] is True

    # 额度耗尽时问飞书 PRD：严禁瞎去搜本地知识库返回“命中 5 条真实条款”，必须明确告知模型额度耗尽
    ctx = RunContext(thread_id="th_quota_honest", role_mode="hr_admin", view_epoch=1, workspace_id="general")
    fb = await _deterministic_supervisor_fallback("飞书文档中查小芸相关的PRD，找到小芸都有什么功能", ctx, quota_exhausted=True)
    assert "额度已耗尽" in fb or "额度已用尽" in fb
    assert "不受影响" in fb
    assert "命中" not in fb


