import json
from fastapi import APIRouter, Depends

from core.security import RequestContext, require_hr_admin
from db.pool import get_db_pool
from pipeline.eval_runner import execute_golden_gate_suite
from schemas.hirejudge import EvalGateMetric, EvalRunSnapshot

router = APIRouter(prefix="/eval", tags=["eval"])


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


@router.get("/runs", response_model=list[EvalRunSnapshot])
async def list_eval_runs() -> list[EvalRunSnapshot]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, prompt_version, dataset_name, providers,
                   gate_results, failed_samples, overall_passed, created_at::text AS created_at
            FROM eval_runs
            ORDER BY prompt_version ASC, created_at DESC
            """
        )
    if not rows:
        await execute_golden_gate_suite(persist_to_db=True)
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id::text AS id, prompt_version, dataset_name, providers,
                       gate_results, failed_samples, overall_passed, created_at::text AS created_at
                FROM eval_runs
                ORDER BY prompt_version ASC, created_at DESC
                """
            )

    snapshots: list[EvalRunSnapshot] = []
    for r in rows:
        gates_raw = _parse_json(r["gate_results"], {}) or {}
        gates_typed = {
            k: EvalGateMetric.model_validate(v)
            for k, v in gates_raw.items()
            if isinstance(v, dict)
        }
        snapshots.append(
            EvalRunSnapshot(
                id=r["id"],
                prompt_version=r["prompt_version"],
                dataset_name=r["dataset_name"],
                providers=[str(x) for x in (_parse_json(r["providers"], []) or [])],
                gate_results=gates_typed,
                failed_samples=_parse_json(r["failed_samples"], []) or [],
                overall_passed=bool(r["overall_passed"]),
                created_at=r["created_at"],
            )
        )
    return snapshots


@router.post("/run", response_model=list[EvalRunSnapshot])
async def trigger_eval_suite(
    _ctx: RequestContext = Depends(require_hr_admin),
) -> list[EvalRunSnapshot]:
    await execute_golden_gate_suite(persist_to_db=True)
    return await list_eval_runs()
