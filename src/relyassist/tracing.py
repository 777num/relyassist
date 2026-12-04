"""TraceRCA-compatible portable trace; exporting never changes task results."""

import re
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

import httpx


def clean(value, secrets: tuple[str, ...] = ()):
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return re.sub(r"\b(?:sk-|ctx7sk)[A-Za-z0-9_-]{12,}", "[REDACTED]", value)
    if isinstance(value, list):
        return [clean(v, secrets) for v in value]
    if isinstance(value, dict):
        return {
            k: "[REDACTED]"
            if re.search(r"api.?key|authorization|password|secret", k, re.I)
            else clean(v, secrets)
            for k, v in value.items()
        }
    return value


class Trace:
    def __init__(self, question: str, *, live: bool, secrets: tuple[str, ...] = ()):
        self.started = perf_counter()
        self.secrets = secrets
        self.value = {
            "id": uuid4().hex,
            "project": "relyassist",
            "question": question,
            "source": "live" if live else "offline",
            "status": "running",
            "final_response": "",
            "error": None,
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "metadata": {},
            "messages": [],
            "events": [],
            "assessment": {},
        }

    def event(self, kind: str, name: str, data: dict):
        self.value["events"].append(
            {
                "id": uuid4().hex,
                "sequence": len(self.value["events"]),
                "kind": kind,
                "name": name,
                "timestamp": datetime.now(UTC).isoformat(),
                "span_id": self.value["id"],
                "parent_span_id": None,
                "data": clean(data, self.secrets),
            }
        )

    def finish(self, answer: str, status: str):
        self.value["status"] = (
            "cancelled"
            if status == "cancelled"
            else ("error" if status == "error" else "completed")
        )
        self.value["final_response"] = answer
        self.value["finished_at"] = datetime.now(UTC).isoformat()
        self.value["metadata"]["duration_ms"] = round((perf_counter() - self.started) * 1000, 1)
        return clean(self.value, self.secrets)


async def export_trace(trace: dict, url: str) -> str | None:
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.post(url.rstrip("/") + "/api/runs", json=trace)
            response.raise_for_status()
    except (httpx.HTTPError, ValueError):
        return "TraceRCA 导出失败；本地轨迹已保存。"
    return None
