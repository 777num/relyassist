"""Inject interruptions into real offline turns and check the next turn after restart."""

import asyncio
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from relyassist.config import Settings
from relyassist.models import ChatRequest
from relyassist.runtime import Runtime


async def discard(event, payload):
    pass


async def run_matrix(root: Path) -> dict:
    if root.exists() and any(root.iterdir()):
        raise ValueError("Use an empty scratch directory for fault injection")
    settings = Settings(
        _env_file=None,
        model_provider="extractive",
        embedding_provider="tfidf",
        data_dir=root,
        api_key="",
        embedding_api_key="",
        tracerca_url="",
        enable_mcp=False,
        history_char_budget=16000,
    )
    rows = []
    threads = []
    rt = Runtime(settings)
    await rt.start()
    try:
        for phase in ("status", "citations", "token", "commit"):
            modes = ("sqlite",) if phase == "commit" else ("error", "cancelled")
            for failure in modes:
                first = await rt.chat(
                    ChatRequest(message="checkpoint persistence thread_id", version="0.6.6"),
                    discard,
                )
                if first.status != "answered":
                    raise RuntimeError("Seed turn failed. Check the local corpus.")
                thread = first.thread_id
                before = rt.store.thread(thread, "default")["state"]
                run_id = None
                interrupted = False
                reached = asyncio.Event()

                async def interrupt(event, payload, target=phase, mode=failure, ready=reached):
                    nonlocal run_id, interrupted
                    if event == "meta":
                        run_id = payload["run_id"]
                    if event == target and not interrupted:
                        interrupted = True
                        if mode == "error":
                            raise ConnectionError("injected consumer failure")
                        ready.set()
                        await asyncio.Event().wait()

                if failure == "sqlite":
                    with rt.store.connection() as db:
                        db.execute(
                            "CREATE TRIGGER fail_trace BEFORE INSERT ON runs "
                            "BEGIN SELECT RAISE(ABORT, 'injected trace failure'); END"
                        )
                request = ChatRequest(
                    message="SqliteSaver checkpoint ABORTED_TURN", thread_id=thread, version="0.2.0"
                )
                task = asyncio.create_task(rt.chat(request, interrupt))
                try:
                    if failure == "cancelled":
                        await asyncio.wait_for(reached.wait(), timeout=10)
                        if not rt.cancel("default", thread):
                            raise RuntimeError("Expected an active turn")
                    response = await asyncio.wait_for(task, timeout=10)
                    if response.status != failure or not interrupted:
                        raise RuntimeError(f"Failed to exercise {phase}/{failure}")
                except sqlite3.IntegrityError as exc:
                    if failure != "sqlite" or "injected trace failure" not in str(exc):
                        raise
                finally:
                    if failure == "sqlite":
                        with rt.store.connection() as db:
                            db.execute("DROP TRIGGER fail_trace")
                if not run_id:
                    raise RuntimeError("Missing run ID")
                try:
                    trace = rt.store.run(run_id, "default")
                except KeyError:
                    trace = None
                audit = rt.store.messages(thread, "default")
                if failure == "sqlite":
                    consistent = len(audit) == 2 and trace is None
                else:
                    consistent = (
                        len(audit) == 4
                        and audit[-1]["response"]["run_id"] == run_id
                        and trace is not None
                        and trace["status"] == failure
                    )
                diagnosis = trace["assessment"].get("failure") if trace else None
                rows.append(
                    {
                        "phase": phase,
                        "fault": failure,
                        "diagnosis": diagnosis,
                        "audit_consistent": consistent,
                        "state_preserved": rt.store.thread(thread, "default")["state"] == before,
                    }
                )
                threads.append(thread)
    finally:
        await rt.close()

    reopened = Runtime(settings)
    await reopened.start()
    try:
        for row, thread in zip(rows, threads, strict=True):
            follow = await reopened.chat(
                ChatRequest(message="继续，异步 checkpoint 呢？", thread_id=thread), discard
            )
            trace = reopened.store.run(follow.run_id, "default")
            search = next(e for e in trace["events"] if e["kind"] == "retrieval")
            row["version_after_restart"] = follow.environment.get("version")
            query = search["data"]["query"]
            history = json.dumps(trace["messages"])
            seed = "checkpoint persistence thread_id"
            row["clean_query"] = "ABORTED_TURN" not in query and seed in query
            row["clean_history"] = "ABORTED_TURN" not in history and seed in history
            row["recovered"] = (
                follow.status == "answered"
                and row["version_after_restart"] == "0.6.6"
                and bool(follow.citations)
                and all(c.version_scope == "==0.6.6" for c in follow.citations)
                and all(row[k] for k in ("state_preserved", "clean_query", "clean_history"))
            )
    finally:
        await reopened.close()
    return {
        "scenarios": len(rows),
        "context_recovered": sum(r["recovered"] for r in rows),
        "audit_consistent": sum(r["audit_consistent"] for r in rows),
        "cases": rows,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="relyassist-recovery-") as tmp:
        result = asyncio.run(run_matrix(Path(tmp)))
    print(json.dumps(result, indent=2))
    if any(result[key] != result["scenarios"] for key in ("context_recovered", "audit_consistent")):
        raise SystemExit(1)
