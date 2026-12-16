import json
from fastapi import APIRouter, Depends

from core.openapi_docs import TAG_EVAL, build_error_responses
from core.security import RequestContext, require_authenticated_user, require_sys_admin
from db.pool import get_db_pool
from pipeline.eval_runner import execute_golden_gate_suite
from schemas.hirejudge import EvalGateMetric, EvalRunSnapshot

router = APIRouter(prefix="/eval", tags=[TAG_EVAL])


def _parse_json(val: object, default: object) -> object:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return default
    return val


@router.get(
    "/runs",
    summary="查询九项量化门控评测快照列表",
    description=(
        "返回数据库 `eval_runs` 中落盘的 **V1（无防线基线）/ V2（脱敏+结构化）/ V3（生产核验版）** 九项量化门控实测快照。\n\n"
        "- 若数据库首次查询为空，将自动执行一次标准黄金集（`golden-dataset.jsonl`）门控评测并持久化返回；\n"
        "- 覆盖 `GATE-1` ~ `GATE-9` 全指标（结构化契约、PII 零泄露、高校明文保留、证据核验、Spearman 秩相关、硬门槛封顶、反事实公平性、越狱拦截与 P95 耗时）。"
    ),
    response_model=list[EvalRunSnapshot],
    response_description="按版本升序、时间倒序排列的评测快照列表",
    responses=build_error_responses(503),
)
async def list_eval_runs(
    _ctx: RequestContext = Depends(require_authenticated_user),
) -> list[EvalRunSnapshot]:
    """查询各版本九项量化门控评测结果快照。"""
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


@router.post(
    "/run",
    summary="手动触发九项量化门控回归评测",
    description=(
        "**权限要求**：仅限 **HR 管理员视角**。\n\n"
        "在服务端重新执行一轮基于 `golden-dataset.jsonl` 的全量 V1/V2/V3 九项量化门控自动化评测，将最新实测结果持久化至 `eval_runs` 表并返回最新快照列表。"
    ),
    response_model=list[EvalRunSnapshot],
    response_description="本次回归执行完成后落库的最新评测快照列表",
    responses=build_error_responses(401, 403, 503),
)
async def trigger_eval_suite(
    _ctx: RequestContext = Depends(require_sys_admin),
) -> list[EvalRunSnapshot]:
    """管理员手动触发九项量化门控评测套件并写入数据库。"""
    await execute_golden_gate_suite(persist_to_db=True)
    return await list_eval_runs(_ctx=_ctx)
