from fastapi import APIRouter
from agents.llm_client import is_llm_configured
from core.config import get_settings
from db.cache import cache_client
from db.pool import check_db_health

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, object]:
    db_status = await check_db_health()
    redis_status = await cache_client.health()
    settings = get_settings()
    llm_ready = is_llm_configured()
    return {
        "status": "ok" if db_status.get("connected") else "degraded",
        "postgres": db_status,
        "redis": redis_status,
        "llm": {
            "configured": llm_ready,
            "mode": "live_dashscope_llm" if llm_ready else "deterministic_fallback",
            "primaryModel": settings.primary_model,
            "juryModels": settings.jury_model_list,
        },
    }
