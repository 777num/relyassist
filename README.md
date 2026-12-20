<p align="center">
  <img src="docs/assets/relyassist.svg" width="100%" alt="RelyAssist · 同一个 StateGraph，LangGraph 0.2.0 使用 config_schema，0.6.6 使用 context_schema">
</p>

<p align="center"><strong>为 LangGraph 和 LangChain 开发者核对版本、查找原文、校验代码示例。</strong></p>

<p align="center">
  <a href="https://github.com/777num/relyassist/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/777num/relyassist/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="docs/mcp-project.md"><img alt="MCP stdio" src="https://img.shields.io/badge/MCP-stdio-246D66"></a>
  <a href="compose.yaml"><img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2376C8?logo=docker&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-526274"></a>
</p>

<p align="center">
  <a href="#quickstart">快速开始</a> · <a href="#demo">界面演示</a> · <a href="#workflow">工作原理</a> · <a href="#evaluation">评测结果</a> · <a href="#docs">开发文档</a> · <a href="README.en.md">English</a>
</p>

## 同一段示例，为什么换个项目就报错？

复制 `StateGraph(State, context_schema=Context)` 后遇到 `unexpected keyword argument`？RelyAssist 会核对项目锁文件、官方文档和本地安装包里的函数签名，帮你找到适用于当前项目的写法。

| 项目环境 | 本地源码依据 | 助手的处理 |
| --- | --- | --- |
| LangGraph `0.2.0` | `graph/state.py:127` 声明了 `config_schema` | 拦截冲突参数，模型重答一次，改用 `config_schema=Context` |
| LangGraph `0.6.6` | `graph/state.py:187` 声明了 `context_schema` | 原示例通过参数检查，保留 `context_schema=Context` |

[双版本实测](docs/answer-guard.md)使用同一份固定初稿，只有旧版纠错调用了模型。[查看原始记录](docs/evidence/answer-guard.json)

<a id="quickstart"></a>

## 快速开始

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后执行以下命令。官方资料和索引已随仓库提供，第一次体验无需模型密钥。

```bash
git clone https://github.com/777num/relyassist.git
cd relyassist
uv sync --frozen --extra dev --python 3.12
uv run --frozen relyassist serve --offline --signatures-for . --port 8000
```

