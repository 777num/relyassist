"""Explicitly paid end-to-end check; output contains no provider credentials."""

import argparse
import asyncio
import json

from relyassist.config import ROOT, Settings
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime


async def run():
    settings = Settings()
    if settings.model_provider != "api" or not settings.api_key:
        raise SystemExit("Configure API credentials in your ignored .env first.")
    settings = settings.model_copy(update={"data_dir": settings.data_dir / "live-smoke"})
    fixture = "data/project-fixtures/checkpoint-demo"
    rt = Runtime(settings)
    events, responses = [], []

    async def emit(name, payload):
        events.append({"event": name, "payload": payload})

    try:
        await rt.start()
        first = await rt.chat(
            ChatRequest(
                message="请说明这个项目如何使用 checkpointer 持久化会话，给出适用资料引用。",
                project_id="live-acceptance",
                project_path=str(ROOT / fixture),
            ),
            emit,
        )
        responses.append(first.model_dump())
        second = await rt.chat(
            ChatRequest(
                message="改成异步时需要改哪些地方？",
                thread_id=first.thread_id,
                project_id="live-acceptance",
            ),
            emit,
        )
        responses.append(second.model_dump())
        third = await rt.chat(
            ChatRequest(
                message="现在换到 langgraph 0.2.0，之前的方案需要怎样调整？",
                thread_id=first.thread_id,
                project_id="live-acceptance",
            ),
            emit,
        )
        responses.append(third.model_dump())
        fourth = await rt.chat(
            ChatRequest(
                message="版本改成 9.9.9，能继续照搬吗？",
                thread_id=first.thread_id,
                project_id="live-acceptance",
            ),
            emit,
        )
        responses.append(fourth.model_dump())
        report = {
            "model": settings.model,
            "embedding_provider": settings.embedding_provider,
            "responses": responses,
            "events": events,
            "checks": {
                "all_initial_answers_registered": all(
                    x["status"] == "answered" for x in responses[:3]
                ),
                "lockfile_read": first.environment.get("locked_version") == "0.6.6",
                "followup_keeps_version": second.environment.get("version") == "0.6.6",
                "version_correction": third.environment.get("version") == "0.2.0",
                "unknown_version_clarified": fourth.status == "clarification",
            },
            "semantic_review": "AI-assisted inspection only; independent human review pending",
        }
        destination = ROOT / "docs" / "evidence" / "live-acceptance.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Keep the published fixture path portable, including nested stream events.
        payload = json.dumps(report, ensure_ascii=False, indent=2)
        local_path = json.dumps(str(ROOT / fixture), ensure_ascii=False)
        payload = payload.replace(local_path, json.dumps(fixture))
        destination.write_text(payload, encoding="utf-8")
        print(
            json.dumps(
                {
                    "report": str(destination),
                    "checks": report["checks"],
                    "model_calls": sum(r["model_calls"] for r in responses),
                    "reported_tokens": sum(r["usage"].get("total_tokens", 0) for r in responses),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        if not all(report["checks"].values()):
            raise SystemExit(1)
    finally:
        await rt.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-paid", action="store_true", required=True)
    parser.parse_args()
    asyncio.run(run())
