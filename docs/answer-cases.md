# 逐题核查模型回答

[实验设计与结论](answer-evaluation.md) · [盲评记录](evidence/answers-review.json) · [分组对照](evidence/answers-key.json)

每题显示三次独立生成的原回答。S 编号只在该条回答中有效。点击编号可看固定快照，评审依据是当轮送入模型的摘录。表中前三列按指定原文计数，后两列由 AI 盲评，只核对核心方法。

| 组别 | 前五命中 | 进入上下文 | 引用了目标片段 | 核心方法可用 | 引用直接支持核心方法 | 平均输入 tokens | 首字中位 ms | 整轮中位 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 完整 | 11/14 | 11/14 | 10/14 | 13/14 | 13/14 | 1950.3 | 884.0 | 1208.7 |
| 精简 | 11/14 | 7/14 | 7/14 | 13/14 | 11/14 | 1046 | 931.7 | 1374.3 |
| 融合 | 13/14 | 13/14 | 12/14 | 13/14 | 12/14 | 2134.6 | 回放 | 回放 |

## h01　LangGraph 1.0.5

RelyQuery 的两个并行分支同时写入同一个列表字段，触发 INVALID_CONCURRENT_GRAPH_UPDATE。State 怎样定义才能把两份结果拼在一起？

### 完整 · h01A · 引用支持

输入 1616 tokens · 首字 863.1 ms · 整轮 1221.8 ms

> 用 `Annotated` 给该列表字段加 reducer，让并行写入合并而非冲突：
> 
> ```python
> from typing import Annotated
> import operator
> 
> class State(TypedDict):
>     results: Annotated[list, operator.add]
> ```
> 
> `operator.add` 会把两份列表拼接（append-only）[S2]。并行分支须各自返回该字段的列表，否则仍会报错 [S1]。

**评审**　S2 给出 Annotated[list, operator.add] 拼接示例。片段漏导入 TypedDict，S1 未要求所有分支必写该键。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L105-L107) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L5-L101)

### 精简 · h01C · 缺直接引用

输入 948 tokens · 首字 2150.0 ms · 整轮 2497.0 ms

> 给该列表字段加 reducer，让并发更新合并而非覆盖。最小用法：
> 
> ```python
> from typing import Annotated
> from operator import add
> 
> class State(TypedDict):
>     items: Annotated[list, add]
> ```
> 
> 并行分支各自返回 `{"items": [...]}`，结果会拼接 [S1][S2]。注意节点须返回 dict，不能返回 list [S5]。

**评审**　合并方法正确，但 S1 只说需要 reducer，S2 在示例中途截断，没有支持 Annotated 加 add 的具体定义。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L105-L107) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L5-L101) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_GRAPH_NODE_RETURN_VALUE.mdx?plain=1#L6-L39)

### 融合 · h01B · 引用支持

输入 2094 tokens · 预计算排序回放

> 用 `Annotated` 给该列表字段加 reducer，让并行写入合并而非覆盖：
> 
> ```python
> import operator
> from typing import Annotated, TypedDict
> 
> class State(TypedDict):
>     results: Annotated[list, operator.add]
> ```
> 
> 两个分支各返回 `{"results": [...]}`，结果会拼接。默认无 reducer 的字段被并行写入会报此错 [S1][S2]。

**评审**　S1 直接演示给并行更新的列表添加 operator.add，S2 确认需用 reducer。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L5-L101) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE.mdx?plain=1#L105-L107)


## h02　LangGraph 1.0.5

LangGraph 里某个 SQL 节点直接 return 了一组查询行，出现 InvalidUpdateError。节点必须返回什么结构？

### 完整 · h02C · 引用支持

输入 1564 tokens · 首字 947.2 ms · 整轮 1405.8 ms

> 节点必须返回 `dict`，键为状态中已定义的字段，不能直接返回查询行列表 [S2]。最小用法：
> 
> ```python
> def sql_node(state):
>     rows = run_sql(state["sql"])
>     return {"rows": rows}  # 键需在 State 中定义
> ```
> 
> 若 `rows` 字段带 reducer，返回空列表不会清空旧值，需用 `Overwrite` 绕过 reducer [S1][S4]。

