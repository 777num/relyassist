# RelyAssist 数据说明

本项目使用小型、可追溯的官方文档语料与自建验收集。它用于比较检索策略和检查回归，样本未按线上流量采集。

## 知识库

`corpus/manifest.json` 记录每个文件的仓库、固定提交、原始路径、永久链接、规范化文本 SHA-256、快照 ID 和版本依据。`corpus/raw/` 保留源 Markdown/MDX，`corpus/licenses/` 保留三个上游提交对应的 MIT 许可证。当前共 234 份来源文件、1,142 个片段。原有 20 份文件、371 个片段保留在前三个快照中。

| 快照 | 固定提交 | 文档范围 | 版本解释 |
|---|---|---|---|
| langgraph-0.2.0 | `172b4af6ed088c74f9a53346e9b8017270cc85c0` | 6份概念/检查点/SQLite/Postgres文档 | 只接受明确 `langgraph==0.2.0` 的过滤，不外推至整个0.2系列 |
| langgraph-0.6.6 | `a692e24a58cd120c27ae3f741f1c2c32efa4d4d2` | 10份概念/持久化/记忆/流式/检查点文档 | 只接受明确 `langgraph==0.6.6` 的过滤，不外推其他版本 |
| langchain-docs-ba020fb8 | `ba020fb8603ab6480628cad12ef7605a36f89f21` | 4份overview/agents/tools/short-term-memory文档 | 未确认其精确包版本，`version_scope`为空；不能认证任何指定版本 |
| langgraph-docs-ba020fb8 | `ba020fb8603ab6480628cad12ef7605a36f89f21` | 43 个正文页、1 份共享更新日志、3 份迁移和发行资料、163 份 Python 示例、4 份共享组件 | 用于 1.x 指南检索，对部分有明确最低版本的特性逐段加严，具体补丁版本仍需核对 |

两个 0.x 快照来自对应 core release 的仓库树。独立发布的 `langgraph-checkpoint-sqlite` 和 `langgraph-checkpoint-postgres` 包需另查版本。固定 commit 证明资料身份，具体建议是否适用于某个环境还需要单独验证。

LangGraph 1.x 索引过滤 JavaScript 分支，纳入页面引用的 Python 示例。详见[覆盖清单](corpus/langgraph-inventory.json)和[文档接入及验证](../docs/corpus-langgraph.md)。旧版快照保留原始切片。外部 API 参考站和所有外链不在范围内。`scripts/snapshot_docs.py` 默认离线核验原文哈希并重建，显式 `--refresh` 才重下同一组固定文件。

## 切片和检索

按标题层级和段落切片，代码围栏内不截断；过长代码块可超过目标字符数，避免生成坏代码。每个片段保留来源、上级标题、版本与内容hash，ID由快照/路径/顺序/hash构成。

BM25、vector、hybrid共享同一语料与版本过滤。默认vector是**离线词项TF-IDF**，不是语义embedding。中文问题在离线模式使用源码中可见的术语词典扩展到英文词；不是模型翻译。配置 `embedding_provider=api` 后vector才调用真实embedding API并按endpoint/model/text hash缓存。混合使用RRF排名融合，不把BM25、cosine和RRF原分数直接比较。

## 自建验收集

`eval/cases.jsonl` 包含40个case：32个单轮、8个构造的多轮episode。它们是AI辅助、依据原文编写的**初稿**，均带 `review_status=needs_human_review`。本轮已检查引用的文档路径与快照存在，**尚未完成用户/独立人工的30条语义抽检**。不能把此数据集描述为已人工金标或真实用户对话日志。

其中4个case来自实际读取的公开社区问题，均为整理/改写，带 `source_type=community_adapted` 与原帖链接；版本fixture若由本项目补入，不声称来自原帖。两条故意保留为未知版本/缺少修复证据，以检查系统会不会从一般文档编造具体修复结论。

- [SO：历史状态持久化到外部数据库](https://stackoverflow.com/questions/79694863/how-to-store-and-load-the-state-from-an-external-database)
- [SO：MongoDB checkpointer讨论](https://stackoverflow.com/questions/78426461/nosql-database-mongodb-checkpointer-classes-in-langgraph)
- [LangGraph #6137：旧检查点加载异常](https://github.com/langchain-ai/langgraph/issues/6137)
- [LangGraph #8038：嵌套子图检查点命名空间报告](https://github.com/langchain-ai/langgraph/issues/8038)

这里只保存问题的短转述和来源，不复制整帖、作者信息或整段社区代码。Issue中的用户判断、帖子关闭和采纳答案不自动作为已验证修复结论。社区帖子也不进入知识库检索索引，避免把参考答案直接喂回应用。

字段包括 `id/category/query/package/version/expected_status/snapshot_id/gold_paths/reference/source_type/source_url/turns`。多轮`turns`是本项目构造测试，包含用户修正；不冒充社区原始讨论顺序。

检索Recall@5/MRR按 `(snapshot_id, upstream_path)` 的**文档级**证据集合计算；多个chunk命中同一文档只计一次。只对有gold的可答单轮题计分；拒答、澄清和多轮分别报告。原集用于当前开发/回归，不宣称独立未见测试。生成脚本 `eval/build_cases.py` 不会调用模型；修改题目/参考后应重新审核再冻结新版本。

原文MIT许可与项目自己的用例说明应同时保留。没有把社区链接、官方资料与未来公开数据集统一宣称为一个新许可或一个总准确率。
