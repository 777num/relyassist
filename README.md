# RelyAssist

面向 LangChain / LangGraph 的开发者问题取证助手。读取项目环境，检索适用的官方资料，在多轮中保留方案与修正，回答附带可回到原文的引用。资料或版本依据不足时，说明缺口并请求补充。

主线：**项目环境 → 版本约束 → 文档检索 → 受控补查 → 回答与证据 → 多轮修正 → 执行记录**。

本次实现与真实验收记录见 [交付记录](docs/implementation-acceptance.md)。数据为20份官方固定提交文件、371片段、40个验收初稿；题集语义审核仍待独立人工完成。

## 本地启动

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。在项目根目录执行：

```powershell
uv sync --frozen --extra dev --python 3.12 --cache-dir .cache/uv
uv run --frozen --cache-dir .cache/uv relyassist serve --port 8000
```

打开 <http://127.0.0.1:8000>。静态前端不依赖 npm、CDN 或前端构建服务。

默认使用无需密钥的 `extractive` 模式和本地 TF-IDF 词项向量。它会执行真实检索并整理原文证据，用于检查应用链路；它不是 LLM 推理，也不代表真实模型准确率。TF-IDF 不称为语义 embedding。

页面支持项目切换、历史会话、框架/版本约束、检索模式、流式回答、来源侧栏、执行记录及显式项目记忆。首次可问：

> LangGraph 如何持久化会话？我需要先提供哪些版本信息？

再补充已收录的具体版本，继续追问“改成异步需要调整哪里”。资料版本范围以页面及来源清单为准。

## 使用模型 API

复制 `.env.example` 为 `.env`，保留本地，不提交密钥。设置服务支持的兼容 API 及模型名称，然后重启：

```dotenv
RELYASSIST_MODEL_PROVIDER=api
RELYASSIST_MODEL=deepseek-flash
RELYASSIST_BASE_URL=https://api.deepseek.com/v1
RELYASSIST_API_KEY=在本机填写
RELYASSIST_DEEPSEEK_THINKING=false
```

语义向量可另外配置，回答模型与 embedding 服务不必相同：

```dotenv
RELYASSIST_EMBEDDING_PROVIDER=api
RELYASSIST_EMBEDDING_MODEL=text-embedding-3-small
RELYASSIST_EMBEDDING_BASE_URL=https://api.openai.com/v1
RELYASSIST_EMBEDDING_API_KEY=在本机填写
```

真实回答、embedding 和语义评测都会产生所配置服务的费用。使用固定资料和缓存控制重复调用，结果记录模型及用量；当前价格以供应商为准。

DeepSeek chat密钥不能作为OpenAI embedding密钥。本项目已验证 `deepseek-flash`；DeepSeek默认思考模式会消耗输出预算，应用默认显式关闭，可由配置开启。示例文件只保留空密钥，真实密钥只放被忽略的 `.env`。

## 只读 MCP 项目工具

通过 `RELYASSIST_PROJECT_ROOTS` 明确允许读取的项目根目录，多个路径以分号分隔。页面“项目路径”填写其中的项目目录；容器中应填写挂载后的容器路径。

```dotenv
RELYASSIST_PROJECT_ROOTS=C:\Users\you\projects
```

工具读取依赖声明与锁定版本，并分开返回来源。它不执行项目代码。首次演示可使用仓库内明确标记的项目 fixture；真实项目需要自己的允许目录配置。缺文件、无法解析、越界及 transport 失败应保持可区分。

MCP SDK 与适配路径通过依赖锁文件固定。实现与测试见 `environment.py`、`mcp_server.py`、`mcp_client.py`。不要求同时实现多种 MCP transport 才能完成首版。

## Docker

需要 Docker Engine / Desktop 和支持可选 `env_file` 的 Docker Compose v2.24+：

```powershell
docker compose up --build -d
```

Compose 将端口绑定到本机 `127.0.0.1:8000`，会话和记忆保存在命名卷 `relyassist-data`。普通 `docker compose down` 不删除卷。容器内应用以非 root 用户运行。

