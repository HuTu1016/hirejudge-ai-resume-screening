import asyncio
import pytest
from httpx import ASGITransport, AsyncClient

from api.auth import reset_login_rate_limit_memory
from core.config import get_settings
from db.pool import get_db_pool
from main import app
from pipeline.task_queue import recover_interrupted_batches, stop_batch_workers


@pytest.mark.asyncio
async def test_public_security_jwt_auth_anti_spoofing_revocation_and_rate_limit():
    """
    公网级安全回归验收：
    1. 伪造 X-Role-Mode: hr_admin + X-Admin-Scope: true 但无有效 Bearer JWT -> 严格拒绝 401；
    2. 错误密码登录 -> 401；连续失败 5 次 -> 触发 429 防暴力撞库限流；
    3. 正确密码登录签发真实 HS256 JWT -> 正常调用管理员接口并带有安全响应头；
    4. 已登录但故意切回盲筛 Header -> 拒绝 403；
    5. 调用 /auth/logout 吊销后原 JWT 复用 -> 立即失效返回 401。
    """
    reset_login_rate_limit_memory()
    settings = get_settings()
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 伪造管理员 Header 攻击（无 JWT）必须返回 401 AUTH_REQUIRED
        r_spoof = await client.post(
            "/api/v1/safety-rules/preview",
            headers={
                "X-Role-Mode": "hr_admin",
                "X-Admin-Scope": "true",
                "X-View-Epoch": "1",
            },
            json={"sampleText": "测试文本", "redlineWords": [], "customMaskWords": []},
        )
        assert r_spoof.status_code == 401
        assert r_spoof.json()["code"] == "AUTH_REQUIRED"
        # 验证公网安全响应头
        assert r_spoof.headers.get("x-content-type-options") == "nosniff"
        assert r_spoof.headers.get("x-frame-options") == "DENY"

        # 2. 防暴力破解登录限流验证（用隔离 IP 头模拟攻击者）
        attacker_ip = {"X-Forwarded-For": "203.0.113.99"}
        for _ in range(settings.login_rate_limit_max_attempts):
            r_bad = await client.post(
                "/api/v1/auth/login",
                headers=attacker_ip,
                json={"username": settings.admin_username, "password": "wrong-password-123"},
            )
            assert r_bad.status_code == 401
            assert r_bad.json()["code"] == "INVALID_CREDENTIALS"

        r_blocked = await client.post(
            "/api/v1/auth/login",
            headers=attacker_ip,
            json={"username": settings.admin_username, "password": settings.admin_password},
        )
        assert r_blocked.status_code == 429
        assert r_blocked.json()["code"] == "TOO_MANY_LOGIN_ATTEMPTS"

        # 3. 合法客户端真实密码登录签发 HS256 JWT
        r_login = await client.post(
            "/api/v1/auth/login",
            headers={"X-Forwarded-For": "198.51.100.10"},
            json={"username": settings.admin_username, "password": settings.admin_password},
        )
        assert r_login.status_code == 200
        login_data = r_login.json()
        token = login_data["accessToken"]
        assert token.count(".") == 2
        assert login_data["role"] == "hr_admin"

        # /auth/me 校验通过
        r_me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r_me.status_code == 200
        assert r_me.json()["authenticated"] is True

        # 4. 携带合法 JWT 但处于盲筛 Header -> 拒绝 403 FORBIDDEN_BLIND_ROLE
        r_blind = await client.post(
            "/api/v1/safety-rules/preview",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Role-Mode": "interviewer_blind",
                "X-View-Epoch": "2",
            },
            json={"sampleText": "测试文本", "redlineWords": [], "customMaskWords": []},
        )
        assert r_blind.status_code == 403
        assert r_blind.json()["code"] == "FORBIDDEN_BLIND_ROLE"

        # 5. 合法 JWT + 管理员 Header -> 200 成功
        r_ok = await client.post(
            "/api/v1/safety-rules/preview",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Role-Mode": "hr_admin",
                "X-Admin-Scope": "true",
                "X-View-Epoch": "2",
            },
            json={"sampleText": "毕业于清华大学，手机 13800138000", "redlineWords": [], "customMaskWords": []},
        )
        assert r_ok.status_code == 200
        assert "清华大学" in r_ok.json()["annotatedText"]

        # 6. 注销吊销后复用原 JWT -> 立即返回 401 TOKEN_REVOKED
        r_logout = await client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_logout.status_code == 200
        assert r_logout.json()["revoked"] is True

        r_after_logout = await client.post(
            "/api/v1/safety-rules/preview",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Role-Mode": "hr_admin",
                "X-Admin-Scope": "true",
                "X-View-Epoch": "3",
            },
            json={"sampleText": "测试文本", "redlineWords": [], "customMaskWords": []},
        )
        assert r_after_logout.status_code == 401
        assert r_after_logout.json()["code"] == "TOKEN_REVOKED"

    reset_login_rate_limit_memory()


@pytest.mark.asyncio
async def test_persistent_queue_recovers_interrupted_batch_on_startup():
    """验证模拟进程崩溃重启后，PostgreSQL 中滞留的 running 批处理任务能被自愈恢复扫描重新入队。"""
    pool = await get_db_pool()
    job_id = None
    batch_id = None
    try:
        async with pool.acquire() as conn:
            job_id = await conn.fetchval(
                """
                INSERT INTO jobs (title, department, description, scoring_weights)
                VALUES ('TDD_QUEUE_断点恢复测试岗', '平台部', 'Python FastAPI', '{"skill":45,"project":25,"experience":15,"education":15}'::jsonb)
                RETURNING id
                """
            )
            batch_id = await conn.fetchval(
                """
                INSERT INTO background_tasks (job_id, task_type, status, total_items, done_items)
                VALUES ($1, 'batch_ingest', 'running', 1, 0)
                RETURNING id
                """,
                job_id,
            )
            await conn.execute(
                """
                INSERT INTO batch_task_items (batch_id, job_id, display_code, original_filename, stored_file_path, stage, progress)
                VALUES ($1, $2, 'RECOVER-01', 'missing_resume.txt', '/nonexistent/resume.txt', 'ocr_parsing', 30)
                """,
                batch_id,
                job_id,
            )

        recovered_count = await recover_interrupted_batches()
        assert recovered_count >= 1
    finally:
        await stop_batch_workers()
        if job_id is not None:
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM batch_task_items WHERE job_id = $1", job_id)
                await conn.execute("DELETE FROM background_tasks WHERE job_id = $1", job_id)
                await conn.execute("DELETE FROM jobs WHERE id = $1", job_id)
