"""
招聘全生命周期闭环全栈自动化回归测试：
覆盖：
1. 腾讯会议个人版邀请文本解析 & .ics 日历生成单元测试；
2. 权限防越权验证（未认证 401 / 盲筛 403）；
3. P0 人工改分乐观锁 version 透传与 HTTP 409 冲突验证；
4. AI 5 道多维度 P0 级面试题生成与结构契约校验；
5. 人工手动批量约面（腾讯会议 + .ics + 幂等防重）、婉拒沉淀人才库、跨岗 pgvector 复捞；
6. 面试评价流转、录用定薪自动套 python-docx 模板发起二级审批、一键催审批、终审签发、.docx 真实内容校验与手动发送正式 Offer 邮件。
"""

import io
from pathlib import Path
from uuid import UUID
from docx import Document
import pytest
from httpx import ASGITransport, AsyncClient

from core.security import create_admin_access_token
from db.pool import get_db_pool
from main import app
from pipeline.meeting_service import build_interview_ics_bytes, parse_tencent_meeting_invite


def test_tencent_meeting_personal_parser_and_ics():
    """验证腾讯会议个人版整段邀请文案解析与 RFC 5545 .ics 日历附件生成。"""
    raw_invite = (
        "王架构总监 邀请您参加腾讯会议\n"
        "会议主题：高级后端工程师技术一面\n"
        "点击链接入会，或添加至会议列表：\n"
        "https://meeting.tencent.com/dm/AbCdEf123456\n"
        "#腾讯会议：358-921-604\n"
        "会议密码：8866"
    )
    info = parse_tencent_meeting_invite(
        scheduled_at="2026-12-08 15:00",
        duration_minutes=45,
        interviewer_name="王架构总监",
        raw_invite_text=raw_invite,
    )
    assert info.meeting_code == "358-921-604"
    assert info.join_url == "https://meeting.tencent.com/dm/AbCdEf123456"
    assert info.passcode == "8866"

    ics = build_interview_ics_bytes(
        summary="【面试】高级后端工程师",
        meeting=info,
        company_name="智筛 HireJudge",
        candidate_display_name="林知远",
    )
    ics_text = ics.decode("utf-8")
    assert "BEGIN:VCALENDAR" in ics_text
    assert "358-921-604" in ics_text
    assert "https://meeting.tencent.com/dm/AbCdEf123456" in ics_text


