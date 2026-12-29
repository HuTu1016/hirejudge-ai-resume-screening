"""
OmniWork 聊天内嵌交互式办公作品后端测试（单元测试 + FastAPI 全链路持久化与权限隔离）：
1. 四大核心形态识别（slides / dashboard / sop / assessment）与中文标题提取；
2. 静态安全门禁：剥离外部 CDN 外链、补齐打印样式与缺失闭合标签、检测截断未闭合 JS、PII 脱敏；
3. Markdown 多代码块精准定位与回写（不破坏前后对话正文）；
4. PATCH /api/v1/agent/runs/{run_id}/artifact：保存双击改字版本、刷新会话还原 artifactVersions、一键回退历史版本；
5. POST /api/v1/agent/runs/{run_id}/artifact-patch：局部 Search/Replace 微调与异常自愈落盘；
6. 越权防护：非归属用户修改他人 run_id 交互作品严格拦截返回 404 防枚举。
"""

from __future__ import annotations

import json
import uuid

from httpx import ASGITransport, AsyncClient
import pytest

from agents.artifact_kit import (
    apply_search_replace_edits,
    detect_artifact_kind,
    detect_truncated_html_in_markdown,
    extract_artifact_title,
    extract_html_blocks_from_markdown,
    heal_broken_markdown_artifacts,
    replace_html_block_in_markdown,
    sanitize_and_validate_artifact_html,
    sanitize_markdown_html_artifacts,
)
from agents.supervisor import _merge_continuation_text
from core.security import create_access_token, hash_password
from db.pool import get_db_pool
from main import app


async def _create_temp_user(role: str) -> tuple[str, str, str]:
    uname = f"ut_art_{role}_{uuid.uuid4().hex[:8]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '办公效率部', $4, TRUE)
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
        department="办公效率部",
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


def test_detect_four_core_archetypes_and_title():
    slides_html = (
        '<!DOCTYPE html><html><head><title>2027 Q1 业务增长复盘汇报</title>'
        '<meta name="omni-artifact-kind" content="slides"></head>'
        '<body><section class="omni-slide" data-slide="1" data-notes="开场先交代营收增幅"><h1>总览</h1></section>'
        '<section class="omni-slide" data-slide="2"><h2>拆解</h2></section></body></html>'
    )
    assert detect_artifact_kind(slides_html) == "slides"
    assert extract_artifact_title(slides_html) == "2027 Q1 业务增长复盘汇报"

    dash_html = (
        '<!DOCTYPE html><html><head><title>渠道阶梯报价测算器</title></head>'
        '<body><input type="range" min="1" max="100" value="30"><div>实时毛利率</div></body></html>'
    )
    assert detect_artifact_kind(dash_html) == "dashboard"
    assert extract_artifact_title(dash_html) == "渠道阶梯报价测算器"

    sop_html = (
        '<!DOCTYPE html><html><head><title>新员工入职 SOP 清单</title></head>'
        '<body><input type="checkbox"><span>步骤 1：开通企业邮箱</span></body></html>'
    )
    assert detect_artifact_kind(sop_html) == "sop"

    assess_html = (
        '<!DOCTYPE html><html><head><title>团队数字化成熟度测评</title></head>'
        '<body><form><input type="radio" name="q1"><div>提交后生成多维雷达诊断报告</div></form></body></html>'
    )
    assert detect_artifact_kind(assess_html) == "assessment"


