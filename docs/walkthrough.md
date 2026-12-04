# 代码阅读和演示路线

从 `api.py` 进入 `Runtime.chat`：HTTP请求先确定项目和线程归属，同一线程的并行执行被拒绝，取消和异常始终释放运行状态。

`runtime.py` 内图节点按 `prepare → reason → tools → reason → finalize` 运行。prepare读选定项目的依赖并检索；reason用真实模型决定补查；tools限制名称、参数、版本范围和预算；finalize进行实际流式生成或离线摘录。checkpointer保存图状态，storage保存可查询的会话/记忆/执行记录。

版本逻辑先看当前显式目标，再看会话与保存偏好；读取锁文件会保留独立locked_version。版本修改后目标继续有效，冲突作为提示保留。换包时不会沿用另一个包的版本。严格检索匹配由 `retrieval.applicable` 执行，未标版本资料不认证某个指定版本。

`retrieval.py` 用同一候选集计算BM25和向量排名，再用RRF融合；`ingestion.py`保留来源、标题、代码块与hash。默认TF-IDF仅是词项向量，真实语义embedding走独立API并缓存。

`mcp_client.py`启动真实官方SDK子进程，`environment.py`只读允许范围内的依赖文件；声明范围、解析结果和运行验证状态分开。工具不会执行项目代码。

`providers.py`处理模型HTTP和真实token流，识别输出截断与上游错误。`tracing.py`脱敏后保存可导入TraceRCA的记录；外部观测失败不会改变技术答案。

演示时先选bundled fixture目录，问“如何持久化会话”，查看锁定0.6.6及引用；追问异步；切换到0.2.0观察目标和锁定值同时显示；最后用9.9.9观察澄清。另在记忆侧栏保存、更新、删除配置，再新建会话检查项目隔离。

评测从 `evaluation.py` 读40条用例，输出检索排名、状态检查、完整episode和待人工审核表。`test_runtime_safety.py`与`test_mcp.py`更适合阅读失败处理，不必从所有测试数量开始背诵。