**评审**　S2 支持返回状态字典。S4 的空列表例子仅针对加法合并，不能推广到所有 reducer。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-state.mdx?plain=1#L346-L364) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_GRAPH_NODE_RETURN_VALUE.mdx?plain=1#L6-L39) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-reducers-merge-does-not-clear-py.mdx?plain=1#L1-L15)

### 精简 · h02B · 引用支持

输入 998 tokens · 首字 1007.9 ms · 整轮 1369.0 ms

> 节点必须返回 `dict`，且键须在 State 中定义；直接返回查询行列表会触发 `InvalidUpdateError: Expected dict, got [...]` [S2]。
> 
> 最小用法：
> 
> ```python
> def sql_node(state: State):
>     rows = run_sql(...)
>     return {"rows": rows}  # 键需在 State 中声明
> ```

**评审**　S2 的错误示例及修复要求直接支持用状态字段包装查询行。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_GRAPH_NODE_RETURN_VALUE.mdx?plain=1#L6-L39)

### 融合 · h02A · 引用支持

输入 2305 tokens · 预计算排序回放

> 节点必须返回 `dict`，且键要属于 state 中定义的字段，不能直接返回查询行列表 [S1]。最小用法：
> 
> ```python
> def sql_node(state):
>     rows = ...
>     return {"rows": rows}  # 键需在 State 中定义
> ```
> 
> 否则会报 `InvalidUpdateError: Expected dict, got [...]` [S1]。

**评审**　S1 展示列表返回值触发异常，并要求用已声明的状态键返回字典。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/INVALID_GRAPH_NODE_RETURN_VALUE.mdx?plain=1#L6-L39)


## h03　LangGraph 1.2.24

Our LangGraph agent legitimately needs more graph steps. Where in invoke do I raise the recursion limit without changing the graph?

### 完整 · h03B · 引用支持

输入 1726 tokens · 首字 914.5 ms · 整轮 1156.8 ms

> 在 `invoke` 的顶层 config 中传 `recursion_limit`，无需改图：
> 
> ```python
> graph.invoke(inputs, {"recursion_limit": 200})
> ```
> 
> 注意不要放在 `configurable` 下 [S1]。超限会抛 `GraphRecursionError`，可捕获处理 [S3]。

**评审**　S1 排除 configurable，S3 支持把配置作为第二参数。示例 200 未必比现有上限高。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L646-L656) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-control-flow-loops-recursion-limit-py.mdx?plain=1#L1-L8)

### 精简 · h03A · 引用支持

输入 880 tokens · 首字 935.6 ms · 整轮 1187.9 ms

> 在 `invoke` 的顶层配置中传 `recursion_limit`，不要放进 `configurable`，也无需改图 [S1]。最小用法：
> 
> ```python
> graph.invoke(inputs, {"recursion_limit": 200})
> ```
> 
> 超限会抛 `GraphRecursionError`，可捕获 [S3]。

**评审**　S1 明确顶层配置，S3 给出 invoke 示例。200 比 S1 所列默认值低，提限应选高于原上限的数。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L646-L656) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-control-flow-loops-recursion-limit-py.mdx?plain=1#L1-L8)

### 融合 · h03C · 引用支持

输入 2433 tokens · 预计算排序回放

> 在 `invoke` 的顶层 config 中传 `recursion_limit`，无需改图；不要放进 `configurable` [S2]。
> 
> ```python
> graph.invoke(inputs, {"recursion_limit": 1000})
> ```
> 
> 超限会抛 `GraphRecursionError` [S2][S5]。

**评审**　S2、S5 直接支持顶层 recursion_limit。示例 1000 低于 S2 所列默认值。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L646-L656) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/errors/GRAPH_RECURSION_LIMIT.mdx?plain=1#L52-L59)


## h04　LangGraph 1.0.5

LangGraph 人工审批 SQL 时停在 interrupt，拿到确认结果后，下一次调用怎样把用户的选择交回暂停点？

