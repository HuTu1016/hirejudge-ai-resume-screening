from fastapi import APIRouter
from api import batches, candidates, eval as eval_api, health, jobs, safety

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(jobs.router)
api_router.include_router(candidates.router)
api_router.include_router(batches.router)
api_router.include_router(safety.router)
api_router.include_router(eval_api.router)
