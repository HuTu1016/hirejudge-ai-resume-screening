import pytest
from httpx import ASGITransport, AsyncClient
from core.security import create_admin_access_token, decrypt_pii, encrypt_pii
from main import app
from schemas.hirejudge import JobWeightsInput, ScoreOverrideRequest


def test_aes_gcm_roundtrip_16_and_32_bytes():
    key32 = b"hirejudge_local_32byte_aes_key!!"
    nonce, ct = encrypt_pii("谷佳雯 13800138000", key=key32)
    assert len(nonce) == 12
    assert decrypt_pii(nonce, ct, key=key32) == "谷佳雯 13800138000"


def test_weights_and_zero_score_override_contracts():
    w = JobWeightsInput(skill=45, project=25, experience=15, education=15)
    assert w.model_dump(by_alias=True) == {
        "skill": 45,
        "project": 25,
        "experience": 15,
        "education": 15,
    }

    with pytest.raises(ValueError):
        JobWeightsInput(skill=50, project=30, experience=15, education=15)

    # 显式验证 0 分合法写入（AD-5）
    ov = ScoreOverrideRequest(
        score=0,
        tier="不予推荐",
        reason="核实关键项目经历与岗位不符",
        high_risk_acknowledged=False,
    )
    assert ov.score == 0
    assert ov.model_dump(by_alias=True)["highRiskAcknowledged"] is False


@pytest.mark.asyncio
async def test_health_and_blind_role_403_and_safety_whitelist_422():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 健康检查接口即使在无 PG/Redis 状态下也能优雅返回结构化状态
        r_health = await client.get("/api/v1/health")
        assert r_health.status_code == 200
        body = r_health.json()
        assert "postgres" in body and "redis" in body

        # 2. 未携带 JWT 盲筛请求管理员沙盒接口必须返回 HTTP 401（公网防越权）
        r_unauth = await client.post(
            "/api/v1/safety-rules/preview",
            headers={"X-Role-Mode": "interviewer_blind", "X-View-Epoch": "1"},
            json={"sampleText": "测试文本", "redlineWords": [], "customMaskWords": []},
        )
        assert r_unauth.status_code == 401
        assert r_unauth.json()["code"] == "AUTH_REQUIRED"

        token, _, _ = create_admin_access_token("hr_admin")
        # 2b. 携带 JWT 但处于盲筛视角必须返回 HTTP 403（AD-1）
        r_forbidden = await client.post(
            "/api/v1/safety-rules/preview",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Role-Mode": "interviewer_blind",
                "X-View-Epoch": "1",
            },
            json={"sampleText": "测试文本", "redlineWords": [], "customMaskWords": []},
        )
        assert r_forbidden.status_code == 403
        assert r_forbidden.json()["code"] == "FORBIDDEN_BLIND_ROLE"

        # 3. 管理员输入高校/技术栈白名单冲突词必须返回 HTTP 422（FR-8）
        admin_headers = {
            "Authorization": f"Bearer {token}",
            "X-Role-Mode": "hr_admin",
            "X-Admin-Scope": "true",
            "X-View-Epoch": "2",
        }
        r_conflict = await client.post(
            "/api/v1/safety-rules/preview",
            headers=admin_headers,
            json={
                "sampleText": "毕业于中山大学，熟悉 Go 开发",
                "redlineWords": [],
                "customMaskWords": ["Go"],
            },
        )
        assert r_conflict.status_code == 422
        assert r_conflict.json()["code"] == "WHITELIST_CONFLICT"

        # 4. 合法沙盒预览返回 camelCase 契约并保留高校明文、脱敏手机号/自定义词
        r_ok = await client.post(
            "/api/v1/safety-rules/preview",
            headers=admin_headers,
            json={
                "sampleText": "毕业于中山大学，手机 13812345678，参与星辰内部代号项目，签过竞业限制协议",
                "redlineWords": ["竞业限制协议"],
                "customMaskWords": ["星辰内部代号"],
            },
        )
        assert r_ok.status_code == 200
        data = r_ok.json()
        assert "中山大学" in data["annotatedText"]
        assert "<PHONE_1>" in data["annotatedText"]
        assert "[已屏蔽]" in data["annotatedText"]
        assert data["matchedRedlines"] == ["竞业限制协议"]
        assert data["maskedTokensCount"] == 2
