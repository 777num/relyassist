"""TraceRCA-compatible portable trace; exporting never changes task results."""

import asyncio
import re
from datetime import UTC, datetime
from functools import wraps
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

    def node(self, function):
        """Measure each node invocation, including failed and cancelled attempts."""

        @wraps(function)
        async def measured(state):
            sample = {"name": function.__name__, "status": "completed"}
            self.value["metadata"].setdefault("nodes", []).append(sample)
            started = perf_counter()
            try:
                result = await function(state)
                if result.get("status") == "error":
                    sample["status"] = "error"
                return result
            except asyncio.CancelledError:
                sample["status"] = "cancelled"
                raise
            except Exception as exc:
                sample.update(status="error", error_type=type(exc).__name__)
                raise
            finally:
                sample["duration_ms"] = round((perf_counter() - started) * 1000, 2)

        return measured

    def finish(self, answer: str, status: str):
        self.value["status"] = (
            "cancelled"
            if status == "cancelled"
            else ("error" if status == "error" else "completed")
        )
        self.value["final_response"] = answer
        self.value["finished_at"] = datetime.now(UTC).isoformat()
        self.value["metadata"]["duration_ms"] = round((perf_counter() - self.started) * 1000, 1)
        if status in {"error", "cancelled"}:
            nodes = self.value["metadata"].get("nodes", [])
            node = nodes[-1] if nodes and nodes[-1]["status"] != "completed" else {}
            errors = [e for e in self.value["events"] if e["kind"] == "error"]
            assessment = self.value["assessment"]
            if status == "cancelled":
                code = "CANCELLED"
            elif errors:
                code = errors[-1]["name"]
                if code in {"ProviderError", "RuntimeError"}:
                    typed = re.match(
                        r"(MODEL_[A-Z0-9_]+|API_KEY_MISSING):", self.value["error"] or ""
                    )
                    if typed:
                        code = typed[1]
            elif assessment.get("citation_ids_exist") is False:
                code = "UNKNOWN_CITATION" if assessment["has_citations"] else "MISSING_CITATION"
            else:
                code = "EXECUTION_ERROR"
            assessment["failure"] = {"node": node.get("name"), "code": code}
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
