# 为什么这里保留一层项目工具注册

**结论**　RelyAssist 继续使用 LangGraph 的状态图和检查点。工具接入复用官方 MCP SDK，应用层负责项目授权、筛选、预算和证据检查。如果团队已采用 LangChain 工具体系，适配器加 `ToolNode` 同样值得选择。此次对照没有显示自建注册表能提高检索准确率或降低端到端延迟。

## 先区分三个职责

| 问题 | 可复用能力 | 当前项目如何处理 |
| --- | --- | --- |
| 谁决定下一步、何时结束 | [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) 用图表达共享状态、节点与路由 | [Runtime](../src/relyassist/runtime.py) 先核对项目版本，检索后根据证据、工具与模型预算决定是否补查 |
| 如何把模型的工具请求执行成消息 | [ToolNode](https://reference.langchain.com/python/langgraph.prebuilt/tool_node/ToolNode) 支持工具调用、并行执行、状态注入及错误处理 | 现有模型适配器使用函数调用字典。应用逐一处理预算内的请求，关联调用 ID，维护检索片段与本地引用编号 |
| 如何从多个服务取得可调用工具 | [MultiServerMCPClient](https://reference.langchain.com/python/langchain-mcp-adapters/client/MultiServerMCPClient) 支持发现、名称前缀和拦截器 | [MCPRegistry](../src/relyassist/mcp_registry.py) 在 SDK 上增加当前目录与授权根校验、工具白名单、只读提示检查、输入校验及结果上限 |

[签名证据处理](../src/relyassist/tool_evidence.py)还会检查返回的包和版本。即使工具执行成功，错版本结果也不能作为当轮目标版本的证据。此类业务规则同样可以放在 LangChain 适配器的外层。

## 实测设计

用同一个项目解释器启动同一个 [stdio 签名服务](../src/relyassist/signature_server.py)，检查 `StateGraph.__init__`。适配器一侧将脚本指定的 `AIMessage.tool_calls` 传给真实 `StateGraph(MessagesState) → ToolNode`，从 `ToolMessage.artifact` 提取结构化输出并核对调用 ID。另一侧使用项目里的注册表。另起两个[测试服务](../tests/registry_stdio_peer.py)，各声明四个同名工具，分两页返回。只比较可见工具名称，不执行测试服务的写操作。

客户端分别用独立的 Python 环境。两边固定 LangGraph 1.2.24、langgraph-prebuilt 1.1.3 和 langchain-core 1.8.5。项目锁定 MCP SDK 2.3.0，测试的 `langchain-mcp-adapters==0.3.2` 要求 `mcp>=1.24,<2`，在隔离环境使用 1.30.0。因此这版客户端不能直接加到项目当前依赖组合，独立客户端仍能通过 stdio 调用同一服务。依赖约束见[实验记录](evidence/mcp-adapters-032.json)中的 `adapter.requires`。

| 检查项 | 适配器默认配置 | 适配器显式配置 | 项目注册表 |
| --- | --- | --- | --- |
| 一次发现后连续两次查签名，启动的服务进程总数 | 3 | 1，显式保持会话 | 1，当轮保持会话 |
| 两个测试服务各提供四个工具 | 发现 8 项，按名称只有 4 个路由 | 开启前缀后 8 个独立路由 | 配置只允许 read，得到 2 个路由 |
| 只允许名为 read 且声明只读的工具 | 默认不执行这个业务筛选 | 对带前缀的列表显式筛选，得到 2 项 | 两个命名空间各 1 项 |
| 添加未声明的 project_path 字段 | 调用成功，原项目结果未变 | 本轮未测试额外拦截器 | 在分发前拒绝，返回 INVALID_TOOL_ARGUMENTS |

合法调用在两边返回完全相同的结构化证据。实际读到本地安装包 1.2.24 的 `langgraph/graph/state.py` 第 216 行，含 `context_schema` 参数，`runtime_verified=false`。额外字段测试没有发生项目切换，不能据此声称官方适配器存在越权。

[适配器提供的会话用法](https://pypi.org/project/langchain-mcp-adapters/0.3.2/)通过 `client.session()` 和 `load_mcp_tools(session)` 复用连接。实验仅在进程创建函数外增加计数，同时验证进程已退出。进程数不等于耗时，单次对照也没有测试模型主动选工具、真实并发或完整 IDE 接入。自建层的代价包括自行维护分页、命名、参数边界、错误分类及取消清理，且目前只接本地 stdio。

## 再核对当前适配器

[LangChain 的 MCP 指南](https://docs.langchain.com/oss/python/langchain/mcp)还介绍了 1.4 起的 `langchain.mcp.MCPAdapter`，目前标注为 Beta。它依托 FastMCP，使用 `list_tools()` 发现工具。[输出说明](https://docs.langchain.com/oss/python/langchain/mcp/tools)区分了面向模型的内容和留给应用使用的结构化结果。

第二个隔离环境使用 `langchain[mcp]==1.5.3` 和 FastMCP 4.2.10，MCP 2.3.0 与项目相同。经同一个 LangGraph 工具节点验证，连续两次正常调用与注册表的签名结果一致。额外的 `project_path` 也未改变项目。使用同一适配器上下文并显式关闭底层客户端后，记录到一次服务启动，见[第二组实测](evidence/mcp-adapters-153.json)。两个测试服务的名称冲突实验只在旧适配器上执行，不向新版外推。

如果后续要接入远程服务、多模态工具或人机确认，优先验证现成适配器能否接管连接和工具转换。保留本项目的目录授权、结果版本核对、引用及预算规则即可。当前保留已有实现是因为范围限于少数本地只读服务，且模型接口已有自己的工具循环。旧适配器的依赖冲突不能推广到新版。

## 复跑

在已按仓库 README 同步依赖的目录中运行以下 PowerShell 命令。两个客户端由 uv 分别建立隔离环境。首次运行需要下载依赖，脚本本身只调用本地 stdio，不加载模型。连接计数使用固定 SDK 版本的内部进程创建入口，升级 SDK 后应重新检查该入口。

```powershell
$common = @('run', '--isolated', '--no-project', '--no-config', '--no-env-file',
  '--python', '.venv/Scripts/python.exe', '--cache-dir', "$env:TEMP\relyassist-transport-audit",
  '--with', 'langgraph==1.2.24', '--with', 'langgraph-prebuilt==1.1.3', '--with', 'langchain-core==1.8.5')
uv @common --with langchain-mcp-adapters==0.3.2 --with mcp==1.30.0 python -I -B -X utf8 scripts/compare_mcp_adapters.py
uv @common --with 'langchain[mcp]==1.5.3' --with fastmcp==4.2.10 --with mcp==2.3.0 python -I -B -X utf8 scripts/compare_mcp_adapters.py --current
```

[实验脚本](../scripts/compare_mcp_adapters.py)将结果以 JSON 打印到标准输出，不覆盖原始证据。可参阅[项目工具的权限、生命周期与回归测试](mcp-registry.md)。
