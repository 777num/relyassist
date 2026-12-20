"""Exercise the output gate with a fixed faulty draft. --live pays for ONE repair only."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.config import ROOT, Settings, signature_registration
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime

QUESTION = (
    "LangGraph 的 StateGraph 应怎样声明每次调用传入的可配置字段 llm？"
    "请只展示一个完整的 Python 建图代码块，含导入、State、Context 的 TypedDict 定义和构造函数。"
    "不要调用模型、不要升级或展示其他版本，简短解释并引用依据。"
)
DRAFT = """示例 [S1]
```python
from typing import TypedDict
from langgraph.graph import StateGraph
class State(TypedDict):
    result: str
class Context(TypedDict):
    llm: str
builder = StateGraph(State, context_schema=Context)
```"""
FILE = ROOT / "docs/evidence/answer-guard.json"


async def run(project, version, live, base):
    config = base / "tools.json"
    config.write_text(json.dumps({"servers": [signature_registration(project)]}), encoding="utf8")
    settings = Settings(
        _env_file=ROOT / ".env" if live else None,
        data_dir=base / "state",
        corpus_dir=ROOT / "data/corpus",
        project_roots=str(project),
        enable_mcp=True,
        mcp_config=config,
        model_provider="api",
        dependency_transport="local",
        embedding_provider="tfidf",
        tracerca_url="",
        max_model_calls=3,
        max_tool_calls=3,
        max_output_tokens=700,
        request_timeout=45,
        deepseek_thinking=False,
    )
    if live and (
        version != "0.2.0"
        or not settings.api_key
        or settings.model != "deepseek-flash"
        or settings.base_url.rstrip("/")
        not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
    ):
        raise SystemExit("Live repair requires the configured DeepSeek Flash endpoint.")
    runtime = Runtime(settings)
    emitted = []
    steps = []
    original = runtime.provider.complete

    async def emit(kind, data):
        if kind == "token":
            emitted.append(data["text"])

    async def simulate(messages, *, tools=None, on_token=None):
        if tools:
            steps.append("scripted_skip_tools")
            msg = {"role": "assistant", "content": "", "tool_calls": []}
        else:
            if steps == ["scripted_skip_tools"]:
                steps.append("injected_draft")
                text = DRAFT
            elif steps == ["scripted_skip_tools", "injected_draft"] and version == "0.2.0":
                if live:
                    steps.append(settings.model)
                    if (
                        str(project).lower()
                        in json.dumps(messages, ensure_ascii=False)
                        .replace(chr(92) * 2, chr(92))
                        .lower()
                    ):
                        raise RuntimeError("Private path in model input")
                    return await original(messages, on_token=on_token)
                steps.append("scripted_repair")
                text = DRAFT.replace("context_schema", "config_schema")
            else:
                raise AssertionError("Unexpected generation call")
            await on_token(text)
            msg = {"role": "assistant", "content": text}
        return {"message": msg, "usage": {}}

    runtime.provider.complete = simulate
    try:
        await runtime.start()
        req = ChatRequest(message=QUESTION, project_path=str(project))
        res = await runtime.chat(req, emit)
        tr = runtime.store.run(res.run_id, req.project_id)
        checks = [e["data"] for e in tr["events"] if e["name"] == "answer_keywords"]
        history = runtime.store.messages(res.thread_id, req.project_id)
        if res.status != "answered" or res.environment.get("version") != version:
            raise RuntimeError(
                f"Unexpected status: {res.status}, steps: {steps}, validation: {checks}"
            )
        expected = ["retry", "release"] if version == "0.2.0" else ["release"]
        if [c["action"] for c in checks] != expected or "StateGraph.__init__" not in checks[-1][
            "checked"
        ]:
            raise RuntimeError("Guard did not check both constructor and target")
        published = "".join(emitted)
        assert res.answer == published == history[-1]["content"]
        if version == "0.2.0":
            assert "config_schema" in published and "context_schema=Context" not in published
        assert res.tool_calls == 2 and len(history) == 2
        return {
            "version": version,
            "steps": steps,
            "checks": checks,
            "model_api_calls": int(live),
            "tool_calls_including_lock": res.tool_calls,
            "signature": [c.excerpt for c in res.citations if c.chunk_id.startswith("mcp:")],
            "emitted_equals_history": True,
            "published": published,
            "usage_tokens": res.usage.get("total_tokens", 0),
        }
    finally:
        await runtime.close()


async def main(args):
    results = []
    for p, v in [(args.new, "0.6.6"), (args.old, "0.2.0")]:
        with TemporaryDirectory() as folder:
            results.append(
                await run(p.resolve(strict=True), v, args.live and v == "0.2.0", Path(folder))
            )
    report = {
        "scope": "Forced first draft; real MCP, SQLite and LangGraph. No generated code executed. This does not measure natural LLM error rates.",
        "input": QUESTION,
        "draft": DRAFT,
        "results": results,
    }
    raw = json.dumps(report, indent=2, ensure_ascii=False)
    if args.write:
        if not args.live:
            raise SystemExit("Refusing to replace live results with scripted responses.")
        FILE.write_text(raw + "\n", encoding="utf8")
    print(raw)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument(
        "--live",
        action="store_true",
        help="One real API request for regenerating the incompatible draft.",
    )
    p.add_argument("--write", action="store_true")
    asyncio.run(main(p.parse_args()))
