# 模型引用了正确文档，仍然写错参数怎么办

## 复现

LangGraph 0.2.0 的 `StateGraph.__init__` 接受 `config_schema`，未声明 `context_schema`，也没有兜底的 `**kwargs`。在 0.6.6 中 `context_schema` 是显式参数。同一份示例可以用来验证检查器是否真正读取当前项目的签名。

[本次对照记录](evidence/answer-guard.json)包含固定问题、注入的首稿、静态签名、重试判定及最终返回文本。计划阶段特意不选工具，生成阶段先给定同一份有明确 import 的示例。两套环境均经过真实 LangGraph 工作流、本地 MCP 服务、检索器与 SQLite。仅 0.2.0 的纠错调用了真实 DeepSeek Flash 一次。

| 项目版本 | 首稿写法 | 程序判定 | 最终发布 |
| --- | --- | --- | --- |
| 0.6.6 | `context_schema=Context` | 本地签名显式支持该参数 | 原稿 |
| 0.2.0 | `context_schema=Context` | 第 9 行存在明确的未知关键字 | 一次重答后使用 `config_schema=Context` |

另行审阅 0.2.0 的修复代码并在该版本的本地测试环境验证。原构造方式抛出 `TypeError`。修复后的图分别接收 `alpha`、`beta` 两个配置值，输出均与输入一致。此项人工检查独立于程序。生成回答中节点的 `config` 类型标注没有准确表达外层配置字典的结构，静态关键字检查也不验证这类问题。两组验证针对指定故障，不能估算模型自然出错率或整体修复成功率。

## 阅读代码的顺序

1. [回答生成](../src/relyassist/runtime.py)中查找 `async def finalize`。只有模型模式、所选项目有目标版本且发现唯一可用的 LangGraph 签名服务时，才启用校验。原先模型每返回一段文本，后端就发送一次 token 事件。现在启用校验的轮次先暂存整段回答，仍发送进度、工具和引用事件，待核验后再发送正文。其他配置保留原有输出方式。
2. [解析回答中的调用](../src/relyassist/code_check.py)提取 Markdown 的 Python 代码块。对 `from langgraph.graph import StateGraph as SG` 和 `SG(State, context_schema=Context)`，先从导入确定 SG 指向哪个类，再从 `ast.Call.keywords` 取得 `context_schema`。不执行用户项目或回答里的代码。
3. [本地签名工具](../src/relyassist/signature_server.py)在选定项目的安装包源码中读取真实定义，返回脱敏签名和源码行号。校验器复用本轮已取得的同一符号的签名，缺少时通过项目的只读 MCP 注册表调用，仍遵守权限、版本和工具预算。
4. [冲突判定](../src/relyassist/answer_guard.py)只使用可核实的信息。明确冲突时，把符号、行号、错误关键字和签名反馈给模型，最多额外生成一次并重新检查。预算不够、同一接口缺失、再次冲突或已识别的调用无法获得匹配签名时，拦截草稿并返回错误。原始错误草稿不进入聊天历史或 token 事件。
5. 查看运行记录中的 `answer_keywords`。其中 `checked` 是核验过显式关键字的符号，`incomplete` 表明还有未确认的部分。`release` 仅代表通过此项交付条件，不代表代码一定能运行。0.2.0 的修复回答中，构造函数已经复核，`graph.invoke(..., config=config)` 的实例类型未静态推断，因此仍标注了检查不完整。

## 可检查的边界

- 目前只覆盖有明确导入的 StateGraph 构造函数、Send 构造函数和 interrupt 的显式关键字，支持导入别名。未尝试跨代码块传递导入信息。
- 遇到重名覆盖、运行时拼装的参数、动态展开、无法确认的实例方法，无法下结论时给出提示。函数接受 `**kwargs` 时，未显式列出的名称也可能被处理。未使用围栏的自然语言和行内代码不在检查范围。
- 已发现明确冲突的接口在重答时需要再次被识别并核验。只删掉错误示例不会被当作修复成功。对纯位置参数改写等保守情形也可能拦截。
- 首次可见正文的等待时间增加。重试消耗现有的调用预算。接入外部助手的 `search_project_docs` 只能返回证据，无法检查宿主随后独立生成的文本。

## 本地演示

在 RelyAssist 根目录运行下列命令即可离线复查，首稿和纠错文本均使用固定样例。第二条使用本工作区两个独立测试项目。需要另行付费验证时，第二条显式增加 `--live` 才会发起一次真实模型纠错，不传 `--write` 不会覆盖原记录。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 -m pytest tests/test_code_check.py tests/test_answer_guard.py -q
.\.venv\Scripts\python.exe -I -B -X utf8 scripts/verify_answer_guard.py ../output/relyassist-version-case/lg020 ../output/relyassist-version-case/lg066
```

[AST 单元测试](../tests/test_code_check.py) · [工作流与错误处理测试](../tests/test_answer_guard.py) · [两版对照脚本](../scripts/verify_answer_guard.py)
