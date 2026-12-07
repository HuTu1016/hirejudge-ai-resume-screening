"""
测试 5：补偿式撤销账本（Compensating Undo，解决 R8）：
1. Turbo 模式下新建岗位 -> 自动执行并返回 ledgerId；调用 /undo 后岗位归档且写入 agent_action_undo 审计；
2. 重复撤销返回 409 ALREADY_UNDONE；
3. 当新建岗位下已入库候选人简历（产生下游依赖）时，撤销被拒绝并返回 409 UNDO_DEPENDENCY_CONFLICT；
4. 超过撤销窗口截止时间后返回 409 UNDO_WINDOW_EXPIRED。
"""

import json
import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from agents.llm_client import AssistantTurn, ToolCallItem, set_mock_tool_llm_handler
from core.config import get_settings
from db.pool import get_db_pool
from main import app


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    out = []
    for blk in raw.split("\n\n"):
        if not blk.strip():
            continue
        ev = "message"
        d = []
        for ln in blk.splitlines():
            if ln.startswith("event:"):
                ev = ln[6:].strip()
            elif ln.startswith("data:"):
                d.append(ln[5:].strip())
        if d:
            out.append((ev, json.loads("\n".join(d))))
    return out


@pytest.fixture(autouse=True)
def _clean_mock():
    set_mock_tool_llm_handler(None)
    yield
    set_mock_tool_llm_handler(None)


@pytest.mark.asyncio
async def test_turbo_compensating_undo_dependency_and_window_guards():
    settings = get_settings()
    created_jids: list[str] = []

    def _turbo_create_llm(messages, _tools):
        if any(m.get("role") == "tool" for m in messages):
            return AssistantTurn(content="Turbo 自动建岗完成。")
        return AssistantTurn(
            tool_calls=[
                ToolCallItem(
                    id="c_turbo_job",
                    name="submit_action",
                    arguments={
                        "action_name": "create_job",
                        "args": {
                            "title": f"Turbo撤销测试岗-{uuid.uuid4().hex[:6]}",
                            "department": "数据平台部",
                            "description": "负责数据仓库与实时计算",
                            "capabilities": ["SQL", "Python"],
                            "weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
                            "hardGatesSummary": "本科及以上",
                            "redlineKeywords": [],
                        },
                    },
                )
            ]
        )

    set_mock_tool_llm_handler(_turbo_create_llm)
    transport = ASGITransport(app=app)
    pool = await get_db_pool()

    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": settings.admin_username, "password": settings.admin_password},
            )
            tok = login.json()["accessToken"]
            hdr = {
                "Authorization": f"Bearer {tok}",
                "X-Role-Mode": "hr_admin",
                "X-Admin-Scope": "true",
                "X-View-Epoch": "2",
            }

            # 开启 Turbo
            r_mode = await client.put("/api/v1/agent/execution-mode", headers=hdr, json={"mode": "turbo"})
            assert r_mode.status_code == 200 and r_mode.json()["mode"] == "turbo"

            # 1. Turbo 自动建岗 1 -> 正常撤销归档
            r1 = await client.post(
                "/api/v1/agent/chat",
                headers=hdr,
                json={"threadId": f"th_u1_{uuid.uuid4().hex[:6]}", "message": "建岗1"},
            )
            ex1 = [p for e, p in _parse_sse(r1.text) if e == "action_executed"][0]
            jid1 = ex1["result"]["jobId"]
            lid1 = ex1["ledgerId"]
            created_jids.append(jid1)

            u1 = await client.post(f"/api/v1/agent/actions/{lid1}/undo", headers=hdr)
            assert u1.status_code == 200 and u1.json()["undone"] is True

            async with pool.acquire() as conn:
                st1 = await conn.fetchval("SELECT status FROM jobs WHERE id = $1::uuid", jid1)
                audit_cnt = await conn.fetchval(
                    "SELECT count(*) FROM pii_audit_logs WHERE job_id = $1::uuid AND action = 'agent_action_undo'",
                    jid1,
                )
            assert st1 == "archived"
            assert int(audit_cnt or 0) >= 1

            # 重复撤销 -> 409 ALREADY_UNDONE
            u1_dup = await client.post(f"/api/v1/agent/actions/{lid1}/undo", headers=hdr)
            assert u1_dup.status_code == 409
            assert u1_dup.json()["code"] == "ALREADY_UNDONE"

            # 2. Turbo 自动建岗 2 -> 写入一份下游简历 -> 拒绝撤销 (409 UNDO_DEPENDENCY_CONFLICT)
            r2 = await client.post(
                "/api/v1/agent/chat",
                headers=hdr,
                json={"threadId": f"th_u2_{uuid.uuid4().hex[:6]}", "message": "建岗2"},
            )
            ex2 = [p for e, p in _parse_sse(r2.text) if e == "action_executed"][0]
            jid2 = ex2["result"]["jobId"]
            lid2 = ex2["ledgerId"]
            created_jids.append(jid2)

            async with pool.acquire() as conn:
                rid = await conn.fetchval(
                    """
                    INSERT INTO resumes (job_id, candidate_code, file_name, file_type, file_size_bytes, content_hash, sanitized_full_text)
                    VALUES ($1::uuid, 'CAND-001', 'dep.txt', 'txt', 120, $2, '脱敏简历正文')
                    RETURNING id
                    """,
                    jid2,
                    "a" * 64,
                )

            u2 = await client.post(f"/api/v1/agent/actions/{lid2}/undo", headers=hdr)
            assert u2.status_code == 409
            assert u2.json()["code"] == "UNDO_DEPENDENCY_CONFLICT"

            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM resumes WHERE id = $1", rid)
                # 模拟窗口过期
                await conn.execute(
                    "UPDATE agent_action_ledger SET undo_deadline = NOW() - INTERVAL '1 minute' WHERE id = $1::uuid",
                    lid2,
                )

            # 3. 窗口过期 -> 409 UNDO_WINDOW_EXPIRED
            u2_exp = await client.post(f"/api/v1/agent/actions/{lid2}/undo", headers=hdr)
            assert u2_exp.status_code == 409
            assert u2_exp.json()["code"] == "UNDO_WINDOW_EXPIRED"
    finally:
        async with pool.acquire() as conn:
            for jid in created_jids:
                await conn.execute("DELETE FROM resumes WHERE job_id = $1::uuid", jid)
                await conn.execute("DELETE FROM jobs WHERE id = $1::uuid", jid)
