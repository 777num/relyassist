# 来源与复用说明

RelyAssist 的工具结果信封和一致性校验改编自本工作区 RelyQuery 的 `ToolResult`，并改为文档、版本与 MCP 场景的错误分类。RelyQuery 基于 eosho/langchain_data_agent（MIT）。保留的许可见 [上游 MIT](docs/licenses/relyquery-upstream-MIT.txt)。

事件/轨迹字段参考同工作区 TraceRCA 的 `TraceRun/Event` 接口；RelyAssist 自行实现采集与可选 HTTP 导出，不依赖 TraceRCA 包运行。导入不代表 TraceRCA 已重新执行或独立验证业务结论。

知识库原文来自 LangChain/LangGraph 官方仓库。具体提交、文件与 hash 见 [manifest](data/corpus/manifest.json)，原许可见 `data/corpus/licenses/`。社区用例只保留短转述与来源链接，构造对话和 AI 辅助标注如实注明。

Python LangGraph 1.x 指南、Python 示例和关联组件来自 [langchain-ai/docs 固定提交](https://github.com/langchain-ai/docs/tree/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph)，沿用 [LangChain 的 MIT 许可](data/corpus/licenses/docs-ba020fb8.txt)。原文保留于 `data/corpus/raw/langgraph-docs-ba020fb8`。索引会过滤其他语言分支、展开页面与示例的关联并分别保留来源，详见[语料说明](docs/corpus-langgraph.md)。

设计参考包括 Onyx 的流式引用、DocsGPT 的证据身份、Grounded Docs 的版本检索和 Deep Agents 的分类验收；未复制这些项目的整套应用或将其效果归为本项目成果。
