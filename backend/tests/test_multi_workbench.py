"""
OmniWork 多工作台平台自动化测试（覆盖核心权限边界、偏好持久化、跨台隔离与知识库作用域）：
1. GET/PUT /api/v1/workbenches：验证不同角色目录可见性、默认落点、不可移除 general、member 越权钉选 hiring 被 403 拦截；
2. member 普通办公成员物理隔离：访问 /jobs、/candidates、/copilot、/agent/chat(workspace_id='hiring')、/agent/threads?workspace_id=hiring 均返回 403；
3. general 工作台智能体分域：识别明确招聘指令触发 workbench_handoff SSE 事件，硬拦截招聘子智能体委派与招聘写动作；
4. agent_runs 按 workspace_id 隔离会话列表；
5. kb_documents 按 workspace_id 过滤且 member 不可查看 hiring 专属制度文档。
"""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from agents.runtime.context import RunContext
from agents.supervisor import (
    SubmitActionArgs,
    _run_single_delegation,
    tool_submit_action,
)
from core.security import create_access_token, hash_password
from db.pool import get_db_pool
from main import app


async def _create_temp_user(role: str) -> tuple[str, str, str]:
    """创建临时测试用户并返回 (user_id, username, access_token)，测试结束需清理。"""
    uname = f"ut_mw_{role}_{uuid.uuid4().hex[:8]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '测试部门', $4, TRUE)
            RETURNING id::text
            """,
            uname,
            hash_password("TestPass@2026"),
            f"测试-{role}",
            role,
        )
    token, _, _ = create_access_token(
        user_id=uid,
        username=uname,
        display_name=f"测试-{role}",
        department="测试部门",
        system_role=role,  # type: ignore[arg-type]
    )
    return uid, uname, token


async def _cleanup_temp_users(user_ids: list[str]) -> None:
    if not user_ids:
        return
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM agent_runs WHERE user_id = ANY($1::uuid[])", user_ids)
        await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", user_ids)


@pytest.mark.asyncio
async def test_workbench_catalog_preferences_and_member_isolation():
    created_users: list[str] = []
    try:
        admin_uid, _, admin_tok = await _create_temp_user("admin")
        hr_uid, _, hr_tok = await _create_temp_user("hr")
        member_uid, _, member_tok = await _create_temp_user("member")
        created_users.extend([admin_uid, hr_uid, member_uid])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. admin 首次落点 general，默认钉选 [general, hiring, grj]
            res_admin = await client.get(
                "/api/v1/workbenches",
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert res_admin.status_code == 200
            data_admin = res_admin.json()
            assert data_admin["recommendedWorkbench"] == "general"
            assert data_admin["pinned"] == ["general", "hiring", "grj"]
            assert len(data_admin["upcoming"]) >= 3

            # 2. hr 首次落点 hiring，默认钉选 [general, hiring]
            res_hr = await client.get(
                "/api/v1/workbenches",
                headers={"Authorization": f"Bearer {hr_tok}"},
            )
            assert res_hr.status_code == 200
            assert res_hr.json()["recommendedWorkbench"] == "hiring"
            assert res_hr.json()["lastWorkbench"] == "hiring"

            # 3. hr 可移除 hiring（不可移除 general，即便不传 general 也会强制保留 general）
            res_unpin = await client.put(
                "/api/v1/workbenches/preferences",
                headers={"Authorization": f"Bearer {hr_tok}"},
                json={"pinnedWorkbenches": [], "lastWorkbench": "general"},
            )
            assert res_unpin.status_code == 200
            assert res_unpin.json()["pinned"] == ["general"]
            assert res_unpin.json()["lastWorkbench"] == "general"

            # 重新加回 hiring 并切换
            res_repin = await client.put(
                "/api/v1/workbenches/preferences",
                headers={"Authorization": f"Bearer {hr_tok}"},
                json={"pinnedWorkbenches": ["general", "hiring"], "lastWorkbench": "hiring"},
            )
            assert res_repin.status_code == 200
            assert res_repin.json()["pinned"] == ["general", "hiring"]
            assert res_repin.json()["lastWorkbench"] == "hiring"

            # 4. member 仅可见 general，不可访问 hiring
            res_mem = await client.get(
                "/api/v1/workbenches",
                headers={"Authorization": f"Bearer {member_tok}"},
            )
            assert res_mem.status_code == 200
            mem_data = res_mem.json()
            assert [w["id"] for w in mem_data["available"]] == ["general"]
            assert mem_data["pinned"] == ["general"]
            hiring_entry = next(w for w in mem_data["catalog"] if w["id"] == "hiring")
            assert hiring_entry["accessible"] is False

            # member 试图越权钉选 hiring -> 403
            res_mem_pin = await client.put(
                "/api/v1/workbenches/preferences",
                headers={"Authorization": f"Bearer {member_tok}"},
                json={"pinnedWorkbenches": ["general", "hiring"]},
            )
            assert res_mem_pin.status_code == 403

            # 5. member 物理隔离：访问全部招聘业务 API 均返回 403
            mem_headers = {"Authorization": f"Bearer {member_tok}"}
            assert (await client.get("/api/v1/jobs", headers=mem_headers)).status_code == 403
            assert (
                await client.get("/api/v1/agent/threads?workspace_id=hiring", headers=mem_headers)
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/agent/chat",
                    headers=mem_headers,
                    json={"workspaceId": "hiring", "message": "查一下招聘漏斗"},
                )
            ).status_code == 403
            assert (
                await client.get("/api/v1/kb/documents?workspace_id=hiring", headers=mem_headers)
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/copilot/chat",
                    headers=mem_headers,
                    json={"message": "对比候选人"},
                )
            ).status_code == 403

            # member 可正常读取通用/全平台知识库和通用会话列表
            assert (await client.get("/api/v1/kb/documents", headers=mem_headers)).status_code == 200
            assert (
                await client.get("/api/v1/agent/threads?workspace_id=general", headers=mem_headers)
            ).status_code == 200
    finally:
        await _cleanup_temp_users(created_users)


@pytest.mark.asyncio
async def test_general_workbench_handoff_and_hard_domain_guards():
    created_users: list[str] = []
    try:
        hr_uid, _, hr_tok = await _create_temp_user("hr")
        member_uid, _, member_tok = await _create_temp_user("member")
        created_users.extend([hr_uid, member_uid])

        # 1. 代码级硬拦截：general 工作台禁止委派招聘子智能体，也禁止提交招聘域写动作
        gen_ctx = RunContext(
            thread_id="th_guard_test",
            role_mode="hr_admin",
            view_epoch=1,
            workspace_id="general",
            system_role="hr",
            authenticated_user="ut_hr",
            token_jti="jti_guard",
        )
        del_res = await _run_single_delegation("matching", "找高分候选人", "返回候选人清单", gen_ctx)
        assert del_res.ok is False
        assert "不开放招聘专属子智能体" in del_res.summary

        act_res = await tool_submit_action(
            SubmitActionArgs(action_name="create_job", args={"title": "测试岗"}),
            gen_ctx,
        )
        assert act_res.ok is False
        assert "无法执行招聘域写动作" in act_res.summary

        # 2. SSE 跨台引导：在 general 工作台提出明确招聘诉求时，返回 workbench_handoff 事件
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # HR 有招聘权限 -> canAccess=True
            r_hr = await client.post(
                "/api/v1/agent/chat",
                headers={"Authorization": f"Bearer {hr_tok}"},
                json={"workspaceId": "general", "message": "帮我对比候选人并查看招聘漏斗"},
            )
            assert r_hr.status_code == 200
            assert "event: workbench_handoff" in r_hr.text
            handoff_line = next(
                line for line in r_hr.text.splitlines() if line.startswith("data:") and "targetWorkbench" in line
            )
            payload_hr = json.loads(handoff_line[5:].strip())
            assert payload_hr["targetWorkbench"] == "hiring"
            assert payload_hr["canAccess"] is True

            # member 无招聘权限 -> canAccess=False
            r_mem = await client.post(
                "/api/v1/agent/chat",
                headers={"Authorization": f"Bearer {member_tok}"},
                json={"workspaceId": "general", "message": "帮我筛选简历并发送面试邀请"},
            )
            assert r_mem.status_code == 200
            assert "event: workbench_handoff" in r_mem.text
            handoff_line_mem = next(
                line for line in r_mem.text.splitlines() if line.startswith("data:") and "targetWorkbench" in line
            )
            payload_mem = json.loads(handoff_line_mem[5:].strip())
            assert payload_mem["targetWorkbench"] == "hiring"
            assert payload_mem["canAccess"] is False
    finally:
        await _cleanup_temp_users(created_users)


@pytest.mark.asyncio
async def test_threads_and_kb_workspace_scoping():
    created_users: list[str] = []
    created_doc_ids: list[str] = []
    try:
        hr_uid, _, hr_tok = await _create_temp_user("hr")
        member_uid, _, member_tok = await _create_temp_user("member")
        created_users.extend([hr_uid, member_uid])

        pool = await get_db_pool()
        gen_tid = f"th_gen_{uuid.uuid4().hex[:8]}"
        hire_tid = f"th_hire_{uuid.uuid4().hex[:8]}"
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agent_runs (thread_id, workspace_id, role_mode, user_id, view_epoch, execution_mode, user_message, final_answer, status)
                VALUES
                    ($1, 'general', 'hr_admin', $3::uuid, 1, 'review', '通用办公周报', '已完成周报', 'completed'),
                    ($2, 'hiring', 'hr_admin', $3::uuid, 1, 'review', '招聘漏斗诊断', '已完成诊断', 'completed')
                """,
                gen_tid,
                hire_tid,
                hr_uid,
            )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            hr_headers = {"Authorization": f"Bearer {hr_tok}"}
            mem_headers = {"Authorization": f"Bearer {member_tok}"}

            # 1. 会话列表严格按 workspace_id 隔离
            t_gen = await client.get("/api/v1/agent/threads?workspace_id=general", headers=hr_headers)
            assert t_gen.status_code == 200
            gen_ids = [x["threadId"] for x in t_gen.json()]
            assert gen_tid in gen_ids
            assert hire_tid not in gen_ids

            t_hire = await client.get("/api/v1/agent/threads?workspace_id=hiring", headers=hr_headers)
            assert t_hire.status_code == 200
            hire_ids = [x["threadId"] for x in t_hire.json()]
            assert hire_tid in hire_ids
            assert gen_tid not in hire_ids

            # 2. 知识库文档按 workspace_id 过滤且 hiring 专属文档对 member 不可见
            d_global = await client.post(
                "/api/v1/kb/documents",
                headers=hr_headers,
                json={
                    "title": f"全员报销规范-{uuid.uuid4().hex[:6]}",
                    "category": "general",
                    "workspaceId": "global",
                    "contentText": "差旅住宿报销需附正式电子发票，并在出差结束后 15 个工作日内提交审批。",
                },
            )
            assert d_global.status_code == 200
            created_doc_ids.append(d_global.json()["id"])

            d_hiring = await client.post(
                "/api/v1/kb/documents",
                headers=hr_headers,
                json={
                    "title": f"招聘内部定薪红线-{uuid.uuid4().hex[:6]}",
                    "category": "compensation",
                    "workspaceId": "hiring",
                    "contentText": "核心岗位定薪超过同级中位数 15% 时须附加事业部 VP 审批说明。",
                },
            )
            assert d_hiring.status_code == 200
            created_doc_ids.append(d_hiring.json()["id"])

            mem_kb = await client.get("/api/v1/kb/documents", headers=mem_headers)
            assert mem_kb.status_code == 200
            mem_doc_ids = {d["id"] for d in mem_kb.json()}
            assert d_global.json()["id"] in mem_doc_ids
            assert d_hiring.json()["id"] not in mem_doc_ids

            hr_kb_hiring = await client.get("/api/v1/kb/documents?workspace_id=hiring", headers=hr_headers)
            assert hr_kb_hiring.status_code == 200
            hr_hiring_ids = {d["id"] for d in hr_kb_hiring.json()}
            assert d_hiring.json()["id"] in hr_hiring_ids
            assert d_global.json()["id"] not in hr_hiring_ids
    finally:
        if created_doc_ids:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM kb_documents WHERE id = ANY($1::uuid[])", created_doc_ids)
        await _cleanup_temp_users(created_users)