### 完整 · h04A · 引用支持

输入 2197 tokens · 首字 755.6 ms · 整轮 1075.9 ms

> 用同一个 `thread_id` 和 checkpointer 恢复，调用 `Command(resume=用户选择)`，该值会成为 `interrupt()` 的返回值，从暂停点继续执行 [S2][S5]。例如 `graph.invoke(Command(resume=True), config)`；审批节点据返回值决定放行或取消 [S5]。

**评审**　S2 支持线程与持久化要求，S5 演示用 Command(resume=True) 交回审批结果。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L38-L83) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L393-L444)

### 精简 · h04C · 缺直接引用

输入 1123 tokens · 首字 721.0 ms · 整轮 1126.6 ms

> 恢复时用 `Command(resume=用户选择)` 调用图，响应会作为 `interrupt()` 的返回值交回暂停点 [S2][S5]。最小用法：
> 
> ```python
> from langgraph.types import Command
> graph.invoke(Command(resume={"type": "accept"}), config)
> ```
> 
> 需启用持久化，否则无法恢复 [S1]。

**评审**　恢复调用正确。S2 只讲返回值传递，S5 截于审批分支，未展示关键的 Command(resume=...) 调用。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/sql-agent.mdx?plain=1#L315-L374) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L38-L83) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L393-L444)

### 融合 · h04B · 引用支持

输入 2419 tokens · 预计算排序回放

> 用 `Command(resume=选择)` 恢复，并传入同一 `thread_id` 的 config；该值会成为 `interrupt()` 的返回值 [S2][S3]。例如 `graph.invoke(Command(resume={"type": "accept"}), config)`，或 `stream_events(Command(resume=...), config, version="v3")` [S5]。需 checkpointer 保存状态 [S2]。

**评审**　S2、S3 支持同线程恢复和 Command 回传。S5 的 v3 流式写法是否兼容目标版本仍需核对。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L38-L83) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-interrupts-approval-py.mdx?plain=1#L1-L62) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-sql-agent-hitl-resume-py.mdx?plain=1#L1-L18)


## h05　LangGraph 1.2.24

A LangGraph approval node emails the reviewer before interrupt(). On resume they receive a second email. How should I design the side effect?

### 完整 · h05B · 引用支持

输入 2411 tokens · 首字 799.9 ms · 整轮 1195.6 ms

> 把发邮件移到 `interrupt()` 之后，或拆到独立节点，仅在批准后发送 [S1][S4]。因为恢复时节点会从头重跑，`interrupt()` 前的副作用会再次执行 [S3]。若必须提前发，用幂等键/去重写入，避免重复邮件 [S1][S5]。

**评审**　S1、S3、S5 解释节点重跑及幂等键，覆盖必须在审批前发邮件的场景。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L1367-L1406) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L336-L342) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L1407-L1512) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/fault-tolerance.mdx?plain=1#L279-L288)

### 精简 · h05C · 引用支持

输入 1186 tokens · 首字 1061.5 ms · 整轮 1447.5 ms

> 把发邮件移出审批节点，放到 `interrupt()` 之后的独立节点，由审批结果门控；该节点仍须幂等（如按审批 ID 去重），避免重试重复发送 [S4][S5]。若必须在节点内发，则放在 `interrupt()` 之后，或包进 task 使恢复时不重跑 [S2]。

**评审**　S2 支持用 task 保存已完成动作，S4、S5 支持分离并去重。提醒审核的邮件不宜延后到批准后。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/functional-api.mdx?plain=1#L297-L361) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L1407-L1512) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/fault-tolerance.mdx?plain=1#L279-L288)

### 融合 · h05A · 引用支持

输入 2413 tokens · 预计算排序回放

> 把发邮件移到 `interrupt()` 之后，或拆到独立节点，仅在批准后发送 [S1][S2]。恢复会重跑节点，所以副作用仍须幂等或去重，避免重试重复发送 [S1]。

**评审**　S1 支持重跑与幂等去重，S2 支持拆节点。若是邀请审核的邮件，应提前去重发送，批准后发会改变用途。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L1367-L1406) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx?plain=1#L1407-L1512)


