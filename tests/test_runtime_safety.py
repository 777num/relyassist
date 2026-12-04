"""Offline integration checks for state precedence and failure accounting.

The corpus and provider below are explicitly authored fixtures. LangGraph and
SQLite are real; no model API or reference answers are used by retrieval.
"""

import asyncio
import json

import httpx
import pytest

from relyassist.config import Settings
from relyassist.models import ChatRequest, ChatResponse, Chunk, SearchHit
from relyassist.providers import ChatProvider, ProviderError
from relyassist.runtime import BusyError, Runtime


def settings(tmp_path, **overrides):
    corpus = tmp_path / "corpus"
    corpus.mkdir(exist_ok=True)
    return Settings(data_dir=tmp_path / "state", corpus_dir=corpus, _env_file=None, **overrides)


class FixtureRetriever:
    def __init__(self):
        self.searches = []
        self.chunks = []

    def stats(self):
        return {"fingerprint": "authored-runtime-fixture"}

    async def search(self, query, package=None, version=None, **kwargs):
        self.searches.append((query, package, version))
        chunk = Chunk(
            id=f"fixture-{package}-{version}",
            title="Checkpoint persistence fixture",
            text="Persist thread state with a checkpointer. Each conversation uses a thread_id.",
            source_url="https://example.invalid/documentation-fixture",
            repo="fixture/documentation",
            commit="0" * 40,
            path="docs/persistence.md",
            package=package or "langgraph",
            version_scope=f"=={version}" if version else "",
            snapshot_id="authored-test-fixture",
        )
        return [SearchHit(chunk=chunk, score=1, rank=1)]

    def list_versions(self, package=None):
        return [
            {"package": "langgraph", "version_scope": "==0.6.6", "snapshot_id": "fixture"},
            {"package": "langchain", "version_scope": "==1.0.0", "snapshot_id": "fixture"},
        ]


async def discard(event, payload):
    pass


@pytest.fixture
async def runtime(tmp_path):
    rt = Runtime(settings(tmp_path))
    await rt.start()
    rt.retriever = FixtureRetriever()
    try:
        yield rt
    finally:
        await rt.close()


async def test_explicit_version_wins_over_saved_configuration(runtime):
    runtime.store.remember("alpha", "version", "0.6.6")
    response = await runtime.chat(
        ChatRequest(message="checkpoint", project_id="alpha", package="langgraph", version="1.0.0"),
        discard,
    )
    assert response.environment["version"] == "1.0.0"
    assert runtime.retriever.searches[-1][2] == "1.0.0"


async def test_version_inference_does_not_assign_another_packages_version(runtime):
    response = await runtime.chat(
        ChatRequest(
            message="langgraph==0.6.6 项目如何与 langchain==1.0.0 配合使用 checkpoint？",
            package="langgraph",
        ),
        discard,
    )
    assert response.environment["package"] == "langgraph"
    assert response.environment["version"] == "0.6.6"


async def test_package_change_does_not_inherit_another_packages_version(runtime):
    first = await runtime.chat(
        ChatRequest(message="checkpoint", package="langgraph", version="0.6.6"), discard
    )
    changed = await runtime.chat(
        ChatRequest(message="LangChain Runnable", thread_id=first.thread_id, package="langchain"),
        discard,
    )
    assert changed.environment["package"] == "langchain"
    assert changed.environment.get("version") is None


async def test_saved_version_update_and_delete_do_not_resurrect_old_preference(runtime):
    runtime.store.remember("alpha", "version", "0.6.6")
    first = await runtime.chat(ChatRequest(message="checkpoint", project_id="alpha"), discard)
    assert first.environment["version"] == "0.6.6"
    runtime.store.remember("alpha", "version", "1.0.0")
    changed = await runtime.chat(
        ChatRequest(message="继续 checkpoint", thread_id=first.thread_id, project_id="alpha"),
        discard,
    )
    assert changed.environment["version"] == "1.0.0"
    runtime.store.forget("alpha", "version")
    forgotten = await runtime.chat(
        ChatRequest(message="继续 checkpoint", thread_id=first.thread_id, project_id="alpha"),
        discard,
    )
    assert forgotten.environment.get("version") is None


async def test_concurrent_projects_and_thread_ownership_are_isolated(runtime):
    responses = await asyncio.gather(
        runtime.chat(
            ChatRequest(message="checkpoint", project_id="alpha", version="0.6.6"), discard
        ),
        runtime.chat(
            ChatRequest(message="checkpoint", project_id="beta", version="1.0.0"), discard
        ),
    )
    assert [response.environment["version"] for response in responses] == ["0.6.6", "1.0.0"]
    assert responses[0].thread_id != responses[1].thread_id
    with pytest.raises(KeyError):
        await runtime.chat(
            ChatRequest(message="checkpoint", project_id="beta", thread_id=responses[0].thread_id),
            discard,
        )


