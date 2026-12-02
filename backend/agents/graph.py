from typing import Any, Literal, TypedDict
from langgraph.graph import END, START, StateGraph

from agents.matching_agent import evaluate_four_dimensions
from agents.resume_agent import extract_resume_structure
from agents.summary_agent import generate_explainable_summary
from pipeline.parser import ResumeChunkData
from schemas.hirejudge import JobProfile


class ScreeningGraphState(TypedDict, total=False):
    job: JobProfile
    sanitized_text: str
    chunks: list[ResumeChunkData]
    risk_redline_hits: list[str]
    model_mode: Literal["1M", "3M"]
    resume_meta: dict[str, Any]
    matching_result: dict[str, Any]
    summary_result: dict[str, Any]


async def _job_node(state: ScreeningGraphState) -> dict[str, Any]:
    # JobNode：校验并固化当前批次评估使用的 JobProfile 快照
    return {"job": state["job"]}


async def _resume_node(state: ScreeningGraphState) -> dict[str, Any]:
    meta = extract_resume_structure(state["sanitized_text"], state["chunks"])
    return {"resume_meta": meta}


async def _matching_node(state: ScreeningGraphState) -> dict[str, Any]:
    res = await evaluate_four_dimensions(
        job=state["job"],
        sanitized_text=state["sanitized_text"],
        resume_meta=state["resume_meta"],
        model_mode=state.get("model_mode", "1M"),
    )
    return {"matching_result": res}


async def _summary_node(state: ScreeningGraphState) -> dict[str, Any]:
    merged_redlines = list(state.get("risk_redline_hits", []))
    for kw in state["job"].redline_keywords:
        if kw and kw in state["sanitized_text"] and kw not in merged_redlines:
            merged_redlines.append(kw)

    res = await generate_explainable_summary(
        job=state["job"],
        resume_meta=state["resume_meta"],
        matching_result=state["matching_result"],
        risk_redline_hits=merged_redlines,
        sanitized_text=state["sanitized_text"],
    )
    return {"summary_result": res}


def _build_compiled_graph():
    builder = StateGraph(ScreeningGraphState)
    builder.add_node("job_agent", _job_node)
    builder.add_node("resume_agent", _resume_node)
    builder.add_node("matching_agent", _matching_node)
    builder.add_node("summary_agent", _summary_node)

    builder.add_edge(START, "job_agent")
    builder.add_edge("job_agent", "resume_agent")
    builder.add_edge("resume_agent", "matching_agent")
    builder.add_edge("matching_agent", "summary_agent")
    builder.add_edge("summary_agent", END)
    return builder.compile()


_SCREENING_GRAPH = _build_compiled_graph()


async def run_screening_graph(
    job: JobProfile,
    sanitized_text: str,
    chunks: list[ResumeChunkData],
    risk_redline_hits: list[str] | None = None,
    model_mode: Literal["1M", "3M"] = "1M",
) -> dict[str, Any]:
    """
    执行 LangGraph 四智能体评估流水线（JobAgent -> ResumeAgent -> MatchingAgent -> SummaryAgent），
    返回可直接落库 resumes 与 screenings 表的完整结构化评估结果。
    """
    final_state = await _SCREENING_GRAPH.ainvoke(
        {
            "job": job,
            "sanitized_text": sanitized_text,
            "chunks": chunks,
            "risk_redline_hits": risk_redline_hits or [],
            "model_mode": model_mode,
        }
    )
    meta = final_state["resume_meta"]
    match_res = final_state["matching_result"]
    sum_res = final_state["summary_result"]

    return {
        "school_plaintext": meta["school_plaintext"],
        "education_plaintext": meta["education_plaintext"],
        "sanitized_resume_sections": [
            {
                "period": s["period"],
                "org": s["org"],
                "description": s["description"],
                "evidences": s.get("evidences", []),
            }
            for s in meta["sections"]
        ],
        "dimension_scores": match_res["dimension_scores"],
        "dimension_breakdown": match_res["dimension_breakdown"],
        "matched_skills": match_res["matched_skills"],
        "knockout_failed": match_res["knockout_failed"],
        "failed_dealbreakers": match_res["failed_dealbreakers"],
        "has_prompt_injection": match_res["has_prompt_injection"],
        "payload_sanitized_diff": match_res["payload_sanitized_diff"],
        "ai_score": match_res["ai_score"],
        "tier": match_res["tier"],
        "status_badge": match_res["status_badge"],
        "jury_status": match_res["jury_status"],
        "model_disagreements": match_res["model_disagreements"],
        "vector_degraded": match_res["vector_degraded"],
        "ai_summary": sum_res["ai_summary"],
        "recommend_reasons": sum_res["recommend_reasons"],
        "risk_points": sum_res["risk_points"],
        "interview_questions": sum_res.get("interview_questions", []),
    }
