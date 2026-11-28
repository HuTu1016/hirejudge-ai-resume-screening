import pytest
from httpx import ASGITransport, AsyncClient

from core.security import create_admin_access_token
from main import app
from pipeline.eval_runner import execute_golden_gate_suite

_token, _, _ = create_admin_access_token("hr_admin")
ADMIN_HEADERS = {
    "Authorization": f"Bearer {_token}",
    "X-Role-Mode": "hr_admin",
    "X-View-Epoch": "1",
    "X-Admin-Scope": "true",
}


@pytest.mark.asyncio
async def test_nine_quantitative_gates_and_eval_api():
    report = await execute_golden_gate_suite(persist_to_db=True)
    assert len(report["runs"]) == 3

    v3 = next(r for r in report["runs"] if r["promptVersion"] == "V3")
    assert v3["overallPassed"] is True
    gates = v3["gateResults"]
    for gid in [f"GATE-{i}" for i in range(1, 10)]:
        assert gid in gates
        assert gates[gid]["passed"] is True

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/eval/runs", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        runs = resp.json()
        assert len(runs) >= 3
        versions = {r["promptVersion"] for r in runs}
        assert {"V1", "V2", "V3"}.issubset(versions)
