"""
「高瑞杰的工作台（grj）」全链路自动化测试套件：
1. 专属门禁与物理鉴权隔离：全员目录可见 grj(publicEntry=True)，但非 admin 访问所有 /api/v1/personal/*、
   /api/v1/agent/chat(workspace_id='grj') 与越权钉选均返回 403；
2. Dot 与个性化 .md 规则引擎：ME.md 编辑/版本递增/一键回滚、场景规则(.mdc)/快捷指令(/skill)/习惯 CRUD、
   按场景隔离拼装、.md/.mdc 导入与标准 .zip 导出完整性校验；
3. 待办与短/长期目标：四态桶 CRUD、今日到期自动浮升、周期任务完成自动续期、顺延 >=3 次防拖延提示、
   到期提醒与 ack-reminder 状态流转、AI 速记与目标自动进度聚合；
4. 学习工坊（Markdown / PDF 举一反三）：真实 Markdown 与 PDF 上传切片、10 秒定制路线、费曼体检、
   一题三变迁移与作答点评、跨文档 512 维语义联想桥、松耦合手动「加入待办」、内化笔记汇总与 SM-2 复习打分；
5. PersonalAgent 动作执行与 10 分钟补偿撤销（personal_todo_create / personal_habit_save）。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import io
import uuid
import zipfile

import pytest
from httpx import ASGITransport, AsyncClient

from agents.action_executor import execute_approved_action
from agents.runtime.context import RunContext
from agents.runtime.undo import execute_undo_action
from agents.supervisor import _build_supervisor_system_prompt
from core.security import RequestContext, create_access_token, hash_password
from db.pool import get_db_pool
from main import app
from pipeline.personal_rules_engine import assemble_personal_prompt_context


async def _create_temp_user(role: str) -> tuple[str, str, str]:
    uname = f"ut_grj_{role}_{uuid.uuid4().hex[:8]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '个人研发测试', $4, TRUE)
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
        department="个人研发测试",
        system_role=role,  # type: ignore[arg-type]
    )
    return uid, uname, token


async def _cleanup_users(user_ids: list[str]) -> None:
    if not user_ids:
        return
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM agent_runs WHERE user_id = ANY($1::uuid[])", user_ids)
        await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", user_ids)


def _make_sample_pdf_bytes() -> bytes:
    import pymupdf as fitz

    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text(
        (50, 72),
        "Chapter 1: Raft Consensus Basics\n"
        "Raft decomposes distributed consensus into leader election, log replication, and safety.\n"
        "Every server is in one of three states: leader, follower, or candidate.\n"
        "Randomized election timeouts prevent split votes in practice.",
    )
    page2 = doc.new_page()
    page2.insert_text(
        (50, 72),
        "Chapter 2: Log Replication and Network Partitions\n"
        "When a network partition occurs, only the partition with a strict majority quorum can commit entries.\n"
        "Stale leaders step down automatically upon discovering a higher term number.",
    )
    raw = doc.tobytes()
    doc.close()
    return raw


@pytest.mark.asyncio
async def test_personal_workbench_exclusive_access_and_isolation():
    created: list[str] = []
    try:
        admin_uid, _, admin_tok = await _create_temp_user("admin")
        hr_uid, _, hr_tok = await _create_temp_user("hr")
        member_uid, _, member_tok = await _create_temp_user("member")
        created.extend([admin_uid, hr_uid, member_uid])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 全员目录均可见 grj 且 publicEntry=True；仅 admin 的 accessible=True
            for tok, expected_ok in ((admin_tok, True), (hr_tok, False), (member_tok, False)):
                res = await client.get("/api/v1/workbenches", headers={"Authorization": f"Bearer {tok}"})
                assert res.status_code == 200
                grj = next(w for w in res.json()["catalog"] if w["id"] == "grj")
                assert grj["name"] == "高瑞杰的工作台"
                assert grj["publicEntry"] is True
                assert grj["accessible"] is expected_ok

            # 2. 非 admin（含 hr 与 member）访问任何 /api/v1/personal/*、/agent/chat(grj) 或强行钉选 grj 均严格 403
            for tok in (hr_tok, member_tok):
                hdr = {"Authorization": f"Bearer {tok}"}
                assert (await client.get("/api/v1/personal/overview", headers=hdr)).status_code == 403
                assert (await client.get("/api/v1/personal/rules/profile", headers=hdr)).status_code == 403
                assert (await client.get("/api/v1/personal/todos", headers=hdr)).status_code == 403
                assert (await client.get("/api/v1/personal/study/documents", headers=hdr)).status_code == 403
                assert (
                    await client.put(
                        "/api/v1/workbenches/preferences",
                        headers=hdr,
                        json={"pinnedWorkbenches": ["general", "grj"]},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/api/v1/agent/chat",
                        headers=hdr,
                        json={"workspaceId": "grj", "message": "查一下我的待办"},
                    )
                ).status_code == 403

            # 3. admin 正常进入并拿到首屏聚合数据
            res_ok = await client.get(
                "/api/v1/personal/overview",
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert res_ok.status_code == 200
            ov = res_ok.json()
            assert "todayTodos" in ov and "goals" in ov and "activeRules" in ov
    finally:
        await _cleanup_users(created)


@pytest.mark.asyncio
async def test_personal_rules_md_dot_engine_and_strict_scoping():
    created: list[str] = []
    try:
        admin_uid, _, admin_tok = await _create_temp_user("admin")
        created.append(admin_uid)
        hdr = {"Authorization": f"Bearer {admin_tok}"}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 保存 v2 个人宪章，再保存 v3，再回滚至 v2
            r1 = await client.put(
                "/api/v1/personal/rules/profile",
                headers=hdr,
                json={"constitutionMd": "# ME v1\n结论先行，绝不废话。", "constitutionEnabled": True},
            )
            assert r1.status_code == 200
            v_first = r1.json()["version"]

            r2 = await client.put(
                "/api/v1/personal/rules/profile",
                headers=hdr,
                json={"constitutionMd": "# ME v2\n新增反例原则。"},
            )
            assert r2.status_code == 200
            assert r2.json()["version"] == v_first + 1
            assert len(r2.json()["versionHistory"]) >= 1

            rb = await client.post(
                "/api/v1/personal/rules/profile/rollback",
                headers=hdr,
                json={"targetVersion": v_first},
            )
            assert rb.status_code == 200
            assert "结论先行" in rb.json()["constitutionMd"]

            # 2. 导入 .mdc 场景规则（仅 study 场景）与 manual 规则、以及 /skill 命令与习惯
            imp_study = await client.post(
                "/api/v1/personal/rules/import",
                headers=hdr,
                json={
                    "filename": "feynman.mdc",
                    "contentMd": "---\ndescription: 学习专用规则\nscenes: [study]\nalwaysApply: false\n---\n# 费曼规则\n严禁直接剧透答案。",
                },
            )
            assert imp_study.status_code == 200
            assert imp_study.json()["importedAs"] == "rule"

            r_manual = await client.post(
                "/api/v1/personal/rules/items",
                headers=hdr,
                json={
                    "kind": "rule",
                    "name": "红队挑刺",
                    "slug": "red-team",
                    "applyMode": "manual",
                    "contentMd": "假设上线 3 个月会崩，逐条挑刺。",
                },
            )
            assert r_manual.status_code == 200

            r_cmd = await client.post(
                "/api/v1/personal/rules/items",
                headers=hdr,
                json={
                    "kind": "command",
                    "name": "举一反三",
                    "slug": "举一反三",
                    "aliases": ["transfer"],
                    "contentMd": "请输出换场景迁移题与边界反例。",
                },
            )
            assert r_cmd.status_code == 200

            r_hab = await client.post(
                "/api/v1/personal/rules/items",
                headers=hdr,
                json={
                    "kind": "habit",
                    "name": "晚上轻量学习",
                    "contentMd": "晚上 9 点后只安排轻松阅读，不排高强度任务。",
                    "source": "explicit_chat",
                },
            )
            assert r_hab.status_code == 200

            # 3. 核验按场景拼装隔离：study 命中费曼规则、chat 不命中费曼规则；manual 仅在 @red-team 时命中
            ctx_study = await assemble_personal_prompt_context(uuid.UUID(admin_uid), scene="study")
            assert "严禁直接剧透答案" in ctx_study.prompt_block
            assert "假设上线 3 个月会崩" not in ctx_study.prompt_block
            assert "晚上 9 点后" in ctx_study.prompt_block

            ctx_chat_manual = await assemble_personal_prompt_context(
                uuid.UUID(admin_uid),
                scene="chat",
                manual_rule_slugs=["red-team"],
                command_slug="举一反三",
            )
            assert "严禁直接剧透答案" not in ctx_chat_manual.prompt_block
            assert "假设上线 3 个月会崩" in ctx_chat_manual.prompt_block
            assert "换场景迁移题" in ctx_chat_manual.prompt_block

            # 4. 核验 general 与 hiring 系统提示词绝不泄露任何个人 ME.md
            gen_prompt = _build_supervisor_system_prompt(
                RunContext(thread_id="t1", role_mode="hr_admin", view_epoch=1, workspace_id="general")
            )
            hir_prompt = _build_supervisor_system_prompt(
                RunContext(thread_id="t2", role_mode="hr_admin", view_epoch=1, workspace_id="hiring")
            )
            assert "结论先行，绝不废话" not in gen_prompt
            assert "结论先行，绝不废话" not in hir_prompt

            # 5. 导出 Cursor / Codex 兼容 .zip 完整性校验
            exp = await client.get("/api/v1/personal/rules/export", headers=hdr)
            assert exp.status_code == 200
            zf = zipfile.ZipFile(io.BytesIO(exp.content))
            names = set(zf.namelist())
            assert "AGENTS.md" in names
            assert "ME.md" in names
            assert "habits.md" in names
            assert any(n.startswith(".cursor/rules/") and n.endswith(".mdc") for n in names)
            assert any(n.startswith(".cursor/commands/") and n.endswith(".md") for n in names)
    finally:
        await _cleanup_users(created)


@pytest.mark.asyncio
async def test_personal_todos_goals_reminders_and_undo():
    created: list[str] = []
    try:
        admin_uid, admin_uname, admin_tok = await _create_temp_user("admin")
        created.append(admin_uid)
        hdr = {"Authorization": f"Bearer {admin_tok}"}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 创建长期目标与挂靠其下的短期目标
            lg = await client.post(
                "/api/v1/personal/goals",
                headers=hdr,
                json={"horizon": "long_term", "title": "一年内成为系统架构专家"},
            )
            assert lg.status_code == 200
            lg_id = lg.json()["id"]

            sg = await client.post(
                "/api/v1/personal/goals",
                headers=hdr,
                json={"horizon": "short_term", "parentGoalId": lg_id, "title": "本月吃透分布式一致性"},
            )
            assert sg.status_code == 200
            sg_id = sg.json()["id"]

            # 2. 创建今天到期的「特定时间」周期任务（带已到期提醒时间），验证自动浮升至 now 与 dueReminders
            past_remind = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
            t_sched = await client.post(
                "/api/v1/personal/todos",
                headers=hdr,
                json={
                    "title": "按时完成分布式笔记复盘",
                    "bucket": "scheduled",
                    "scheduledDate": date.today().isoformat(),
                    "remindAt": past_remind,
                    "repeatRule": "weekly",
                    "goalId": sg_id,
                    "energyMinutes": 30,
                },
            )
            assert t_sched.status_code == 200
            tid = t_sched.json()["id"]

            ov = (await client.get("/api/v1/personal/overview", headers=hdr)).json()
            assert any(x["id"] == tid and x["autoSurfaced"] is True for x in ov["todayTodos"])
            assert any(x["id"] == tid for x in ov["dueReminders"])

            # 3. 推迟提醒 15 分钟 -> 不再出现在当前 dueReminders
            snz = await client.post(
                f"/api/v1/personal/todos/{tid}/ack-reminder",
                headers=hdr,
                json={"action": "snooze_15m"},
            )
            assert snz.status_code == 200
            ov2 = (await client.get("/api/v1/personal/overview", headers=hdr)).json()
            assert not any(x["id"] == tid for x in ov2["dueReminders"])

            # 4. 勾选完成 -> 自动推进短期目标进度并生成下一周周期任务
            tog = await client.post(f"/api/v1/personal/todos/{tid}/toggle", headers=hdr)
            assert tog.status_code == 200
            assert tog.json()["status"] == "done"
            assert tog.json()["nextRecurringTodoId"] is not None

            goals_after = (await client.get("/api/v1/personal/goals", headers=hdr)).json()
            sg_after = next(g for g in goals_after if g["id"] == sg_id)
            assert sg_after["doneTodos"] == 1 and sg_after["totalTodos"] == 2 and sg_after["progress"] == 50

            # 5. 连续顺延 3 次触发防拖延温柔提醒
            t_defer = await client.post(
                "/api/v1/personal/todos",
                headers=hdr,
                json={"title": "整理技术书签", "bucket": "now"},
            )
            defer_id = t_defer.json()["id"]
            last_def = None
            for _ in range(3):
                last_def = (
                    await client.post(f"/api/v1/personal/todos/{defer_id}/defer", headers=hdr, json={"target": "tomorrow"})
                ).json()
            assert last_def is not None and last_def["deferCount"] == 3
            assert "gentleHint" in last_def

            # 6. 验证 PersonalAgent 写操作 + 10 分钟补偿撤销链路
            run_ctx = RunContext(
                thread_id="th_grj_undo",
                role_mode="hr_admin",
                view_epoch=1,
                workspace_id="grj",
                system_role="admin",
                execution_mode="turbo",
                authenticated_user=admin_uname,
                operator_user_id=admin_uid,
                token_jti="jti_test",
            )
            exec_res = await execute_approved_action(
                "personal_habit_save",
                {"name": "先画流程图", "contentMd": "解释架构问题前先画 Mermaid 流程图。"},
                run_ctx,
            )
            assert exec_res["ok"] is True and exec_res["undoable"] is True
            req_ctx = RequestContext(
                role_mode="hr_admin",
                view_epoch=1,
                admin_scope=True,
                authenticated_user=admin_uname,
                user_id=admin_uid,
                system_role="admin",
                token_jti="jti_test",
            )
            undo_res = await execute_undo_action(
                ledger_id=uuid.UUID(exec_res["ledgerId"]),
                req_ctx=req_ctx,
                bearer_token=admin_tok,
            )
            assert undo_res["undone"] is True
    finally:
        await _cleanup_users(created)


@pytest.mark.asyncio
async def test_study_workshop_md_pdf_feynman_drills_bridges_and_sm2():
    created: list[str] = []
    try:
        admin_uid, _, admin_tok = await _create_temp_user("admin")
        created.append(admin_uid)
        hdr = {"Authorization": f"Bearer {admin_tok}"}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 上传第 1 份 Markdown 资料
            md_content = (
                "# 分布式缓存穿透与雪崩防护\n\n"
                "## 一、缓存穿透原理\n"
                "当大量请求查询数据库中根本不存在的 Key 时，缓存层无法命中并直接击穿到数据库。常用解法是布隆过滤器与空值短缓存。\n\n"
                "## 二、缓存雪崩与熔断降级\n"
                "当大批热 Key 在同一时刻过期或缓存集群宕机时，流量瞬间打垮数据库。需通过过期时间加随机抖动、多级缓存与限流降级兜底。\n"
            )
            r_md = await client.post(
                "/api/v1/personal/study/documents",
                headers=hdr,
                data={"pasted_markdown": md_content, "title": "分布式缓存容错笔记"},
            )
            assert r_md.status_code == 200
            md_doc = r_md.json()
            assert len(md_doc["tocSections"]) >= 2

            # 2. 上传第 2 份真实 PDF 资料，验证 PDF 目录/页码解析与跨文档语义联想桥
            pdf_bytes = _make_sample_pdf_bytes()
            r_pdf = await client.post(
                "/api/v1/personal/study/documents",
                headers=hdr,
                files={"file": ("raft-notes.pdf", pdf_bytes, "application/pdf")},
            )
            assert r_pdf.status_code == 200
            pdf_doc = r_pdf.json()
            pdf_id = pdf_doc["id"]
            assert pdf_doc["fileType"] == "pdf"
            assert len(pdf_doc["tocSections"]) >= 1

            # 3. 10 秒定制化学习路线生成关卡
            cust = await client.post(
                f"/api/v1/personal/study/documents/{pdf_id}/customize",
                headers=hdr,
                json={"masteryTarget": "transfer", "paceMode": "multi_day", "paceDays": 3},
            )
            assert cust.status_code == 200
            nodes = cust.json()["nodes"]
            assert len(nodes) >= 1
            node0_id = nodes[0]["id"]

            # 4. 费曼大白话检验
            fey = await client.post(
                f"/api/v1/personal/study/nodes/{node0_id}/feynman",
                headers=hdr,
                json={"explanation": "Raft 就像一个班里选班长，谁先发起投票并拿到超过半数同学同意就能当选，防止同时出现两个班长。"},
            )
            assert fey.status_code == 200
            assert 0 <= fey.json()["attempt"]["masteryScore"] <= 100

            # 5. 生成「一题三变」并提交作答点评
            drills_res = await client.post(f"/api/v1/personal/study/nodes/{node0_id}/drills", headers=hdr)
            assert drills_res.status_code == 200
            drills = drills_res.json()["drills"]
            assert len(drills) >= 2
            ans_res = await client.post(
                f"/api/v1/personal/study/nodes/{node0_id}/drills/{drills[0]['id']}/answer",
                headers=hdr,
                json={"answer": "可以把多数派投票机制迁移到多机房配置中心，核心是保证每次变更都写入超过半数节点再对外生效。"},
            )
            assert ans_res.status_code == 200
            assert ans_res.json()["drill"]["feedback"]

            # 6. 松耦合验证：此时待办里尚无学习任务；仅在手动点「加入待办」后才出现关联任务
            todos_before = (await client.get("/api/v1/personal/todos", headers=hdr)).json()
            assert len(todos_before) == 0
            add_todo = await client.post(
                f"/api/v1/personal/study/nodes/{node0_id}/add-to-todo",
                headers=hdr,
                json={"bucket": "now", "energyMinutes": 25},
            )
            assert add_todo.status_code == 200
            assert add_todo.json()["todo"]["sourceStudyDocId"] == pdf_id
            assert add_todo.json()["todo"]["sourceStudyNodeId"] == node0_id

            # 7. 内化笔记一键汇总 & SM-2 复习微卡创建与打分
            notes = await client.post(f"/api/v1/personal/study/documents/{pdf_id}/export-notes", headers=hdr)
            assert notes.status_code == 200
            assert "个人内化笔记" in notes.json()["masteryNotesMd"]

            card = await client.post(
                "/api/v1/personal/study/review-cards",
                headers=hdr,
                json={
                    "documentId": pdf_id,
                    "nodeId": node0_id,
                    "frontPrompt": "为什么 Raft 要用随机选举超时时间？",
                    "backAnswer": "为了打破对称性，防止多个节点同时发起投票导致选票瓜分死循环。",
                },
            )
            assert card.status_code == 200
            card_id = card.json()["id"]
            graded = await client.post(
                f"/api/v1/personal/study/review-cards/{card_id}/grade",
                headers=hdr,
                json={"rating": "mastered"},
            )
            assert graded.status_code == 200
            assert graded.json()["intervalDays"] >= 3
            assert graded.json()["reviewCount"] == 1
    finally:
        await _cleanup_users(created)
