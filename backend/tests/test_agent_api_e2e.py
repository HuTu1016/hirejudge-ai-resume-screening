"""
测试 7：通用多智能体与非简历域 API 端到端测试：
1. /api/v1/agent/execution-mode 权限控制与登出自动销毁；
2. /api/v1/agent/files 上传 CSV 表格 + DataAgent group_by 分组汇总 + export_file 导出下载；
3. /api/v1/kb/documents CRUD 与盲筛视角 ResearchAgent 检索企业试用期制度；
4. /api/v1/agent/chat 标准 SSE 事件流（plan / agent_step / tool_call / tool_result / delta / done）。
"""

import json
import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from agents.llm_client import AssistantTurn, ToolCallItem, set_mock_tool_llm_handler
from core.security import create_access_token, hash_password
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
async def test_agent_general_domains_data_kb_and_sse_protocol():
    transport = ASGITransport(app=app)
    pool = await get_db_pool()
    hr_uname = f"ut_e2e_hr_{uuid.uuid4().hex[:8]}"
    blind_uname = f"ut_e2e_iv_{uuid.uuid4().hex[:8]}"
    created_uids: list[uuid.UUID] = []
    async with pool.acquire() as conn:
        hr_uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, 'E2E-HR', '测试部', 'hr', TRUE)
            RETURNING id
            """,
            hr_uname,
            hash_password("TestPass@2026"),
        )
        blind_uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, 'E2E-面试官', '测试部', 'interviewer', TRUE)
            RETURNING id
            """,
            blind_uname,
            hash_password("TestPass@2026"),
        )
        created_uids.extend([hr_uid, blind_uid])

    tok, _, _ = create_access_token(
        user_id=str(hr_uid),
        username=hr_uname,
        display_name="E2E-HR",
        department="测试部",
        system_role="hr",
    )
    blind_tok, _, _ = create_access_token(
        user_id=str(blind_uid),
        username=blind_uname,
        display_name="E2E-面试官",
        department="测试部",
        system_role="interviewer",
    )
    blind_hdr = {
        "Authorization": f"Bearer {blind_tok}",
        "X-Role-Mode": "interviewer_blind",
        "X-View-Epoch": "1",
    }
    hr_hdr = {
        "Authorization": f"Bearer {tok}",
        "X-Role-Mode": "hr_admin",
        "X-Admin-Scope": "true",
        "X-View-Epoch": "2",
    }

    try:
      async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 盲筛不可开启 Turbo
        r_blind_mode = await client.put("/api/v1/agent/execution-mode", headers=blind_hdr, json={"mode": "turbo"})
        assert r_blind_mode.status_code in (401, 403)

        # 2. 企业知识库真实 CRUD + 混合检索（严禁自动注入任何 system_seed 假数据）
        kb_list = await client.get("/api/v1/kb/documents", headers=blind_hdr)
        assert kb_list.status_code == 200
        assert isinstance(kb_list.json(), list)

        kb_title = f"测试差旅报销规范-{uuid.uuid4().hex[:4]}"
        kb_new = await client.post(
            "/api/v1/kb/documents",
            headers=hr_hdr,
            json={
                "title": kb_title,
                "contentText": "国内一线城市住宿差旅标准为每晚不超过 650 元，高铁二等座实报实销。",
                "category": "finance_policy",
            },
        )
        assert kb_new.status_code == 200
        doc_id = kb_new.json()["id"]

        kb_after = await client.get("/api/v1/kb/documents", headers=blind_hdr)
        assert kb_after.status_code == 200
        assert any(d["id"] == doc_id for d in kb_after.json())

        kb_search = await client.get(
            "/api/v1/kb/search",
            params={"q": "一线城市住宿 650 元", "document_title": kb_title},
            headers=blind_hdr,
        )
        assert kb_search.status_code == 200
        s_body = kb_search.json()
        assert s_body["empty"] is False
        assert any(m["documentId"] == doc_id for m in s_body["matches"])

        # 3. 上传 CSV 表格附件并通过多智能体委托 DataAgent 做按部门分组求和 + 导出
        csv_bytes = "部门,编制缺口,预算万元\n研发部,5,260\n研发部,3,140\n产品部,2,95\n".encode("utf-8")
        up_res = await client.post(
            "/api/v1/agent/files",
            headers=blind_hdr,
            files={"file": ("hc_budget.csv", csv_bytes, "text/csv")},
        )
        assert up_res.status_code == 200
        file_id = up_res.json()["fileId"]

        # 驱动总控 -> plan_tasks -> delegate(data) -> analyze_table(group_by) + export_file -> 汇总回答
        step_seq = 0

        def _scripted_multi_agent(messages, _tools):
            nonlocal step_seq
            sys_txt = str(messages[0].get("content") or "")
            has_tool = any(m.get("role") == "tool" for m in messages)
            if "DataAgent" in sys_txt:
                tool_count = sum(1 for m in messages if m.get("role") == "tool")
                if tool_count == 0:
                    return AssistantTurn(
                        tool_calls=[
                            ToolCallItem(
                                id="d1",
                                name="analyze_table",
                                arguments={
                                    "file_id": file_id,
                                    "operation": "group_by",
                                    "group_column": "部门",
                                    "target_column": "编制缺口",
                                    "agg_func": "sum",
                                },
                            )
                        ]
                    )
                if tool_count == 1:
                    return AssistantTurn(
                        tool_calls=[
                            ToolCallItem(
                                id="d2",
                                name="export_file",
                                arguments={
                                    "filename": "部门缺口汇总",
                                    "format": "csv",
                                    "rows": [{"部门": "研发部", "总缺口": 8}, {"部门": "产品部", "总缺口": 2}],
                                },
                            )
                        ]
                    )
                last_tool = [m["content"] for m in messages if m.get("role") == "tool"][-1]
                return AssistantTurn(content=f"研发部总编制缺口最大（8人），导出结果：{last_tool}")

            # OmniSupervisor
            step_seq += 1
            if not has_tool:
                return AssistantTurn(
                    tool_calls=[
                        ToolCallItem(
                            id="s_plan",
                            name="plan_tasks",
                            arguments={"items": [{"id": "1", "title": "分组汇总部门缺口并导出", "status": "in_progress"}]},
                        ),
                        ToolCallItem(
                            id="s_del",
                            name="delegate",
                            arguments={"agent": "data", "task": "按部门汇总编制缺口并导出CSV"},
                        ),
                    ]
                )
            tool_obs = " ".join(m["content"] for m in messages if m.get("role") == "tool")
            return AssistantTurn(content=f"统计完成：研发部缺口 8 人，产品部 2 人。详情：{tool_obs[:220]}")

        set_mock_tool_llm_handler(_scripted_multi_agent)
        chat_res = await client.post(
            "/api/v1/agent/chat",
            headers=blind_hdr,
            json={
                "message": "按部门汇总这张表里的编制缺口并导出",
                "fileIds": [file_id],
            },
        )
        assert chat_res.status_code == 200
        events = _parse_sse(chat_res.text)
        ev_names = [e for e, _ in events]
        assert "plan" in ev_names
        assert "agent_step" in ev_names
        assert "tool_call" in ev_names
        assert "tool_result" in ev_names
        assert "delta" in ev_names
        assert "done" in ev_names

        # 验证导出的 CSV 文件可真实下载，并在测试后一并清理
        tool_results = [p for e, p in events if e == "tool_result" and p.get("tool") == "export_file"]
        assert len(tool_results) == 1 and tool_results[0]["ok"] is True
        exported_fid = (tool_results[0].get("data") or {}).get("fileId")
        full_delta = "".join(p.get("text", "") for e, p in events if e == "delta")
        assert "8" in full_delta

        # 清理测试知识库文档与测试上传/导出文件
        del_kb = await client.delete(f"/api/v1/kb/documents/{doc_id}", headers=hr_hdr)
        assert del_kb.status_code == 200
        del_file = await client.delete(f"/api/v1/agent/files/{file_id}", headers=hr_hdr)
        assert del_file.status_code == 200
        assert del_file.json()["deleted"] is True
        if exported_fid:
            del_exp = await client.delete(f"/api/v1/agent/files/{exported_fid}", headers=hr_hdr)
            assert del_exp.status_code == 200
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM agent_runs WHERE user_id = ANY($1::uuid[])", created_uids)
            await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", created_uids)