async def test_meta_callback_failure_does_not_leave_a_permanently_busy_thread(runtime):
    thread = runtime.store.create_thread("alpha", "checkpoint")

    async def broken_emit(event, payload):
        if event == "meta":
            raise RuntimeError("client disconnected before generation")

    try:
        await runtime.chat(
            ChatRequest(message="checkpoint", project_id="alpha", thread_id=thread["id"]),
            broken_emit,
        )
    except RuntimeError:
        pass
    assert ("alpha", thread["id"]) not in runtime.active


async def test_early_cancellation_releases_active_thread(runtime):
    thread = runtime.store.create_thread("alpha", "checkpoint")
    entered = asyncio.Event()

    async def block_meta(event, payload):
        if event == "meta":
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(
        runtime.chat(
            ChatRequest(message="checkpoint", project_id="alpha", thread_id=thread["id"]),
            block_meta,
        )
    )
    await asyncio.wait_for(entered.wait(), 2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    # Avoid close() trying to cancel/gather the currently executing test if this fails.
    active = dict(runtime.active)
    runtime.active.clear()
    assert ("alpha", thread["id"]) not in active


async def test_thread_is_busy_during_generation_then_reusable_after_cancel(runtime):
    thread = runtime.store.create_thread("alpha", "checkpoint")
    entered = asyncio.Event()

    async def block_status(event, payload):
        if event == "status":
            entered.set()
            await asyncio.Event().wait()

    request = ChatRequest(message="checkpoint", project_id="alpha", thread_id=thread["id"])
    task = asyncio.create_task(runtime.chat(request, block_status))
    await asyncio.wait_for(entered.wait(), 2)
    with pytest.raises(BusyError):
        await runtime.chat(request, discard)
    assert runtime.cancel("alpha", thread["id"])
    cancelled = await asyncio.wait_for(task, 2)
    assert cancelled.status == "cancelled"
    assert not runtime.active
    recovered = await runtime.chat(request, discard)
    assert recovered.status == "answered"


class PlanningThenBrokenProvider:
    async def complete(self, messages, *, tools=None, on_token=None):
        if tools:
            return {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "fixture-call-1",
                            "type": "function",
                            "function": {"name": "list_document_versions", "arguments": "{}"},
                        }
                    ],
                },
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }
        raise ProviderError("MODEL_STREAM_INTERRUPTED: authored failure")

    async def close(self):
        pass


async def test_failure_preserves_completed_usage_and_tool_evidence(tmp_path):
    rt = Runtime(settings(tmp_path, model_provider="api", max_model_calls=2))
    await rt.start()
    rt.retriever = FixtureRetriever()
    await rt.provider.close()
    rt.provider = PlanningThenBrokenProvider()
    try:
        response = await rt.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
        assert response.status == "error"
        assert response.model_calls >= 1
        assert response.tool_calls == 1
        assert response.usage.get("prompt_tokens") == 10
        assert response.citations
    finally:
        await rt.close()


async def test_sqlite_state_and_checkpoint_survive_runtime_restart(tmp_path):
    configured = settings(tmp_path)
    first_runtime = Runtime(configured)
    await first_runtime.start()
    first_runtime.retriever = FixtureRetriever()
    first_runtime.store.remember("alpha", "answer_language", "中文")
    first = await first_runtime.chat(
        ChatRequest(message="checkpoint", project_id="alpha", version="0.6.6"), discard
    )
    await first_runtime.close()
    reopened = Runtime(configured)
    await reopened.start()
    reopened.retriever = FixtureRetriever()
    try:
        checkpoint = await reopened.checkpointer.aget_tuple(
            {"configurable": {"thread_id": f"alpha:{first.thread_id}"}}
        )
        assert checkpoint is not None
        assert checkpoint.checkpoint["channel_values"]["environment"]["version"] == "0.6.6"
        followup = await reopened.chat(
            ChatRequest(
                message="改成异步 checkpoint", project_id="alpha", thread_id=first.thread_id
            ),
            discard,
        )
        assert followup.environment["version"] == "0.6.6"
        assert len(reopened.store.messages(first.thread_id, "alpha")) == 4
        assert reopened.store.memories("beta") == []
        assert reopened.store.memories("alpha")[0]["value"] == "中文"
    finally:
        await reopened.close()


