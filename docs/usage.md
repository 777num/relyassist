# 配置与接口

[返回首页](../README.md) · [MCP 宿主配置](mcp-project.md) · [本地签名](mcp-signature.md) · [源码入口](../src/relyassist/api.py)

## 选择运行方式

| 目标 | 在仓库根目录运行 | 预期行为 |
| --- | --- | --- |
| 只查看资料 | `uv run --frozen relyassist serve --offline --port 8000` | 本地检索，按引用编号展示原文 |
| 核对项目 API | `uv run --frozen relyassist serve --offline --signatures-for . --port 8000` | 为当前项目临时注册只读签名服务 |
| 生成回答并检查示例 | `uv run --frozen relyassist serve --signatures-for . --port 8000` | 在下方配置模型后，按需补查和校验 |

以上三条命令共用端口，一次运行一条。打开 [工作台](http://127.0.0.1:8000) 或检查 [服务状态](http://127.0.0.1:8000/health)。省略 `--port` 时 CLI 默认使用 `8787`。

<a id="model"></a>

## 模型与数据边界

复制 [`.env.example`](../.env.example) 为 `.env`。下面以项目曾测试的 DeepSeek 配置为例。请在本机填写空值，并使用账户支持的模型名。

```dotenv
RELYASSIST_MODEL_PROVIDER=api
RELYASSIST_MODEL=deepseek-flash
RELYASSIST_BASE_URL=https://api.deepseek.com/v1
RELYASSIST_API_KEY=
RELYASSIST_DEEPSEEK_THINKING=false
RELYASSIST_EMBEDDING_PROVIDER=tfidf
RELYASSIST_EVIDENCE_MODE=full
```

重启时去掉 `--offline`。API 模式可能向所选服务发送问题、相关会话历史、文档摘录和工具证据。不要把不允许外发的内容放进问题或项目记忆。在线生成和向量服务可能分别计费。

- `full` 保留完整的引用摘录。可将 `RELYASSIST_EVIDENCE_MODE` 改为 `compact`，围绕匹配行裁剪普通文档到每段至多 600 字符，并从模型输入省去 URL。界面保留原引用。参阅[上下文实验](answer-evaluation.md)。
- `tfidf` 在本地计算词项向量。使用语义向量时设置 `RELYASSIST_EMBEDDING_PROVIDER=api`，并单独填写 `RELYASSIST_EMBEDDING_MODEL`、`RELYASSIST_EMBEDDING_BASE_URL` 和 `RELYASSIST_EMBEDDING_API_KEY`。此时检索可能把查询和文档片段发往向量服务。
- 模型调用和工具调用分别受 `RELYASSIST_MAX_MODEL_CALLS` 与 `RELYASSIST_MAX_TOOL_CALLS` 约束，默认每轮为 4 和 5。生成后重答也消耗预算。[完整配置](../src/relyassist/config.py)

## 让助手读取项目

默认只允许访问 [示例项目目录](../data/project-fixtures)。使用页面上的 **项目路径** 指向允许范围内的具体项目。页面左侧的 **项目 ID** 用于区分会话和显式记忆，不能授予文件访问权限。

- **只读清单**　在 `.env` 设置 `RELYASSIST_PROJECT_ROOTS`，例如 `/home/you/projects`。多个绝对路径用分号分隔。默认在工作线程解析清单，`RELYASSIST_DEPENDENCY_TRANSPORT=mcp` 切换到 stdio 读取。设 `RELYASSIST_ENABLE_MCP=false` 会同时禁用这两种读取路径。
- **核验签名**　`--signatures-for` 可以重复传入不同目录，并为本次服务指定允许的根目录。选定项目需要有可读的 `.venv`、安装元数据和 Python 源码。自定义工具使用可信的 [MCP 注册配置](mcp-registry.md)。
- **版本冲突**　用户显式指定的目标优先。选中项目却缺乏可靠版本时，请补充精确版本或修复锁文件。[完整决策表](version-routing.md)

本地签名工具通过 AST 读取安装包，不执行目标项目。工具进程以本机用户权限运行，务必自行审核启动命令。默认会话、项目记忆和运行记录位于 `.relyassist/`，不要公开该目录或未经脱敏的执行记录。

<a id="docker"></a>

## Docker Compose

在仓库根目录运行 `docker compose up --build -d`，用 `docker compose logs -f relyassist` 查看日志。Compose 将端口绑定到本机 `127.0.0.1:8000`。运行 `docker compose down` 停止容器并保留数据卷。

若要读取宿主机项目，在仓库根目录创建本地 `compose.override.yaml`，把示例中的宿主路径改为已授权的目录。此例只开启清单读取。

```yaml
services:
  relyassist:
    environment:
      RELYASSIST_PROJECT_ROOTS: /projects/my-app
    volumes:
      - /absolute/path/to/my-app:/projects/my-app:ro
```

运行 `docker compose up -d` 后，在界面填写容器内的 `/projects/my-app`。默认容器使用非 root 用户，需确保挂载文件可读。可选的 `RELYASSIST_TRACERCA_URL` 也要使用容器可达的地址。

<a id="api"></a>

## HTTP API

服务启动后可浏览 [交互式接口文档](http://127.0.0.1:8000/docs)。以下 Python 示例只用标准库，通过同一 `thread_id` 改变目标版本，打印每轮的状态、目标版本和首条出处。

```python
import json
from urllib.request import Request, urlopen

def ask(**data):
    req = Request(
        "http://127.0.0.1:8000/api/chat",
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=60) as response:
        result = json.load(response)
    print(result["status"], result["environment"].get("version"))
    for source in result["citations"][:1]:
        print(source["title"], source["version_scope"], source["source_url"])
    return result["thread_id"]

thread = ask(message="如何用 thread_id 保存会话？", package="langgraph", version="0.6.6")
ask(message="旧项目如何用 thread_id 保存会话？", thread_id=thread, version="0.2.0")
```

| 路径 | 用途 |
| --- | --- |
| `GET /health` · `GET /api/corpus` | 健康检查、语料与版本范围 |
| `POST /api/chat` · `POST /api/stream` | 完整 JSON 回答或 SSE 流 |
| `GET /api/threads` · `GET /api/threads/{thread_id}` | 会话列表、消息和历史证据 |
| `POST /api/threads/{thread_id}/cancel` | 请求取消当前执行 |
| `GET /api/memory/{project_id}` · `PUT /api/memory/{project_id}` | 列出记忆，或提交包含 `key` 和 `value` 的 JSON 对象 |
| `DELETE /api/memory/{project_id}/{key}` | 删除指定记忆 |
| `GET /api/runs/{run_id}` | 查看节点、耗时和工具调用 |

会话和运行记录接口使用查询参数 `project_id`，默认值为 `default`。处理 SSE 时读取 `result.status` 判断结果，区分 `clarification`、`refused`、`cancelled` 和 `error`。`done` 只表示流结束。断连后可以从历史会话核对状态，恢复策略见[中断恢复](recovery.md)。
