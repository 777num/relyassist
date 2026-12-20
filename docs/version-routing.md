# MCP 版本决策与回归

**复现的问题**　第一轮从 `uv.lock` 读到 LangGraph 0.6.6，第二轮删除锁文件，只保留 `langgraph` 声明。旧逻辑会继续报告锁定版本为 0.6.6，并返回该版本的引用。同样的错误会出现在清单解析失败、出现多份平台解析结果或工具超时后。另一类错误出现在声明为 `langgraph==0.2.0` 且无锁的项目上，旧逻辑未约束检索，返回的引用全是 0.6.6。

## 处理方式

每轮重新构建环境。会话只继承同目录、同包的用户指定目标。上轮 MCP 的锁版本、依赖清单和错误信息不参与下一轮判断。准备阶段取得的一次读取结果供同轮模型补查复用，避免用户修改文件后出现同一回答中两套证据。模型重复请求仍占用工具预算。

| 证据 | 动作 |
| --- | --- |
| 用户指定目标，或同目录同包的明确目标仍有效 | 按目标过滤快照，项目记录不一致或读取失败时显示警告 |
| 当前锁只有一个解析版本，且与无条件声明无冲突 | 用锁版本过滤 |
| 无目标包锁记录，主依赖中有唯一精确 `==` 声明，其他声明也允许该值 | 暂用声明版本过滤，同时提示未验证实际安装版本 |
| 已选目录，无指定目标，出现冲突、多版本、缺包、仅有范围或工具失败 | 在检索前澄清，不产生引用，不调用模型。用户可只回复 `0.2.0` 继续原问题 |
| 未选目录，无指定目标 | 保留原有快照浏览方式，版本未知时给出适用范围提示 |

精确声明只从 `project.dependencies` 或 `requirements.txt` 选取。通配符、环境条件、可选依赖组、直接 URL 均不能单独确定检索版本。服务不替用户选择平台，不执行项目代码，也不检查虚拟环境。该检查只比对声明和锁结果，无法证明整个锁文件最新。

排查时查看响应和 trace 的 `environment`。例如用户指定 0.2.0 而锁为 0.6.6 时，`version` 是 0.2.0，`version_source` 是 `current_request`，`locked_version` 是 0.6.6。字段 `version_reason` 描述本轮项目证据，如 `lockfile`、`lock_conflict`、`multiple_resolutions` 或 `tool_error`。工具失败另记 `mcp_error_code`，实际运行环境始终标为 `runtime_verified=false`。

## 同一批场景的前后对比

| 判定 | 修改前 | 修改后 |
| --- | ---: | ---: |
| 无可靠目标时发出澄清且无引用 | 0/9 | 9/9 |
| 有明确目标时，回答状态、引用范围、目标和锁证据均正确 | 4/7 | 7/7 |
| 完整场景通过数 | 4/16 | 16/16 |

每个场景按末轮计一次，首轮只用于建立上下文。须同时匹配目标版本、单一锁记录或其缺失、回答状态和返回引用的版本范围。故障场景还要求无残留依赖且有警告。例如 `explicit-after-timeout` 在旧版已经检索到指定的 0.2.0，但仍携带上轮 0.6.6 的锁证据，因此判为失败。

这是针对已知故障自建的离线回归集。用同一个问题固定检索意图，改变临时依赖文件、上下文和用户目标。使用实际 LangGraph、SQLite、固定官方资料和复用的 stdio MCP 连接。两组超时在末轮注入 `MCP_TIMEOUT` 结果，另测 SDK 超时错误映射。这里不测真实网络时延、模型回答准确率或线上故障发生率。

原始记录见[修改前](evidence/version-routing-before.json)与[修改后](evidence/version-routing-after.json)。两份报告记录了相同的测试脚本和语料 SHA-256。运行以下命令可检查当前实现并输出逐例结果。

```powershell
uv run --frozen pytest tests/test_version_binding.py tests/test_version_policy.py tests/test_mcp.py tests/test_tools.py tests/test_api.py
uv run --frozen python tests/test_version_binding.py
```

实现入口包括[声明与锁文件解析](../src/relyassist/environment.py)、[MCP 结果分类](../src/relyassist/mcp_client.py)、[版本决策](../src/relyassist/version_binding.py)和[检索前处理](../src/relyassist/runtime.py)。[回归脚本](../tests/test_version_binding.py)独立于[补充边界测试](../tests/test_version_policy.py)，后者不计入 16 个场景。
