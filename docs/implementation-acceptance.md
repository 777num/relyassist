# 初版验收记录

> 以下是早期语料与功能的历史记录。最新结果请查看 [实验对照](benchmarks.md) 和 [GitHub Actions](https://github.com/777num/relyassist/actions)。

实现范围为已确定的展示级应用：官方文档取证、精确版本过滤、多轮修正、显式项目记忆、只读MCP、流式界面、评测和独立部署配置。原有 RelyQuery 与 TraceRCA 仓库没有被修改。

## 已交付功能

- Python 3.12、FastAPI、LangGraph受控工具循环及SQLite checkpointer。
- 会话历史、任务问题、当前环境、方案记录持久化；当前指定版本与锁文件版本分开，修改目标版本后不会被后续锁文件读取悄悄覆盖。
- BM25、TF-IDF词项向量、API语义embedding接口、RRF融合；缓存包含endpoint/model/text身份。
- 稳定引用注册表，独立文本/引用/工具/结果事件；未注册引用或截断输出不能当作正常完成。
- 项目记忆查看、写入、更新、删除与项目隔离；用户当前指令优先。
- 官方MCP SDK 2.3.0真实stdio子进程；依赖声明/锁定值/冲突分开；限制允许目录、文件大小和格式，退出清理子进程。
- 原生中文Web界面、历史恢复、引用侧栏、运行JSON、取消及窄屏布局，无CDN或npm依赖。
- 结构化本地轨迹与可选TraceRCA HTTP导出，CLI评测、Docker/Compose与双平台CI配置。

## 实际检查结果

| 检查 | 本次结果 | 解释 |
|---|---|---|
| 自动化测试 | **50 passed，1 skipped** | Windows当前账户不能创建symlink，因此对应越界symlink测试跳过；其它路径边界、MCP真实往返、ASGI断连、预算和状态测试通过 |
| Ruff | check与format检查通过 | 排除虚拟环境、uv缓存及保持原样的上游文档 |
| 前端 | node语法检查、桌面与390px窄屏浏览器操作通过 | 见[界面QA](ui-qa.md)；浏览器检查未把快速离线响应的人为中止当独立验收，取消由实际ASGI测试覆盖 |
| 来源 | 20份固定官方文件、371片段；原文hash与gold路径检查通过 | 精确版本仅为LangGraph0.2.0、0.6.6；LangChain当前资料标记适用版本未知 |
| 自建验收 | 40个case：32单轮、8多轮，状态/版本/引用身份检查40/40 | **不是模型回答正确率**；标签为AI辅助初稿，独立人工语义审阅仍待完成 |
| DeepSeek | 已查询账户可用模型并使用deepseek-flash，真实单轮及四轮链路完成 | 最终四轮检查全部通过；语义结论仅作AI辅助检查，不冒充人工金标 |
| TraceRCA | 真实模型轨迹经相邻项目ASGI接口导入201、回读200 | TraceRCA正确保留外部导入边界，source变为imported；不宣称已新增RelyAssist重执行runner |
| Docker/托管CI | 配置已交付，**本机未运行Docker，未推送远端CI** | 当前环境没有Docker命令；不把配置文件称作运行验收 |

### 检索实测

在24个带gold文档的可答单轮题上，按前5检索片段计分，命中同一gold文档去重：

| 模式 | gold文档召回/前5片段 | MRR/前5片段 |
|---|---:|---:|
| BM25 | 0.8542 | 0.7361 |
| TF-IDF词项向量 | 0.8333 | 0.7083 |
| RRF混合 | 0.8542 | 0.7569 |

本轮混合没有提高该召回值；不预设或宣称+10pp。这里使用的是词项向量，**未配置独立语义embedding服务**，不能把它称为语义模型比较。APIembedding实现及缓存有协议测试，配置独立embedding凭据后可以重跑。

### 真实模型验收与发现的问题

最初两道单轮题通过。随后完整对话暴露出输出截断：DeepSeek当前默认启用思考模式，2000 token预算不足。应用改为对DeepSeek显式默认关闭思考，分开工具决策与最终回答的预算，截断保持错误状态并保留可得到的usage。依据为[DeepSeek官方思考模式说明](https://api-docs.deepseek.com/guides/thinking_mode/)。

修复后实际四轮为：读取项目锁文件0.6.6并回答持久化→追问异步→改目标版本为0.2.0→未知版本9.9.9澄清。三个回答正常完成并使用注册引用，最后一轮没有调用模型来猜答案。检查了锁文件读入、版本保留、版本修正和澄清；这些检查不能替代逐主张的人工支持性审核。

本次共记录25次模型请求，已知返回用量144,061 tokens，含成功与失败尝试。部分失败流未提供完整usage，因此不是完整账单；不按未经核对的单价推算费用。

证据：

- [最终四轮真实记录](evidence/live-acceptance.json)
- [包含失败的尝试摘要](evidence/live-attempts-summary.json)
- [离线评测汇总](evidence/offline-evaluation-summary.json)
- [可读检索结果](evidence/offline-evaluation.md)
- [TraceRCA导入检查](evidence/tracerca-import.json)

## 如何重现

```powershell
uv sync --frozen --extra dev --python 3.12 --cache-dir .cache/uv
uv run --frozen --cache-dir .cache/uv python scripts/snapshot_docs.py
uv run --frozen --cache-dir .cache/uv pytest -o addopts= --tb=short -q
uv run --frozen --cache-dir .cache/uv ruff check .
uv run --frozen --cache-dir .cache/uv relyassist evaluate
uv run --frozen --cache-dir .cache/uv relyassist serve --port 8000
```

完整逐题输出和人工审核CSV位于 `.relyassist/evaluation/`。`evaluate`默认强制使用离线摘录生成，但若用户配置了APIembedding，检索仍会调用该embedding服务；完全不付费的重跑需保持 `RELYASSIST_EMBEDDING_PROVIDER=tfidf`。

真实模型验收需要本机 `.env` 配置有效密钥，再显式运行 `uv run python scripts/live_smoke.py --allow-paid`。这些命令会产生API费用。

## 仍需用户完成的核对

自建参考与人工审核表仍是待审阅状态；不将AI辅助检查称为独立人工抽检。Docker/远端CI以及独立语义embedding供应商可以在有对应环境后补验。项目是个人本地应用，不提供互联网多用户认证或生产流量承诺。

## 密钥安全事项（2026-12-08 已处理）

早期配置中误写入示例文件的密钥已撤销。示例仅保留空值，CI 运行 [密钥检查](../scripts/check_secrets.py)。
