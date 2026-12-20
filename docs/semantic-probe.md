# 14 个版本约束问题的语义召回与重排实验

## 实验边界

[同一批 14 个问题](../data/eval/langgraph1_holdout.jsonl)中中文 9 题、英文 5 题，目标环境为 LangGraph 1.0.5 或 1.2.24。每题只标了一处证据。按当前应用相同的包名和版本范围过滤，命中要求同一个固定快照、文件路径，以及片段原文包含指定短句。其他同样合理的段落可能被记为未命中。测试仅度量检索，未执行回答生成。整个实验用本地 CPU，无在线推理或额外生产依赖。

- 词项基线直接调用 RelyAssist 的默认 `hybrid`，包含术语扩展、BM25、TF-IDF、融合与已有排序规则。
- 语义支路使用 [多语 MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) 的 [INT8 ONNX](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900)。长度 128，标题和章节最多占 30 个词元。正文按剩余长度无重叠分窗，避免长代码只剩开头。掩码平均池化后做单位化，取各窗口余弦相似度的最大值作为片段得分。长片段拥有更多命中机会，这可能引入偏差。
- 融合层对两支各前 20 名等权求和，每个入围名次贡献 `1 / (60 + rank)`。所有问题共用同一参数，未按问题调权。
- 重排实验采用 [多语 mMARCO Cross Encoder](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825)，分别给词项和融合的前 20 名打分。输入为问题、标题、章节和正文，最多 256 个词元，超长时截断文档尾部。重排只能移动候选内部的顺序。候选完全遗漏时，再强的重排模型也无法找回目标。

## 对照结果

| 方法 | 首位命中 | 前五命中 | 前二十命中 | MRR@5 | 中文前五 | 英文前五 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 现有词项基线 | 6/14 | 11/14 | 13/14 | 0.5833 | 7/9 | 4/5 |
| 多语向量 | 3/14 | 7/14 | 12/14 | 0.3060 | 2/9 | 5/5 |
| 词项与向量融合 | 6/14 | 13/14 | 13/14 | 0.6274 | 8/9 | 5/5 |
| 词项候选再重排 | 3/14 | 10/14 | 13/14 | 0.4429 | 7/9 | 3/5 |
| 融合候选再重排 | 5/14 | 10/14 | 13/14 | 0.5238 | 7/9 | 3/5 |

此次没有返回超出索引版本约束的片段。通用 1.x 文档实际支持哪些具体 API 仍需单独核对。MRR@5 计算每题前五中首个命中位置的倒数，未命中记零，按题求均值。

- **看增益。** h12 并行分支恢复对应的 `pending checkpoint writes` 在词项候选中排第 8，向量排第 1，融合排第 2。h03 递归限制从第 10 升到第 5。两道新增命中的题原来都已在词项前 20，说明此次主要改善了证据位置。h07 则从首位退到第 4。
- **看失败。** h10 节点发送自定义进度消息所需的 `get_stream_writer` 在两路前 20 中均未出现。可增加更多无直接函数名的中文改写题，单独评估候选召回。h12 在融合后重排降到第 18，说明即使召回成功，打分模型也可能挤掉目标。此处没有定位到截断或训练语料中的具体原因。
- **看开销。** 771 份候选片段分成 2,223 窗，本次 CPU 编码约 41 秒。14 题单次顺序执行，词项路径中位 3.41 ms，向量路径中位 8.46 ms。后者计查询编码和扫描，排除预先筛选版本的成本。词项、融合候选各重排 20 条额外耗时中位数分别为 1,106.19 和 1,064.39 ms。均不含首次加载模型，未测并发或端到端回答延迟。
- **取舍。** 融合值得拿更多盲测问题复核。此次 Cross Encoder 让融合候选的中文首位命中从 3/9 到 5/9，英文从 3/5 到 0/5，整体前五命中也下降。因此仍保留生产默认词项方案。这组小样本已用于方案比较，下次调优需要独立测试集，不能推广到所有嵌入模型和重排器。

## 复现方法

已安装 RelyAssist 的 Windows 仓库中，从根目录执行下列命令。仅首次准备模型需要网络，两个 ONNX 权重各约 118 MB。临时库装入忽略提交的独立目录。脚本离线运行，先核对四份文件的 SHA-256，再做 CPU 推理。模型转换版本、分词文件、索引和题集指纹见[逐题原始结果](evidence/semantic-probe.json)。不同 CPU 的量化推理可能造成接近分数的排序差异。

```powershell
$d = '.cache/semantic-probe'
New-Item -ItemType Directory -Path $d -Force | Out-Null
uv pip install --cache-dir "$d/pip" --python .\.venv\Scripts\python.exe --target "$d/packages" --only-binary :all: --no-deps onnxruntime==1.23.2 numpy==2.3.5 tokenizers==0.22.1 flatbuffers==25.9.23 protobuf==6.33.5
$emb = 'https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/2c4055b12046f11709e9df2c122e59ffbdc2f900'
$ce = 'https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/resolve/1427fd652930e4ba29e8149678df786c240d8825'
Invoke-WebRequest -UseBasicParsing -Uri "$emb/onnx/model_int8.onnx" -OutFile "$d/model_int8.onnx"
Invoke-WebRequest -UseBasicParsing -Uri "$emb/tokenizer.json" -OutFile "$d/tokenizer.json"
Invoke-WebRequest -UseBasicParsing -Uri "$ce/onnx/model_quint8_avx2.onnx" -OutFile "$d/ce-model_quint8_avx2.onnx"
Invoke-WebRequest -UseBasicParsing -Uri "$ce/tokenizer.json" -OutFile "$d/ce-tokenizer.json"
.\.venv\Scripts\python.exe -B -X utf8 scripts/semantic_probe.py
```
