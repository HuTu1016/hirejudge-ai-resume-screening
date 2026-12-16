from fastapi import APIRouter, Depends
from agents.llm_client import (
    get_free_quota_status,
    is_llm_configured,
    reset_exhausted_free_models,
)
from agents.runtime.checkpoint import get_checkpointer_status
from agents.runtime.registry import REGISTRY
import agents.supervisor  # noqa: F401 - 确保多智能体工具注册表已初始化
from core.config import get_settings
from core.openapi_docs import TAG_HEALTH, build_error_responses
from core.security import RequestContext, require_sys_admin
from db.cache import cache_client
from db.pool import check_db_health
from pipeline.embedder import get_embedding_status
from pipeline.task_queue import get_queue_status
from schemas.hirejudge import HealthCheckResponse, ResetQuotaCacheResponse

router = APIRouter(tags=[TAG_HEALTH])


@router.get(
    "/health",
    summary="查询全栈系统健康状态与模型热备池",
    description=(
        "公开探针接口，用于工作台顶栏热备监控胶囊、容器健康检查与运维诊断：\n"
        "- **PostgreSQL**：探测连接池、`pgvector` 扩展及 11 张核心表状态；\n"
        "- **Redis & Queue**：展示热缓存是否启用或已优雅降级至 PostgreSQL 直查，以及持久化批处理 Worker 存活数；\n"
        "- **Embedding**：返回本地 `BAAI/bge-small-zh-v1.5` 512 维语义向量引擎是否降级；\n"
        "- **LLM Pool**：返回天翼 AI 与阿里云百炼跨平台免费模型槽位的当前激活模型与熔断状态。"
    ),
    response_model=HealthCheckResponse,
    response_description="全栈依赖组件与跨平台大模型热备槽位的实时健康快照",
)
async def health_check() -> dict[str, object]:
    """查询数据库、缓存、队列、本地语义向量与跨平台大模型热备池的实时健康状态。"""
    db_status = await check_db_health()
    redis_status = await cache_client.health()
    settings = get_settings()
    llm_ready = is_llm_configured()
    quota_status = await get_free_quota_status()
    embedding_status = get_embedding_status()
    queue_status = await get_queue_status()
    return {
        "status": "ok" if db_status.get("connected") else "degraded",
        "postgres": db_status,
        "redis": redis_status,
        "auth": {
            "mode": "jwt_hs256_bearer",
            "headerSpoofingBlocked": True,
        },
        "queue": queue_status,
        "embedding": embedding_status,
        "llm": {
            "configured": llm_ready,
            "mode": "live_multi_provider_llm" if llm_ready else "deterministic_fallback",
            "primaryModel": quota_status["activeModel"] or settings.primary_model,
            "juryModels": settings.jury_model_list,
            **quota_status,
        },
        "agent": {
            "checkpointer": get_checkpointer_status(),
            "registeredTools": len(REGISTRY),
        },
    }


@router.post(
    "/health/reset-quota-cache",
    summary="重置免费大模型熔断缓存",
    description=(
        "**权限要求**：仅限已登录的 **HR 管理员视角**（`Authorization: Bearer <JWT>` + `X-Role-Mode: hr_admin` + `X-Admin-Scope: true`）。\n\n"
        "当在天翼 AI 或阿里云百炼控制台补充额度、或更新 `FREE_MODEL_POOL` 配置后，调用本接口可一键清空内存与 Redis 中的已耗尽模型熔断记录，立即恢复优先槽位调度。"
    ),
    response_model=ResetQuotaCacheResponse,
    response_description="本次清除的熔断模型列表及恢复后的可用免费模型池",
    responses=build_error_responses(401, 403),
)
async def reset_quota_cache(
    _ctx: RequestContext = Depends(require_sys_admin),
) -> dict[str, object]:
    """在百炼/天翼控制台补充额度或更新 FREE_MODEL_POOL 后，一键清空内存与 Redis 中的已耗尽模型熔断记录。"""
    result = await reset_exhausted_free_models()
    return {"status": "ok", **result}
