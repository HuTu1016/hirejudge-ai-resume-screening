from fastapi import APIRouter
from api import (
    agent as agent_api,
    auth,
    batches,
    candidates,
    copilot,
    emails,
    eval as eval_api,
    health,
    jobs,
    offers,
    personal,
    safety,
    talent_pool,
    users,
    workbenches,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(workbenches.router)
api_router.include_router(users.router)
api_router.include_router(health.router)
api_router.include_router(jobs.router)
api_router.include_router(candidates.router)
api_router.include_router(batches.router)
api_router.include_router(safety.router)
api_router.include_router(eval_api.router)
api_router.include_router(emails.router)
api_router.include_router(talent_pool.router)
api_router.include_router(offers.router)
api_router.include_router(copilot.router)
api_router.include_router(agent_api.router)
api_router.include_router(agent_api.kb_router)
api_router.include_router(personal.router)
