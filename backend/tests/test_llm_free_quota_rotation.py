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
    def _factory(slot: ModelSlot):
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