如需在容器中读取项目，将选定目录只读挂载到一个固定位置，例如 `/projects/my-app`，并将允许根设为 `/projects`；工具不会自动获得宿主机全部目录。若接宿主机的 TraceRCA，配置其容器可访问地址，不能直接把容器内 `127.0.0.1` 当作宿主机。

本项目面向个人本地开发。当前不提供互联网多用户认证、租户权限管理或生产流量承诺。CI 配置了 Linux / Windows 基础测试和 Linux Docker smoke；“写有工作流”与“远端工作流已运行通过”分别记录。

## 验证

```powershell
uv run --frozen --cache-dir .cache/uv pytest
uv run --frozen --cache-dir .cache/uv ruff check .
node --check src/relyassist/static/app.js
uv run --frozen --cache-dir .cache/uv python scripts/check_secrets.py
uv run --frozen --cache-dir .cache/uv relyassist evaluate
```

默认测试不需要付费 API。真实模型结果、检索基线和人工引用审核须分别报告；没有实测记录时不填成功率或提升值。

`relyassist evaluate --live` 明确开启付费生成；完整四轮在线验收可运行 `uv run python scripts/live_smoke.py --allow-paid`。人工审核表输出到 `.relyassist/evaluation/manual-review.csv`。检索指标的精确口径是“前5检索片段覆盖的gold文档比例”和“前5片段首个命中的倒数排名”，不是模型回答正确率。

- 入库：来源、固定提交、内容 hash 与版本范围。
- 检索：固定用例上的 Recall@5 / MRR，BM25、向量、混合分开比较。
- 生成与引用：引用存在自动检查；支持具体结论和版本适用性人工检查。
- 多轮与记忆：完整 episode、版本修正、项目隔离、持久化更新/删除。

MCP 真实往返、流式取消与独立启动另做集成检查。构造用例与真实社区问题标记来源，不混称生产用户日志。数据、演示模式、模型模式和人工审核状态的细节见 [验收说明](docs/acceptance.md)。

## API

启动后访问 <http://127.0.0.1:8000/docs> 查看实际 OpenAPI schema。

| 接口 | 用途 |
|---|---|
| `POST /api/chat` | 完整回答，返回环境、引用、状态与用量 |
| `POST /api/stream` | fetch/SSE 流式文本、证据、工具进度与最终结果 |
| `GET /api/threads` | 当前项目的会话列表 |
| `GET /api/threads/{id}` | 历史消息与回答证据 |
| `POST /api/threads/{id}/cancel` | 请求取消进行中的执行 |
| `GET/PUT /api/memory/{project_id}` | 查看、写入或更新显式项目记忆 |
| `DELETE /api/memory/{project_id}/{key}` | 删除记忆 |
| `GET /api/corpus` | 资料统计及适用版本范围 |
| `GET /api/runs/{run_id}` | 结构化执行记录 |

当前 `project_id` 用于本地项目隔离，不代表身份认证。SSE 的 `result` 是完整结果，浏览器不能把连接关闭当作成功；`done`、错误和取消保持区别。

## 来源与项目关系

RelyAssist 独立运行，不需要同时启动 RelyQuery 或 TraceRCA。

- 工具信封和错误传播设计借鉴自 RelyQuery，并为文档/版本任务定义本领域行为。
- 轨迹事件参考 TraceRCA 的 `TraceRun/Event` 边界，可选通过接口接入；采集轨迹与完成语义回归门禁分别说明。
- 官方资料保留原始来源、固定提交与许可；数据清单位于 `data/`。
- 开源应用实践参考 Onyx 的流式引用、DocsGPT 的引用身份、Grounded Docs 的版本/资料组织及 Deep Agents 的分类验收；未整仓引入这些平台。

详细取舍见 [架构与实现边界](docs/architecture.md)。FreshStack / MTRAG 可作为后续外部评测扩展，不是首版启动依赖。
