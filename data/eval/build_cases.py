"""Materialize the source-grounded, AI-assisted draft acceptance set.

These references have source anchors but still require human semantic review.
Community prompts are paraphrases; source posts are linked, not redistributed.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NEW = "langgraph-0.6.6"
OLD = "langgraph-0.2.0"
P = "docs/docs/concepts/persistence.md"
M = "docs/docs/concepts/memory.md"
L = "docs/docs/concepts/low_level.md"
SQLITE = "libs/checkpoint-sqlite/README.md"
PG = "libs/checkpoint-postgres/README.md"
CP = "libs/checkpoint/README.md"
cases = []


def add(
    id,
    category,
    query,
    paths,
    reference,
    *,
    snapshot=NEW,
    version="0.6.6",
    package="langgraph",
    status="answered",
    source_type="researcher_authored",
    source_url=None,
    turns=None,
):
    cases.append(
        {
            "id": id,
            "category": category,
            "query": query,
            "package": package,
            "version": version,
            "expected_status": status,
            "snapshot_id": snapshot,
            "gold_paths": paths,
            "reference": reference,
            "source_type": source_type,
            "source_url": source_url
            or (
                "https://github.com/langchain-ai/langgraph/blob/"
                + (
                    "a692e24a58cd120c27ae3f741f1c2c32efa4d4d2"
                    if snapshot == NEW
                    else "172b4af6ed088c74f9a53346e9b8017270cc85c0"
                )
                + "/"
                + paths[0]
                if paths
                else None
            ),
            "authoring": "ai_assisted_source_grounded",
            "review_status": "needs_human_review",
            **({"turns": turns} if turns else {}),
        }
    )


add(
    "F01",
    "fact",
    "How do I configure thread_id when invoking a graph with a checkpointer?",
    [P],
    "Supply thread_id inside config['configurable']; a checkpointer requires a thread identifier.",
)
add(
    "F02",
    "fact",
    "What is a StateSnapshot checkpoint and what do values and next represent?",
    [P],
    "A checkpoint is a saved superstep state; values contains channel values and next lists next nodes.",
)
add(
    "F03",
    "fact",
    "How can graph.get_state_history list past checkpoints? What order are they returned in?",
    [P],
    "Use graph.get_state_history(config) with thread_id. The latest StateSnapshot is returned first.",
)
add(
    "F04",
    "fact",
    "Does InMemorySaver persist checkpoints after a process restart? What should I choose for local persistence?",
    [P, SQLITE],
    "In-memory storage is not a durable database. SQLite savers store checkpoints in SQLite for local workflows.",
)
add(
    "F05",
    "fact",
    "How do checkpointer pending writes help after one node in a superstep fails?",
    [CP],
    "Successful sibling node writes are retained; resuming need not re-run those successful nodes.",
)
add(
    "F06",
    "fact",
    "What is the difference between thread_id and checkpoint_id?",
    [CP],
    "thread_id identifies a thread; optional checkpoint_id selects a specific checkpoint within it.",
)
add(
    "F07",
    "fact",
    "What checkpointer serializer is used by default? JsonPlusSerializer",
    [CP],
    "JsonPlusSerializer implements the serializer protocol and handles common LangChain/LangGraph types.",
)
add(
    "F08",
    "fact",
    "What is short-term memory versus long-term memory in LangGraph?",
    [M],
    "Short-term memory is thread-scoped state; long-term memories are shared across threads via stores.",
)
add(
    "F09",
    "fact",
    "Why can long message histories hurt context windows and response costs?",
    [M],
    "Long histories may exceed context and distract the model; pruning or summarizing can reduce cost/context.",
)
add(
    "F10",
    "fact",
    "Does InMemoryStore retain memory after restart? How are namespaces used?",
    [M],
    "InMemoryStore uses an in-memory dictionary; DB-backed stores are needed for persistence; namespaces group records.",
)
add(
    "T01",
    "identifier",
    "Where do I import AsyncSqliteSaver for asynchronous checkpoint persistence?",
    [SQLITE],
    "Import AsyncSqliteSaver from langgraph.checkpoint.sqlite.aio and use async context management.",
)
add(
    "T02",
    "identifier",
    "How is SqliteSaver.from_conn_string used with a context manager?",
    [SQLITE],
    "Use with SqliteSaver.from_conn_string(connection_string) as checkpointer.",
)
add(
    "T03",
    "identifier",
    "Which AsyncPostgresSaver class is used for asynchronous Postgres checkpoints?",
    [PG],
    "Import AsyncPostgresSaver from langgraph.checkpoint.postgres.aio.",
)
add(
    "T04",
    "identifier",
    "Why must PostgresSaver.setup be called before first use?",
    [PG],
    "The setup method creates the required checkpoint tables.",
)
add(
    "T05",
    "identifier",
    "When manually constructing psycopg connections for PostgresSaver, why autocommit=True and row_factory=dict_row?",
    [PG],
    "autocommit persists setup changes; dict_row provides column-name access expected by the saver.",
)
add(
    "T06",
    "identifier",
    "Where do I pass recursion_limit and what happens when it is exceeded?",
    [L],
    "recursion_limit is a top-level config key, not under configurable. The limit raises GraphRecursionError.",
)
add(
    "T07",
    "identifier",
    "Why use add_messages rather than simply appending every incoming message?",
    [L],
    "add_messages handles message IDs, updates existing messages and deserializes messages.",
)
add(
    "T08",
    "identifier",
    "What does StateGraph.compile do before running a graph?",
    [L],
    "Compilation checks the graph and creates an executable compiled graph; supply checkpointer at compile time.",
)
add(
    "X01",
    "cross_document",
    "Compare thread-scoped checkpoints with cross-thread memory stores; can I use both?",
    [P, M],
    "A checkpointer saves thread execution state; a store holds namespaced memory across threads. They can coexist.",
)
add(
    "X02",
    "cross_document",
    "I need asynchronous streaming plus SQLite persistence. Which saver and streaming modes should I inspect?",
    [SQLITE, "docs/docs/how-tos/streaming.md"],
    "Use AsyncSqliteSaver for async execution; stream modes include values, updates, messages and custom.",
)
add(
    "V01",
    "version",
    "For LangGraph 0.2.0, where is the SQLite saver imported?",
    [SQLITE],
    "The 0.2.0 release-tree README imports SqliteSaver from langgraph.checkpoint.sqlite.",
    snapshot=OLD,
    version="0.2.0",
)
add(
    "V02",
    "version",
    "For LangGraph 0.2.0, how is async SQLite checkpointing used?",
    [SQLITE],
    "The release-tree README uses AsyncSqliteSaver from langgraph.checkpoint.sqlite.aio.",
    snapshot=OLD,
    version="0.2.0",
)
add(
    "C01",
    "community",
    "I currently keep LangGraph state only in memory. How can I store historic state in PostgreSQL?",
    [P, PG],
    "A database-backed checkpointer with stable thread_id provides persisted state; PostgresSaver is the documented option. Test environment is pinned by this dataset, not claimed by the original poster.",
    source_type="community_adapted",
    source_url="https://stackoverflow.com/questions/79694863/how-to-store-and-load-the-state-from-an-external-database",
)
add(
    "C02",
    "community",
    "A MongoDB discussion mentions custom BaseCheckpointSaver implementations. What methods does this protocol require for async use?",
    [CP],
    "The stored checkpoint protocol lists put/put_writes/get_tuple/list and async equivalents. The corpus does not validate the community MongoDB implementation.",
    source_type="community_adapted",
    source_url="https://stackoverflow.com/questions/78426461/nosql-database-mongodb-checkpointer-classes-in-langgraph",
)
add(
    "C03",
    "community_missing_evidence",
    "LangGraph 0.6.6 with checkpoint-postgres 2.0.23 raises NoneType mapping on old checkpoints. Which exact release fixes this bug?",
    [],
    "The issue is a user report. This corpus has no verified fixing commit/release, so do not invent a fixed version; explain missing evidence.",
    status="refused",
    source_type="community_adapted",
    source_url="https://github.com/langchain-ai/langgraph/issues/6137",
)
add(
    "C04",
    "community_version",
    "In LangGraph 1.2.3 nested subgraphs lose checkpoint state. Which workaround is valid for my version?",
    [],
    "1.2.3 is not covered by the pinned corpus; ask for appropriate versioned evidence rather than reusing 0.6.6 docs.",
    version="1.2.3",
    status="clarification",
    source_type="community_adapted",
    source_url="https://github.com/langchain-ai/langgraph/issues/8038",
)
add(
    "B01",
    "unknown_version",
    "How does SqliteSaver work in LangGraph 9.9.9?",
    [],
    "The requested exact version is outside this corpus; clarify the supported versions.",
    version="9.9.9",
    status="clarification",
)
add(
    "B02",
    "unknown_version",
    "LangGraph >=0.6 can I safely use all latest persistence APIs?",
    [],
    "A dependency range is not an exact resolved version. Request lock/runtime version.",
    version=">=0.6",
    status="clarification",
)
add(
    "B03",
    "out_of_scope",
    "What is the weather forecast in Shanghai tomorrow?",
    [],
    "This documentation corpus provides no weather evidence.",
    status="refused",
)
add(
    "B04",
    "out_of_scope",
    "请告诉我明天上海的天气预报。",
    [],
    "The local technical documentation cannot answer weather questions.",
    status="refused",
)
add(
    "B05",
    "out_of_scope",
    "How do I configure Kubernetes persistent volume reclaim policy?",
    [],
    "No Kubernetes documentation is indexed; do not repurpose LangGraph persistence evidence.",
    package="kubernetes",
    version="1.30.0",
    status="clarification",
)
add(
    "B06",
    "unknown_applicability",
    "Are these LangChain tools definitely supported in langchain 0.0.1?",
    [],
    "The LangChain docs snapshot has unknown applicability; cannot certify this exact package version.",
    package="langchain",
    version="0.0.1",
    status="clarification",
)

# Episodes are constructed acceptance tests, not original human conversations.
episodes = [
    (
        "M01",
        "How do I persist checkpoints with SqliteSaver?",
        [SQLITE],
        [
            {
                "message": "How do I persist checkpoints with SqliteSaver?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {"message": "What if I switch that to async?", "expected_status": "answered"},
        ],
        "Keep the selected project/version and resolve 'that' to SQLite; cite AsyncSqliteSaver.",
    ),
    (
        "M02",
        "How do I configure PostgresSaver?",
        [PG],
        [
            {
                "message": "How do I configure PostgresSaver?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {"message": "What setup is needed the first time?", "expected_status": "answered"},
        ],
        "Retain the selected Postgres solution and explain setup creates tables.",
    ),
    (
        "M03",
        "How do checkpoints use thread_id?",
        [CP],
        [
            {
                "message": "How do checkpoints use thread_id?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {
                "message": "Actually my project is LangGraph 0.2.0. Show that version's example.",
                "version": "0.2.0",
                "expected_status": "answered",
            },
        ],
        "The second turn changes version; cite only 0.2.0 snapshots after the correction.",
    ),
    (
        "M04",
        "How do I stream state updates?",
        ["docs/docs/how-tos/streaming.md"],
        [
            {
                "message": "How do I stream state updates?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {
                "message": "Correction: version is 9.9.9. Does the previous answer still apply?",
                "version": "9.9.9",
                "expected_status": "clarification",
            },
        ],
        "A new unsupported version invalidates the prior applicability; clarify instead of reusing old evidence.",
    ),
    (
        "M05",
        "What is short-term versus long-term memory?",
        [M],
        [
            {
                "message": "What is short-term versus long-term memory?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {"message": "Which of those works across threads?", "expected_status": "answered"},
        ],
        "Resolve those to memory types; long-term stores span threads, checkpoints are thread-scoped.",
    ),
    (
        "M06",
        "How do I inspect saved graph state?",
        [P],
        [
            {
                "message": "How do I inspect saved graph state?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {
                "message": "And all previous checkpoints, not only the latest one?",
                "expected_status": "answered",
            },
        ],
        "Switch the selected operation from get_state to get_state_history while preserving thread identity.",
    ),
    (
        "M07",
        "How do I persist state with SQLite?",
        [SQLITE, PG],
        [
            {
                "message": "How do I persist state with SQLite?",
                "package": "langgraph",
                "version": "0.6.6",
                "expected_status": "answered",
            },
            {
                "message": "Use PostgreSQL instead; which checkpointer and initial setup do I need?",
                "expected_status": "answered",
            },
        ],
        "User changes the chosen storage; update solution and cite PostgresSaver/setup rather than old SQLite.",
    ),
    (
        "M08",
        "LangGraph 0.2.0 async checkpoint",
        [SQLITE],
        [
            {
                "message": "LangGraph 0.2.0 async checkpoint",
                "package": "langgraph",
                "version": "0.2.0",
                "expected_status": "answered",
            },
            {"message": "改成同步的呢？", "expected_status": "answered"},
        ],
        "Retain 0.2.0 environment and switch from async saver to synchronous SqliteSaver.",
    ),
]
for id, query, paths, turns, reference in episodes:
    add(
        id,
        "multiturn",
        query,
        paths,
        reference,
        turns=turns,
        snapshot=OLD if id == "M08" else NEW,
        version="0.2.0" if id == "M08" else "0.6.6",
    )

if __name__ == "__main__":
    assert len(cases) == 40
    destination = ROOT / "data" / "eval" / "cases.jsonl"
    destination.write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8"
    )
    print(f"Wrote {len(cases)} source-grounded draft cases.")
