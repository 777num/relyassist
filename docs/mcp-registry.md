# 在 RelyAssist 中接入项目工具

开发者的项目可能需要不同的工具。这里把工具的启用范围、启动命令和允许名称交给部署者配置。模型获得当轮可用的函数定义，只能提出函数名和业务参数。已有的本地检索与清单解析仍可独立使用。

## 示例

将下面的 JSON 存为可信目录中的 `mcp-tools.json`。将示例路径替换为自己的绝对路径。`command` 是安装了 RelyAssist 与 MCP SDK 的解释器，`project` 是要检查的项目。不要使用待分析项目提供的可执行程序、配置或虚拟环境启动服务。仅当项目本身可信时才让部署目录与项目目录重合。

```json
{
  "servers": [
    {
      "name": "local",
      "project": "C:/work/relyquery-agent",
      "command": "C:/work/relyassist/.venv/Scripts/python.exe",
      "args": ["-I", "-B", "-m", "relyassist.signature_server", "--project", "{project}"],
      "tools": ["inspect_api_signature"],
      "timeout": 10
    }
  ]
}
```

在 RelyAssist 仓库下设置当前 PowerShell 会话的配置并启动服务。

```powershell
$env:RELYASSIST_MCP_CONFIG = 'C:/work/relyassist/.relyassist/mcp-tools.json'
$env:RELYASSIST_PROJECT_ROOTS = 'C:/work/relyquery-agent'
.\.venv\Scripts\relyassist.exe serve --port 8000
```

项目路径须选中配置中的项目。检查 [签名工具](mcp-signature.md) 时，可询问“LangGraph 的 StateGraph 构造函数在本项目安装包中是否显式声明了 context_schema？”。实际调用与否取决于使用的工作流和模型。要单独验证发现与调用，可以从仓库根目录用以下脚本执行一次确定性检查。它读取上例的 JSON，不使用模型。

```powershell
@'
import asyncio
import os
from pathlib import Path
from relyassist.mcp_registry import MCPRegistry

async def check():
    config = Path(os.environ["RELYASSIST_MCP_CONFIG"])
    project = Path(os.environ["RELYASSIST_PROJECT_ROOTS"])
    async with MCPRegistry(config, [project], str(project)) as registry:
        names = [tool["function"]["name"] for tool in registry.tools]
        print(names, registry.warnings)
        name = "mcp__local__inspect_api_signature"
        assert name in names
        result = await registry.call(name, {"symbol": "StateGraph.__init__"})
        assert result.ok, result.error_code
        print(result.data)

asyncio.run(check())
'@ | .\.venv\Scripts\python.exe -I -B -X utf8 -
```

`result.ok` 表示工具成功返回了可读取的结构。仍要看 `data.status` 与 `runtime_verified`，检查安装包和目标版本是否一致。签名只能证明静态定义，不能证明某段代码会成功运行。

## 工具如何进入一轮对话

1. 每次新建[注册表](../src/relyassist/mcp_registry.py)时重读配置。只有选中目录位于授权根内且与服务器绑定的真实目录完全相同，才允许启动。省略配置或未选择项目时工具集为空。
2. 每个条目提供独立的命名空间和工具白名单。服务器从可信可执行文件所在目录启动，参数列表中唯一的 `{project}` 由宿主替换。SDK 继承必要平台变量，宿主不复制完整环境、模型密钥或配置中的任意环境变量。
3. 完成 MCP 协议协商后遍历 `tools/list` 的分页结果。取白名单、有明确只读声明、无破坏性声明、输入为对象且通过本地校验的工具交集。对两台服务器上的同名工具，分别以 `mcp__服务器名__工具名` 注册。相同项目中重复的服务器名全部跳过，避免覆盖。
4. 工具描述与 JSON Schema 转为模型函数定义。收到调用后，按注册表精确查找原服务器和原工具名，校验参数，再发出 `tools/call`。禁止未声明的顶层字段、路径与启动控制字段、远程 Schema 引用。仅接受结构化对象输出。
5. 在当轮重用连接和路由，退出上下文时按相反顺序关闭客户端。下一轮重新发现。当前没有跨轮连接池或工具热更新订阅。增加服务器通常要改配置和权限；新增结果若需进入专门的引用或决策逻辑，还要定义相应的证据处理规则。

## 限制与验证

| 项目 | 当前策略 |
| --- | --- |
| 配置 | 至多 64 KiB、32 个条目，单个项目每轮至多尝试 4 个服务 |
| 工具发现 | 每服务最多 8 页，合计最多 16 个工具，公开名称不超过 64 个字符 |
| 单工具 | 输入 Schema 与参数各至多 4 KiB，说明最多 768 字符，结构化结果至多 8 KiB |
| 超时 | 每服务发现、单次调用各自默认 10 秒，可配置 0.1–30 秒。服务依次启动，关闭进程另需时间 |
| 错误 | 配置与发现失败产生告警。调用返回可区分的参数、权限、超时、传输、结果格式及超限错误 |

上述字节上限按序列化后的 UTF-8 内容计算，结果限制发生在 SDK 接收之后。只读提示和参数校验无法约束恶意进程。配置、工具描述、程序及其依赖须来自可信来源，进程仍拥有部署账号的权限。只在本地单用户部署验证了 stdio，没有远程传输、租户授权或系统级沙箱。

[回归测试](../tests/test_mcp_registry.py)通过两个真实子进程提供可控的协议响应。测试比较同名工具的实际调用去向、权限过滤、配置刷新、分页异常、无效 Schema、参数拒绝、结果超限及超时后的其他服务可用性。取消和并发测试检查子进程退出状态及同名路由的项目隔离。这些是协议和生命周期检查，不代表模型选工具的准确率。

```powershell
.\.venv\Scripts\python.exe -I -B -m pytest tests/test_mcp_registry.py
```

外部助手调用 RelyAssist 自己的版本文档检索工具，请参见[项目文档工具](mcp-project.md)。该用法与这里接收多个服务的角色不同。
