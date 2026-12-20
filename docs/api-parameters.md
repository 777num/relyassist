# 本地 API 参数核验

**结论**　在四个固定的 LangGraph 安装环境中，各检查相同的 10 个函数或方法。40 个组合里，38 个有可比较的定义，工具给出的有序参数名与对应解释器的 `inspect.signature` 全部一致。余下 2 个在该导入位置没有定义，工具均返回澄清。

[逐项原始记录](evidence/api-parameters.json)包含工具结果、独立参考结果、安装版本、锁定版本、源码行号与本次核验的代码哈希。另见[离线核验脚本](../scripts/verify_api_parameters.py)和[签名工具原理](mcp-signature.md)。

## 为什么要测

`uv.lock` 能告诉我们 RelyQuery Agent 锁定了 LangGraph 1.0.5，RelyAssist 锁定了 1.2.24。两者都是 1.x，但用户提问“我的 interrupt 可以直接声明返回值结构吗”时，仅看大版本或通用文档不足以判断具体项目的显式参数。

| 检查项 | 0.2.0 | 0.6.6 | 1.0.5 | 1.2.24 |
| --- | --- | --- | --- | --- |
| `StateGraph.__init__` 的上下文配置 | `config_schema` | `context_schema` | `context_schema` | `context_schema` |
| `StateGraph.add_node` 是否显式声明 `timeout` | 否 | 否 | 否 | 是 |
| `Pregel.invoke` 是否显式声明 `version` | 否 | 否 | 否 | 是 |
| `langgraph.types.interrupt` 的参数 | 此位置不可用 | `value` | `value` | `value, response_schema` |

工具提供定位到安装包源码的参数证据。带 `**kwargs` 的函数还可能处理其他名称，未显式列出某个名字不能证明调用会抛异常。没有为锁文件人为设定“参数识别率 0%”，也没有推断检索、生成或代码可运行率的提升。

## 样本与评分

| 项目 | LangGraph 版本 | 适用 | 有序参数名完全一致 | 不适用且澄清 |
| --- | --- | ---: | ---: | ---: |
| lg020 | 0.2.0 | 8 | 8 | 2 |
| lg066 | 0.6.6 | 10 | 10 | 0 |
| RelyQuery Agent | 1.0.5 | 10 | 10 | 0 |
| RelyAssist | 1.2.24 | 10 | 10 | 0 |
| 合计 | 4 个版本 | 38 | 38 | 2 |

- 每个环境的 10 个检查项包括 `StateGraph` 的 `__init__`、`add_node`、`add_edge`、`compile`，`Pregel` 的 `invoke`、`ainvoke`、`stream`、`astream`，以及 `langgraph.types` 的 `interrupt` 和 `Send.__init__`。构造函数别名不重复计数。
- **候选结果**来自真实的 stdio 进程。宿主通过 `MCPRegistry` 发现 `inspect_api_signature` 并传入符号名，工具只静态读取发行包元数据和 Python AST。
- **对照结果**来自各自安装环境的解释器，独立导入固定的 LangGraph 库符号，调用 `inspect.signature` 获取参数列表。对照侧只在可信环境离线执行，线上工具没有导入待检查库的权限需求。
- **一项通过**要求工具返回静态签名证据、安装值和锁定值均符合预期，且所有参数名与顺序完全相同。保留 `self` 和可变参数名。未比较类型注解、默认值、参数种类及装饰器实际行为。
- 0.2.0 中 `langgraph.types` 导入位置不可用，对应两项只能按缺失处理。是否可从其他模块导入同名对象未作验证。不存在的 API 必须返回 `symbol_not_found`，不能混入成功分母。
- **补充检查单列**。装饰器生成的 `Command` 构造函数缺少普通的源码函数定义。工具报告已知字段，三个可用环境的字段名和顺序均匹配，另一个环境返回澄清。此组 4 项未计入上表。

## 复跑

从 RelyAssist 目录执行。脚本要求本地已有相同布局的四套可信虚拟环境，另外三个目录分别在 `../relyquery-agent` 和 `../output/relyassist-version-case/{lg020,lg066}`。脚本会更新本页链接的 JSON。不要对来历未知的虚拟环境运行独立对照。

```powershell
.\.venv\Scripts\python.exe -I -B scripts/verify_api_parameters.py
```

对照进程以 `-I -B -S` 启动，跳过用户路径与 .pth 启动脚本，仅附加对应虚拟环境的安装目录，在临时目录运行。传入的环境变量只保留系统与临时目录所需项。实验没有执行项目图、导入业务模块、请求模型或测试模型选工具的能力。
