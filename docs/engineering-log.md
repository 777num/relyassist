# RelyAssist 工程实验记录

2026 年 12 月 17 日 · [逐题看检索排名和原文](retrieval-review.html) · [查看模型原回答](evidence/mcp-live-example.json) · [重跑脚本](../scripts/verify_project_tools.py)

## 先复现开发者的问题

RelyQuery 使用 LangGraph 1.0.5，RelyAssist 使用 1.2.24。在两个项目中查询 `StateGraph.__init__` 是否支持 `context_schema`，旧工具能读到正确的锁记录，但两个版本在旧索引中都没有适用候选。放宽版本过滤会把旧示例带回来。更稳妥的办法是保留版本约束，分别解决资料覆盖、参数核实和检索排序三个问题。

**一分钟演示**　在 RelyAssist 根目录运行下列命令。第二条为本次进程临时生成可信配置，服务退出后配置失效。若另有手写配置，去掉 `--signatures-for` 即可使用[常规注册方式](mcp-registry.md)。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 scripts/verify_project_tools.py --project . --project ../relyquery-agent
.\.venv\Scripts\relyassist.exe serve --offline --signatures-for . --signatures-for ../relyquery-agent --port 8000
```

打开 [本机页面](http://127.0.0.1:8000)，在项目环境中选择允许目录，版本留空，提问“LangGraph StateGraph.__init__ 的签名有哪些参数？支持 context_schema 吗？”。展开本地签名引用，再查看执行记录中的 `mcp_discovery`、`mcp_call` 和 `tool_result`。清除路径后再问，当前项目工具应消失。离线模式按显式符号与签名意图匹配一个唯一的工具，模型模式把本轮允许的定义发给模型选择。

## 1　怎样接入新的工具

**原有约束**　应用内部读清单默认走 Python 函数。原有 MCP 客户端只会调用读清单服务。新增一个工具需同时改定义和分发逻辑。面向外部助手的 `search_project_docs` 属于另一个入口。

**参考和选择**　[LangChain MCP Adapters](https://github.com/langchain-ai/langchain-mcp-adapters) 可以发现服务并把工具交给 LangGraph 的 ToolNode 执行。[两种官方适配器的实测](mcp-choice.md)均能复用同一个本地签名服务。当前项目通过官方 SDK 直接接入已有的模型工具循环，按 [MCP 工具接口](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)发现定义。项目授权、工具白名单、预算与版本证据校验由应用负责。这些规则也可以包在现成适配器外层。

- [注册表](../src/relyassist/mcp_registry.py)按选定项目加载可信配置，分页发现工具，过滤未授权或未标只读的工具，生成带服务名的函数名。工具名、参数和返回大小在执行侧再检查。同名服务、非法参数、超时、取消和子进程退出均有[协议测试](../tests/test_mcp_registry.py)。
- [工作流](../src/relyassist/runtime.py)每轮重新发现，轮内复用连接。新工具通过通用分发路径调用，保留模型的工具调用 ID。单服务失败产生警告，其他已授权服务可以继续使用。[脚本化模型测试](../tests/test_dynamic_runtime.py)实际经过 LangGraph、SQLite 和 stdio。
- 代价是每轮启动子进程。只读标记不能约束恶意程序，配置和可执行文件由部署者控制。当前只接本机 stdio 和结构化输出，尚未实现跨轮进程池、远程授权、连接中热更新或任意工具结果自动转为可信引用。离线自动匹配只处理明确的单符号请求。新增业务证据类型还需要相应的核验规则。
- [本地签名服务](mcp-signature.md)读取绑定目录中唯一可识别的 LangGraph 安装记录与源码，用 AST 提取参数名、默认值形态和文件行号。工具不导入目标项目。检索目标与安装记录不符时，工作流拒绝把该签名作为当前证据。没有文档但签名可信时也能返回本地引用。[端到端测试](../tests/test_project_integration.py)还覆盖了清除项目后不能沿用工具。

**如何验收**　借鉴 [LangSmith 的 Agent 轨迹评估](https://docs.langchain.com/langsmith/evaluate-complex-agent)，分别检查允许列表、实际调用名与参数、调用次数、版本一致性和最终引用。每轮工具预算设为 2，一次用于清单读取，另一次用于签名。以下同一问题采用离线规则路由，四次均检查了实际工具结果和引用。

| 选定项目 | 锁与安装记录 | 构造参数 | 源码行号 |
| --- | --- | --- | ---: |
| lg020 | 0.2.0 | config_schema | 127 |
| lg066 | 0.6.6 | context_schema | 187 |
| RelyQuery | 1.0.5 | context_schema | 196 |
| RelyAssist | 1.2.24 | context_schema | 216 |

[四组记录](evidence/mcp-projects.json)均指向各自安装包的 `langgraph/graph/state.py`。另以 DeepSeek Flash 运行[一次真实问答](evidence/mcp-live-example.json)，未在提问中写工具名。模型选择了动态发现的签名工具，最终回答引用 [S6]，包含正确的第 216 行、参数和静态分析限制。该请求共两次模型调用、6,051 token。引用存在性检查无法证明整段回答的所有事实，例如需要逐条核对回答中泛指的 [S1] 到 [S5]。这个案例只能证明调用链走通，无法估计工具选择准确率。

## 2　文档覆盖与引用

[官方指南固定提交](https://github.com/langchain-ai/docs/tree/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph)包含 MDX 语言分支和外部示例。原始 Markdown 分段会混入其他语言，部分代码只有组件名。现在保留 Python 分支、父章节和示例源文件的独立行号，重建时核对哈希。详见[目录、版本限制和切片对照](corpus-langgraph.md)。

| 指标 | 改造前 | 改造后 |
| --- | ---: | ---: |
| 来源文件 | 20 | 234 |
| 可检索片段 | 371 | 1,142 |
| 固定提交的 Python LangGraph 导航入口 | 未接入该套指南 | 38/38，含一个更新日志跳转 |
| 1.x 留出题有对应目标原文 | 0/14 | 14/14 |

其中新增 163 份独立 Python 示例。文件数包含示例及共享组件。新增指南以版本系列为范围，明确标有最低版本的内容进一步过滤。独立 API 参考站、所有历史补丁与第三方链接均不在这个覆盖口径内。某页出现相同关键词，不能证明特定补丁版本有某个修复。扩库后 C04 一度把通用指南当成故障变通方案，现对明确要求特定版本变通方案且只有系列资料的请求先澄清。该规则依赖关键词，仍可能有遗漏。

## 3　扩库导致的排名回归

**现象**　旧版本的候选没变，24 道原文题的首位命中却从 16 降至 14。原实现先在全库算词频、平均长度和向量归一化，再筛选适用的候选。新增文档会改变老版本的 BM25、TF-IDF 分数。

**改动**　[检索入口](../src/relyassist/retrieval.py)按适用片段集合共享[倒排索引](../src/relyassist/lexical.py)，最多保留八个集合。按集合算 IDF 和平均长度，查询只访问命中词的倒排项。索引文件属性不变时复用内存数据，变更后按哈希重载。保留双路召回、RRF、片段重排和同来源折扣。在重排中引入页面标题、章节及文件名，并扩充查询端中文开发术语。

[Anthropic 的上下文检索实验](https://www.anthropic.com/research/contextual-retrieval)提示孤立片段会丢失背景，并将召回和重排分别验证。本地实现使用可追溯的文档结构，未生成额外的模型摘要。离线两路均为词项检索，不能把 TF-IDF 说成语义向量。术语映射和标题调整在本次对照中作为一组，不能单独归因。

**评测定义**　沿用 [BEIR 的排名指标](https://github.com/beir-cellar/beir)，并参考 [LangSmith 的 RAG 分项评估](https://docs.langchain.com/langsmith/evaluate-rag-tutorial)，把命中文档、命中证据、摘录是否包含证据、回答是否有依据分开。本次自动计分用快照、路径和原文子串定位目标。每题取前五个片段，先算覆盖了多少比例的目标再跨题平均。MRR@5 取首个命中名次的倒数，未命中计 0。nDCG@5 对每个不同目标首次命中按名次折扣。多目标题的首条命中与所有目标均命中分别统计。

| 题组与对照 | 首条命中 | 全部目标进前五 | Recall@5 | MRR@5 | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 旧原文题 · 原库 | 16/24 | 18/24 | 81.25% | 0.7500 | 0.7309 |
| 旧原文题 · 只扩库 | 14/24 | 18/24 | 81.25% | 0.6910 | 0.6944 |
| 旧原文题 · 再按范围算词频 | 15/24 | 18/24 | 81.25% | 0.7257 | 0.7261 |
| 旧原文题 · 再加上下文与术语 | 18/24 | 19/24 | 85.42% | 0.8090 | 0.7941 |
| 1.x 留出题 · 只扩库 | 4/14 | 8/14 | 57.14% | 0.3929 | 0.4379 |
| 1.x 留出题 · 再按范围算词频 | 4/14 | 8/14 | 57.14% | 0.3869 | 0.4330 |
| 1.x 留出题 · 再加上下文与术语 | 6/14 | 11/14 | 78.57% | 0.5833 | 0.6352 |

[对照原始数据](evidence/rag-ablation.json)包含语料和题集哈希、每题目标排名、前五片段 ID 及摘录覆盖。[旧库记录](evidence/retrieval-comparison.json)与原库复算的 24 道原文题前五列表逐一核对一致。新增 14 道问题由另一路助手根据固定文档独立编写，包含 9 道中文、5 道英文，检索调整完成后才看该组排名。留出题在旧库全部缺乏对应资料，主对照从同一扩展语料起算。最终两组均未返回超出标注版本范围的片段，仍受版本标注质量限制。

**失败分析**　旧题 E15 的两个目标由均未命中变为第 3 和第 1。E24 的第一个目标从第 1 退至第 3，第二个仍未命中。新题 h03 递归步数上限、h10 自定义流和 h12 并行失败后的待提交写入没有找回指定原文。严格路径可能漏计其他等价证据。保留这些失败，优先独立复核等价答案与跨文件示例，再准备新的盲测题，不把这批看过的题继续当成盲测。

**其他口径**　[五种检索方法](evidence/retrieval-expanded.json)在另 24 道文档级单轮题上，BM25、RRF、最终方案的文档 Recall@5 分别为 85.42%、85.42%、95.83%。这个指标只要求找对文档。[40 条流程检查](evidence/contracts-expanded.json)中有 8 条多轮用例，覆盖状态、指定版本及引用编号，40/40 通过。所有本地题集都需要人工复核，不推及线上用户或模型回答正确率。

## 4　复现与交付

在仓库根目录运行。以下命令不要求模型密钥，不修改已保存的实验对照。

```powershell
.\.venv\Scripts\python.exe -I -B -m pytest -q -rs
.\.venv\Scripts\relyassist.exe evaluate --check
.\.venv\Scripts\relyassist.exe benchmark --check
.\.venv\Scripts\python.exe -I -B scripts/rag_ablation.py --check
.\.venv\Scripts\python.exe -I -B scripts/verify_project_tools.py --project . --project ../relyquery-agent --project ../output/relyassist-version-case/lg020 --project ../output/relyassist-version-case/lg066
```

最后一条依赖本工作区的四个项目及各自 `.venv`。在独立克隆上可只传 `--project .`。脚本显式加 `--live` 时才走付费模型，限制单项目和两次模型调用。CI 采用离线检查。

## 5　真实问答与实现取舍

- [API 参数核验](api-parameters.md)将真实 MCP 返回值与各环境独立解释器的反射结果逐项比较，只验证可用性、参数名与顺序。
- [多语向量和重排](semantic-probe.md)按相同的适用版本对比五种排序。增益来自哪些问题，可以在逐题结果里查到。
- [42 次真实回答](answer-evaluation.md)分别统计进入前五、进入提示词、被模型引用、引用支持核心方法四步。精简组的平均输入低了 46.4%，首字延迟中位数未降低。对照[原回答](answer-cases.md)可见部分示例在关键调用前被截断。保留默认完整窗口。
- [中断恢复](recovery.md)注入 7 个本地故障。[本次复跑](evidence/recovery-recheck-1217.json)中追问恢复和审计一致性均为 7/7。

## 6　进一步复核

可对照 [30 题版本与排序实验](benchmarks.md) 和 [BM25 词频复算](bm25-walkthrough.md)。前者使用四个项目的锁文件，后者只依赖仓库内的固定快照。