def test_sanitize_strips_external_cdn_injects_print_guard_and_catches_broken_js():
    dirty_html = """
    <html>
    <head>
      <title>华东大区销售测算看板</title>
      <script src="https://cdn.tailwindcss.com"></script>
      <link rel="stylesheet" href="https://unpkg.com/chart.css">
      <style>@import url('https://fonts.googleapis.com/css2?family=Inter');</style>
    </head>
    <body>
      <h1>华东大区销售测算看板</h1>
      <p>联系人手机 13812345678</p>
      <script>
        function calc() {
          const x = 10;
          if (x > 5) {
            return x * 2;
          // 故意漏掉右花括号模拟被截断
      </script>
    """
    rep = sanitize_and_validate_artifact_html(dirty_html)
    assert rep.ok is False
    assert len(rep.stripped_external_urls) == 3
    assert "cdn.tailwindcss.com" not in rep.sanitized_html
    assert "unpkg.com" not in rep.sanitized_html
    assert "fonts.googleapis.com" not in rep.sanitized_html
    assert 'id="omni-base-guard"' in rep.sanitized_html
    assert "</body>" in rep.sanitized_html and "</html>" in rep.sanitized_html
    assert "13812345678" not in rep.sanitized_html
    assert any("未闭合" in iss or "语法错误" in iss for iss in rep.issues)


def test_truncated_script_never_injects_body_inside_script_and_triggers_continuation():
    """回归真实故障：打地鼠脚本在末尾被 max_tokens 截断且无 </script> 时，门禁绝不可错拼 </body></html> 吞掉闭合边界。"""
    truncated_mole = (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'><title>打地鼠小游戏</title></head>"
        "<body><div id='grid'></div><button id='startBtn'>开始游戏</button>"
        "<script>(function(){ function startGame(){ const p = (30 - t) / GAME"
    )
    rep = sanitize_and_validate_artifact_html(truncated_mole)
    assert rep.ok is False
    assert any("未闭合的 <script>" in iss for iss in rep.issues)
    # 严禁在未闭合的 <script> 内部硬拼 </body></html>
    assert "</body>" not in rep.sanitized_html
    assert "</html>" not in rep.sanitized_html

    md_unclosed = f"```html\n{truncated_mole}"
    need_cont, reason = detect_truncated_html_in_markdown(md_unclosed, finish_reason="length")
    assert need_cont is True
    assert reason

    merged = _merge_continuation_text(
        md_unclosed,
        "```html\n(30 - t) / GAME_TIME; } startBtn.onclick = startGame; })();</script></body></html>\n```",
    )
    assert merged.count("```html") == 1
    assert "</script></body></html>" in merged
    need_cont_after, _ = detect_truncated_html_in_markdown(merged, finish_reason="stop")
    assert need_cont_after is False


@pytest.mark.asyncio
async def test_heal_broken_markdown_artifacts_auto_repairs_and_rejects_broken_patch(monkeypatch):
    """验证落盘前强制门禁：检出截断坏 HTML 自动静默自愈，且拒绝将同样有语法错误的假补丁放行。"""
    broken_md = (
        "为您生成小游戏：\n\n```html\n"
        "<!DOCTYPE html><html><head><title>打地鼠</title></head>"
        "<body><div id='grid'></div><script>const x = (1 + 2;</body></html>\n"
        "```"
    )

    # 1. 先模拟模型返回了一个依然有语法错误的烂补丁：必须拒绝采纳，不伪造成功
    async def _bad_heal(_sys: str, _usr: str):
        return {
            "summary": "错误修复",
            "fullHtml": "<!DOCTYPE html><html><head><title>打地鼠</title></head><body><script>function broken( {</script></body></html>",
        }

    monkeypatch.setattr("agents.llm_client.call_llm_json_for_artifact_patch", _bad_heal)
    _, bad_reports, _ = await heal_broken_markdown_artifacts(broken_md)
    assert bad_reports[0]["ok"] is False
    assert not bad_reports[0].get("healed")

    # 2. 再模拟模型返回完整有效修复补丁：门禁通过并回写完好 HTML
    async def _good_heal(_sys: str, _usr: str):
        return {
            "summary": "已补全截断脚本并确保点击开始可正常游玩",
            "fullHtml": (
                "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'><title>打地鼠</title></head>"
                "<body><div id='grid'></div><button id='startBtn'>开始游戏</button>"
                "<script>document.getElementById('startBtn').addEventListener('click',function(){document.getElementById('grid').textContent='ok';});</script>"
                "</body></html>"
            ),
        }

    monkeypatch.setattr("agents.llm_client.call_llm_json_for_artifact_patch", _good_heal)
    healed_md, good_reports, changed = await heal_broken_markdown_artifacts(broken_md)
    assert changed is True
    assert good_reports[0]["ok"] is True
    assert good_reports[0].get("healed") is True
    assert "addEventListener" in healed_md


