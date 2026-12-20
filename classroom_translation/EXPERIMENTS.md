# OPUS-MT 英中课堂适配实验

项目使用 [Helsinki-NLP/opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh) 基座。每轮都从原始基座开始，只训练最后一层解码器交叉注意力的 1,050,624 个参数。上一轮的权重只用于同一批试题上的横向比较。仓库保存三份适配参数和训练记录，基座由下载脚本另行获取。三个适配文件均不能单独推理。

## 实验结果与文件

| 轮次 | 训练句数 | 评测句数 | 步数 | 原始模型 | 本轮适配 | 文件 |
|---|---:|---:|---:|---:|---:|---|
| 课堂 | 11 | 7 | 16 | 17/20 | 17/20 | [参数](runs/classroom-pilot/classroom_adapter.safetensors) · [逐句对照与损失](runs/classroom-pilot/report.json) |
| 加入公开课 | 45 | 18 | 96 | 22/43 | 27/43 | [参数](runs/open-course-pilot/classroom_adapter.safetensors) · [逐句对照与损失](runs/open-course-pilot/report.json) |
| 加入技术句对 | 77 | 20 | 144 | 39/57 | 43/57 | [参数](runs/technical-pilot/classroom_adapter.safetensors) · [逐句对照与损失](runs/technical-pilot/report.json) |

分数为预设词面检查命中次数除以检查总数，每句可以包含多项检查。每轮评测集不同，只比较同一行。第三轮的同一份试题上，第二轮权重命中 41/57，第三轮命中 43/57，第三轮加当时的术语表命中 45/57。[术语表诊断](runs/open-course-pilot/course-terms-diagnostic.json) · [桌面原型对比](runs/technical-pilot/desktop-quality-comparison.json)。[后续两门公开课的 135/137](../VALIDATION.md) 使用另一套 Hy-MT2 翻译流程，衡量不同任务。

## 本地复现

在已安装主项目依赖的环境中，从仓库根目录执行。默认使用 CPU，沿用报告中的线程数、批大小、学习率、训练步数与随机种子 42。可加 `--device cuda`。驱动、设备或库版本不同可能改变输出。

```powershell
python download_models.py --profile opus
python -m classroom_translation.reproduce --round 1
python -m classroom_translation.reproduce --round 2
python -m classroom_translation.reproduce --round 3
```

每条命令可独立执行，输出保存在 `runtime/` 下的独立目录，保留仓库中的原始实验。主程序使用 `models/classroom_adapter.safetensors`。该文件由下载脚本从第三轮复制，同名文件内容不同时会中止并提示。需使用主程序识别音频时，另执行 `python download_models.py` 下载 Whisper。

## 语料及来源

- [课堂训练集](data/train.jsonl)和[课堂评测集](data/eval.jsonl)来自两节不同的云计算课。保留编辑后的教学句、中文草稿及检查项，重新编号，去掉日期、音频位置、原始转写和本机路径。组员请勿提交私人录音或含身份信息的导出结果。
- [公开课训练集](data/open-course-train.jsonl)包含 34 条改写句对，[评测集](data/open-course-eval.jsonl)含 18 条。按整讲分组，原始课程链接在各行的 `source_url` 中。中文参考由 AI 起草，仍需核对。
- [技术训练集](data/technical-train.jsonl)、[技术评测集](data/technical-eval.jsonl)和[跨课程评测集](data/cross-course-eval.jsonl)为 AI 编写的样例。
- MIT OpenCourseWare 的课程资料来自 6.830 Database Systems（Michael Stonebraker，第 10、11 讲）、6.172 Performance Engineering of Software Systems（Julian Shun，第 14、15 讲）、6.033 Computer System Engineering（Katrina LaCurts，第 18 讲）和 6.006 Introduction to Algorithms（Justin Solomon，第 9、10 讲）。
- [演示录音](data/mit6006-dfs-demo.wav)节选自 Justin Solomon 的 [MIT 6.006 Lecture 10, Depth-First Search](https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/resources/lecture-10-depth-first-search/)，2020 年春季，01:13.660 至 02:00.240，转为 16 kHz 单声道 WAV。公开课句对按讲义及字幕改写并翻译。上述 MIT OCW 节选、改写及相应报告中的衍生材料按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 分享，保留原作者与 MIT OpenCourseWare 署名，限非商业使用，改编后须以相同许可分享。[MIT OCW 使用条款](https://ocw.mit.edu/pages/privacy-and-terms-of-use/)。
