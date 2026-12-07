"""
测试 6：批处理「默认快路径 + 确定性规则深审」与 AGENT-7 同输入重复评估一致性测试。
"""

from pathlib import Path
import pytest

from pipeline.deep_review import detect_low_density_pages, maybe_run_deep_review
from pipeline.parser import ParsedDocument, chunk_sanitized_resume
from pipeline.pii_vault import desensitize_resume_text
from schemas.hirejudge import DimensionWeights, JobProfile


def _sample_job() -> JobProfile:
    return JobProfile(
        id="00000000-0000-0000-0000-000000000001",
        title="高级 Python 后端工程师",
        capabilities=["Python", "FastAPI", "PostgreSQL", "Redis"],
        weights=DimensionWeights(skill=45, project=25, experience=15, education=15),
        hard_gates_summary="本科及以上",
        redline_keywords=[],
    )


@pytest.mark.asyncio
async def test_deep_review_fast_path_skips_extra_calls():
    """高字符密度、无防伪归零且分数不在临界区（如 91.0 分）时，快路径 0 额外深审触发。"""
    raw = "教育背景：浙江大学 软件工程 本科\n项目经历：主导 Python FastAPI PostgreSQL Redis 微服务性能优化，QPS提升3倍。" * 3
    parse_res = ParsedDocument(raw_text=raw, effective_char_count=180, parse_source="text", page_offsets=[(1, 0, len(raw))])
    desens = desensitize_resume_text(raw, [], [])
    chunks = chunk_sanitized_resume(desens.sanitized_text)
    base_graph = {
        "ai_score": 91.0,
        "tier": "强烈推荐",
        "status_badge": None,
        "knockout_failed": False,
        "has_prompt_injection": False,
        "dimension_scores": {"skill": 92, "project": 90, "experience": 90, "education": 90},
        "dimension_breakdown": [{"dimension": "skill", "raw_score": 92, "verified_score": 92, "evidence_quote": "Python FastAPI", "cleared_by_verification": False}],
        "matched_skills": ["Python", "FastAPI"],
        "jury_status": "single",
        "model_disagreements": None,
    }
    called = 0

    async def _runner(**_kw):
        nonlocal called
        called += 1
        return base_graph

    out = await maybe_run_deep_review(
        file_path=Path("dummy.pdf"),
        file_ext="pdf",
        job_profile=_sample_job(),
        parse_res=parse_res,
        desens=desens,
        chunks=chunks,
        graph_res=base_graph,
        custom_mask_words=[],
        redline_words=[],
        screening_runner=_runner,
    )
    assert out.review_trace["triggered"] is False
    assert called == 0


@pytest.mark.asyncio
async def test_deep_review_all_three_deterministic_rules_and_agent7_consistency():
    """依次验证：低字符页局部补 OCR、防伪归零原句修复、75-85 临界分 3M 仲裁，以及同输入重复评估分差 <= 0.5（AGENT-7）。"""
    # 第 2 页仅 5 个字符，低于 80 阈值 -> 命中低字符密度页
    p1 = "教育背景：复旦大学 计算机 本科。" + "Python FastAPI 后端研发实践经历。" * 6
    p2 = "扫描页"
    raw = f"{p1}\n{p2}"
    parse_res = ParsedDocument(
        raw_text=raw,
        effective_char_count=120,
        parse_source="text",
        page_offsets=[(1, 0, len(p1)), (2, len(p1) + 1, len(raw))],
    )
    assert detect_low_density_pages(parse_res, 80) == [2]

    desens = desensitize_resume_text(raw, [], [])
    chunks = chunk_sanitized_resume(desens.sanitized_text)

    initial_graph = {
        "ai_score": 65.0,
        "tier": "建议复核",
        "status_badge": None,
        "knockout_failed": False,
        "has_prompt_injection": False,
        "dimension_scores": {"skill": 85, "project": 0, "experience": 80, "education": 85},
        "dimension_breakdown": [
            {"dimension": "skill", "raw_score": 85, "verified_score": 85, "evidence_quote": "Python FastAPI", "cleared_by_verification": False},
            {"dimension": "project", "raw_score": 82, "verified_score": 0, "evidence_quote": "模型改写导致的不存在句子", "cleared_by_verification": True},
        ],
        "matched_skills": ["Python", "FastAPI"],
        "jury_status": "single",
        "model_disagreements": None,
    }

    async def _stub_runner(**kw):
        mode = kw.get("model_mode", "1M")
        if mode == "3M":
            return {
                **initial_graph,
                "ai_score": 81.5,
                "tier": "强烈推荐",
                "jury_status": "consensus",
                "model_disagreements": [{"model": "m1", "score": 81.5}, {"model": "m2", "score": 82.0}],
            }
        # OCR 补全后第 1 轮仍带一条待修复的 cleared_by_verification，随后修复进 75-85 区间再触发规则 3
        return dict(initial_graph)

    def _fake_ocr(_path: Path, pages: set[int]) -> dict[int, str]:
        assert pages == {2}
        return {2: "项目经历：主导 PostgreSQL 与 Redis 分布式缓存架构落地，高并发吞吐提升 200%。"}

    scores = []
    for _ in range(3):
        out = await maybe_run_deep_review(
            file_path=Path("scan.pdf"),
            file_ext="pdf",
            job_profile=_sample_job(),
            parse_res=parse_res,
            desens=desens,
            chunks=chunks,
            graph_res=initial_graph,
            custom_mask_words=[],
            redline_words=[],
            ocr_page_fn=_fake_ocr,
            screening_runner=_stub_runner,
            inline_3m=True,
        )
        assert out.review_trace["triggered"] is True
        rules = " ".join(out.review_trace["rulesHit"])
        assert "low_density_page_ocr" in rules
        assert "cleared_evidence_recovery" in rules
        assert "borderline_3m_arbitration" in rules
        assert out.model_mode == "3M"
        scores.append(out.graph_res["ai_score"])

    # AGENT-7：同输入重复评估最大分差 <= 0.5
    assert max(scores) - min(scores) <= 0.5