async def test_provider_http_failure_is_typed_and_does_not_echo_remote_body(tmp_path):
    provider = ChatProvider(settings(tmp_path, api_key="test-provider-secret"))
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                401, json={"error": "test-provider-secret: remote detail"}
            )
        )
    )
    try:
        with pytest.raises(ProviderError) as captured:
            await provider.complete([{"role": "user", "content": "checkpoint"}])
        assert "MODEL_HTTP_401" in str(captured.value)
        assert "test-provider-secret" not in str(captured.value)
        assert "remote detail" not in str(captured.value)
    finally:
        await provider.close()


async def test_provider_partial_stream_without_done_is_not_success(tmp_path):
    provider = ChatProvider(settings(tmp_path, api_key="test-provider-secret"))
    await provider.client.aclose()
    data = {"choices": [{"delta": {"content": "partial answer"}, "finish_reason": None}]}
    provider.client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="data: " + json.dumps(data) + "\n\n")
        )
    )
    tokens = []

    async def on_token(token):
        tokens.append(token)

    try:
        with pytest.raises(ProviderError, match="MODEL_STREAM_INTERRUPTED"):
            await provider.complete([{"role": "user", "content": "checkpoint"}], on_token=on_token)
        assert tokens == ["partial answer"]
    finally:
        await provider.close()


class RepeatingToolsProvider:
    def __init__(self, answer="Valid evidence [S1]"):
        self.calls = 0
        self.answer = answer

    async def complete(self, messages, *, tools=None, on_token=None):
        self.calls += 1
        if tools:
            return {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"fixture-{self.calls}-{n}",
                            "type": "function",
                            "function": {"name": "list_document_versions", "arguments": "{}"},
                        }
                        for n in range(5)
                    ],
                },
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }
        if on_token:
            await on_token(self.answer)
        return {
            "message": {"role": "assistant", "content": self.answer},
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        }

    async def close(self):
        pass


async def test_model_cannot_exceed_tool_call_budget_with_parallel_requests(tmp_path):
    rt = Runtime(settings(tmp_path, model_provider="api", max_tool_calls=2, max_model_calls=4))
    await rt.start()
    rt.retriever = FixtureRetriever()
    await rt.provider.close()
    rt.provider = RepeatingToolsProvider()
    try:
        response = await rt.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
        assert response.status == "answered"
        assert response.tool_calls == 2
        assert response.model_calls <= 4
        trace = rt.store.run(response.run_id, "default")
        assert len([event for event in trace["events"] if event["kind"] == "tool_result"]) == 2
    finally:
        await rt.close()


async def test_unregistered_citations_are_visible_as_failed_existence_check(tmp_path):
    rt = Runtime(settings(tmp_path, model_provider="api", max_model_calls=1))
    await rt.start()
    rt.retriever = FixtureRetriever()
    await rt.provider.close()
    rt.provider = RepeatingToolsProvider("Unsupported citation [S99]")
    try:
        response = await rt.chat(ChatRequest(message="checkpoint", version="0.6.6"), discard)
        assert any("未注册引用" in warning for warning in response.warnings)
        trace = rt.store.run(response.run_id, "default")
        assert trace["assessment"]["citation_ids_exist"] is False
    finally:
        await rt.close()


async def test_stream_disconnect_does_not_hang_with_full_event_queue(tmp_path):
    from relyassist.api import create_app

    app = create_app(settings(tmp_path))
    disconnected = asyncio.Event()
    producer_stopped = asyncio.Event()

    class SaturatingRuntime:
        async def chat(self, request, emit):
            try:
                for _ in range(1000):
                    await emit("token", {"text": "fixture"})
            except asyncio.CancelledError:
                # Same contract as Runtime: save a cancelled result instead of
                # propagating cancellation after generation has begun.
                pass
            finally:
                producer_stopped.set()
            return ChatResponse(
                thread_id="fixture-thread",
                project_id="default",
                run_id="fixture-run",
                answer="cancelled",
                status="cancelled",
            )

    app.state.runtime = SaturatingRuntime()
    body = json.dumps({"message": "checkpoint"}).encode()
    initial_request = True

    async def receive():
        nonlocal initial_request
        if initial_request:
            initial_request = False
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            disconnected.set()
            # Let Starlette's disconnect listener cancel the response task.
            await asyncio.sleep(0)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/stream",
        "raw_path": b"/api/stream",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 10001),
        "server": ("127.0.0.1", 8000),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=3)
    assert producer_stopped.is_set()
