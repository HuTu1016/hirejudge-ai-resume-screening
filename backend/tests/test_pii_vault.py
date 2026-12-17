from core.security import decrypt_pii
from pipeline.pii_vault import desensitize_resume_text


def test_preserve_school_major_degree_and_tech_urls():
    raw = (
        "姓名：李明  电话：13912345678  邮箱：liming@163.com\n"
        "教育背景：2019-2023 中山大学 计算机科学与技术 本科\n"
        "个人主页：https://github.com/liming-dev\n"
        "项目技术参考：https://fastapi.tiangolo.com 与 https://react.dev/learn"
    )
    res = desensitize_resume_text(raw, candidate_name_hint="李明")

    # 院校、专业、学历与官方文档必须 100% 明文保留
    assert "中山大学" in res.sanitized_text
    assert "计算机科学与技术" in res.sanitized_text
    assert "本科" in res.sanitized_text
    assert "https://fastapi.tiangolo.com" in res.sanitized_text
    assert "https://react.dev/learn" in res.sanitized_text

    # 个人身份 PII 必须被彻底替换为占位符
    assert "李明" not in res.sanitized_text
    assert "13912345678" not in res.sanitized_text
    assert "liming@163.com" not in res.sanitized_text
    assert "https://github.com/liming-dev" not in res.sanitized_text
    assert "<PERSON_1>" in res.sanitized_text
    assert "<PHONE_1>" in res.sanitized_text
    assert "<EMAIL_1>" in res.sanitized_text
    assert "<URL_1>" in res.sanitized_text


def test_qq_email_overlap_and_literal_placeholder_escape():
    raw = (
        "联系邮箱：87654321@qq.com，备用QQ：87654321，微信号：wx_liming_88\n"
        "项目说明：在提示词模板中使用了字面量 <PERSON_1> 与 <EMAIL_1> 作为测试样例。"
    )
    res = desensitize_resume_text(raw)

    # 原文自带的 <PERSON_1> 必须先被转义为全角括号，不能与系统生成的占位符混淆
    assert "＜PERSON_1＞" in res.sanitized_text
    assert "＜EMAIL_1＞" in res.sanitized_text

    # 87654321@qq.com 必须按长跨度优先整体识别为 <EMAIL_1>，绝不能变成 <QQ_1>@qq.com
    assert "<QQ_1>@qq.com" not in res.sanitized_text
    assert "<EMAIL_1>" in res.sanitized_text
    assert "<QQ_1>" in res.sanitized_text
    assert "<WECHAT_1>" in res.sanitized_text


def test_primary_contact_vs_secondary_person_and_id_card():
    raw = (
        "姓名：李明\n"
        "手机：13912345678\n"
        "身份证号：110101199501011234\n"
        "毕业设计指导教师：张伟\n"
    )
    res = desensitize_resume_text(raw, candidate_name_hint="李明")

    assert "110101199501011234" not in res.sanitized_text
    assert "<ID_CARD_1>" in res.sanitized_text
    assert res.masked_display_profile["real_name_masked"] == "李*"
    assert res.masked_display_profile["phone_masked"] == "139****5678"

    # 主身份与正文导师必须在金库中通过 is_primary_contact 严格区分
    person_entries = [e for e in res.vault_entries if e.entity_type == "PERSON"]
    primary_names = [
        decrypt_pii(e.nonce, e.ciphertext) for e in person_entries if e.is_primary_contact
    ]
    secondary_names = [
        decrypt_pii(e.nonce, e.ciphertext) for e in person_entries if not e.is_primary_contact
    ]
    assert primary_names == ["李明"]
    assert "张伟" in secondary_names


def test_demographic_bias_cleaning_and_dual_track_order():
    raw = "基本信息：女 | 31岁 | 已婚已育。曾参与星辰机密代号研发，签署竞业限制协议。"
    res = desensitize_resume_text(
        raw,
        custom_mask_words=["星辰机密代号"],
        redline_words=["竞业限制协议"],
    )

    assert "<GENDER>" in res.sanitized_text
    assert "<AGE>" in res.sanitized_text
    assert "<MARITAL>" in res.sanitized_text
    assert "[已屏蔽]" in res.sanitized_text
    assert "星辰机密代号" not in res.sanitized_text
    # 风控红线词保留原文并记录命中
    assert "竞业限制协议" in res.sanitized_text
    assert res.risk_redline_hits == ["竞业限制协议"]


