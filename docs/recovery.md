# 取消改版后，下一次追问应该用哪个版本？

用户先在 LangGraph 0.6.6 下询问持久化，尝试改为 0.2.0 时中断，接着追问“继续，异步 checkpoint 呢？”。旧实现把中断轮次当成已完成的修改，重开应用后仍用 0.2.0 检索，连被取消的问题都会拼入新查询。

在同一组 7 个本地故障场景里，重开 Runtime 后能延续上次有效版本和问题、排除中断输入且引用正确版本的场景从 **0/7 增至 7/7**。记录见[改造前](evidence/recovery-before.json)和[改造后](evidence/recovery-after.json)。

| 注入位置 | 方式 | 追问恢复，改造前 → 后 | 消息与轨迹一致，改造前 → 后 |
|---|---|---|---|
| 首个状态事件 | 回调抛出连接错误、调用取消接口 | 0/2 → 2/2 | 2/2 → 2/2 |
| 引用事件 | 回调抛出连接错误、调用取消接口 | 0/2 → 2/2 | 2/2 → 2/2 |
| 首个文本片段 | 回调抛出连接错误、调用取消接口 | 0/2 → 2/2 | 2/2 → 2/2 |
| SQLite 写入轨迹 | 在临时库用触发器拒绝插入 | 0/1 → 1/1 | 0/1 → 1/1 |

## 如何处理一次失败

1. **把可见历史和后续输入分开。** 用户仍能在会话里看到错误或取消记录。构造下一轮输入时成对排除这些问答，保留最近一次已完成的环境、任务问题与方案。正常回答、主动澄清和拒答都算完整回复，保留原有语义。
2. **检查快照的归属。** [LangGraph 的 checkpoint 文档](https://docs.langchain.com/oss/python/langgraph/checkpointers)说明，按线程取状态默认返回该线程的最新快照。如果本轮尚未写入快照，取出的可能是上一轮。现在每轮写入独立的 `turn_id`，异常恢复时只接受与本轮运行 ID 一致的快照。快照缺失或读取失败时回退到本轮初始输入，避免借用上一轮引用。
3. **让本地写入同时生效。** [应用存储](../src/relyassist/storage.py)在一个 SQLite 事务内完成消息对、会话状态和运行轨迹的写入。重复运行 ID 或轨迹写入失败会回滚本次事务。可选 TraceRCA 导出放在提交之后，外部服务故障不撤销本地记录。
4. **记录中断发生的节点。** 参考 [OpenTelemetry 对错误类型的建议](https://opentelemetry.io/docs/specs/semconv/general/recording-errors/)，[跟踪代码](../src/relyassist/tracing.py)按每次节点执行记录耗时和结果，区分主动取消、异常和引用校验失败。沿用项目现有 JSON 格式，无需部署外部服务。

## 怎样定位一次异常

从页面的运行 JSON，或 `GET /api/runs/{run_id}?project_id={project_id}` 查看下列字段。

| 字段 | 看什么 |
|---|---|
| `assessment.failure` | 终止节点及错误码。例如首个文本事件断开对应 `finalize` 和 `ConnectionError`。节点之外失败时节点为空。 |
| `metadata.nodes` | 每次准备、规划、调用工具、生成的执行顺序、状态和毫秒耗时。重复调用分别记录。 |
| `metadata.checkpoint_recovery` | 中断时读到本轮快照、没有匹配快照或读取失败。 |
| `metadata.context_parent_run_id` | 此轮继承的已完成运行 ID。首轮以及旧存档缺失 ID 时为空。 |
| `metadata.context_advanced` | 当前回答能否更新后续追问使用的状态。 |
| `metadata.interrupted_turns_skipped` | 按历史预算回溯时排除的中断问答对数。 |

例如 A 正常完成、B 在输出时取消、C 追问。B 的 `context_advanced` 为 `false`，C 的 `context_parent_run_id` 指向 A。若 SQLite 事务本身回滚，B 不会产生可查询的本地轨迹，该次错误由调用方捕获。

## 复现与判定

在项目根目录执行，脚本强制使用离线摘录、TF-IDF、独立临时库和固定语料，禁用 MCP 及远程导出。

```powershell
.\.venv\Scripts\python.exe scripts/recovery_matrix.py
.\.venv\Scripts\python.exe -m pytest tests/test_recovery.py tests/test_runtime_safety.py
```

[故障脚本](../scripts/recovery_matrix.py)为每个场景创建独立会话。注入中断后关闭并重新创建 Runtime，复用原 SQLite 文件再追问。恢复通过要求同时满足以下条件。

- 中断前后应用会话状态完全一致。
- 追问正常完成、继承 0.6.6，有引用且所有引用适用范围均为 `==0.6.6`。
- 检索查询和输入历史都含原始问题，且均不含中断轮次的标记。

审计一致性单独计分。连接错误或主动取消必须保留可关联的消息和轨迹。轨迹写入异常必须整轮回滚。旧版结果取自修改前同一故障脚本的实测，未记录新增的节点诊断字段。额外的[回归测试](../tests/test_recovery.py)覆盖旧快照、快照不可读、重复运行 ID、模型流中断和无效引用。

这里测量的是构造场景下的多轮状态恢复，样本没有覆盖断电、跨进程并发写入或线上模型正确率。LangGraph 的 checkpoint 文件独立于应用数据库，事务保证仅覆盖应用库中的三类记录。升级不会重写已有会话中的旧状态。
