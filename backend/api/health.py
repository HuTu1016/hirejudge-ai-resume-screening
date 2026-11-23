from fastapi import APIRouter
from db.cache import cache_client
from db.pool import check_db_health

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, object]:
    db_status = await check_db_health()
    redis_status = await cache_client.health()
    return {
        "status": "ok" if db_status.get("connected") else "degraded",
        "postgres": db_status,
        "redis": redis_status,
    }