def test_markdown_block_extraction_sanitization_and_replacement():
    md = (
        "已为您整理好两份交互办公页面：\n\n"
        "```html\n"
        '<!DOCTYPE html><html><head><title>页面A</title><script src="https://cdn.example.com/a.js"></script></head>'
        "<body><h1>旧标题A</h1></body></html>\n"
        "```\n\n"
        "下方为补充说明文字，应保持原样。\n\n"
        "```html\n"
        "<!DOCTYPE html><html><head><title>页面B</title></head><body><h1>标题B</h1></body></html>\n"
        "```\n"
    )
    cleaned_md, reports = sanitize_markdown_html_artifacts(md)
    assert len(reports) == 2
    assert "cdn.example.com" not in cleaned_md

    blocks = extract_html_blocks_from_markdown(cleaned_md)
    assert len(blocks) == 2
    assert blocks[0].index == 0 and blocks[1].index == 1

    updated_md = replace_html_block_in_markdown(
        cleaned_md,
        0,
        "<!DOCTYPE html><html><head><title>页面A</title></head><body><h1>新标题A</h1></body></html>",
    )
    assert "新标题A" in updated_md
    assert "下方为补充说明文字，应保持原样。" in updated_md
    assert "标题B" in updated_md


def test_apply_search_replace_edits():
    src = "<div><h1>2026 Q4 汇报</h1><p>营收 1200 万</p></div>"
    patched, cnt = apply_search_replace_edits(
        src,
        [
            {"target": "<h1>2026 Q4 汇报</h1>", "replacement": "<h1>2027 Q1 汇报</h1>"},
            {"target": "<p>营收 1200 万</p>", "replacement": "<p>营收 1580 万</p>"},
        ],
    )
    assert cnt == 2
    assert "2027 Q1 汇报" in patched
    assert "1580 万" in patched


