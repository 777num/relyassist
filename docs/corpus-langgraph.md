# Python LangGraph 开发文档接入与验证

## 为什么需要改

原始索引包含 LangGraph 0.2.0、0.6.6 的指定文档，以及 4 份未标确切版本的 LangChain 文档。RelyQuery 与 RelyAssist 的项目锁记录分别为 LangGraph 1.0.5 与 1.2.24。原有语料在限定这两个版本时没有候选。为保留旧案例，扩展使用单独的 `langgraph-docs-ba020fb8` 快照，原有 371 个片段沿用原 ID。

## 范围和口径

数据取自 LangChain 的 [官方开发指南目录](https://github.com/langchain-ai/docs/tree/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph)和同一提交的[站点导航](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/docs.json)。核对依据为 Git 对象 ID、[目录清单](../data/corpus/langgraph-inventory.json)和[文件清单](../data/corpus/manifest.json)。

| 核对项目 | 固定提交中的范围 |
| --- | --- |
| `src/oss/langgraph` | 45 个 Markdown 或 MDX 文件。其中 43 个有正文，另有 Python、JavaScript 两个更新日志跳转页 |
| Python 导航 | 38 个不同路径全部可解析，含 37 个正文页和 1 个更新日志跳转。重定向配置不计入导航 |
| 补充页面 | 6 个错误页已计入 43 个正文页。另纳入两份 Python 迁移指南、1 份发行说明和跳转目标中的 LangGraph 标签更新 |
| 关联示例 | 163 个页面实际引用的 Python 示例文件，4 个共享内容组件。未引用的导入和引导安装工具的提示词不入库 |
| 结果 | 本次新增 214 份文件、771 个片段。全库共 234 份文件、1,142 个片段 |

38/38 是这个固定提交的 Python LangGraph 导航覆盖，不能解释为覆盖所有发布版本、独立 API 参考站、产品文档、外链或当前网站新增内容。[在线指南](https://docs.langchain.com/oss/python/langgraph/overview)会随上游发布继续变化。

## 从普通 Markdown 到面向 Python 的 MDX 索引

有些正文在 Python 与 JavaScript 分支中引用不同代码文件。仅切分页面会遗漏示例，且容易将同名 JS 接口召回给 Python 用户。处理时先标记语言区块与代码围栏，过滤另一语言分支和 MDX 导入语句，删除的行用空行占位。随后根据组件引用提取 Python 代码文件。每个示例单独索引，保留父页面、对应章节和示例自身的固定链接。这样示例的行号仍能指向原始文件。

在同一批 47 份入口文件上，分别运行旧 Markdown 切片和上述 Python 处理。每种计数按片段内是否出现相应标记计算。同一个片段可被多个指标计入。

| 结构指标 | 旧切片，仅入口文件 | Python 处理，含引入文件 |
| --- | ---: | ---: |
| 片段数 | 757 | 771 |
| 带 JS、TS 或对应前端语言围栏 | 222 | 0 |
| 含 `/snippets/` 导入路径 | 26 | 0 |
| 带 Python、py 或 pycon 围栏 | 233 | 382 |

这里同时改变了语言过滤与关联文件接入两个因素。数据仅说明索引内容发生的变化，不能推导用户提问的命中率或生成正确率。旧版 Markdown 仍保留原流程。

## 版本限制

[1.0 发行说明](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/python/releases/langgraph-v1.mdx)与上述文档库使用同一提交。为支持 1.x 场景，项目在检索层采用 `>=1.0,<2` 的候选策略，未将通用指南伪装为 1.0.5 或 1.2.24 的版本文档。

遇到明确版本要求时，章节和相应代码示例进一步加严。例如[节点配置](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/graph-api-nodes.mdx)中的服务器信息需要 1.1.5，节点超时需要 1.2。[中断文档](https://github.com/langchain-ai/docs/blob/ba020fb8603ab6480628cad12ef7605a36f89f21/src/oss/langgraph/interrupts.mdx)的响应 schema 要求 1.2.12。另有整页或混合段落采取保守下限，可能损失旧版可用内容。这些规则无法识别每个 API 的首次引入版本。涉及具体参数应核对项目中安装包的签名和运行测试。

## 复现

在仓库根目录，使用已安装项目的 Python 环境运行。前两条离线完成，包含目录核对、重新切片、片段逐行核验、语言围栏对照、已知最低版本检查与样例父章节验证。

```powershell
.\.venv\Scripts\python.exe -B scripts/snapshot_langgraph.py
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_ingestion.py tests/test_ingestion_langgraph.py
```

如需根据 Git 目录独立复核覆盖范围，可用 `scripts/snapshot_langgraph.py --fetch` 拉取固定提交的目录及所需对象，或用 `--cache` 重用已下载的对象。脚本分别校验 Git 对象及归一化文本哈希。此次已用空缓存再次下载并对比，文件清单和目录清单相同。[采集脚本](../scripts/snapshot_langgraph.py)、[MDX 规则](../src/relyassist/langgraph_docs.py)和[回归测试](../tests/test_ingestion_langgraph.py)记录具体实现。