def test_infer_candidate_name_hint_and_llm_masking_without_label():
    from pipeline.pii_vault import infer_candidate_name_hint

    raw = (
        "林知远\n"
        "求职意向：高级后端架构师 | 电话：13800138000 | 邮箱：linzy@example.com\n"
        "教育背景：2018-2022 桂林学院 软件工程 本科\n"
    )
    hint = infer_candidate_name_hint(raw, "林知远_后端工程师.pdf")
    assert hint == "林知远"

    res = desensitize_resume_text(raw, candidate_name_hint=hint)
    # 送入大模型前依然彻底脱敏姓名、手机与邮箱，并保留高校明文
    assert "林知远" not in res.sanitized_text
    assert "<PERSON_1>" in res.sanitized_text
    assert "13800138000" not in res.sanitized_text
    assert "linzy@example.com" not in res.sanitized_text
    assert "桂林学院" in res.sanitized_text

    # 常见标题/院校/城市绝不误判为姓名
    heading_only = "个人简历\n桂林学院\n技术研发部\n北京\n项目经历：负责高并发服务开发。"
    assert infer_candidate_name_hint(heading_only, "个人简历_北京_高级开发.pdf") is None

    # 真实场景覆盖：带连字符手机号、Boss直聘水印、换行「姓\\n名：」与「姓名-岗位」
    pipe_resume = "陈启明 | 191-4438-1495 | 岗位：Java开发工程师 | chen@example.com\n教育背景：桂林学院 本科"
    assert infer_candidate_name_hint(pipe_resume) == "陈启明"
    res_pipe = desensitize_resume_text(pipe_resume)
    assert "陈启明" not in res_pipe.sanitized_text
    assert "191-4438-1495" not in res_pipe.sanitized_text
    assert "<PERSON_1>" in res_pipe.sanitized_text
    assert "<PHONE_1>" in res_pipe.sanitized_text

    boss_standalone = "e5a72febf557a4ba03Vy0t-_FVtSwYu4UfOXWOKimPPXNxdg3g~~\ne5a72febf557a4ba03Vy0t-_FVtSwYu4UfOXWOKimPPXNxdg3g~~\n苏晚晴\nTel：136-1234-5678"
    assert infer_candidate_name_hint(boss_standalone) == "苏晚晴"

    vertical_label = "9dddd1ed2343554c~~\n个人信息\n姓\n名：\n周子昂\n手机：13800138000"
    assert infer_candidate_name_hint(vertical_label) == "周子昂"

    dash_title = "700d5fc498f3fb~~\n林若溪-产品经理\n电话：13800138000"
    assert infer_candidate_name_hint(dash_title) == "林若溪"


def test_no_human_blind_view_while_preserving_rbac():
    import asyncio
    from uuid import uuid4
    from core.security import _build_context_from_payload, encrypt_pii, load_candidates_pii_map

    for role in ("admin", "hr", "interviewer", "approver"):
        ctx = _build_context_from_payload(
            {"sub": f"u_{role}", "uid": str(uuid4()), "name": role, "dept": "研发", "srole": role, "jti": "jti_1"},
            x_role_mode="interviewer_blind",
            x_view_epoch=1,
            x_admin_scope="false",
        )
        assert ctx.blind_view is False
        if role in ("admin", "hr"):
            assert ctx.is_admin is True
        else:
            assert ctx.is_admin is False

    rid = uuid4()
    n_name, c_name = encrypt_pii("陈思远")
    n_phone, c_phone = encrypt_pii("13911112222")
    n_id, c_id = encrypt_pii("110101199001011234")

    class _FakeConn:
        def __init__(self) -> None:
            self.calls = 0
            self.last_sql = ""

        async def fetch(self, sql: str, ids: list):
            self.calls += 1
            self.last_sql = sql
            assert "entity_type != 'ID_CARD'" in sql
            return [
                {"resume_id": rid, "entity_type": "PERSON", "nonce": n_name, "ciphertext": c_name},
                {"resume_id": rid, "entity_type": "PHONE", "nonce": n_phone, "ciphertext": c_phone},
            ]

    conn = _FakeConn()
    pii_map = asyncio.run(load_candidates_pii_map(conn, [rid, rid, None]))
    assert conn.calls == 1
    assert pii_map[str(rid)]["PERSON"] == "陈思远"
    assert pii_map[str(rid)]["PHONE"] == "13911112222"
    assert "ID_CARD" not in pii_map[str(rid)]
    assert n_id and c_id

    # 验证历史存量简历缺失 PERSON/PHONE 时从 resumes.sanitized_full_text 兜底提取（且列名正确）
    rid_legacy = uuid4()

    class _LegacyFakeConn:
        def __init__(self) -> None:
            self.calls = 0

        async def fetch(self, sql: str, ids: list):
            self.calls += 1
            if "candidate_pii_vault" in sql:
                return []
            assert "sanitized_full_text" in sql
            assert "file_name" in sql
            return [
                {
                    "id": rid_legacy,
                    "file_name": "陈启明_Java开发.pdf",
                    "head_text": "陈启明 | 191-4438-1495 | 岗位：Java开发工程师",
                }
            ]

    legacy_conn = _LegacyFakeConn()
    legacy_map = asyncio.run(load_candidates_pii_map(legacy_conn, [rid_legacy]))
    assert legacy_conn.calls == 2
    assert legacy_map[str(rid_legacy)]["PERSON"] == "陈启明"
    assert legacy_map[str(rid_legacy)]["PHONE"] == "191-4438-1495"