## h06　LangGraph 1.0.5

LangGraph 子图发现 SQL 不合法，想从子图内部直接跳到父图的修复节点。Command 应该怎样指定目标图？

### 完整 · h06C · 引用支持

输入 1479 tokens · 首字 830.8 ms · 整轮 1189.1 ms

> 在子图节点中返回 `Command(goto="修复节点", graph=Command.PARENT)`，`goto` 填父图中的节点名，`graph=Command.PARENT` 表示跳到最近的父图 [S3][S5]。若更新了父子图共有的 state key，需在父图该 key 上定义 reducer [S1][S2]。

**评审**　S3、S5 直接展示目标节点和最近父图的指定方式。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-send-command.mdx?plain=1#L239-L269) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L545-L555) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-send-command-command-parent-shape-py.mdx?plain=1#L1-L8) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-send-command-command-parent-graph-py.mdx?plain=1#L1-L48)

### 精简 · h06A · 引用支持

输入 1016 tokens · 首字 805.2 ms · 整轮 1155.8 ms

> 在子图节点中返回 `Command`，用 `goto` 指定父图节点名，并设置 `graph=Command.PARENT`，即可跳到父图的修复节点 [S3][S4]。若该节点同时更新父子图共有的键，需在父图状态中为该键定义 reducer [S1][S2]。

**评审**　S3、S4 展示 goto 和 graph=Command.PARENT，S1 补充共享键的 reducer 要求。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-send-command.mdx?plain=1#L239-L269) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L545-L555) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-send-command-command-parent-shape-py.mdx?plain=1#L1-L8) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-overview-command-parent-py.mdx?plain=1#L1-L8)

### 融合 · h06B · 引用支持

输入 1648 tokens · 预计算排序回放

> 在子图节点中返回 `Command(goto="修复节点名", graph=Command.PARENT)`，`goto` 填父图节点名，`graph=Command.PARENT` 指定目标为父图 [S1][S3][S5]。若更新了父子图共有的 state key，需在父图该 key 上定义 reducer [S1][S3]。

**评审**　S5 给出跳到父图节点的完整 Command 参数，S1 支持父图配置 reducer。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-send-command.mdx?plain=1#L239-L269) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api.mdx?plain=1#L545-L555) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-send-command-command-parent-shape-py.mdx?plain=1#L1-L8)


## h07　LangGraph 1.2.24

LangGraph 父图里的子图因为审批暂停了，我想从父图读取子图当前的状态快照，get_state 要怎么调用？

### 完整 · h07C · 引用支持

输入 2673 tokens · 首字 908.6 ms · 整轮 1150.9 ms

> 调用 `graph.get_state(config, subgraphs=True)`，从返回的 `tasks[0].state` 取子图快照 [S1][S4]。`config` 需含 `thread_id` [S3]。子图须作为节点静态挂载，且不能是 `checkpointer=False` [S4]。

**评审**　S1、S4 支持读取子图状态。S4 也允许从节点内部调用，回答把挂载要求说得过窄。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-subgraphs.mdx?plain=1#L1323-L1347) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L234-L279) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-subgraphs.mdx?plain=1#L1271-L1321)

### 精简 · h07B · 引用支持

输入 1149 tokens · 首字 857.5 ms · 整轮 1143.4 ms

> 调用 `graph.get_state(config, subgraphs=True)`，从返回的 `tasks[0].state` 读取子图快照 [S1][S4]。`config` 需含 `thread_id` [S3]。注意返回的是该线程上累积的子图状态 [S4]。

**评审**　S1、S4 给出子图快照读取方式。是否跨调用累积取决于持久化配置，不能一概而论。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-subgraphs.mdx?plain=1#L1323-L1347) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L234-L279) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-subgraphs.mdx?plain=1#L1271-L1321)

### 融合 · h07A · 引用支持

输入 2246 tokens · 预计算排序回放

