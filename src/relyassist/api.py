"""Local-first HTTP API and streaming UI."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from relyassist.config import Settings
from relyassist.models import ChatRequest, MemoryWrite
from relyassist.runtime import BusyError, Runtime

STATIC = Path(__file__).parent / "static"


class ManagedStreamingResponse(StreamingResponse):
    """Close the generator even if ASGI disconnect interrupts an in-flight send."""

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            closer = getattr(self.body_iterator, "aclose", None)
            if closer is not None:
                with anyio.CancelScope(shield=True):
                    await closer()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application):
        runtime = Runtime(settings)
        application.state.runtime = runtime
        try:
            await runtime.start()
            yield
        finally:
            await runtime.close()

    application = FastAPI(title="RelyAssist", version="0.1.0", lifespan=lifespan)

    def runtime(request: Request) -> Runtime:
        return request.app.state.runtime

    @application.exception_handler(KeyError)
    async def missing(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(BusyError)
    async def busy(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @application.get("/health")
    async def health(request: Request):
        return {"status": "ok", "corpus": runtime(request).retriever.stats()}

    @application.get("/api/config")
    async def configuration():
        return {
            "provider": settings.model_provider,
            "model": settings.model,
            "embedding_provider": settings.embedding_provider,
            "demo_mode": settings.model_provider == "extractive",
            "api_configured": bool(settings.api_key),
            "project_roots": [str(p) for p in settings.allowed_roots()],
            "max_tool_calls": settings.max_tool_calls,
            "max_model_calls": settings.max_model_calls,
        }

    @application.get("/api/corpus")
    async def corpus(request: Request):
        index = runtime(request).retriever
        return {"stats": index.stats(), "versions": index.list_versions()}

    @application.get("/api/threads")
    async def threads(request: Request, project_id: str = "default"):
        return {"threads": runtime(request).store.threads(project_id)}

    @application.get("/api/threads/{thread_id}")
    async def thread(thread_id: str, request: Request, project_id: str = "default"):
        store = runtime(request).store
        return {
            "thread": store.thread(thread_id, project_id),
            "messages": store.messages(thread_id, project_id),
        }

    @application.post("/api/chat")
    @application.post("/chat", include_in_schema=False)
    async def chat(body: ChatRequest, request: Request):
        async def discard(event, payload):
            pass

        return await runtime(request).chat(body, discard)

    @application.post("/api/stream")
    @application.post("/stream", include_in_schema=False)
    async def stream(body: ChatRequest, request: Request):
        rt = runtime(request)
        if body.thread_id:
            rt.store.thread(body.thread_id, body.project_id)
            if (body.project_id, body.thread_id) in rt.active:
                raise BusyError("此会话正在生成。")
        queue = asyncio.Queue(maxsize=128)
        abandoned = False

        async def emit(event, payload):
            if not abandoned:
                await queue.put((event, payload))

        async def produce():
            try:
                result = await rt.chat(body, emit)
                if result.status == "cancelled":
                    await emit("result", result.model_dump())
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Runtime hides provider details; only known public exceptions reach here.
                message = (
                    str(exc)[:300] if isinstance(exc, (BusyError, KeyError)) else "请求执行失败。"
                )
                await emit("error", {"message": message})
            finally:
                await emit("done", {})

        async def events():
            nonlocal abandoned
            task = asyncio.create_task(produce())
            try:
                while True:
                    try:
                        event, payload = await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        if task.done():
                            break
                        yield ": keepalive\n\n"
                        continue
                    yield f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    if event == "done":
                        break
            finally:
                abandoned = True
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        return ManagedStreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @application.post("/api/threads/{thread_id}/cancel")
    async def cancel(thread_id: str, request: Request, project_id: str = "default"):
        rt = runtime(request)
        rt.store.thread(thread_id, project_id)
        return {"cancelled": rt.cancel(project_id, thread_id)}

    @application.get("/api/memory/{project_id}")
    async def memories(project_id: str, request: Request):
        return {"memories": runtime(request).store.memories(project_id)}

    @application.put("/api/memory/{project_id}")
    async def remember(project_id: str, body: MemoryWrite, request: Request):
        runtime(request).store.remember(project_id, body.key, body.value)
        return {"saved": True}

    @application.delete("/api/memory/{project_id}/{key}")
    async def forget(project_id: str, key: str, request: Request):
        return {"deleted": runtime(request).store.forget(project_id, key)}

    @application.get("/api/runs/{run_id}")
    async def run(run_id: str, request: Request, project_id: str = "default"):
        return runtime(request).store.run(run_id, project_id)

    @application.get("/api/evaluation")
    async def evaluation():
        report = settings.data_dir / "evaluation" / "report.json"
        if not report.exists():
            raise HTTPException(404, "尚无本地评测报告；运行 relyassist evaluate。")
        return json.loads(report.read_text(encoding="utf-8"))

    @application.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    application.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")
    return application


app = create_app()