打开 [本地工作台](http://127.0.0.1:8000)，点击 **项目路径**，选择刚克隆的仓库目录，版本留空。输入下面的问题。

> StateGraph 构造参数有哪些？

`--signatures-for .` 只为当前目录临时启用本地签名工具。按本仓库的锁文件安装后，可在右侧找到 **本地签名 · StateGraph**，核对 LangGraph `1.2.24` 中的 `context_schema` 和源码行号。第一次安装需要联网，`--offline` 下的问答只做本地检索与摘录。

<details>
<summary><strong>使用 Docker Compose 启动</strong></summary>

在仓库根目录执行 `docker compose up --build -d`，需要 Docker Compose v2.24+。打开同一地址，选择 LangGraph，版本填 `0.6.6`，提问“如何用 thread_id 保存会话？”。

默认配置将会话保存在命名卷中，容器看不到宿主机项目。访问本地目录需要单独配置只读挂载。[部署与目录授权](docs/usage.md#docker)

</details>

<details>
<summary><strong>启用模型回答与代码纠错</strong></summary>

将 [`.env.example`](.env.example) 复制为 `.env`，填写兼容的模型服务、模型名和密钥，将 `RELYASSIST_MODEL_PROVIDER` 设为 `api`。停止离线服务后，去掉 `--offline` 重新启动。

```bash
uv run --frozen relyassist serve --signatures-for . --port 8000
```

选中项目后，模型可以按需补查。启用校验的轮次会先暂存草稿，检查可识别的 Python 调用，再展示正文。模型调用会发送问题和相关证据，可能产生费用。[配置与数据边界](docs/usage.md#model) · [校验覆盖范围](docs/answer-guard.md)

</details>

<details>
<summary><strong>通过命令行、HTTP 或外部 MCP 客户端使用</strong></summary>

```bash
uv run --frozen relyassist search "checkpointer thread_id" --package langgraph --version 0.6.6
```

服务启动后，访问 [OpenAPI](http://127.0.0.1:8000/docs) 或调用 `POST /api/chat`。支持 MCP 的编程助手可以直接调用 `search_project_docs`，一次获取版本依据、原文和链接。外部助手自行生成回答。[接口说明](docs/usage.md#api) · [MCP 接入](docs/mcp-project.md)

</details>

<a id="demo"></a>

## 界面演示

![离线工作台实测。左侧切换项目与会话，中间展示文档示例及本地签名，右侧 S6 标出 LangGraph 1.2.24 的源码位置。](docs/assets/workspace.png)

**试一次版本切换。** 新建会话，先将版本设为 `0.6.6`，询问“如何保存会话状态？”。接着输入“改用 LangGraph 0.2.0”，观察引用范围如何变化。再将版本设为 `9.9.9`，助手会提示缺少适用资料。点击 **执行记录** 可以查看每一轮使用的版本和工具。

<a id="workflow"></a>

## 工作原理

```mermaid
flowchart TD
    A["问题与项目依赖"] --> B{"核对目标版本"}
    B -->|选中项目但版本不明| C["请求澄清"]
    B --> D["按适用范围检索官方资料"]
    D -->|离线| E["整理证据摘录"]
    D -->|模型| F["生成回答"]
    T["只读 MCP 工具"] <-->|按需补查| F
    F -->|启用签名校验| G{"核对示例参数"}
    G -->|冲突时最多重答一次| F
    G -->|通过| H["回答与引用"]
    G -->|仍冲突| I["拦截示例"]
    F -->|未启用校验| H
    E --> H
```

| 关键决策 | 实现方式 |
| --- | --- |
| [用哪个版本检索？](docs/version-routing.md) | 每轮核对显式目标、锁文件和依赖声明。用户指定的目标优先，锁文件冲突单独提示。 |
| [如何找到适用的示例？](docs/bm25-walkthrough.md) | 在适用文档内计算词频，用 RRF 融合 BM25 与 TF-IDF，再按父章节、术语和接口名重排，对重复来源降权。 |
| [本地 API 接受这个参数吗？](docs/mcp-signature.md) | 按项目发现只读工具，用 AST 从已安装的源码提取签名和行号，无需导入目标项目。 |
| [中途取消后，下一轮继承什么？](docs/recovery.md) | 用轮次 ID 校验检查点，保留取消记录，跳过未完成问答。SQLite 一次提交消息、会话状态和执行轨迹。 |

**资料范围**　[234 份固定来源、1,142 个片段](data/README.md)，其中包括 [163 份与父章节关联的 Python 示例](docs/corpus-langgraph.md)。LangGraph 旧版快照覆盖 `0.2.0` 和 `0.6.6`，1.x 指南按系列及明确的最低版本过滤。LangChain 资料未标定精确包版本。静态校验目前覆盖明确导入的 `StateGraph`、`Send` 和 `interrupt` 的显式关键字，无法证明整段代码能运行。

<a id="evaluation"></a>

## 评测结果

| 问题 | 实验 | 结果 |
| --- | --- | --- |
| 绑定项目版本有什么用？ | [30 道同题对照](docs/benchmarks.md)，保持排序策略一致 | 原文 Recall@5 **66.7% → 83.3%**，前五含不适用版本的题数 **25 → 0** |
| 扩库后旧版示例排名下降，怎么修复？ | [24 道原文题](docs/engineering-log.md)，依次调整统计范围与章节、术语特征 | 首位命中 **14 → 15 → 18 题** |
| 静态签名与实际定义一致吗？ | [4 个版本 × 10 个接口](docs/api-parameters.md)，与独立解释器反射对照 | **38/38** 组可比参数名及顺序一致，另 2 组缺失时请求澄清 |
| 取消后还能接着问吗？ | [7 个故障场景](docs/recovery.md)，断连、取消或写入失败后重启 | 正确恢复上下文 **0/7 → 7/7** |

这些数据来自自建回归集。原文 Recall@5 衡量前五个片段对标注原文的平均覆盖率，回答质量另行评估。

**为什么默认保留完整摘录？** 在 [14 道题、42 次 DeepSeek Flash 调用](docs/answer-evaluation.md)中，精简模式比完整模式少用 **46.4%** 的输入 Token，但 AI 盲评认为引用直接支持核心方法的回答从 13 条降至 11 条。部分示例恰好在关键调用前被截断，因此精简模式保留为可选项。[逐题看回答与引用](docs/answer-cases.md)

<details>
<summary><strong>离线复现检索、会话恢复和回答统计</strong></summary>

在仓库根目录、默认离线配置下运行。

```bash
uv run --frozen relyassist evaluate --check
uv run --frozen relyassist benchmark --check
uv run --frozen python scripts/rag_ablation.py --check
uv run --frozen python scripts/recovery_matrix.py
uv run --frozen python scripts/review_answers.py
```

最后一条校验已保存的模型回答和评审映射，不会重新请求模型。四版本对照需要另外准备对应的安装环境，详见 [复现条件](docs/benchmarks.md)。

</details>

<a id="docs"></a>

## 开发文档

| 我想了解 | 从这里开始 |
| --- | --- |
| 运行与集成 | [配置和 API](docs/usage.md) · [MCP 宿主接入](docs/mcp-project.md) · [动态工具注册](docs/mcp-registry.md) |
| 代码与架构 | [架构设计](docs/architecture.md) · [代码导读](docs/walkthrough.md) · [LangGraph 工作流](src/relyassist/runtime.py) |
| 检索与评测 | [语料构建](docs/corpus-langgraph.md) · [检索消融](docs/engineering-log.md) · [语义检索实验](docs/semantic-probe.md) · [评测方法](docs/acceptance.md) |
| 参与开发 | [贡献指南](CONTRIBUTING.md) · [报告问题](https://github.com/777num/relyassist/issues/new/choose) · [持续集成](.github/workflows/ci.yml) |

面向个人本地开发。服务没有多用户认证，请保持本机访问。项目可独立运行，也可将执行记录导出至 [TraceRCA](https://github.com/777num/TraceRCA)。

[MIT License](LICENSE) · [第三方许可与来源](THIRD_PARTY_NOTICES.md) · [官方资料清单](data/corpus/manifest.json)