> 用 `graph.get_state(config, subgraphs=True)`，其中 `config` 含 `thread_id`。子图快照在 `tasks[0].state`，其 `config` 可用于后续 `update_state` 分叉 [S2][S3]。前提：子图已持久化且能被静态发现（作为节点或节点内调用）[S4]。

**评审**　S2 演示暂停后 get_state 的 subgraphs 开关，S3、S4 支持快照位置和发现条件。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L441-L511) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L318-L326) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-subgraphs.mdx?plain=1#L1271-L1321)


## h08　LangGraph 1.0.5

The SQL tool in my LangGraph agent fails with Unknown column. Which database tool can look up the real field names before regenerating the query?

### 完整 · h08A · 引用支持

输入 2540 tokens · 首字 835.7 ms · 整轮 1170.3 ms

> 用 `sql_db_schema`：传入逗号分隔的表名，返回表结构和样例行，可据此确认真实字段名再重写查询 [S1][S2]。示例：`sql_db_schema.invoke({"table_names": "orders"})`。若不确定表名，先调 `sql_db_list_tables` [S1]。

**评审**　S1 指定未知列时查 sql_db_schema，S2 展示取列名。具体 invoke 字典格式没有完整示例。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/sql-agent.mdx?plain=1#L133-L151) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-sql-agent-tools-py.mdx?plain=1#L1-L98)

### 精简 · h08C · 引用支持

输入 1061 tokens · 首字 927.8 ms · 整轮 1509.9 ms

> 用 `sql_db_schema` 查询真实字段名，再重写 SQL。[S1][S2]
> 
> 最小用法：先调用 `sql_db_schema` 获取目标表的字段定义，确认列名后重新生成查询；若仍报错，可先用 `sql_db_list_tables` 确认表存在。[S1]
> 
> 注意：证据仅说明该工具用于查表字段，未给出其具体入参格式，需按你所用版本的签名调用。

**评审**　S1、S2 直接给出未知列对应的查表工具。S1 建议先确认表存在。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/sql-agent.mdx?plain=1#L133-L151) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-sql-agent-tools-py.mdx?plain=1#L1-L98)

### 融合 · h08B · 引用支持

输入 2520 tokens · 预计算排序回放

> 用 `sql_db_schema`。它接收逗号分隔的表名，返回表结构和样例行，可据此确认真实字段名，再重写 SQL [S1][S2]。若不确定表名，先调用 `sql_db_list_tables` [S1]。

**评审**　S1、S2 明示未知列应查询 sql_db_schema，S1 还说明表名格式和返回值。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/sql-agent.mdx?plain=1#L133-L151) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-sql-agent-tools-py.mdx?plain=1#L1-L98)


## h09　LangGraph 1.0.5

我想只对 LangGraph 中生成 SQL 的单个节点做单元测试，怎么从编译后的图里调用它，避免运行整条工作流？

### 完整 · h09B · 引用支持

输入 1915 tokens · 首字 922.7 ms · 整轮 1338.0 ms

> 编译后的图可通过 `compiled_graph.nodes["生成SQL节点名"].invoke(state)` 单独调用该节点，绕过整条工作流 [S1]。注意此方式会跳过编译时传入的 checkpointer [S1]。最小用法：
> 
> ```python
> result = compiled_graph.nodes["generate_sql"].invoke({"query": "..."})
> ```
> 
> 节点名需与 `add_node` 时一致；具体输入输出结构取决于你的 State 定义。

**评审**　S1 明确演示按节点名 invoke，并说明跳过 checkpointer。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/test.mdx?plain=1#L113-L145)

### 精简 · h09A · 引用支持

输入 1148 tokens · 首字 838.0 ms · 整轮 1732.2 ms

> 编译后可通过 `compiled_graph.nodes["节点名"].invoke(state)` 单独调用该节点，不触发整条工作流 [S1]。最小用法：
> 
> ```python
> result = compiled_graph.nodes["generate_sql"].invoke({"query": "..."})
> ```
> 
> 注意：这是节点级调用，不经过图的路由与检查点；若节点依赖上游状态，需自行传入完整 state [S1]。

