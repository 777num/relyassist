"""Offline paired benchmark of two API lookups via one or two MCPRegistry contexts."""

import argparse
import asyncio
import json
import platform
import sys
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from relyassist.config import ROOT
from relyassist.mcp_registry import MCPRegistry

SYMBOLS = ("StateGraph.__init__", "Pregel.invoke")
TOOL = "inspect_api_signature"
ROUTE = f"mcp__local__{TOOL}"
FRESH, SHARED = "fresh_per_lookup", "shared_per_pair"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


async def measure(config, mode):
    # Include every launch, discovery, call and shutdown in the total for both arms.
    groups = [SYMBOLS] if mode == SHARED else [(s,) for s in SYMBOLS]
    responses = []
    started = perf_counter_ns()
    for group in groups:
        async with MCPRegistry(config, [ROOT], str(ROOT)) as registry:
            if registry.warnings or [t["function"]["name"] for t in registry.tools] != [ROUTE]:
                raise RuntimeError(f"Unexpected discovery: {registry.warnings}")
            for symbol in group:
                result = await registry.call(ROUTE, {"symbol": symbol})
                responses.append(result)
    elapsed_ms = (perf_counter_ns() - started) / 1_000_000
    for result, symbol in zip(responses, SYMBOLS, strict=True):
        data = result.data or {}
        if not (
            result.ok
            and data.get("status") == "evidence"
            and data.get("symbol") == symbol
            and data.get("parameters")
            and data.get("installed_version") == data.get("locked_version") == version("langgraph")
        ):
            raise RuntimeError(f"Incomplete signature: {symbol}")
    return round(elapsed_ms, 3), [r.model_dump() for r in responses]


async def compare(pairs):
    if pairs < 2 or pairs % 2:
        raise ValueError("Use an even number of paired observations.")
    rows = []
    server = {
        "name": "local",
        "project": str(ROOT),
        "command": sys.executable,
        "args": ["-I", "-B", "-m", "relyassist.signature_server", "--project", "{project}"],
        "tools": [TOOL],
    }
    with TemporaryDirectory() as folder:
        config = Path(folder) / "tools.json"
        config.write_text(json.dumps({"servers": [server]}), encoding="utf-8")
        # Prime both paths once, including file caches. Never reuse across measurements.
        _, expected = await measure(config, FRESH)
        _, second = await measure(config, SHARED)
        if second != expected:
            raise RuntimeError("Warm-up signatures differ")
        for n in range(pairs):
            order = [FRESH, SHARED] if n % 2 == 0 else [SHARED, FRESH]
            row = {"order": order, "ms": {}, "response_sha256": {}}
            for mode in order:
                elapsed, responses = await measure(config, mode)
                if responses != expected:
                    raise RuntimeError("Tool response changed across runs")
                row["ms"][mode] = elapsed
                row["response_sha256"][mode] = digest(responses)
            rows.append(row)
    times = {mode: median(row["ms"][mode] for row in rows) for mode in (FRESH, SHARED)}
    return {
        "project": "relyassist",
        "system": platform.system(),
        "python": platform.python_version(),
        "versions": {package: version(package) for package in ["langgraph", "mcp"]},
        "code_sha256": {
            f: sha256((ROOT / f).read_bytes()).hexdigest()
            for f in [
                "scripts/benchmark_mcp_reuse.py",
                "src/relyassist/mcp_registry.py",
                "src/relyassist/signature_server.py",
                "src/relyassist/environment.py",
            ]
        },
        "scope": "Two different sequential inspect_api_signature calls via one local stdio server. "
        "Includes configuration, launch, discovery, both calls and shutdown. Excludes chat, "
        "model, retrieval and reference checks. No cross-turn pooling or concurrent load.",
        "symbols": SYMBOLS,
        "strategy": {
            FRESH: "Control: open and close an MCPRegistry separately for each symbol.",
            SHARED: "Application lifecycle: open once for both lookups and close afterwards.",
        },
        "warmup_pairs_excluded": 1,
        "paired_observations": pairs,
        "all_responses_equal": True,
        "reference_results": expected,
        "median_pair_ms": {mode: round(value, 3) for mode, value in times.items()},
        "reduction_pct_of_medians": round(100 * (1 - times[SHARED] / times[FRESH]), 2),
        "shared_faster_pairs": sum(r["ms"][SHARED] < r["ms"][FRESH] for r in rows),
        "observations": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=8)
    report = asyncio.run(compare(parser.parse_args().pairs))
    print(json.dumps(report, indent=2, allow_nan=False))
