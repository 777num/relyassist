<p align="center">
  <img src="docs/assets/relyassist.svg" width="100%" alt="RelyAssist — version-aware answers for developers">
</p>

<p align="center"><strong>Check LangGraph and LangChain examples against your Python project.</strong></p>
<p align="center"><a href="README.md">简体中文</a> · <a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#evaluation">Evaluation</a> · <a href="CONTRIBUTING.md">Contributing</a></p>

## Does this example work with my version?

A guide suggests `StateGraph(State, context_schema=Context)`. Your project raises an unexpected keyword error. RelyAssist reads the project's dependency files, searches pinned documentation and can check the constructor in your installed package. Each answer links back to its evidence.

In a [controlled two-version test](docs/evidence/answer-guard.json), the same starting example passed the keyword check on LangGraph 0.6.6. On 0.2.0 the checker flagged `context_schema` and the model revised the example to use `config_schema` in one retry.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the following commands. The first install needs network access. The corpus is included, and the offline demo needs no model key.

```bash
git clone https://github.com/777num/relyassist.git
cd relyassist
uv sync --frozen --extra dev --python 3.12
uv run --frozen relyassist serve --offline --signatures-for . --port 8000
```

Open the [local app](http://127.0.0.1:8000). The UI is in Chinese. Select the cloned directory under **项目路径** (project path), leave the version blank and ask **What parameters does StateGraph accept?** The evidence panel shows documentation excerpts and the source location for the local signature.

![Offline session showing a StateGraph signature, source location and supporting documentation](docs/assets/workspace.png)

- **Command line** — Run `uv run --frozen relyassist search "checkpointer thread_id" --package langgraph --version 0.6.6` to see ranked excerpts.
- **Model answers** — Copy [`.env.example`](.env.example) to `.env`, set `RELYASSIST_MODEL_PROVIDER=api`, configure the model, endpoint and key, then restart without `--offline`. The model provider can receive your questions, relevant history and evidence. Service charges may apply.
- **HTTP and MCP** — Explore [OpenAPI](http://127.0.0.1:8000/docs) or connect an [MCP host](docs/mcp-project.md) to `search_project_docs`. The external host controls the final answer.
- **Docker** — Run `docker compose up --build -d` with Compose v2.24+. Host projects require explicit read-only mounts. See the [configuration guide](docs/usage.md).

## How it works

1. **Resolve the target.** Track the requested version, lockfile and manifest separately. Ask for clarification if a selected project has no reliable version and the user did not specify one.
2. **Retrieve evidence.** Compute term statistics within eligible documents. Fuse BM25 and TF-IDF ranks, then rerank by section, terminology and identifier matches while discounting repeated sources.
3. **Check code.** A project-scoped MCP tool reads installed Python sources through the AST. For supported examples, the app checks explicit keyword arguments before releasing an answer. It allows one corrective attempt and blocks unresolved conflicts.
4. **Resume safely.** SQLite stores messages, state and trace in one transaction. Interrupted turns remain visible in history and are skipped when building the next question.

The bundled corpus includes LangGraph 0.2.0 and 0.6.6 snapshots, series-level 1.x guides, and a small set of LangChain documents without precise version claims. Keyword checks cover explicitly imported `StateGraph`, `Send` and `interrupt`. Static inspection cannot establish runtime behavior.

## Evaluation

| Comparison | Recorded result |
| --- | --- |
| [Version-aware retrieval](docs/evidence/project-retrieval.json) on 30 questions | Mean evidence Recall@5 rose from 66.7% to 83.3% |
| [Local signatures](docs/evidence/api-parameters.json) across four versions | 38 of 38 comparable signatures matched parameter names and order. Two unavailable interfaces triggered clarification. |
| [Conversation recovery](docs/evidence/recovery-after.json) after interruptions and write failure | All seven scenarios recovered after restart |
| [Paired model calls](docs/evidence/answers-paired.json) on 14 questions | Compact excerpts used 46.4% fewer input tokens but sometimes omitted crucial code. Full excerpts remain the default. |

These are small, project-specific regression sets. Retrieval metrics measure overlap with marked passages. See [reproduction details](docs/benchmarks.md) and [test commands](CONTRIBUTING.md).

This is a single-user local service without authentication. Keep it on loopback and share only trusted project paths. [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