@pytest.mark.asyncio
async def test_full_hiring_lifecycle_closure_and_security():
    """端到端覆盖：P0面试题 -> 乐观锁 -> 批量约面/婉拒幂等 -> 人才库跨岗复捞 -> 定薪审批催办 -> 电子Offer生成发送。"""
    token, _, _ = create_admin_access_token("hr_admin")
    admin_headers = {
        "Authorization": f"Bearer {token}",
        "X-Role-Mode": "hr_admin",
        "X-Admin-Scope": "true",
        "X-View-Epoch": "2",
    }
    blind_headers = {
        "Authorization": f"Bearer {token}",
        "X-Role-Mode": "interviewer_blind",
        "X-View-Epoch": "2",
    }

    transport = ASGITransport(app=app)
    pool = await get_db_pool()
    created_job_ids: list[UUID] = []
    created_docx_paths: list[Path] = []

    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 0. 权限测试：无 JWT 返 401，盲筛视角返 403
            r_unauth = await client.get("/api/v1/offers")
            assert r_unauth.status_code == 401
            r_blind = await client.get("/api/v1/talent-pool", headers=blind_headers)
            assert r_blind.status_code == 403

            # 1. 创建两个岗位：岗位 A（主筛选岗）与岗位 B（人才库跨岗复捞目标岗）
            job_a = (
                await client.post(
                    "/api/v1/jobs",
                    headers=admin_headers,
                    json={
                        "title": "TDD_全链路测试_Python后端架构师",
                        "department": "AI 平台部",
                        "description": "精通 Python FastAPI PostgreSQL pgvector Redis 与大模型智能体架构",
                        "capabilities": ["Python", "FastAPI", "PostgreSQL", "Redis", "LangGraph"],
                        "weights": {"skill": 45, "project": 25, "experience": 15, "education": 15},
                        "hardGatesSummary": "本科及以上学历 · 熟练掌握 Python 与 FastAPI",
                        "redlineKeywords": ["简历造假"],
                    },
                )
            ).json()
            job_b = (
                await client.post(
                    "/api/v1/jobs",
                    headers=admin_headers,
                    json={
                        "title": "TDD_全链路测试_后端研发工程师(中级)",
                        "department": "基础架构部",
                        "description": "负责 Python FastAPI 接口服务与 Redis 缓存开发维护",
                        "capabilities": ["Python", "FastAPI", "Redis"],
                        "weights": {"skill": 50, "project": 20, "experience": 15, "education": 15},
                        "hardGatesSummary": "本科及以上学历",
                        "redlineKeywords": [],
                    },
                )
            ).json()
            created_job_ids.extend([UUID(job_a["id"]), UUID(job_b["id"])])

            # 2. 上传两份包含有效 QQ 邮箱的真实测试简历（1 位入围走完整 Offer，1 位初筛婉拒进人才库复捞）
            resume_pass = (
                "姓名：林知远\n电话：13800138111\n邮箱：linzhiyuan_tdd@qq.com\n"
                "教育经历：2016.09 - 2020.06 浙江大学 计算机科学与技术 本科\n"
                "工作经历：2020.07 - 2026.10 某云科技 高级后端工程师\n"
                "项目经历：主导基于 Python FastAPI PostgreSQL pgvector 与 LangGraph 的智能检索平台，QPS 提升 3 倍，P99 延迟降至 42ms。\n"
                "专业技能：Python, FastAPI, PostgreSQL, Redis, LangGraph, Docker\n"
            ).encode("utf-8")
            resume_reject = (
                "姓名：周明轩\n电话：13900139222\n邮箱：zhoumingxuan_tdd@qq.com\n"
                "教育经历：2018.09 - 2022.06 南京邮电大学 软件工程 本科\n"
                "工作经历：2022.07 - 2025.10 某互联网公司 Python 开发工程师\n"
                "项目经历：使用 Python FastAPI 与 Redis 开发内部工单 API 服务，日处理请求 20 万次。\n"
                "专业技能：Python, FastAPI, Redis, MySQL\n"
            ).encode("utf-8")

            b_resp = await client.post(
                "/api/v1/batches",
                headers={**admin_headers, "X-Job-Id": job_a["id"]},
                files=[
                    ("files", ("lin_pass.txt", resume_pass, "text/plain")),
                    ("files", ("zhou_reject.txt", resume_reject, "text/plain")),
                ],
            )
            assert b_resp.status_code == 202
            batch_id = b_resp.json()["batchId"]

            # 同步等待批处理 Worker 完成（实时云端大模型并发评估预留充足等待窗口）
            import asyncio
            for _ in range(80):
                st = (await client.get(f"/api/v1/batches/{batch_id}", headers=admin_headers)).json()
                if all(it["stage"] in ("completed", "prompt_injection_locked", "timeout_failed") for it in st["items"]):
                    break
                await asyncio.sleep(0.5)

            feed = (await client.get(f"/api/v1/jobs/{job_a['id']}/candidates", headers=admin_headers)).json()
            assert len(feed["candidates"]) == 2
            cand_high = feed["candidates"][0]
            cand_low = feed["candidates"][1]
            assert cand_high["hasInterviewQuestions"] is True

            # 3. 验证 P0 乐观锁 version 透传 & 并发冲突 409
            det = (await client.get(f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}", headers=admin_headers)).json()
            assert det["version"] >= 1
            assert len(det["interviewQuestions"]) == 5

            ov_ok = await client.post(
                f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}/override",
                headers=admin_headers,
                json={
                    "score": 92,
                    "tier": "强烈推荐",
                    "reason": "初筛核心项目与架构深度完全匹配目标岗位",
                    "highRiskAcknowledged": True,
                    "expectedVersion": det["version"],
                },
            )
            assert ov_ok.status_code == 200
            assert ov_ok.json()["version"] == det["version"] + 1

            ov_conflict = await client.post(
                f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}/override",
                headers=admin_headers,
                json={
                    "score": 88,
                    "tier": "强烈推荐",
                    "reason": "使用过期版本号提交测试乐观锁拦截",
                    "highRiskAcknowledged": True,
                    "expectedVersion": det["version"],
                },
            )
            assert ov_conflict.status_code == 409
            assert ov_conflict.json()["code"] == "VERSION_CONFLICT"

            # 4. 触发 AI 深度生成 5 道多维度 P0 面试题并验证 5 大维度齐备
            q_resp = await client.post(
                f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}/interview-questions",
                headers=admin_headers,
            )
            assert q_resp.status_code == 200
            q_list = q_resp.json()["questions"]
            assert len(q_list) == 5
            assert {q["dimension"] for q in q_list} == {
                "core_skill",
                "project_deep_dive",
                "architecture_boundary",
                "quantified_impact",
                "gap_and_risk",
            }
            assert all(q["priority"] == "P0" and len(q["followUps"]) == 2 for q in q_list)

            # 5. 人工手动批量发送腾讯会议约面邮件（边界校验 422 -> 成功发送 -> 幂等防重跳过）
            inv_bad = await client.post(
                f"/api/v1/jobs/{job_a['id']}/emails/interview-invite",
                headers=admin_headers,
                json={
                    "candidateIds": [cand_high["id"]],
                    "scheduledAt": "2026-12-08 15:00",
                    "durationMinutes": 45,
                    "interviewerName": "王架构总监",
                },
            )
            assert inv_bad.status_code == 422
            assert inv_bad.json()["code"] == "MEETING_INFO_REQUIRED"

            inv_ok = await client.post(
                f"/api/v1/jobs/{job_a['id']}/emails/interview-invite",
                headers=admin_headers,
                json={
                    "candidateIds": [cand_high["id"]],
                    "scheduledAt": "2026-12-08 15:00",
                    "durationMinutes": 45,
                    "interviewerName": "王架构总监",
                    "rawInviteText": "点击链接入会：https://meeting.tencent.com/dm/E2E999 #腾讯会议：358-921-604 会议密码：8866",
                },
            )
            assert inv_ok.status_code == 200
            assert inv_ok.json()["sentCount"] == 1

            # 幂等防重验证
            inv_dup = await client.post(
                f"/api/v1/jobs/{job_a['id']}/emails/interview-invite",
                headers=admin_headers,
                json={
                    "candidateIds": [cand_high["id"]],
                    "scheduledAt": "2026-12-08 15:00",
                    "durationMinutes": 45,
                    "interviewerName": "王架构总监",
                    "meetingCode": "358-921-604",
                },
            )
            assert inv_dup.status_code == 200
            assert inv_dup.json()["skippedCount"] == 1
            assert inv_dup.json()["results"][0]["status"] == "skipped_duplicate"

            # 6. 对次选候选人手动发送初筛婉拒邮件 -> 自动沉淀企业人才库 -> 跨岗 pgvector 召回 -> 一键复捞到岗位 B
            rej_ok = await client.post(
                f"/api/v1/jobs/{job_a['id']}/emails/reject",
                headers=admin_headers,
                json={
                    "candidateIds": [cand_low["id"]],
                    "stage": "screening",
                    "summaryNote": "本次架构师岗年限要求更高，您的 FastAPI 基础非常适合中级研发岗",
                    "keepInTalentPool": True,
                    "talentTags": ["中级后端高潜", "FastAPI扎实"],
                },
            )
            assert rej_ok.status_code == 200
            assert rej_ok.json()["sentCount"] == 1

            recs = (
                await client.get(
                    f"/api/v1/talent-pool/recommend?targetJobId={job_b['id']}",
                    headers=admin_headers,
                )
            ).json()
            matched_entry = next((r for r in recs if r["resumeId"] == cand_low["id"]), None)
            assert matched_entry is not None
            assert matched_entry["similarityScore"] > 0

            rev_resp = await client.post(
                f"/api/v1/talent-pool/{matched_entry['id']}/revive",
                headers=admin_headers,
                json={"targetJobId": job_b["id"]},
            )
            assert rev_resp.status_code == 200
            assert rev_resp.json()["newCandidateCode"] == "CAND-001"

            # 7. 为入围候选人录入面试通过 -> 手动发送面试通过邮件
            fb_resp = await client.post(
                f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}/interview-feedback",
                headers=admin_headers,
                json={
                    "decision": "pass",
                    "score": 91,
                    "interviewerName": "王架构总监",
                    "summary": "5道P0深度追问均给出扎实细节与压测数据，一致同意录用",
                },
            )
            assert fb_resp.status_code == 200
            assert fb_resp.json()["pipelineStage"] == "interview_passed"

            pass_mail = await client.post(
                f"/api/v1/jobs/{job_a['id']}/emails/interview-pass",
                headers=admin_headers,
                json={"candidateIds": [cand_high["id"]], "feedbackNote": "恭喜通过技术与综合面试！"},
            )
            assert pass_mail.status_code == 200
            assert pass_mail.json()["sentCount"] == 1

            # 8. 录用定薪 -> 自动套模板生成 Offer 并发起二级审批 -> 未审批禁止发信 409 -> 催审批 -> 二级通过 -> 下载 .docx 校验 -> 手动发送 Offer
            offer_resp = await client.post(
                f"/api/v1/jobs/{job_a['id']}/candidates/{cand_high['id']}/offers",
                headers=admin_headers,
                json={
                    "jobLevel": "P7",
                    "baseSalaryMonthly": 35000,
                    "bonusMonths": 3.0,
                    "probationMonths": 3,
                    "probationSalaryRatio": 100,
                    "expectedOnboardDate": "2026-12-20",
                    "workLocation": "上海·张江研发中心",
                    "remarks": "含餐补与年度体检",
                    "managerApproverName": "王架构总监",
                    "managerApproverEmail": "mgr_tdd@qq.com",
                    "hrbpApproverName": "李薪酬BP",
                    "hrbpApproverEmail": "hrbp_tdd@qq.com",
                },
            )
            assert offer_resp.status_code == 201
            offer = offer_resp.json()
            assert offer["status"] == "pending_approval"
            assert offer["annualPackageEstimate"] == 525000
            assert offer["hasDocx"] is True

            # 未完成审批尝试发送正式 Offer 必须被拒绝 409
            send_early = await client.post(f"/api/v1/offers/{offer['id']}/send-email", headers=admin_headers)
            assert send_early.status_code == 409
            assert send_early.json()["code"] == "OFFER_NOT_APPROVED"

            # 一键催审批
            rem_resp = await client.post(f"/api/v1/offers/{offer['id']}/remind", headers=admin_headers)
            assert rem_resp.status_code == 200
            assert rem_resp.json()["remindCount"] == 1

            # 二级审批依次同意
            ap1 = await client.post(
                f"/api/v1/offers/{offer['id']}/approve",
                headers=admin_headers,
                json={"comment": "业务总监同意定级 P7"},
            )
            assert ap1.status_code == 200
            assert ap1.json()["status"] == "pending_approval"

            ap2 = await client.post(
                f"/api/v1/offers/{offer['id']}/approve",
                headers=admin_headers,
                json={"comment": "薪酬BP终审同意签发"},
            )
            assert ap2.status_code == 200
            assert ap2.json()["status"] == "approved"

            # 下载电子 Offer .docx 并反向解析校验正文内容完整包含 Offer 编号、真实姓名与薪资
            dl = await client.get(f"/api/v1/offers/{offer['id']}/download", headers=admin_headers)
            assert dl.status_code == 200
            doc = Document(io.BytesIO(dl.content))
            full_doc_text = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
                cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells
            )
            assert offer["offerNumber"] in full_doc_text
            assert "35,000" in full_doc_text
            assert "525,000" in full_doc_text

            # HR 手动发送正式电子 Offer 邮件
            send_offer = await client.post(f"/api/v1/offers/{offer['id']}/send-email", headers=admin_headers)
            assert send_offer.status_code == 200
            assert send_offer.json()["attachmentName"] == f"{offer['offerNumber']}.docx"

            # 校验发件箱落盘记录（约面 + 婉拒 + 面试通过 + 催办 + Offer >= 5 封，且全部脱敏）
            outbox = (await client.get(f"/api/v1/emails/outbox?jobId={job_a['id']}", headers=admin_headers)).json()
            assert len(outbox) >= 5
            assert all("linzhiyuan_tdd@qq.com" not in item["recipientMasked"] for item in outbox)
    finally:
        # 清理所有临时测试数据（不破坏不可篡改审计表）
        if created_job_ids:
            async with pool.acquire() as conn:
                docx_rows = await conn.fetch(
                    "SELECT docx_file_path FROM offer_records WHERE job_id = ANY($1::uuid[])",
                    created_job_ids,
                )
                for dr in docx_rows:
                    if dr["docx_file_path"]:
                        created_docx_paths.append(Path(dr["docx_file_path"]))
                await conn.execute("DELETE FROM email_outbox_logs WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM offer_records WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM talent_pool_entries WHERE source_job_id = ANY($1::uuid[]) OR revived_to_job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM batch_task_items WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM background_tasks WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM screenings WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM resumes WHERE job_id = ANY($1::uuid[])", created_job_ids)
                await conn.execute("DELETE FROM jobs WHERE id = ANY($1::uuid[])", created_job_ids)
        for p in created_docx_paths:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