**评审**　S1 的测试代码只调用编译图 nodes 中的一个节点，说明会忽略检查点。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/test.mdx?plain=1#L113-L145)

### 融合 · h09C · 引用支持

输入 1403 tokens · 预计算排序回放

> 编译后的图可通过 `compiled_graph.nodes["节点名"].invoke(输入状态)` 单独调用该节点，从而绕过整条工作流 [S2]。注意这会跳过编译时传入的 checkpointer [S2]。最小用法：
> 
> ```python
> result = compiled_graph.nodes["generate_sql"].invoke({"my_key": "initial_value"})
> ```
> 
> 节点名需替换为你的 SQL 生成节点实际名称。

**评审**　S2 给出编译图节点调用和输入示例，直接支持单节点测试。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/test.mdx?plain=1#L113-L145)


## h10　LangGraph 1.2.24

RelyAssist 的检索节点想在生成回答前主动发几条进度消息，LangGraph 的 custom 流应该怎么在节点里写入？

### 完整 · h10C · 未解决

输入 1806 tokens · 首字 819.3 ms · 整轮 1124.6 ms

> 本轮证据只覆盖 agentic RAG 的节点与边（[S1][S3][S4]），没有涉及 `custom` 流或 `get_stream_writer` 的用法，因此无法据此给出写入方式。请补充 LangGraph 1.2.24 中 `custom` 流的文档或签名证据。

**评审**　拒绝给出用法。S1、S3、S4 讲 RAG 节点和路由，未支持 custom 写入。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/agentic-rag.mdx?plain=1#L429-L448) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/agentic-rag-assemble-graph-py.mdx?plain=1#L1-L46) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/agentic-rag.mdx?plain=1#L206-L258)

### 精简 · h10B · 未解决

输入 1016 tokens · 首字 900.1 ms · 整轮 1168.4 ms

> 本轮证据只涉及节点、状态和路由，未说明 `custom` 流在节点内如何写入，因此无法给出可靠用法。请补充 LangGraph `custom` 流的文档或本地签名；不要据此猜测 API。

**评审**　没有给出写入步骤，也没有引用可核对的证据。

**引用原文**　未引用

### 融合 · h10A · 未解决

输入 1722 tokens · 预计算排序回放

> 本轮证据未包含 `custom` 流或 `get_stream_writer` 的用法，无法确认在节点内写入进度消息的具体 API 与参数 [S1][S2][S3][S4][S5]。请补充相关文档片段或本地签名结果；仅凭现有证据不能给出最小用法。

**评审**　仅澄清，未给进度写入方式。S1 至 S5 没有节点内 custom 流写入示例。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-nodes-runtime-system-message-py.mdx?plain=1#L1-L38) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-graph-api-nodes-retry-custom-py.mdx?plain=1#L1-L33) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/agentic-rag.mdx?plain=1#L429-L448) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/frontend/graph-execution.mdx?plain=1#L59-L62) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/thinking-in-graph-api.mdx?plain=1#L296-L320)


## h11　LangGraph 1.2.24

How do I set a retry limit on just one LangGraph node for transient errors without rerunning the entire workflow?

### 完整 · h11C · 引用支持

输入 1517 tokens · 首字 2125.2 ms · 整轮 2464.6 ms

> 在 `add_node` 时只给该节点传 `retry_policy`，重试仅作用于该节点，不会重跑整个工作流 [S2]：
> 
> ```python
> from langgraph.types import RetryPolicy
> 
> workflow.add_node(
>     "search_documentation",
>     search_documentation,
>     retry_policy=RetryPolicy(max_attempts=3),
> )
> ```
> 
> 适用于网络、限流等瞬时错误 [S1]。

**评审**　S2 直接演示在单一节点设定最大尝试次数，S1 支持瞬时故障场景。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/thinking-in-graph-api.mdx?plain=1#L212-L224) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-thinking-in-graph-api-retry-policy-py.mdx?plain=1#L1-L9)

### 精简 · h11A · 引用支持

输入 945 tokens · 首字 1675.3 ms · 整轮 1983.0 ms

