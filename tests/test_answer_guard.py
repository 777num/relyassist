"""Exercise generated-code checks through the real graph and local stdio server.

Only model decisions are scripted. The test project is inert source for the AST
reader; neither its module nor the model's proposed code may be executed.
"""

import json
from types import SimpleNamespace

import pytest

from relyassist.config import Settings, signature_registration
from relyassist.mcp_registry import MCPRegistry
from relyassist.models import ChatRequest, Chunk
from relyassist.runtime import Runtime

ROUTE = "mcp__local__inspect_api_signature"
IMPORT = "from langgraph.graph import StateGraph"
WRONG = "StateGraph(State, context_schema=Context)"
RIGHT = "StateGraph(State, config_schema=Context)"
DRAFT = f"Unreleased-first\n```python\n{IMPORT}\ngraph = {WRONG}\n```\n[S1]"
REJECTED = DRAFT.replace("Unreleased-first", "Unreleased-second")
REPAIRED = f"Corrected example [S1]\n```python\n{IMPORT}\ngraph = {RIGHT}\n```"


@pytest.fixture
async def run(tmp_path, monkeypatch):
    project = tmp_path / "project"
    site = project / ".venv/Lib/site-packages"
    metadata = site / "langgraph-0.2.0.dist-info/METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text("Name: langgraph\nVersion: 0.2.0\n\n", encoding="utf-8")
    source = site / "langgraph/graph/state.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        "raise RuntimeError('fixture source must not be imported')\n"
        "class StateGraph:\n"
        "    def __init__(self, state_schema, config_schema=None): pass\n",
        encoding="utf-8",
    )
    (project / "uv.lock").write_text(
        '[[package]]\nname="langgraph"\nversion="0.2.0"\n', encoding="utf-8"
    )
    config = tmp_path / "tools.json"
    config.write_text(json.dumps({"servers": [signature_registration(project)]}), encoding="utf-8")
    # The document deliberately contains neither keyword. A repair prompt must
    # acquire the correct parameter via the project tool, not the test corpus.
    doc = Chunk(
        id="fixture",
        title="StateGraph",
        text="Use StateGraph to construct a graph in LangGraph.",
        source_url="https://example.invalid/state",
        repo="test/fixture",
        commit="0" * 40,
        path="docs/state.md",
        package="langgraph",
        version_scope="==0.2.0",
        snapshot_id="test",
    )
    (tmp_path / "chunks.jsonl").write_text(doc.model_dump_json(), encoding="utf-8")
    runtime = Runtime(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "state",
            corpus_dir=tmp_path,
            project_roots=str(project),
            dependency_transport="local",
            enable_mcp=True,
            mcp_config=config,
            model_provider="api",
            model="offline-script-only",
            api_key="",
            embedding_provider="tfidf",
            embedding_api_key="",
            tracerca_url="",
            max_model_calls=4,
            max_tool_calls=5,
        )
    )

    script = SimpleNamespace(
        responses=[DRAFT, REPAIRED],
        plans=[],
        first_calls=[],
        generations=[],
        calls=[],
        events=[],
        live_emissions=[],
    )

    async def emit(kind, data):
        script.events.append((kind, data))

    async def complete(messages, *, tools=None, on_token=None):
        if tools:
            script.plans.append([t["function"]["name"] for t in tools])
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": script.first_calls if len(script.plans) == 1 else [],
            }
        else:
            script.generations.append(json.dumps(messages, ensure_ascii=False))
            text = script.responses[len(script.generations) - 1]
            message = {"role": "assistant", "content": text}
            if on_token:
                split = len(text) // 2
                for part in (text[:split], text[split:]):
                    count = sum(e == "token" for e, _ in script.events)
                    await on_token(part)
                    script.live_emissions.append(
                        sum(e == "token" for e, _ in script.events) > count
                    )
        n = len(script.plans) + len(script.generations)
        return {"message": message, "usage": {"prompt_tokens": 10 * n, "completion_tokens": n}}

    real_call = MCPRegistry.call

    async def observe(registry, name, arguments):
        result = await real_call(registry, name, arguments)
        script.calls.append((name, arguments["symbol"], (result.data or {}).get("signature")))
        return result

    async def ask():
        request = ChatRequest(
            message="LangGraph StateGraph: show a Python graph construction example.",
            project_path=str(project),
        )
        response = await runtime.chat(request, emit)
        script.tokens = "".join(d["text"] for event, d in script.events if event == "token")
        script.history = runtime.store.messages(response.thread_id, response.project_id)
        script.trace = runtime.store.run(response.run_id, response.project_id)
        script.verdicts = [
            e["data"] for e in script.trace["events"] if e["name"] == "answer_keywords"
        ]
        return response

    monkeypatch.setattr(runtime.provider, "complete", complete)
    monkeypatch.setattr(MCPRegistry, "call", observe)
    await runtime.start()
    try:
        yield runtime, script, ask
    finally:
        await runtime.close()


