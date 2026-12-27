# 英语课堂转写与双语字幕评测

## 12 月 20 日复测

下表统计两门公开课的术语命中次数，分母为参考字幕中每段出现的不同词表项数。对照使用相同的 Whisper 英文转写和 Hy-MT2 权重。调整项包括英文口语比较句、翻译提示和学科术语处理。OPUS-MT 的三轮训练使用独立评测集，不适用此表。[逐课程汇总与缺失项](classroom_translation/runs/general-quality/team-validation.json)

| 版本 | 线性代数 | 微观经济学 | 总计 |
|---|---:|---:|---:|
| 修改前，使用相邻片段 | 68/72 | 64/65 | 132/137（96.35%） |
| 修改后，关闭相邻片段 | 70/72 | 64/65 | 134/137（97.81%） |
| 修改后，使用相邻片段 | 71/72 | 64/65 | 135/137（98.54%） |

同一套 60 个片段共 180 个转写块，参与过调试。两次 origin 和一次 row 恢复了命中。水和钻石供给量的比较方向在复测时也已恢复，但术语计数无法体现这些语义差异。仍有方程和机会成本漏检，不能用此指标推算整句翻译准确率。

另外在每门课约第 24 分钟起取 6 段，每隔 36 秒选择最近的字幕起点。12 段共 429.78 秒，英文词错误率 91/1073（8.48%）。术语检查命中 15/15，仍出现列向量分量译成算式、否定对象混淆等问题。讲者与前表相同，未对该时段进行新旧版配对比较。

组内真实课堂使用 120 秒云计算节选，得到 11 段双语字幕，两套模型均复用了同一份转写。恢复已有字幕时新增翻译为 0 条。生成 1 张知识卡、0 条事务候选。该录音不随仓库提供，示例音频的输出数量也会不同。

使用下方复测步骤准备文件后，可在项目根目录运行以下补充检查。第一条使用临时账号，模拟缺少模型并恢复，验证真实翻译、回听、知识卡和日程提取。默认配置也可只指定 `opus-cpu`。后两条使用 Hy-MT2 GPU。

```powershell
python verify_subtitles.py classroom_translation/data/mit6006-dfs-demo.wav --workflow --modes opus-cpu hy-gpu
python verify_lectures.py $folder --holdout
python verify_translation.py $folder --holdout
```

## 12 月 17 日原始评测

2026 年 12 月 17 日，在 RTX 4060 Laptop GPU 上使用本地 Whisper Small（英语，3 束搜索）和 Hy-MT2 1.8B Q4_K_M。使用两门公开课做本次独立测试，未将这些片段用于本次训练。现有数据可以衡量英文转写错误和特定术语的保留情况，尚无逐句人工译文评分。

## 结果

| 课程 | 片段时长合计 | 英文词错误率（编辑次数／参考词数） | 逐段翻译术语命中 | 参考相邻片段后 |
| --- | ---: | ---: | ---: | ---: |
| [MIT 18.06 线性代数第 1 讲](https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/resources/lecture-1-the-geometry-of-linear-equations/index.html) | 1,077.72 秒 | 10.11%（236/2,334） | 67/72 | 68/72 |
| [MIT 14.01 微观经济学第 1 讲](https://ocw.mit.edu/courses/14-01-principles-of-microeconomics-fall-2023/resources/lec-1-introduction-to-principles-of-microeconomics-and-supply-demand/) | 1,079.30 秒 | 10.21%（318/3,114） | 64/65 | 64/65 |
| 合计 | 2,157.02 秒 | **10.17%（554/5,448）** | **95.62%（131/137）** | **96.35%（132/137）** |

相邻片段帮助模型把线性代数第 22 个片段的 columns 从“栏目”改为“列”。两组使用相同的英文转写、模型与术语后处理，只有跨段提示不同。净增 1 项，约 0.73 个百分点，样本不足以证明普遍提升。

## 计分方法与误差

- 每门课从约第 60 秒开始，按 36 秒间距取最近的官方字幕起点为边界，连续截取 30 段。两门课共 60 段，模型再分为 180 个转写块。
- 英文词错误率（WER）等于将转写与英文字幕对齐所需的最少替换、删除、插入次数之和除以参考词数。转为小写，保留英文、数字与词内撇号。数字读法未统一，字幕本身的编辑也可能计入误差。该指标越低越好。
- 依据英文字幕预选每门课 12 个术语，共 24 个，其中 23 个实际出现。同一术语在一个参考片段内最多计一次。对应片段的中文结果任一处出现词表认可的译法即算命中，包括识别阶段漏掉术语的片段在内。单字匹配可能误计，同义译法也可能漏计。词表见 `verify_translation.py`。
- 线性代数有两次 origin 译作“起点”，另有方程和行各一次未命中。微观经济学中“机会成本”在转写阶段已遗漏。第 16 个经济学片段中，原意是水的供应比钻石多，译文却写成水的供应更有限。即使“供应”命中，句意仍可出错。现已为部分比较结构增加回听提示，未自动改写译文。
- 两名讲者的公开课无法覆盖国际学院课堂的多种口音、混响及远距离收音。要估计整句可用率，需另取实际课堂样本，请双语评审独立核对关键事实、数字、否定和比较方向。本次没有给知识卡和日程识别准确率打分。

## 20 分钟长录音与联调

线性代数第 1 至 21 分钟与上表样本重叠，时长不重复计算。用模拟输入流将 16 kHz 单声道音频按 50 毫秒一块加速送入实际录音写盘模块。回读的 1,920 万个采样点与输入逐字节一致。此项未测试真实麦克风连续采集或设备中断。

桌面程序重新打开该 WAV 后，转写用时 103.76 秒，翻译用时 38.17 秒，共得到 86 段非空双语字幕。末段回听在 1,200,000 毫秒处停止。再次加载时复用全部译文。界面定时器目标间隔 100 毫秒，观察到的最大间隔为 250 毫秒。耗时为单次运行记录，会受模型加载和其他显卡任务影响。

22 项自动化测试通过，覆盖修订后重新翻译、回听时间、账号隔离、知识卡版本、待确认事务更新、重复确认、改期、取消、日历导出及学习数据库备份恢复等。功能测试只验证相应流程。

## 复测步骤

按 README 配置本地模型与 Python 环境。将公开课文件保存在仓库外的同一目录，按下表命名。脚本会写入含原文、转写及译文的本地中间文件，请勿提交这些文件。

| 课程 | 视频 | 字幕 |
| --- | --- | --- |
| 线性代数 | [math.mp4](https://archive.org/download/MIT18.06S05_MP4/01.mp4) | [math.vtt](https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/d292ec07b3ed5124ae1409dc520e61fe_J7DzL2_Na80.vtt) |
| 微观经济学 | [econ.mp4](https://ocw.mit.edu/courses/14-01-principles-of-microeconomics-fall-2023/1401-lecture01-2023sep06_360p_16_9.mp4) | [econ.vtt](https://ocw.mit.edu/courses/14-01-principles-of-microeconomics-fall-2023/1eUcoskiOny7uj-hC8hI-l230fqqWeRCH_transcript.webvtt) |

在项目根目录依次运行，确保每一步成功后再继续。请使用未启用 Python 优化选项的环境，以保留脚本断言。

```powershell
$folder = '../work/validation'
python -m unittest discover -s tests -v
python verify_lectures.py $folder
python verify_translation.py $folder
python verify_translation.py $folder --names math econ --baseline
$wav = Get-ChildItem $folder -Filter 'recording-*.wav' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
python verify_subtitles.py $wav.FullName --modes hy-gpu
```
