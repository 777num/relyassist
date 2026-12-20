"""Local check: identical project, identical manifest result, three invocation costs."""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from relyassist.config import ROOT, Settings
from relyassist.mcp_client import ProjectMCPClient
from relyassist.runtime import Runtime


async def measure(project: Path, runs: int):
    project = project.resolve(strict=True)
    if not project.is_dir() or runs < 1:
        raise ValueError("Select a project directory and at least one repetition.")
    rows = {}
    expected = None

    async def time_calls(label, reader):
        nonlocal expected
        values = []
        for _ in range(runs):
            begin = perf_counter()
            observed = await reader(str(project))
            values.append((perf_counter() - begin) * 1000)
            if not observed.ok:
                raise RuntimeError(observed.error_code)
            if expected is None:
                expected = observed
            if expected != observed:
                raise RuntimeError("Manifest responses differ. Did the project change?")
        rows[label] = {
            "median_ms": round(median(values), 3),
            "samples_ms": [round(x, 3) for x in values],
        }

    with TemporaryDirectory() as folder:
        runtime = Runtime(
            Settings(
                _env_file=None,
                data_dir=Path(folder),
                project_roots=str(project),
                model_provider="extractive",
                embedding_provider="tfidf",
                enable_mcp=True,
                dependency_transport="local",
                tracerca_url="",
            )
        )
        try:
            await time_calls("local_thread", runtime.read_dependencies)
            runtime.settings.dependency_transport = "mcp"
            await time_calls("stdio_new_session", runtime.read_dependencies)
            async with ProjectMCPClient([project]) as client:
                # Session startup and shutdown are intentionally outside this timing.
                await time_calls("stdio_open_session", client.read_dependencies)
        finally:
            await runtime.close()
    return {"identical_results": True, "runs_per_mode": runs, "read_only_ms": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, default=ROOT / "data/project-fixtures/checkpoint-demo"
    )
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(measure(args.project, args.runs)), indent=2))
