import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from pipeline.eval_runner import execute_golden_gate_suite


async def _main() -> None:
    report = await execute_golden_gate_suite(persist_to_db=True)
    for run in report["runs"]:
        ver = run["promptVersion"]
        passed = run["overallPassed"]
        print(f"[{ver}] overallPassed={passed}")


if __name__ == "__main__":
    asyncio.run(_main())
