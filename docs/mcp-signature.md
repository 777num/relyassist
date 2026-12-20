# 检查本地 LangGraph API 的参数

开发者在旧项目中照着新版示例写了 `StateGraph(..., context_schema=Context)`，想知道当前目录的安装包是否声明了这个参数。此时可以查看本地静态定义，特别是文档只覆盖一个大版本、和本地代码无法一一对应的时候。

## 配置边界

在 RelyAssist 仓库执行以下命令可以手动启动 stdio 服务。正常接入由宿主启动，选定待检查的项目，使用安装了 RelyAssist 的 Python 解释器。宿主发送 JSON-RPC 消息，终端不会出现交互式提示。

```powershell
.\.venv\Scripts\python.exe -I -B -m relyassist.signature_server --project (Resolve-Path .).Path
```

调用 `inspect_api_signature` 的示例参数如下。

```json
{"symbol": "StateGraph.__init__", "package": "langgraph"}
```

工具通过固定的枚举和文件映射支持 `StateGraph` 构造函数及 `add_node`、`add_edge`、`compile`，`Pregel` 的 `invoke`、`ainvoke`、`stream`、`astream`，以及 `interrupt`、`Send.__init__` 和 `Command`。最后一个只列出已知的类字段，返回 `reason=declared_fields` 和空签名，不能据此认定装饰器实际生成的构造函数。

## 证据如何判断

1. 从选中项目的 `.venv/Lib/site-packages` 或 `.venv/lib/python3.x/site-packages` 定位 LangGraph。要求发行包元数据唯一，名称与版本相符。每次调用重新检查，未启用跨次缓存。
2. 核对清单，分别返回 `installed_version`、`locked_version` 与 `declared_pin`。后者是无条件主依赖中可确定的精确声明。若数值不一致，返回警告。存在冲突时应确认目标环境，避免将本地代码的结论用于其他版本。
3. 读取固定模块并解析 Python AST，略过重载声明，保留参数顺序、位置限制和关键字限制。隐藏注解，将大多数默认值替换为 `...`。返回相对于安装目录的文件位置 `source`、行号 `line` 和参数列表 `parameters`。
4. 读不到唯一的发行包或函数定义时返回 `clarification`。文件越界、过大、语法不支持或元数据异常时返回错误。函数含有 `**kwargs` 时，某个名字没单独出现也不能直接断言运行时会拒绝它。

服务不会导入目标项目、执行模块、求值默认值或读取用户指定的任意符号路径。元数据与源码单文件上限分别为 128 KiB 和 512 KiB。路径检查拒绝重定向的虚拟环境及源码。请使用可信、没有并发替换的项目目录。该进程没有操作系统级沙箱，工具也没有验证安装包签名、解释器选择、猴子补丁和运行时行为。所有响应保持 `runtime_verified=false`。

## 本地实测

在四个本地环境对同一个 `StateGraph.__init__` 进行静态检查，锁定值和发行包元数据均一致。以下行号指安装包的 `langgraph/graph/state.py`。

| 环境 | 发行包版本 | 定义行 | 显式参数 |
| --- | --- | ---: | --- |
| 旧版实验项目 | 0.2.0 | 127 | `config_schema` |
| 新版实验项目 | 0.6.6 | 187 | `context_schema` |
| RelyQuery Agent | 1.0.5 | 196 | `context_schema` |
| RelyAssist | 1.2.24 | 216 | `context_schema` |

这四个样本验证了静态读取能力。是否能在具体环境执行仍需单独验证。[工具实现](../src/relyassist/signature_server.py)和[测试代码](../tests/test_signature_server.py)包含绝对路径约束、真实 stdio、重载、多发行包、安装版本冲突、默认值脱敏和文件异常等检查。

```powershell
.\.venv\Scripts\python.exe -I -B -m pytest tests/test_signature_server.py
```

### 经动态注册表复核

本机四个目录各启动一个独立 stdio 会话，通过工具发现获取函数名，再依次检查三个符号。12 次调用都取得了安装版本对应的静态定义。每个目录额外给参数塞入一次 `project_path`，4 次均在宿主侧被拒绝。计数只覆盖发现、调用、版本与指定参数检查，没有调用付费模型。

从 RelyAssist 仓库运行以下 PowerShell 命令。后面三个目录属于本地实验环境，换机器时需要替换为实际项目及预期版本。

```powershell
@'
import asyncio, json, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from relyassist.mcp_registry import MCPRegistry

async def verify():
    projects = {
        ".": "1.2.24",
        "../relyquery-agent": "1.0.5",
        "../output/relyassist-version-case/lg020": "0.2.0",
        "../output/relyassist-version-case/lg066": "0.6.6",
    }
    with TemporaryDirectory() as temp:
        config = Path(temp) / "servers.json"
        for folder, version in projects.items():
            project = Path(folder).resolve(strict=True)
            server = {
                "name": "sig", "command": sys.executable, "project": str(project),
                "args": ["-I", "-B", "-m", "relyassist.signature_server", "--project", "{project}"],
                "tools": ["inspect_api_signature"],
            }
            config.write_text(json.dumps({"servers": [server]}), encoding="utf-8")
            async with MCPRegistry(config, [project], str(project)) as registry:
                tool, = registry.tools
                name = tool["function"]["name"]
                for symbol in ("StateGraph.__init__", "StateGraph.add_node", "Pregel.invoke"):
                    result = await registry.call(name, {"symbol": symbol})
                    assert result.ok and result.data["reason"] == "ast_signature"
                    assert result.data["installed_version"] == version
                    if symbol == "StateGraph.__init__":
                        key = "config_schema" if version == "0.2.0" else "context_schema"
                        assert key in result.data["parameters"]
                    print(project.name, version, symbol, result.data["line"])
                bad = await registry.call(name, {"symbol": "StateGraph", "project_path": "/"})
                assert not bad.ok and bad.error_code == "INVALID_TOOL_ARGUMENTS"

asyncio.run(verify())
'@ | .\.venv\Scripts\python.exe -I -B -
```
