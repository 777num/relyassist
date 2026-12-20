# 参与 RelyAssist 开发

[首页](README.md) · [英文简介](README.en.md) · [项目架构](docs/architecture.md) · [评测方法](docs/acceptance.md)

## 复现问题

请在 [Issues](https://github.com/777num/relyassist/issues) 中附上最小问题、Python 与框架版本、项目里的依赖约束、期望结果和实际结果。若与检索相关，提供一条适用的上游链接，并说明是否指定了项目或版本。

请勿上传 `.env`、密钥、个人目录、完整数据库或未脱敏的执行记录。报告多轮问题时，只保留能触发问题的对话和必要的状态。

## 安装与检查

```bash
uv sync --frozen --extra dev --python 3.12
uv run --frozen ruff check .
uv run --frozen pytest
uv run --frozen python scripts/check_secrets.py
uv run --frozen relyassist evaluate --check
uv run --frozen relyassist benchmark --check
uv run --frozen python scripts/rag_ablation.py --check
```

默认配置无需模型密钥。若本地启用了在线向量服务，请先把 `RELYASSIST_EMBEDDING_PROVIDER` 改回 `tfidf`。改动前端时运行 `node --check src/relyassist/static/app.js`，可参考 [CI](.github/workflows/ci.yml) 查看跨平台检查。

## 按改动选择回归测试

| 修改内容 | 建议验证 |
| --- | --- |
| 依赖解析、目标版本 | `tests/test_version_binding.py` 和 `tests/test_version_policy.py`，覆盖多版本、锁文件变化和用户纠正 |
| 检索与片段 | [数据来源及标注](data/README.md)、[消融脚本](scripts/rag_ablation.py)。记录排名退化的案例，比较同一批问题 |
| 只读工具和代码校验 | `tests/test_mcp_registry.py`、`tests/test_code_check.py`、`tests/test_answer_guard.py`。补充无法判断和明确冲突两种分支 |
| 会话与流式响应 | `tests/test_recovery.py`、`tests/test_runtime_safety.py` 和 `scripts/recovery_matrix.py`，检查取消后再追问的结果 |

提交 PR 时说明问题、行为变化及运行过的检查。若更新语料，请保留上游仓库、固定提交、原始路径、适用版本和许可。若基准发生变化，请说明哪些问题发生变化以及原因，再更新对应的记录。

## Contributing in English

English issues and pull requests are welcome. Include a minimal reproduction, the relevant package versions, expected behavior and a redacted result. Use the offline checks above, add a regression test for changed behavior and identify any affected benchmark cases. Keep credentials, personal paths and local databases out of reports.
