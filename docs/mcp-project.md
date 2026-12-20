# 用编程助手查询当前项目适用的文档

开发者在编辑器里遇到 `context_schema` 报错，想继续在当前助手里问怎么改。若工具只给出依赖清单，助手还得自己判断哪个锁记录有效、查找哪个版本的资料、怎样引用原文。RelyAssist 把这三个步骤放在同一次只读调用里，宿主继续负责对话和代码生成。

## 选择入口

| 场景 | 做法 | 理由 |
| --- | --- | --- |
| RelyAssist 自己的 Python 聊天服务 | 默认 `local`，在线程里调用解析函数 | 省去每轮启动 Python 子进程的开销 |
| 已经支持 MCP 的本地宿主 | 用 `--project` 启动 stdio 服务 | 宿主可以发现工具、读取参数结构、调用并获得结构化证据。接入方无需自己实现版本判定，也无需再接入一套私有 API |
| 已有应用必须复现原始读取方式 | 设置 `RELYASSIST_DEPENDENCY_TRANSPORT=mcp` | 保留内部 `read_project_dependencies(project_path)`，沿用根目录授权，每次读取打开并关闭会话 |
| 客户端和远端服务都由同一团队控制 | 可考虑普通 HTTP 接口 | 有现成协议、认证和部署体系时，可直接按业务定义接口。这里没有部署远程 MCP 服务 |

MCP 的具体收益取决于宿主已经支持它。跨语言也可以用 HTTP 或命令行实现。Node.js 演示验证了协议互通，尚未测量真实 IDE 接入工时、模型主动选择工具的效果或用户留存。MCP 只负责工具的发现和调用。版本过滤与排名由 RelyAssist 实现。

## 五分钟复现

在源码仓库根目录按 [README](../README.md) 完成 `uv sync`。演示用 Node.js 24 和仓库的可编辑安装，无需启动 Web 服务或配置模型。以下命令适用于 PowerShell。

```powershell
$p = (Resolve-Path -LiteralPath '.\data\project-fixtures\checkpoint-demo').Path
$r = node scripts/mcp_host_demo.mjs $p | ConvertFrom-Json
$r.tools
$r.structuredContent | Select-Object status, version, version_source, runtime_verified
$r.structuredContent.citations | Select-Object title, version_scope, source_url
node scripts/mcp_host_demo.mjs $p 'LangGraph 0.2.0 如何配置 StateGraph？'
.\.venv\Scripts\python.exe -B scripts/compare_readers.py --project $p --runs 5
```

示例项目只含测试清单。第一问预期返回锁定的 0.6.6 及对应资料，最后一个 Node 命令明确要求 0.2.0，预期返回 `target_mismatch` 且引用为空。测时脚本只比较读取，换机器或项目后数据会变化。

### 宿主配置示意

下面按支持 `mcpServers` 的宿主举例，具体配置字段由宿主决定。把路径改为本机的绝对路径，项目由人选定。若使用非源码方式安装，传入可信的 `--corpus`，指向带有 `chunks.jsonl` 的快照目录。工具无需模型凭据，请勿把凭据写进配置。

```json
{
  "mcpServers": {
    "relyassist-docs": {
      "command": "C:/work/relyassist/.venv/Scripts/python.exe",
      "args": [
        "-I", "-B", "-m", "relyassist.mcp_server",
        "--project", "C:/work/my-project",
        "--corpus", "C:/work/relyassist/data/corpus"
      ]
    }
  }
}
```

不要省略 `--project`。无参数入口是供应用内部使用的依赖清单服务，会按允许目录返回项目清单。外部模式的项目授权来自宿主启动参数，与聊天服务的读取开关和项目目录配置分开。每个服务实例绑定一个项目，切换项目需重启或另开实例。

[Node 客户端](../scripts/mcp_host_demo.mjs) 通过 [stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) 与子进程交换 JSON-RPC 消息。先[协商协议和能力](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)，再以 [tools/list 和 tools/call](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 发现和调用工具。本例只接受 2025-11-25 协议、一次一条请求，属于演示客户端。

## 输入、输出与失败处理

- 唯一工具 `search_project_docs(query, package)` 只接受问题和包名两个业务字段。问题限 1–4000 个字符，包名支持 `langgraph`（默认）与 `langchain`。调用方不能传入路径来切换项目。
- 读取允许的依赖文件，每次调用重新判断版本。沿用[版本规则](version-routing.md)中的锁冲突检查与精确声明判断。唯一一致的锁版本优先，缺少该包的锁记录时仅在有一致的主依赖精确声明时采用声明值。锁文件无法证明解释器安装状态，所以 `runtime_verified` 始终为 `false`。
- `evidence` 返回包名、版本、来源、原因和最多三条引用。每条含快照标识、片段标识、标题、版本范围、原文截取和可追踪链接。工具不会主动返回完整依赖清单或项目路径，使用本地 TF-IDF 和固定文档，不调用模型，不执行项目代码。
- `clarification` 表示证据不足。锁与声明冲突、多版本、版本不明确、识别到问题目标与项目不符或检索无命中时，均返回空引用。外部工具专门查询当前项目，和允许显式切换检索目标的聊天界面有所不同。自然语言版本识别依赖规则，建议把包名与版本写在一起。
- `error` 代表读取失败，如损坏的 TOML。输入不符合工具参数约束时，SDK 还可能直接返回调用错误。宿主不要把这些结果当作可用引文。
- 目录检查、文件名与大小限制由服务端实现，`readOnlyHint` 只是提示。子进程沿用本地账号权限，不能当作操作系统沙箱。版本未知的资料无法匹配确切目标，工具不会改用其他版本凑数。

## 这次实际测到了什么

固定同一段完整的 `StateGraph(..., context_schema=Context)` 报错，分别绑定两个含真实锁文件的项目。比较聊天服务本地读取、聊天服务内部 MCP 读取、Node.js 外部调用。三种方式都用本地检索。两个项目各自的前三条引用逐字段一致。

| 项目锁版本 | 首条文档 | 示例所用参数 |
| --- | --- | --- |
| 0.2.0 | Low Level Conceptual Guide / Configuration | `config_schema` |
| 0.6.6 | Graph API concepts / Runtime Context | `context_schema` |

0.6.6 组只比较同一问题下的检索结果，该写法在新版可用。把问题简化成“LangGraph StateGraph invoke 时如何给节点传 llm 名称？”时，两版对应示例都排在第二。版本命中、文档相关性和代码运行通过是三项不同的验证。两个案例无法推算整体正确率。

用 0.2.0 项目在同一台 Windows 机器上连续读取，各 5 次，返回内容相同。[测时脚本](../scripts/compare_readers.py) 只测内部依赖读取，不含检索、生成、外部工具的索引加载。已连接组不含首次启动和关闭。

| 读取方式 | 中位数 |
| --- | ---: |
| Python 工作线程 | 8.563 ms |
| 每次新建并关闭 stdio 会话 | 1157.257 ms |
| 已打开 stdio 会话内调用 | 10.580 ms |

聊天服务据此默认直接调用。外部宿主若希望连续提问，可以保持会话。服务端仍须每次重读依赖，以免修改锁文件后沿用旧证据。[协议回归测试](../tests/test_project_docs.py) 覆盖同会话换锁、冲突、越权尝试、无覆盖及解析失败。见[工具实现](../src/relyassist/project_docs.py)和[共享的引用生成](../src/relyassist/excerpts.py)。
