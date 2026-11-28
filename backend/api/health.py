from fastapi import APIRouter
from agents.llm_client import (
    get_free_quota_status,
    is_llm_configured,
    reset_exhausted_free_models,
)
from core.config import get_settings
from db.cache import cache_client
from db.pool import check_db_health
from pipeline.embedder import get_embedding_status

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, object]:
    db_status = await check_db_health()
    redis_status = await cache_client.health()
    settings = get_settings()
    llm_ready = is_llm_configured()
    quota_status = await get_free_quota_status()
    embedding_status = get_embedding_status()
    return {
        "status": "ok" if db_status.get("connected") else "degraded",
        "postgres": db_status,
        "redis": redis_status,
        "embedding": embedding_status,
        "llm": {
            "configured": llm_ready,
            "mode": "live_multi_provider_llm" if llm_ready else "deterministic_fallback",
            "primaryModel": quota_status["activeModel"] or settings.primary_model,
            "juryModels": settings.jury_model_list,
            **quota_status,
        },
    }


@router.post("/health/reset-quota-cache")
async def reset_quota_cache() -> dict[str, object]:
    """在百炼控制台补充额度或更新 FREE_MODEL_POOL 后，一键清空内存与 Redis 中的已耗尽模型熔断记录。"""
    result = await reset_exhausted_free_models()
    return {"status": "ok", **result}
