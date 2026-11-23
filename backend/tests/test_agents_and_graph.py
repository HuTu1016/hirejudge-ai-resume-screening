import math
import pytest

from pipeline.embedder import cosine_similarity, embed_text_512
from pipeline.parser import chunk_sanitized_resume
from agents.job_agent import parse_jd_to_job_draft
from agents.graph import run_screening_graph
from schemas.hirejudge import DimensionWeights, JobProfile


def test_embedder_512d_unit_vector_and_semantic_similarity():
    v1, degraded1 = embed_text_512("精通 Python FastAPI 与 PostgreSQL pgvector 向量检索系统")
    v2, _ = embed_text_512("熟悉 Python FastAPI 后端架构与 PostgreSQL 向量数据库开发")
    v3, _ = embed_text_512("擅长行政前台接待、办公用品采购与考勤统计归档")

    assert len(v1) == 512
    assert isinstance(degraded1, bool)
    norm = math.sqrt(sum(x * x for x in v1))
    assert 0.98 <= norm <= 1.02

    sim_close = cosine_similarity(v1, v2)
    sim_far = cosine_similarity(v1, v3)
    assert sim_close > sim_far


@pytest.mark.asyncio
async def test_job_agent_parse_jd_to_structured_profile():
    raw_jd = (
        "岗位职责：负责基于 Python、FastAPI、LangGraph 与 PostgreSQL/pgvector 的大模型智能体后端研发，"
        "熟悉 Redis 与 Docker 容器化部署。\n"
        "任职要求：本科及以上学历，3年以上后端经验。严禁简历造假或竞业限制未解除。"
    )
    draft = await parse_jd_to_job_draft("高级 AI 智能体后端工程师", raw_jd)
    assert "Python" in draft["capabilities"]
    assert "FastAPI" in draft["capabilities"]
    assert sum(draft["weights"].values()) == 100
    assert "本科" in draft["hard_gates_summary"]


@pytest.mark.asyncio
async def test_langgraph_4_agent_pipeline_executes_end_to_end():
    job = JobProfile(
        id="00000000-0000-0000-0000-000000000001",
        title="高级 Python 后端与大模型智能体工程师",
        capabilities=["Python", "FastAPI", "PostgreSQL", "LangGraph", "Redis", "Docker"],
        weights=DimensionWeights(skill=45, project=25, experience=15, education=15),
        hard_gates_summary="本科及以上学历 · 具备 Python 后端开发经验",
        redline_keywords=["竞业限制未解除"],
        vector_degraded=False,
    )
    sanitized_text = (
        "候选人：<PERSON_1>  电话：<PHONE_1>  邮箱：<EMAIL_1>\n"
        "教育背景\n"
        "2018.09 - 2022.06 中山大学 计算机科学与技术 本科\n"
        "专业技能\n"
        "精通 Python、FastAPI 异步高并发服务开发，深入理解 PostgreSQL 与 pgvector 混合检索及 Redis 缓存。\n"
        "工作经历\n"
        "2022.07 - 2025.06 星云智算科技有限公司 高级后端工程师\n"
        "主导基于 LangGraph 与 FastAPI 的多智能体编排引擎研发，结合 Docker 容器化与 PostgreSQL 实现毫秒级证据溯源。\n"
        "项目经历\n"
        "2023.03 - 2024.11 企业级 RAG 知识检索平台 技术负责人\n"
        "使用 Python、FastAPI、PostgreSQL pgvector 与 Redis 构建千万级文档向量检索流水线，检索召回率提升 28%。"
    )
    chunks = chunk_sanitized_resume(sanitized_text)
    result = await run_screening_graph(
        job=job,
        sanitized_text=sanitized_text,
        chunks=chunks,
        risk_redline_hits=[],
    )

    assert result["school_plaintext"] == "中山大学"
    assert "本科" in result["education_plaintext"]
    assert result["ai_score"] >= 75.0
    assert result["tier"] in ("强烈推荐", "建议复核")
    assert "Python" in result["matched_skills"]
    assert "FastAPI" in result["matched_skills"]
    assert len(result["recommend_reasons"]) >= 2

    # 校验项目起止日期中的 11 月/12 月未被正则截断为 1 月
    periods = [sec["period"] for sec in result["sanitized_resume_sections"]]
    assert any("2024.11" in p for p in periods)

    # 校验每一条证据原文都真实存在于 sanitized_text 中
    all_evidences = [
        ev["text"]
        for sec in result["sanitized_resume_sections"]
        for ev in sec.get("evidences", [])
    ]
    assert len(all_evidences) >= 2
    for quote in all_evidences:
        assert quote in sanitized_text
