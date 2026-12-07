# RelyAssist

**面向 LangChain / LangGraph 的版本感知问答助手：先核对项目版本，再检索官方资料，让回答有据可查。**

[![CI](https://github.com/777num/relyassist/actions/workflows/ci.yml/badge.svg)](https://github.com/777num/relyassist/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[快速开始](#快速开始) · [工作原理](#工作原理) · [评测结果](#评测结果) · [文档导航](#文档导航)

查到一段 API 示例之后，它是否适用于当前项目？修改依赖版本后，上一轮的建议是否还成立？RelyAssist 将项目依赖、版本约束和文档来源放到同一条问答链路中，帮助开发者核对这些问题。

项目提供本地 Web 界面、命令行检索和 HTTP API。默认无需 API Key，即可体验真实文档检索、引用查看和多轮状态管理；配置模型 API 后，可启用模型驱动的补查与回答生成。

## 核心能力

- **按版本找资料**：区分依赖声明、锁定版本和用户指定的目标版本，按适用范围过滤文档；版本依据不足时请求澄清。
- **查看回答依据**：检索固定提交的官方资料，保留原文片段、来源链接和版本范围；支持 BM25、TF-IDF 词项向量及 RRF 融合检索。
- **连续追问与修正**：通过 LangGraph + SQLite 保存会话状态；项目记忆可查看、更新和删除，当前明确指令优先于历史偏好。
- **只读检查项目环境**：通过 MCP stdio 读取允许目录内的依赖文件，限制文件格式、大小与访问范围，并为工具调用设置预算。
- **观察执行过程**：Web 界面支持 SSE 流式响应、取消、来源侧栏和执行记录；可选导出轨迹到 TraceRCA。

## 快速开始

准备 Python 3.12 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，在终端执行：

```bash
git clone https://github.com/777num/relyassist.git
cd relyassist
uv sync --frozen --extra dev --python 3.12
uv run --frozen relyassist serve --port 8000
```

打开 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**。资料已随仓库提供，安装依赖后无需额外下载知识库。

> 默认使用 `extractive` 回答模式与 `tfidf` 检索后端：系统检索并整理原文摘录，不调用大模型，也不调用付费 embedding API。TF-IDF 是词项向量，不等同于语义 embedding。

### 试一次带版本的问答

1. 在页面中选择 **LangGraph**，将“项目版本”填写为 **0.6.6**。
2. 提问：`checkpointer thread_id persistence`，在右侧查看原文及其适用版本。
3. 将“项目版本”改为 **9.9.9**，再次提问。由于资料未覆盖该版本，系统应请求澄清，而不是换用另一版本的文档。

同样可以直接运行检索命令：

```bash
uv run --frozen relyassist search "checkpointer thread_id persistence" --package langgraph --version 0.6.6 --mode hybrid
```

输出为 JSON，包含片段、来源、版本范围和排名。当前随附语料中，首条命中是 `Persistence > Threads`，`version_scope` 为 `==0.6.6`，可继续回到固定提交的官方原文。

需要接入自己的前端或脚本时，启动服务后访问 **[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)** 查看交互式 API 文档。

### 启用模型回答

将 [`.env.example`](.env.example) 复制为 `.env`，填写模型服务配置。以下与仓库示例一致，以 DeepSeek 为例：

```dotenv
RELYASSIST_MODEL_PROVIDER=api
RELYASSIST_MODEL=deepseek-flash
RELYASSIST_BASE_URL=https://api.deepseek.com/v1
RELYASSIST_API_KEY=在本机填写你的密钥
RELYASSIST_DEEPSEEK_THINKING=false
```

重启服务后，模型可基于检索证据补查并生成回答。模型调用按服务商规则计费；模型名与可用性以你的服务账户为准。`.env` 已被 Git 忽略，请勿提交密钥。

回答模型和检索 embedding 分别配置。启用模型回答后仍可保留免费的本地 TF-IDF；如需语义 embedding，再填写 `.env.example` 中的 `RELYASSIST_EMBEDDING_*` 配置，此时检索也可能产生 API 费用。

### 读取本地项目依赖

默认仅允许读取随仓库提供的 [`data/project-fixtures`](data/project-fixtures)。如需检查自己的项目，在 `.env` 设置允许根目录：

```dotenv
RELYASSIST_PROJECT_ROOTS=C:\Users\you\projects
```

多个根目录用 `;` 分隔，Linux / macOS 可填写 `/home/you/projects` 等绝对路径。重启后，在页面“项目路径”中填写该根目录内的具体项目目录。

工具只读取依赖声明与锁文件，不执行项目代码。你也可以只在页面填写框架及版本，不授权本地项目目录。

### Docker 启动

使用 Docker 与 Compose v2.24+：

```bash
docker compose up --build -d
```

访问地址仍为 [http://127.0.0.1:8000](http://127.0.0.1:8000)，会话数据保存在 `relyassist-data` 命名卷中。容器默认无法读取宿主机项目；如需读取，请在 [`compose.yaml`](compose.yaml) 中添加指定目录的只读挂载，并将允许根设为容器内路径。

## 工作原理

```mermaid
flowchart LR
    Q[问题与目标版本] --> G[LangGraph 问答流程]
    G --> E[MCP 只读依赖检查]
    E --> R[版本过滤与文档检索]
    G --> R
    D[固定提交的官方资料] --> R
    R --> A[摘录或模型回答]
    A --> C[引用与来源侧栏]
    G <--> S[SQLite 会话与项目记忆]
    G --> T[执行轨迹]
    T -. 可选导出 .-> X[TraceRCA]
```

核心流程为 `prepare → reason → tools → reason → finalize`。API 模式下，模型可在调用预算内决定是否补查；默认摘录模式直接使用检索资料组织输出。工具失败、资料不足和版本冲突会保留为可观察的状态。

声明范围、锁定版本和用户目标版本分别保存。用户改变目标版本时，系统保留原有锁定值并提示冲突；固定文档提交用于追溯来源，不能单独证明它适用于所有版本。设计细节见 [架构说明](docs/architecture.md)。

## 评测结果

随附语料包含 **20 份官方资料快照、371 个片段**。LangGraph 资料标注了 **0.2.0 / 0.6.6** 的适用范围；LangChain 资料保留快照来源，但尚未确认版本适用范围，不能据此承诺特定版本的回答覆盖。

以下为 **2026-11-30** 留档的离线检索结果，使用同一组 **24 条可答单轮样例**，比较本地检索方案：

| 检索方式 | Recall@5 | MRR |
| --- | ---: | ---: |
| BM25 | 0.8542 | 0.7361 |
| TF-IDF 词项向量 | 0.8333 | 0.7083 |
| RRF 融合 | 0.8542 | 0.7569 |

Recall@5 按前 5 个片段覆盖的目标文档计算；MRR 按其中首个目标文档命中的倒数排名计算。该组实验中，RRF 与 BM25 的召回相同，首个相关结果的排名有所改善。

完整开发集共 **40 条用例（32 条单轮 + 8 条多轮）**，还覆盖版本澄清、状态更新和失败处理。上述检索指标不代表回答准确率；独立人工语义审核尚未完成。

- [逐题结果与检索配置](docs/evidence/offline-evaluation.md) · [机器可读汇总](docs/evidence/offline-evaluation-summary.json)
- [真实模型四轮对话记录](docs/evidence/live-acceptance.json)：覆盖持久化、异步追问、版本修正与未知版本澄清。
- [验收方法](docs/acceptance.md) · [实现与验收记录](docs/implementation-acceptance.md)

## 开发与验证

在默认离线配置下运行：

```bash
uv run --frozen pytest
uv run --frozen ruff check .
uv run --frozen python scripts/check_secrets.py
uv run --frozen relyassist evaluate
```

修改前端 JavaScript 时，另运行 `node --check src/relyassist/static/app.js`。CI 包含 Linux / Windows 检查和容器启动检查，当前状态见顶部 CI 徽章。

`evaluate` 默认使用摘录模式；如已配置 API embedding，检索仍可能产生费用。需要全离线复现时，保持 `RELYASSIST_EMBEDDING_PROVIDER=tfidf`。只有明确需要真实模型评测时才使用 `evaluate --live`，或执行 `scripts/live_smoke.py --allow-paid`。

欢迎通过 [Issues](https://github.com/777num/relyassist/issues) 提交复现问题或改进建议。涉及版本适配时，请附框架版本、最小问题和预期来源；提交 PR 前请运行相关检查。

## 文档导航

- [架构与设计取舍](docs/architecture.md)：版本约束、记忆、检索、工具与追踪。
- [代码阅读和演示路线](docs/walkthrough.md)：从 HTTP 入口跟到图执行、引用和评测。
- [验收方法](docs/acceptance.md)：检索、回答、引用和多轮状态如何分别验证。
- [实现与验收记录](docs/implementation-acceptance.md)：已留档的运行结果和已知限制。
- [配置示例](.env.example) · [CI 流程](.github/workflows/ci.yml) · [资料清单](data/corpus)

## 适用范围与许可

当前面向个人本地使用与开发实验。服务没有多用户身份认证，`project_id` 用于项目数据隔离，不是访问权限控制；内置资料是固定快照，需要更新语料才能覆盖更多版本。

项目采用 [MIT License](LICENSE)。官方文档片段保留来源、提交及许可证信息。工具结果结构借鉴 RelyQuery，保留了 [上游 MIT 声明](docs/licenses/relyquery-upstream-MIT.txt)；轨迹契约参考 TraceRCA，具体边界见架构说明。

相关项目可独立使用：

- [RelyQuery Agent](https://github.com/777num/relyquery-agent)：关注数据查询中的业务校验、工具失败传播与恢复策略。
- [TraceRCA](https://github.com/777num/TraceRCA)：关注 Agent 执行轨迹、失败诊断与回归检查。RelyAssist 可选接入轨迹导出，基础问答无需启动它。
