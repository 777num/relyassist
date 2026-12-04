"""Local service, retrieval and reproducible evaluation commands."""

import argparse
import asyncio
import json
import sys

from relyassist.config import Settings


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="relyassist")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Start the local web application")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    search = sub.add_parser("search", help="Search pinned documentation")
    search.add_argument("query")
    search.add_argument("--package", default="langgraph")
    search.add_argument("--version")
    search.add_argument("--mode", choices=["bm25", "vector", "hybrid"], default="hybrid")
    evaluate = sub.add_parser("evaluate", help="Run the frozen local evaluation dataset")
    evaluate.add_argument("--live", action="store_true", help="Explicitly allow paid generation")
    evaluate.add_argument("--limit", type=int)
    evaluate.add_argument("--mode", choices=["bm25", "vector", "hybrid", "all"], default="all")
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        uvicorn.run("relyassist.api:app", host=args.host, port=args.port)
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

        asyncio.run(evaluate(Settings(), live=args.live, limit=args.limit, mode=args.mode))


if __name__ == "__main__":
    main()
