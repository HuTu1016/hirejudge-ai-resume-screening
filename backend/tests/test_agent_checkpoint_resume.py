"""
测试 4：PostgreSQL 检查点（AsyncPostgresSaver）挂起审批、断点恢复与身份绑定作废（R10）：
1. Review 模式下发起写动作 -> interrupt() 挂起并返回 approval_required；
2. 同一 HR 管理员身份调用 /resume 批准 -> 从 Postgres 检查点恢复并落库岗位；
3. 挂起期间切回盲筛（view_epoch 变更）或登出吊销 JWT -> 尝试恢复返回 403 APPROVAL_VOIDED 且挂起记录置为 voided。
"""

import json
import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from agents.llm_client import AssistantTurn, ToolCallItem, set_mock_tool_llm_handler
from agents.runtime.checkpoint import get_checkpointer_status, init_agent_checkpointer
from core.config import get_settings
from db.pool import get_db_pool
from main import app


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for blk in raw.split("\n\n"):
        blk = blk.strip()
        if not blk:
            continue
        ev = "message"
        data_lines: list[str] = []
        for ln in blk.splitlines():
            if ln.startswith("event:"):
                ev = ln[6:].strip()
            elif ln.startswith("data:"):
                data_lines.append(ln[5:].strip())
        if data_lines:
            events.append((ev, json.loads("\n".join(data_lines))))
    return events


@pytest.fixture(autouse=True)
def _clean_mock():
    set_mock_tool_llm_handler(None)
    yield
    set_mock_tool_llm_handler(None)


@pytest.mark.asyncio
async def test_postgres_checkpoint_pause_resume_and_void_on_logout_or_epoch_shift():
    await init_agent_checkpointer()
    status = get_checkpointer_status()
    assert status["persistent"] is True, f"Expected persistent Postgres checkpointer, got {status}"

    settings = get_settings()
    job_title_ok = f"检查点恢复测试岗位-{uuid.uuid4().hex[:6]}"
    job_title_void = f"检查点作废测试岗位-{uuid.uuid4().hex[:6]}"

    def _mock_supervisor(messages, _tools):
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        if has_tool_result:
            return AssistantTurn(content="已从检查点恢复并成功创建招聘岗位！")
        user_txt = " ".join(str(m.get("content") or "") for m in messages if m.get("role") == "user")
        title = job_title_void if "作废" in user_txt else job_title_ok
        return AssistantTurn(
            tool_calls=[
                ToolCallItem(
                    id="call_create_1",
                    name="submit_action",
                    arguments={
                        "action_name": "create_job",
                        "args": {
                            "title": title,
                            "department": "智能体平台部",
                            "description": "负责多智能体系统架构研发",
                            "capabilities": ["Python", "LangGraph"],
                            "weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
                            "hardGatesSummary": "本科及以上",
                            "redlineKeywords": [],
                        },
                    },
                )
            ]
        )

    set_mock_tool_llm_handler(_mock_supervisor)

    transport = ASGITransport(app=app)
    created_job_id: str | None = None
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            login1 = await client.post(
                "/api/v1/auth/login",
                json={"username": settings.admin_username, "password": settings.admin_password},
            )
            assert login1.status_code == 200
            tok1 = login1.json()["accessToken"]
            hdr1 = {
                "Authorization": f"Bearer {tok1}",
                "X-Role-Mode": "hr_admin",
                "X-Admin-Scope": "true",
                "X-View-Epoch": "2",
            }

            # 1. Review 模式下发起建岗 -> 挂起等待审批
            tid1 = f"th_resume_{uuid.uuid4().hex[:8]}"
            r_chat = await client.post(
                "/api/v1/agent/chat",
                headers=hdr1,
                json={"threadId": tid1, "message": "请帮我新建一个智能体架构师岗位"},
            )
            assert r_chat.status_code == 200
            evs = _parse_sse(r_chat.text)
            approvals = [p for e, p in evs if e == "approval_required"]
            done_ev = [p for e, p in evs if e == "done"][-1]
            assert len(approvals) == 1
            assert done_ev["status"] == "awaiting_approval"
            action_id = approvals[0]["actionId"]

            # 2. 同一身份批准并修改部门名称后恢复执行 -> 岗位成功落库
            r_res = await client.post(
                f"/api/v1/agent/runs/{tid1}/resume",
                headers=hdr1,
                json={
                    "actionId": action_id,
                    "decision": "edit",
                    "editedArgs": {"department": "AI 基础架构部"},
                },
            )
            assert r_res.status_code == 200
            res_evs = _parse_sse(r_res.text)
            executed = [p for e, p in res_evs if e == "action_executed"]
            done2 = [p for e, p in res_evs if e == "done"][-1]
            assert len(executed) == 1
            assert done2["status"] == "completed"
            created_job_id = executed[0]["result"]["jobId"]
            assert created_job_id

            # 3. 发起第 2 个挂起请求，随后管理员切换视角代次（viewEpoch 2 -> 3）或注销 -> 恢复必须 403 作废
            tid2 = f"th_void_{uuid.uuid4().hex[:8]}"
            r_chat2 = await client.post(
                "/api/v1/agent/chat",
                headers=hdr1,
                json={"threadId": tid2, "message": "测试作废挂起建岗"},
            )
            act_id2 = [p for e, p in _parse_sse(r_chat2.text) if e == "approval_required"][0]["actionId"]

            # 视角代次已变更为 3（模拟切回过盲筛）
            hdr_epoch_changed = {**hdr1, "X-View-Epoch": "3"}
            r_void = await client.post(
                f"/api/v1/agent/runs/{tid2}/resume",
                headers=hdr_epoch_changed,
                json={"actionId": act_id2, "decision": "approve"},
            )
            assert r_void.status_code == 403
            assert r_void.json()["code"] == "APPROVAL_VOIDED"

            # 4. 再建第 3 个挂起请求并调用 /auth/logout -> 自动置为 voided
            tid3 = f"th_logout_{uuid.uuid4().hex[:8]}"
            r_chat3 = await client.post(
                "/api/v1/agent/chat",
                headers=hdr1,
                json={"threadId": tid3, "message": "测试作废登出挂起"},
            )
            act_id3 = [p for e, p in _parse_sse(r_chat3.text) if e == "approval_required"][0]["actionId"]

            await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                st = await conn.fetchval(
                    "SELECT status FROM agent_pending_actions WHERE id = $1::uuid",
                    act_id3,
                )
            assert st == "voided"
    finally:
        if created_job_id:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM jobs WHERE id = $1::uuid", created_job_id)
