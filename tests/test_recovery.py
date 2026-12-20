"""Conversation recovery across graph, checkpoint and application-store failures."""

import asyncio
import json
import sqlite3

import pytest
from langgraph.graph.state import CompiledStateGraph

from relyassist.config import Settings
from relyassist.models import ChatRequest
from relyassist.providers import ProviderError
from relyassist.runtime import Runtime


async def discard(event, payload):
    pass


@pytest.fixture
async def runtime(tmp_path):
    rt = Runtime(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            model_provider="extractive",
            embedding_provider="tfidf",
            api_key="",
            embedding_api_key="",
            tracerca_url="",
        )
    )
    await rt.start()
    try:
        yield rt
    finally:
        await rt.close()


@pytest.mark.parametrize(
    ("status", "code"), [("error", "ConnectionError"), ("cancelled", "CANCELLED")]
)
async def test_interrupted_turn_stays_in_audit_but_not_followup(runtime, status, code):
    seed = await runtime.chat(
        ChatRequest(message="checkpoint persistence", version="0.6.6"), discard
    )
    thread = seed.thread_id
    reached = asyncio.Event()

    async def disconnect(event, payload):
        if event == "token":
            if status == "error":
                raise ConnectionError("injected disconnect")
            reached.set()
            await asyncio.Event().wait()

    request = ChatRequest(message="checkpoint BAD_TURN", version="0.2.0", thread_id=thread)
    task = asyncio.create_task(runtime.chat(request, disconnect))
    if status == "cancelled":
        await asyncio.wait_for(reached.wait(), timeout=10)
        assert runtime.cancel("default", thread)
    failed = await asyncio.wait_for(task, timeout=10)
    assert failed.status == status
    assert failed.citations and all(c.version_scope == "==0.2.0" for c in failed.citations)
    failure = runtime.store.run(failed.run_id, "default")
    assert failure["assessment"]["failure"] == {"node": "finalize", "code": code}
    assert failure["metadata"]["context_advanced"] is False
    assert failure["metadata"]["checkpoint_recovery"] == "current_turn"
    assert failure["metadata"]["context_parent_run_id"] == seed.run_id

    follow = await runtime.chat(ChatRequest(message="继续 checkpoint", thread_id=thread), discard)
    assert follow.status == "answered"
    assert follow.environment["version"] == "0.6.6"
    trace = runtime.store.run(follow.run_id, "default")
    assert trace["metadata"]["context_parent_run_id"] == seed.run_id
    assert trace["metadata"]["interrupted_turns_skipped"] == 1
    assert trace["metadata"]["history_omitted_messages"] == 2
    assert trace["metadata"]["context_advanced"] is True
    assert [n["name"] for n in trace["metadata"]["nodes"]] == ["prepare", "reason", "finalize"]
    assert all(n["duration_ms"] >= 0 for n in trace["metadata"]["nodes"])
    assert "failure" not in trace["assessment"]
    assert "BAD_TURN" not in json.dumps(trace)
    assert "checkpoint persistence" in trace["messages"][0]["content"]
    audit = runtime.store.messages(thread, "default")
    assert len(audit) == 6 and audit[3]["response"]["run_id"] == failed.run_id


@pytest.mark.parametrize("broken_reader", [False, True])
async def test_old_or_unreadable_checkpoint_cannot_supply_evidence(
    runtime, monkeypatch, broken_reader
):
    seed = await runtime.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
    assert seed.citations

    async def fail_early(*args, **kwargs):
        raise RuntimeError("injected failure before first checkpoint")

    monkeypatch.setattr(CompiledStateGraph, "ainvoke", fail_early)
    if broken_reader:
        monkeypatch.setattr(CompiledStateGraph, "aget_state", fail_early)
    failed = await runtime.chat(
        ChatRequest(message="checkpoint", version="0.2.0", thread_id=seed.thread_id), discard
    )
    assert failed.status == "error"
    assert not failed.citations
    assert failed.environment["version"] == "0.2.0"
    trace = runtime.store.run(failed.run_id, "default")
    assert trace["metadata"]["checkpoint_recovery"] == (
        "unavailable" if broken_reader else "no_matching_turn"
    )
    assert trace["assessment"]["failure"] == {"node": None, "code": "RuntimeError"}
    assert runtime.store.thread(seed.thread_id, "default")["state"]["last_run_id"] == seed.run_id


async def test_duplicate_trace_cannot_overwrite_an_existing_run_or_commit_half_a_turn(runtime):
    seed = await runtime.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
    store = runtime.store
    before = store.thread(seed.thread_id, "default")
    trace = store.run(seed.run_id, "default")
    with pytest.raises(sqlite3.IntegrityError):
        store.finish_turn(
            seed.thread_id,
            "default",
            "different turn",
            seed.model_dump(),
            {"environment": {}},
            {"id": seed.run_id, "question": "overwritten"},
        )
    assert store.thread(seed.thread_id, "default") == before
    assert len(store.messages(seed.thread_id, "default")) == 2
    assert store.run(seed.run_id, "default") == trace


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (None, "MODEL_STREAM_INTERRUPTED"),
        ("invalid [S999]", "UNKNOWN_CITATION"),
        ("no citations", "MISSING_CITATION"),
    ],
)
async def test_model_failures_have_diagnostic_codes_and_no_context(
    runtime, monkeypatch, output, expected
):
    async def complete(*args, **kwargs):
        if output is None:
            raise ProviderError("MODEL_STREAM_INTERRUPTED: injected failure")
        return {"message": {"content": output}, "usage": {}}

    monkeypatch.setattr(runtime.provider, "complete", complete)
    runtime.settings.model_provider = "api"
    runtime.settings.max_model_calls = 1
    response = await runtime.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
    assert response.status == "error"
    trace = runtime.store.run(response.run_id, "default")
    assert trace["assessment"]["failure"] == {"node": "finalize", "code": expected}
    assert runtime.store.thread(response.thread_id, "default")["state"] == {}
