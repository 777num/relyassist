"""Small SQLite application store, separate from LangGraph checkpoint tables."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def now() -> str:
    return datetime.now(UTC).isoformat()


def advances_context(status: str) -> bool:
    """A clarification or refusal is an intentional reply. An interruption is audit-only."""
    return status in {"answered", "clarification", "refused"}


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS threads (
                  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL,
                  state TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS threads_project ON threads(project_id, updated_at);
                CREATE TABLE IF NOT EXISTS messages (
                  id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(id),
                  role TEXT NOT NULL, content TEXT NOT NULL, response TEXT, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread_id, id);
                CREATE TABLE IF NOT EXISTS memories (
                  project_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                  revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
                  PRIMARY KEY(project_id,key)
                );
                CREATE TABLE IF NOT EXISTS runs (
                  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, thread_id TEXT NOT NULL,
                  trace TEXT NOT NULL, created_at TEXT NOT NULL
                );
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        finally:
            db.close()

    def thread(self, thread_id: str, project_id: str) -> dict:
        with self.connection() as db:
            row = db.execute(
                "SELECT * FROM threads WHERE id=? AND project_id=?", (thread_id, project_id)
            ).fetchone()
        if not row:
            raise KeyError("Conversation does not exist in this project")
        value = dict(row)
        value["state"] = json.loads(value["state"])
        return value

    def create_thread(self, project_id: str, title: str) -> dict:
        thread_id, timestamp = uuid4().hex, now()
        with self.connection() as db:
            db.execute(
                "INSERT INTO threads VALUES (?,?,?,?,?,?)",
                (thread_id, project_id, title[:100], "{}", timestamp, timestamp),
            )
        return self.thread(thread_id, project_id)

    def threads(self, project_id: str) -> list[dict]:
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,title,created_at,updated_at FROM threads WHERE project_id=? "
                    "ORDER BY updated_at DESC LIMIT 100",
                    (project_id,),
                )
            ]

    def messages(self, thread_id: str, project_id: str) -> list[dict]:
        self.thread(thread_id, project_id)
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM messages WHERE thread_id=? ORDER BY id", (thread_id,)
            ).fetchall()
        return [
            dict(r) | {"response": json.loads(r["response"]) if r["response"] else None}
            for r in rows
        ]

    def finish_turn(
        self,
        thread_id: str,
        project_id: str,
        question: str,
        response: dict,
        state: dict,
        trace: dict,
    ) -> None:
        """Atomically persist the audit pair, portable trace and optional context update."""
        if trace["id"] != response["run_id"]:
            raise ValueError("Trace and response belong to different runs")
        timestamp = now()
        with self.connection() as db:
            changed = db.execute(
                "UPDATE threads SET state=CASE WHEN ? THEN ? ELSE state END, updated_at=? "
                "WHERE id=? AND project_id=?",
                (
                    advances_context(response["status"]),
                    json.dumps(state, ensure_ascii=False),
                    timestamp,
                    thread_id,
                    project_id,
                ),
            )
            if not changed.rowcount:
                raise KeyError("Conversation does not exist in this project")
            db.executemany(
                "INSERT INTO messages(thread_id,role,content,response,created_at) VALUES(?,?,?,?,?)",
                [
                    (thread_id, "user", question, None, timestamp),
                    (
                        thread_id,
                        "assistant",
                        response["answer"],
                        json.dumps(response, ensure_ascii=False),
                        timestamp,
                    ),
                ],
            )
            db.execute(
                "INSERT INTO runs(id,project_id,thread_id,trace,created_at) VALUES (?,?,?,?,?)",
                (
                    trace["id"],
                    project_id,
                    thread_id,
                    json.dumps(trace, ensure_ascii=False),
                    timestamp,
                ),
            )

    def memories(self, project_id: str) -> list[dict]:
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT key,value,revision,updated_at FROM memories WHERE project_id=? ORDER BY key",
                    (project_id,),
                )
            ]

    def remember(self, project_id: str, key: str, value: str) -> None:
        with self.connection() as db:
            db.execute(
                """INSERT INTO memories VALUES(?,?,?,1,?)
                ON CONFLICT(project_id,key) DO UPDATE SET value=excluded.value,
                revision=memories.revision+1,updated_at=excluded.updated_at""",
                (project_id, key, value, now()),
            )

    def forget(self, project_id: str, key: str) -> bool:
        with self.connection() as db:
            return (
                db.execute(
                    "DELETE FROM memories WHERE project_id=? AND key=?", (project_id, key)
                ).rowcount
                > 0
            )

    def run(self, run_id: str, project_id: str) -> dict:
        with self.connection() as db:
            row = db.execute(
                "SELECT trace FROM runs WHERE id=? AND project_id=?", (run_id, project_id)
            ).fetchone()
        if not row:
            raise KeyError("Run not found")
        return json.loads(row[0])
