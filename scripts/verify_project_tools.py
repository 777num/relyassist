"""Exercise the real graph, discovery, invocation, source citations and budget. No model by default."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.config import ROOT, Settings, signature_registration
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime

QUESTION = (
    "我项目里 LangGraph StateGraph.__init__ 的签名有哪些参数？"
    "是否显式接受 context_schema？请给出本地源文件及行号，区分声明、安装记录与运行结果。"
)


async def run(projects, *, live=False):
    with TemporaryDirectory() as folder:
        base = Path(folder)
        config = base / "servers.json"
        config.write_text(
            json.dumps({"servers": [signature_registration(p) for p in projects]}), encoding="utf-8"
        )
        settings = Settings(
            _env_file=ROOT / ".env" if live else None,
            mcp_config=config,
            enable_mcp=True,
            data_dir=base / "run",
            project_roots=";".join(map(str, projects)),
            model_provider="api" if live else "extractive",
            dependency_transport="local",
            embedding_provider="tfidf",
            tracerca_url="",
            max_model_calls=2,
            max_tool_calls=2,
            max_output_tokens=600,
            request_timeout=60,
        )
        if live and (
            not settings.api_key
            or settings.base_url.rstrip("/")
            not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
        ):
            raise SystemExit("Live check needs the known configured provider. No request sent.")
        rt = Runtime(settings)
        report = {"mode": "live" if live else "offline_schema_match", "query": QUESTION, "rows": []}

        async def discard(*args):
            pass

        try:
            await rt.start()
            report["corpus"] = rt.retriever.stats()["fingerprint"]
            for project in projects:
                req = ChatRequest(message=QUESTION, project_path=str(project))
                result = await rt.chat(req, discard)
                trace = rt.store.run(result.run_id, req.project_id)
                discovered = trace["metadata"].get("mcp_tools", [])
                calls = [
                    e
                    for e in trace["events"]
                    if e["kind"] == "tool_result" and e["name"] in discovered
                ]
                details = (calls[0]["data"].get("data") or {}) if calls else {}
                signatures = [c for c in result.citations if c.chunk_id.startswith("mcp:")]
                docs = [c for c in result.citations if not c.chunk_id.startswith("mcp:")]
                correct = bool(
                    len(discovered) == 1
                    and len(calls) == 1
                    and details.get("symbol") == "StateGraph.__init__"
                    and details.get("installed_version") == result.environment.get("locked_version")
                    and details.get("runtime_verified") is False
                    and len(signatures) == 1
                    and f"[{signatures[0].id}]" in result.answer
                    and result.status == "answered"
                    and result.tool_calls == 2
                    and trace["assessment"]["citation_ids_exist"]
                )
                row = {
                    "project": project.name,
                    "version": result.environment.get("version"),
                    "discovered": discovered,
                    "invoked": [c["name"] for c in calls],
                    "first_doc": docs[0].chunk_id if docs else None,
                    "status": result.status,
                    "matches_expected_path": correct,
                    "model_calls": result.model_calls,
                    "tool_calls": result.tool_calls,
                    "signature": details.get("signature"),
                    "source": details.get("source"),
                    "line": details.get("line"),
                    "parameters": details.get("parameters"),
                    "runtime_verified": details.get("runtime_verified"),
                    "usage": result.usage,
                    "warnings": result.warnings,
                }
                if live:
                    row.update(model=settings.model, answer=result.answer)
                report["rows"].append(row)
        finally:
            await rt.close()
        content = json.dumps(report, indent=2, ensure_ascii=False)
        if settings.api_key and settings.api_key in content:
            raise SystemExit("Refusing to write secrets.")
        return content, all(item["matches_expected_path"] for item in report["rows"])


if __name__ == "__main__":
    # Windows CI may redirect stdout through a code page that cannot encode the query.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", type=Path, action="append")
    ap.add_argument(
        "--live", action="store_true", help="Paid, up to two completions for one project."
    )
    ap.add_argument("--output", type=Path)
    ap.add_argument("--config-only", action="store_true", help="Print a trusted local config.")
    args = ap.parse_args()
    paths = [p.resolve(strict=True) for p in (args.project or [ROOT])]
    if args.config_only:
        print(json.dumps({"servers": [signature_registration(p) for p in paths]}, indent=2))
    else:
        if args.live and len(paths) != 1:
            ap.error("Only one project allowed for --live")
        report, passed = asyncio.run(run(paths, live=args.live))
        print(report)
        if args.output:
            args.output.write_text(report + "\n", encoding="utf-8")
        if not passed:
            sys.exit(1)