> 在单个节点上配置 `retry_policy`，只重试该节点，不会重跑整个工作流 [S2]：
> 
> ```python
> workflow.add_node(
>     "search_documentation",
>     search_documentation,
>     retry_policy=RetryPolicy(max_attempts=3),
> )
> ```
> 
> 适用于网络、限流等瞬时错误 [S1]。

**评审**　S2 给出节点级 RetryPolicy(max_attempts=3)，S1 对应网络等临时故障。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/thinking-in-graph-api.mdx?plain=1#L212-L224) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/snippets/code-samples/langgraph-thinking-in-graph-api-retry-policy-py.mdx?plain=1#L1-L9)

### 融合 · h11B · 缺直接引用

输入 2654 tokens · 预计算排序回放

> 在 `add_node` 时给该节点单独传 `retry_policy=RetryPolicy(max_attempts=3)`，重试只作用于该节点，不会重跑整个图 [S1][S2]。重试耗尽后异常上抛，除非另配 `error_handler` [S5]。

**评审**　方案可行。S1、S2 支持节点重试，S5 描述耗尽后处理，均没给设置次数的 max_attempts 参数。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/thinking-in-graph-api.mdx?plain=1#L212-L224) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/fault-tolerance.mdx?plain=1#L971-L979) · [S5](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/fault-tolerance.mdx?plain=1#L11-L62)


## h12　LangGraph 1.0.5

LangGraph 中两个节点在同一个 super-step 并行执行，一个成功一个失败。开启持久化后，恢复时怎样保留已成功分支的写入？

### 完整 · h12A · 引用支持

输入 2497 tokens · 首字 892.3 ms · 整轮 1331.6 ms

> 开启持久化后，成功节点的写入会作为 task 级 pending writes 持久化，恢复时无需重跑；但整个 super-step 是事务性的，失败时该步更新不会应用到状态，需等该步完成后才提交完整快照 [S1][S4]。最小用法：配置 checkpointer，用同一 thread_id 恢复执行即可 [S1]。

**评审**　S1 支持逐任务保存和恢复时跳过成功节点，S4 解释并行步的事务边界。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L95-L103) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-control-flow.mdx?plain=1#L239-L305)

### 精简 · h12C · 引用支持

输入 1159 tokens · 首字 900.1 ms · 整轮 1379.7 ms

> 开启 checkpointer 后，成功节点的输出会作为 task 级写入存入 `checkpoint_writes`，并关联到进行中的 checkpoint；恢复时据此保留已成功分支的写入，无需重跑该节点 [S1]。最小用法：编译图时传入 checkpointer，失败后从该 checkpoint 恢复执行。具体恢复 API 与参数本轮证据未给出，需查对应版本签名。

**评审**　S1 明确任务输出写入 checkpoint_writes 并用于失败恢复。末句截断，未完整说明无需重跑。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L95-L103)

### 融合 · h12B · 引用支持

输入 2348 tokens · 预计算排序回放

> 开启 checkpointer 后，成功节点的写入会作为 task 级 pending writes 持久化，恢复时不会重跑成功分支，只重跑失败分支 [S1][S2][S3]。最小用法：编译图时传入 checkpointer，用同一 `thread_id` 恢复执行即可 [S2]。注意：该 super-step 的完整状态快照要等全部节点完成后才提交，时间旅行只能从 super-step 边界恢复 [S1]。

**评审**　S1、S2 直接说明成功分支的 pending writes 如何持久化并避免重复执行。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L95-L103) · [S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L22-L29) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-control-flow.mdx?plain=1#L239-L305)


## h13　LangGraph 1.2.24

I want to fork my saved LangGraph run from an earlier checkpoint, change the input topic there, then execute the remaining nodes. How do I create the branch?

### 完整 · h13B · 引用支持

输入 2048 tokens · 首字 2168.5 ms · 整轮 2682.0 ms

> 用 `get_state_history(config)` 找到目标 checkpoint，对其 `config` 调用 `graph.update_state(..., values={"topic": "新主题"})` 得到 `fork_config`，再 `graph.invoke(None, fork_config)` 继续执行。`update_state` 不会回滚原线程，而是新建分支，原历史保留；checkpoint 之前的节点不重跑，之后的节点会重新执行 [S1][S4]。

