# 印度英语全参数微调实验记录

## 实验问题

检验在公开印度英语教育语音上，对现有 Whisper Small 进行 PyTorch 全参数微调，能否提升不重叠来源视频上的英语 ASR 准确度。

## 数据

- 数据集：AI4Bharat 发布的 NPTEL2020 Indian-English Speech Dataset Pure Set。
- 官方说明：https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset
- 官方下载：https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset/releases/tag/v0.1
- 下载包大小：188,815,224 字节。
- 下载文件 SHA-256：cad8b68cce78adb4af2b432a2112d43c4c4425b0762564db20a03c3263bc051e。
- 对齐后纳入清单：998 条片段，合计 2.17 小时。
- 文字采用发布包内的 corrected_txt。源视频 ID 用作分组键，避免同一来源的视频片段跨训练、验证或测试集合。
- 按源视频分组，随机种子 42：训练 800 条，验证 99 条，测试 99 条。
- 该小型 Pure Set 适合课程实验和初步评估，不代表完整 NPTEL 语料或实际课堂的印度口音覆盖。

## 方法

- 基座：项目本地 openai/whisper-small，PyTorch 2.9.1+cu128。
- 训练：Whisper 编码器与解码器全部参数均参与更新，共约 242M 参数；非 LoRA。
- 硬件：RTX 4070 Laptop，约 8 GiB 显存。
- 优化：BF16 autocast、梯度检查点、每卡批量 1、8 步梯度累积、Adafactor，学习率 1e-5，共 3 轮。
- 选模：以 99 条验证片段 WER 选最低值的第 1 轮检查点。测试集未参与选模。
- 指标：大小写和标点归一后的词错误率 WER。较低表示较好。
- 首轮测试已使用贪心解码完成。之后的解码改进和模型核对仍使用同一保留测试集，结果作为后续探索性测量，不视为新的独立测试集。

## 结果

| 同一保留测试集配置 | WER | 参考词错误数 |
| --- | ---: | ---: |
| 原模型，贪心解码、标准生成 | 16.85% | 273/1620 |
| 全参数微调第 1 轮，贪心解码、标准生成 | 21.11% | 342/1620 |
| 原模型，贪心解码、应用直出路径 | 16.91% | 274/1620 |
| 原模型，3-beam、应用直出路径 | **15.06%** | **244/1620** |
| 全参数微调第 1 轮，3-beam、应用直出路径 | 19.94% | 323/1620 |

最终应用直出路径上，贪心解码切换到 3-beam 少错 **30 个词**，WER 下降 **1.85 个百分点**。99 条片段的总处理时间由约 27 秒增至约 36 秒。验证集上，原模型 3-beam WER 为 14.75%，全参数微调第 1 轮为 16.47%，学习率 2e-6 单轮候选为 18.07%。当前应用保留原始 Whisper Small，实时字幕用贪心解码，完整转写用 3-beam。

3-beam 的准确率数字来自同一保留测试集上的解码配置探索，不是新的独立测试集。原数据只有视频 ID，没有真实说话人 ID，因此不同视频仍可能由同一讲师录制。该结果可用于课程阶段的工程选择，不能表述成经过说话人隔离的印度口音基准性能。后续正式结论应再收集含说话人标识、未用于本轮开发的课堂语音。

首轮全参数微调在标准贪心解码测试中将 WER 从 16.85% 提高到 21.11%。在应用的 3-beam 直出路径中，微调模型也落后于原模型。这次训练展示了完整 PyTorch 全参数更新和评测流程，但微调本身没有提升留出语音效果。

训练损失从第 1 轮的 0.4970 降至第 3 轮的 0.0768，但验证 WER 从第 1 轮的 18.07% 升至第 3 轮的 18.75%。训练损失降低不等于泛化准确率提升。

## 复现命令

运行以下 PowerShell 命令：

    & .\.venv\Scripts\python.exe .\prepare_indian_english_data.py
    & .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode split
    & .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode baseline
    & .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode train --epochs 3
    & .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode compare

实验清单、说话人分组、模型权重和逐条识别结果在本机 data/indian_english/ 与 models/whisper-small-indian-english/。这些文件已通过 .gitignore 排除，不会随源码提交。

## 限制

- 仅评估 NPTEL 教育领域的小型 Pure Set，不代表 Svarah 的 117 位说话人多地区口音基准。
- 课程领域差异、字幕校正质量和测试样本差异可能影响结果。
- 当前实验未经过多随机种子或跨数据集复现。
- 验证过的通用印度英语初始提示使验证集 WER 增至 37.22%，加入宽泛术语提示后增至 53.12%。Whisper 会把提示上下文带入解码结果，通用提示不应直接套用。
- 应用通过直接生成文本，再将每 15 秒音频块作为来源时间范围，避免原时间戳管线的错词增加。块边界约有 1 秒重叠并执行文字去重。该时间范围是块级定位，并非词级强制对齐。
- 3-beam 比贪心解码多花约 31% 的测试处理时间。正式实时字幕继续使用贪心解码，课后最终稿使用 3-beam。
- 公开仓库 README 描述其来源视频使用 Creative Commons 内容；本地逐条抓取元数据未为所有视频记录明确许可证。课程内外再分发数据或微调权重前，需逐项核对数据与来源内容的使用条件。