@pytest.mark.asyncio
async def test_artifact_inline_save_version_switch_ai_patch_and_ownership_isolation(monkeypatch):
    created_users: list[str] = []
    try:
        owner_uid, _, owner_tok = await _create_temp_user("member")
        other_uid, _, other_tok = await _create_temp_user("member")
        created_users.extend([owner_uid, other_uid])

        thread_id = f"ut_art_thread_{uuid.uuid4().hex[:10]}"
        initial_html = (
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="omni-artifact-kind" content="dashboard">'
            "<title>渠道返点测算器</title></head>"
            "<body><h1 id=\"main-title\">渠道返点测算器（旧版）</h1>"
            '<input type="range" id="rate" min="5" max="30" value="12">'
            "<div id=\"kpi\">预计净利 120 万</div></body></html>"
        )
        initial_md = f"已根据您的数据生成渠道返点测算器：\n\n```html\n{initial_html}\n```"

        pool = await get_db_pool()
        async with pool.acquire() as conn:
            run_id = await conn.fetchval(
                """
                INSERT INTO agent_runs (
                    thread_id, workspace_id, user_id, role_mode, view_epoch,
                    execution_mode, user_message, final_answer, status, steps
                )
                VALUES ($1, 'general', $2::uuid, 'interviewer_blind', 1, 'review',
                        '帮我做一个渠道返点测算器', $3, 'completed', '[]'::jsonb)
                RETURNING id::text
                """,
                thread_id,
                owner_uid,
                initial_md,
            )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 越权红队测试：other 用户尝试修改 owner 的交互作品，必须被拦截返回 404
            res_forbid = await client.patch(
                f"/api/v1/agent/runs/{run_id}/artifact",
                headers={"Authorization": f"Bearer {other_tok}"},
                json={
                    "blockIndex": 0,
                    "action": "save",
                    "html": initial_html.replace("旧版", "越权篡改"),
                    "label": "非法修改",
                },
            )
            assert res_forbid.status_code == 404

            # 2. 本人双击改字保存为 v2
            edited_v2 = initial_html.replace("渠道返点测算器（旧版）", "渠道返点测算器（2027 正式版）")
            res_v2 = await client.patch(
                f"/api/v1/agent/runs/{run_id}/artifact",
                headers={"Authorization": f"Bearer {owner_tok}"},
                json={
                    "blockIndex": 0,
                    "action": "save",
                    "html": edited_v2,
                    "label": "直接修改标题",
                    "source": "inline_edit",
                },
            )
            assert res_v2.status_code == 200
            d2 = res_v2.json()
            assert d2["activeVersion"] == 2
            assert len(d2["versions"]) == 2
            assert d2["versions"][0]["version"] == 1
            assert d2["versions"][1]["version"] == 2
            assert "2027 正式版" in d2["html"]

            # 3. 刷新会话查询接口：验证 final_answer 与 artifactVersions 均完整持久化，且 steps 轨迹不泄漏内部快照对象
            res_thread = await client.get(
                f"/api/v1/agent/threads/{thread_id}",
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
            assert res_thread.status_code == 200
            turns = res_thread.json()["turns"]
            assert len(turns) == 1
            assert "2027 正式版" in turns[0]["content"]
            assert turns[0]["artifactVersions"]["0"]["activeVersion"] == 2
            assert len(turns[0]["artifactVersions"]["0"]["versions"]) == 2
            assert all(tr.get("name") != "artifact_versions" for tr in turns[0]["trace"])

            # 4. 模拟点选局部区块 AI 微调（Search/Replace 外科手术补丁）生成 v3
            async def _fake_patch_llm(sys_prompt: str, user_prompt: str):
                assert "max=\"50\"" in user_prompt or "上限改成 50" in user_prompt
                return {
                    "summary": "已将返点滑块上限调至 50%",
                    "edits": [
                        {
                            "target": '<input type="range" id="rate" min="5" max="30" value="12">',
                            "replacement": '<input type="range" id="rate" min="5" max="50" value="12">',
                        }
                    ],
                }

            monkeypatch.setattr("agents.llm_client.call_llm_json_for_artifact_patch", _fake_patch_llm)
            res_v3 = await client.post(
                f"/api/v1/agent/runs/{run_id}/artifact-patch",
                headers={"Authorization": f"Bearer {owner_tok}"},
                json={
                    "blockIndex": 0,
                    "mode": "edit",
                    "instruction": "把返点滑块上限改成 50%",
                    "selectedSelector": "#rate",
                    "selectedSnippet": '<input type="range" id="rate" min="5" max="30" value="12">',
                },
            )
            assert res_v3.status_code == 200
            d3 = res_v3.json()
            assert d3["activeVersion"] == 3
            assert len(d3["versions"]) == 3
            assert 'max="50"' in d3["html"]
            assert "2027 正式版" in d3["html"]

            # 5. 一键切换回 v1（初始生成版），验证内容完整回退
            res_switch = await client.patch(
                f"/api/v1/agent/runs/{run_id}/artifact",
                headers={"Authorization": f"Bearer {owner_tok}"},
                json={
                    "blockIndex": 0,
                    "action": "switch",
                    "targetVersion": 1,
                },
            )
            assert res_switch.status_code == 200
            ds = res_switch.json()
            assert ds["activeVersion"] == 1
            assert "渠道返点测算器（旧版）" in ds["html"]
    finally:
        await _cleanup_temp_users(created_users)