def assert_never_published(script, response):
    public = json.dumps(
        [script.events, script.history, script.trace, response.model_dump()], ensure_ascii=False
    )
    for fragment in (WRONG, "Unreleased-first", "Unreleased-second"):
        assert fragment not in public
    assert len(script.history) == 2
    assert script.history[-1]["content"] == response.answer


async def test_guard_retries_with_real_signature_and_publishes_only_repaired_text(run):
    _, script, ask = run
    result = await ask()
    assert result.status == "answered"
    assert len(script.plans) == 1 and ROUTE in script.plans[0]
    assert len(script.generations) == 2
    assert len(script.calls) == 1
    name, symbol, signature = script.calls[0]
    assert (name, symbol) == (ROUTE, "StateGraph.__init__")
    assert "config_schema" in signature
    assert signature in script.generations[1] and "context_schema" in script.generations[1]
    assert [v["action"] for v in script.verdicts] == ["retry", "release"]
    assert script.tokens == result.answer == REPAIRED
    assert_never_published(script, result)
    assert (result.tool_calls, result.model_calls) == (2, 3)
    assert result.usage["prompt_tokens"] == 60
    assert result.usage["completion_tokens"] == 6


@pytest.mark.parametrize(("budget", "generations"), [(4, 2), (2, 1)])
async def test_guard_blocks_failed_repair_or_exhausted_model_budget(run, budget, generations):
    runtime, script, ask = run
    runtime.settings.max_model_calls = budget
    script.responses = [DRAFT, REJECTED]
    result = await ask()
    assert result.status == "error"
    assert len(script.generations) == generations
    assert result.model_calls == 1 + generations
    assert script.verdicts[-1]["action"] == "block"
    assert len(script.calls) == 1 and result.tool_calls == 2
    assert script.trace["metadata"]["context_advanced"] is False
    assert_never_published(script, result)


async def test_guard_rejects_a_repair_that_drops_the_call(run):
    _, script, ask = run
    script.responses = [DRAFT, "No more code, see [S1]."]
    result = await ask()
    assert result.status == "error"
    assert script.verdicts[-1]["missing_after_retry"] == ["StateGraph.__init__"]
    assert result.model_calls == 3 and result.tool_calls == 2
    assert script.responses[1] not in script.tokens
    assert_never_published(script, result)


async def test_guard_never_bypasses_tool_budget_after_the_manifest_read(run):
    runtime, script, ask = run
    runtime.settings.max_tool_calls = 1
    result = await ask()
    assert result.status == "error"
    assert not script.calls and not script.plans
    assert (result.tool_calls, result.model_calls) == (1, 1)
    assert script.verdicts[-1]["unknown"] == ["StateGraph.__init__"]
    assert_never_published(script, result)


async def test_without_signature_registration_retains_incremental_delivery(run):
    runtime, script, ask = run
    runtime.settings.mcp_config = None
    script.responses = [REPAIRED]
    result = await ask()
    assert result.status == "answered"
    assert not script.calls and ROUTE not in script.plans[0]
    assert script.live_emissions == [True, True]
    assert script.tokens == REPAIRED
    assert (result.tool_calls, result.model_calls) == (1, 2)


async def test_planning_signature_used_even_at_tool_limit(run):
    runtime, script, ask = run
    runtime.settings.max_tool_calls = 2
    script.first_calls = [
        {
            "id": "sig1",
            "type": "function",
            "function": {"name": ROUTE, "arguments": json.dumps({"symbol": "StateGraph"})},
        }
    ]
    response = await ask()
    assert response.status == "answered"
    assert response.answer == REPAIRED
    assert len(script.calls) == 1 and response.tool_calls == 2
    assert [r["action"] for r in script.verdicts] == ["retry", "release"]
    assert_never_published(script, response)


async def test_conflicting_installation_never_authorizes_repair(run, tmp_path):
    _, script, ask = run
    site = tmp_path / "project/.venv/Lib/site-packages"
    dist = site / "langgraph-0.2.0.dist-info"
    changed = dist.rename(site / "langgraph-0.6.6.dist-info")
    (changed / "METADATA").write_text("Name: langgraph\nVersion: 0.6.6\n\n", encoding="utf8")
    response = await ask()
    assert response.status == "error" and len(script.generations) == 1
    assert script.verdicts[-1]["unknown"] == ["StateGraph.__init__"]
    assert_never_published(script, response)
