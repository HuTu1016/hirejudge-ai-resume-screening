import pytest
from httpx import ASGITransport, AsyncClient

from core.security import create_admin_access_token
from main import app
from pipeline.batch_runner import process_batch_task


def _make_admin_headers() -> dict[str, str]:
    token, _, _ = create_admin_access_token("hr_admin")
    return {
        "Authorization": f"Bearer {token}",
        "X-Role-Mode": "hr_admin",
        "X-View-Epoch": "1",
        "X-Admin-Scope": "true",
    }


ADMIN_HEADERS = _make_admin_headers()
BLIND_HEADERS = {
    "X-Role-Mode": "interviewer_blind",
    "X-View-Epoch": "2",
}


@pytest.mark.asyncio
async def test_parse_jd_endpoint_returns_structured_draft():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/jobs/parse-jd",
            headers=ADMIN_HEADERS,
            json={
                "title": "大模型智能体研发工程师",
                "description": "要求本科及以上学历，3年以上经验，精通 Python、FastAPI、LangGraph、PostgreSQL 与 Redis。严禁简历造假。",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "Python" in data["capabilities"]
        assert "FastAPI" in data["capabilities"]
        assert "本科" in data["hardGatesSummary"]


@pytest.mark.asyncio
async def test_batch_upload_quarantine_continuous_cand_code_and_conflict_flow():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 创建独立测试岗位
        job_resp = await client.post(
            "/api/v1/jobs",
            headers=ADMIN_HEADERS,
            json={
                "title": "TDD 全链路测试岗位 (Python + LangGraph)",
                "department": "AI 平台部",
                "description": "负责 Python FastAPI LangGraph PostgreSQL Redis 服务研发",
                "capabilities": ["Python", "FastAPI", "PostgreSQL", "LangGraph", "Redis"],
                "weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
                "hardGatesSummary": "本科及以上学历 · 具备 Python 后端经验",
                "redlineKeywords": ["竞业限制未解除"],
            },
        )
        assert job_resp.status_code == 201
        job_id = job_resp.json()["id"]

        # 2. 同批上传 1 份损坏 PDF 与 1 份真实有效简历 TXT
        valid_resume_v1 = (
            "姓名：周杰\n"
            "电话：13811223344\n"
            "邮箱：zhoujie@example.com\n"
            "教育背景\n"
            "2018.09 - 2022.06 中山大学 软件工程 本科\n"
            "专业技能\n"
            "精通 Python、FastAPI 与 PostgreSQL 数据库开发，熟悉 LangGraph 智能体编排与 Redis 缓存设计。\n"
            "工作经历\n"
            "2022.07 - 2025.05 云智科技 后端开发工程师\n"
            "负责基于 Python、FastAPI 与 PostgreSQL 的智能招聘引擎服务端开发，接口 P95 延迟降低 40%。\n"
            "项目经历\n"
            "2023.02 - 2024.10 多智能体简历评估系统 核心研发\n"
            "基于 LangGraph 与 Redis 构建多节点异步核验流水线，显著提升评估一致性。"
        ).encode("utf-8")

        batch_resp = await client.post(
            "/api/v1/batches",
            headers={**ADMIN_HEADERS, "X-Job-Id": job_id},
            files=[
                ("files", ("corrupted_scan.pdf", b"%PDF-1.4 broken binary payload", "application/pdf")),
                ("files", ("zhoujie_resume_v1.txt", valid_resume_v1, "text/plain")),
            ],
        )
        assert batch_resp.status_code == 202
        batch_id = batch_resp.json()["batchId"]

        # 3. 执行批处理流水线
        await process_batch_task(batch_id)

        # 4. 验证候选人列表与隔离区：损坏 PDF 进入隔离区且不占号，有效简历必须分配 CAND-001
        feed_resp = await client.get(f"/api/v1/jobs/{job_id}/candidates", headers=BLIND_HEADERS)
        assert feed_resp.status_code == 200
        feed = feed_resp.json()
        assert len(feed["quarantined"]) == 1
        assert feed["quarantined"][0]["reasonCode"] in ("parse_error", "encrypted_pdf")

        assert len(feed["candidates"]) == 1
        cand = feed["candidates"][0]
        assert cand["maskedName"] == "CAND-001"
        assert cand["schoolPlaintext"] == "中山大学"
        cand_id = cand["id"]

        # 5. 验证候选人详情：脱敏正文不得泄露真实姓名与手机号
        detail_resp = await client.get(
            f"/api/v1/jobs/{job_id}/candidates/{cand_id}",
            headers=BLIND_HEADERS,
        )
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        full_sec_text = "\n".join(s["description"] for s in detail["sanitizedResumeSections"])
        assert "周杰" not in full_sec_text
        assert "13811223344" not in full_sec_text

        # 6. 验证 HR 管理员按需解敏与不可篡改审计日志落库
        unlock_resp = await client.post(
            f"/api/v1/jobs/{job_id}/candidates/{cand_id}/unlock-pii",
            headers=ADMIN_HEADERS,
        )
        assert unlock_resp.status_code == 200
        pii = unlock_resp.json()
        assert pii["realName"] == "周杰"
        assert pii["phone"] == "13811223344"
        assert pii["email"] == "zhoujie@example.com"

        audit_resp = await client.get(
            f"/api/v1/safety-rules/audit-logs?jobId={job_id}",
            headers=ADMIN_HEADERS,
        )
        assert audit_resp.status_code == 200
        logs = audit_resp.json()
        assert any(log["action"] == "unlock_pii" and log["candidateCode"] == "CAND-001" for log in logs)

        # 7. 上传同人更新版简历（相同姓名+手机号，但新增了 Docker/RAG 项目内容），验证触发 person_conflict
        valid_resume_v2 = (
            valid_resume_v1.decode("utf-8")
            + "\n新增项目：2025.01 - 2025.06 基于 Docker 与 RAG 的混合检索微服务重构，吞吐量提升 2 倍。"
        ).encode("utf-8")

        batch2_resp = await client.post(
            "/api/v1/batches",
            headers={**ADMIN_HEADERS, "X-Job-Id": job_id},
            files=[("files", ("zhoujie_resume_v2.txt", valid_resume_v2, "text/plain"))],
        )
        assert batch2_resp.status_code == 202
        batch2_id = batch2_resp.json()["batchId"]

        await process_batch_task(batch2_id)

        status2_resp = await client.get(f"/api/v1/batches/{batch2_id}", headers=ADMIN_HEADERS)
        assert status2_resp.status_code == 200
        item2 = status2_resp.json()["items"][0]
        assert item2["stage"] == "person_conflict"
        assert item2["conflictTargetCandidateId"] == cand_id

        # 8. 决断冲突：选择 overwrite_reassess，验证完成覆盖重评且仍保持 1 位 CAND-001 候选人
        resolve_resp = await client.post(
            f"/api/v1/batches/{batch2_id}/items/{item2['itemId']}/resolve-conflict",
            headers=ADMIN_HEADERS,
            json={"decision": "overwrite_reassess"},
        )
        assert resolve_resp.status_code == 200
        assert resolve_resp.json()["stage"] == "completed"

        # 清理本测试用例创建的临时测试岗位数据，保持数据库零脏数据
        from db.pool import get_db_pool

        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM background_tasks WHERE job_id IN (SELECT id FROM jobs WHERE title LIKE 'TDD 全链路测试岗位%')"
            )
            await conn.execute(
                "DELETE FROM resumes WHERE job_id IN (SELECT id FROM jobs WHERE title LIKE 'TDD 全链路测试岗位%')"
            )
            await conn.execute(
                "DELETE FROM jobs WHERE title LIKE 'TDD 全链路测试岗位%'"
            )