**评审**　S1 支持查历史、更新和恢复的调用链，S4 说明断点前后的重跑范围。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L125-L150) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L9-L14)

### 精简 · h13C · 引用支持

输入 1090 tokens · 首字 1548.2 ms · 整轮 1981.8 ms

> 先找到目标 checkpoint，调用 `graph.update_state(config, {"topic": "新主题"}, as_node=...)` 创建分支（不会回滚原线程，原历史保留）[S1]；再用 `graph.invoke(None, 新config)` 继续执行，checkpoint 之后的节点会重跑，之前的不会 [S1][S4]。注意只能从 super-step 边界恢复 [S3]。

**评审**　S1 明示旧快照 update_state 后用 None 继续，S4 支持重跑范围。摘录未展示 as_node 参数。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L125-L150) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/checkpointers.mdx?plain=1#L95-L103) · [S4](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L9-L14)

### 融合 · h13A · 引用支持

输入 1950 tokens · 预计算排序回放

> 用 `graph.update_state(旧checkpoint.config, values={"topic": "新主题"})` 创建分支，再用 `graph.invoke(None, fork_config)` 从该分支继续执行 [S1]。`update_state` 不会回滚原线程，而是新建 checkpoint，原历史保留 [S1]。若需指定从哪个节点之后恢复，可传 `as_node` [S3]。

**评审**　S1 完整展示修改旧快照并从新分支继续，S3 支持可选的 as_node。

**引用原文**　[S1](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L125-L150) · [S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/use-time-travel.mdx?plain=1#L176-L197)


## h14　LangGraph 1.2.24

LangGraph 的 State 使用 reducer 累加结果，但某次查询需要彻底重置这个字段，如何绕过合并逻辑直接替换？

### 完整 · h14A · 引用支持

输入 1315 tokens · 首字 875.7 ms · 整轮 1299.2 ms

> 用 `Overwrite` 包裹新值，即可绕过 reducer 直接替换该字段 [S3]。最小用法：
> 
> ```python
> from langgraph.types import Overwrite
> 
> def clear_errors(state: State):
>     return {"errors": Overwrite([])}
> ```
> 
> 注意：同一 super-step 内多个节点对同一键使用 `Overwrite` 会抛 `InvalidUpdateError`，且会丢弃其他节点的普通更新 [S3]。

**评审**　S3 支持 Overwrite 替换和并行覆盖限制。多次覆盖报错与单次覆盖丢弃普通更新需区分。

**引用原文**　[S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-state.mdx?plain=1#L346-L364)

### 精简 · h14B · 引用支持

输入 925 tokens · 首字 962.1 ms · 整轮 1264.5 ms

> 用 `Overwrite` 包裹新值返回，即可绕过 reducer 直接替换字段 [S3]。最小用法：
> 
> ```python
> from langgraph.types import Overwrite
> 
> def clear_errors(state):
>     return {"errors": Overwrite([])}
> ```
> 
> 这样 `errors` 会被直接设为 `[]`，而不是与旧值合并 [S3]。

**评审**　S3 明确用 Overwrite 包装新值绕过累加器，支持直接清空。

**引用原文**　[S3](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-state.mdx?plain=1#L346-L364)

### 融合 · h14C · 引用支持

输入 1730 tokens · 预计算排序回放

> 用 `Overwrite` 包裹新值返回，即可绕过 reducer 直接替换该字段，而非合并 [S2]。最小用法：
> 
> ```python
> from langgraph.types import Overwrite
> 
> return {"errors": Overwrite([])}
> ```
> 
> 注意：同一 super-step 内多个节点对同一 key 使用 `Overwrite` 会抛 `InvalidUpdateError`，且它会丢弃其他节点的普通写入 [S2]。

**评审**　S2 解释直接替换、同键覆盖冲突和普通写入丢弃规则。

**引用原文**　[S2](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-state.mdx?plain=1#L346-L364)
