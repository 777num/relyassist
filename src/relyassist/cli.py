"""Local service, retrieval and reproducible evaluation commands."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.config import Settings, signature_registration


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="relyassist")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Start the local web application")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument(
        "--signatures-for",
        type=Path,
        action="append",
        metavar="PROJECT",
        help="Use temporary project-bound signature MCP config (repeat for multiple projects).",
    )
    serve.add_argument(
        "--offline", action="store_true", help="Local retrieval without provider calls"
    )
    search = sub.add_parser("search", help="Search pinned documentation")
    search.add_argument("query")
    search.add_argument("--package", default="langgraph")
    search.add_argument("--version")
    search.add_argument("--mode", choices=["bm25", "vector", "rrf", "hybrid"], default="hybrid")
    evaluate = sub.add_parser("evaluate", help="Run the frozen local evaluation dataset")
    evaluate.add_argument("--live", action="store_true", help="Explicitly allow paid generation")
    evaluate.add_argument("--check", action="store_true", help="Fail for any broken turn contract")
    evaluate.add_argument("--limit", type=int)
    evaluate.add_argument(
        "--mode", choices=["bm25", "vector", "rrf", "hybrid", "all"], default="all"
    )
    benchmark = sub.add_parser("benchmark", help="Offline retrieval ablation and quote checks")
    benchmark.add_argument("--check", action="store_true", help="Compare with committed results")
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        from relyassist.api import create_app

        opts = {}
        if args.offline:
            opts.update(model_provider="extractive", embedding_provider="tfidf", tracerca_url="")
        with TemporaryDirectory() as temp:
            if args.signatures_for:
                paths = list(dict.fromkeys(p.resolve() for p in args.signatures_for))
                if any(not p.is_dir() or ";" in str(p) for p in paths) or len(paths) > 32:
                    parser.error(
                        "Select at most 32 existing project directories without semicolons"
                    )
                config = Path(temp) / "tools.json"
                config.write_text(
                    json.dumps({"servers": [signature_registration(p) for p in paths]}),
                    encoding="utf-8",
                )
                opts.update(mcp_config=config, project_roots=";".join(map(str, paths)))
            settings = Settings(**opts)
            if args.signatures_for and not settings.enable_mcp:
                parser.error("Project tools disabled by RELYASSIST_ENABLE_MCP")
            uvicorn.run(create_app(settings), host=args.host, port=args.port)
    elif args.command == "benchmark":
        from relyassist.benchmark import benchmark as run_benchmark

        asyncio.run(run_benchmark(check=args.check))
    elif args.command == "search":

        async def run():
            from relyassist.runtime import Runtime

            runtime = Runtime(Settings())
            try:
                await runtime.start()
                hits = await runtime.retriever.search(
                    args.query, package=args.package, version=args.version, mode=args.mode
                )
                print(json.dumps([hit.model_dump() for hit in hits], ensure_ascii=False, indent=2))
            finally:
                await runtime.close()

        asyncio.run(run())
    else:
        from relyassist.evaluation import evaluate

        report = asyncio.run(evaluate(Settings(), live=args.live, limit=args.limit, mode=args.mode))
        if args.check and report["contract_checks_passed"] != report["n_cases"]:
            raise SystemExit("Turn contract failed. Inspect the evaluation report.")


if __name__ == "__main__":
    main()
