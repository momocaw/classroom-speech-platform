# 第 12 组全组验收记录

2026 年 12 月 18 日 · 桌面入口为 `python classroom_gui.py`。按 [README](README.md) 安装运行依赖和本地权重。已有原型的同学也请从仓库根目录启动，单独运行翻译原型无法看到其余模块。

## 合并范围

| 来源 | 合并版位置 | 主要职责 |
| --- | --- | --- |
| 主分支 `acc0ab2` | `audio_recorder.py`、`whisper_asr.py`、`live_transcription.py` | 录音、实时预览、分段转写 |
| 翻译 `c23a302`、联调 `37d124c` | `classroom_gui.py`、`classroom_translation/` | 桌面窗口、双语字幕、跨段提示、分段回听 |
| 纠错 `ada3ada` | `auth.py`、`correction_core.py`、`revision_service.py` | 账号、受约束纠错和历史版本 |
| 成员 4 的 `member4.zip` | `knowledge_cards.py`、`study/`、`tests/study/` | 重点分类、标题提取、证据、存储、备份、训练对照和可视化 |
| 日程 `b701a37` | `classroom_events/` | 规则提取、候选确认、日历、命令行、日志和数据校验 |

日程分支的 19 个 Python 文件统一放入包内。保留联调版的待确认事务更新、当前修订过滤和日志改动。未带入分支里的 Python 缓存。成员 4 的原始压缩包已在主分支中，应用启动时不解压、不加载其中的数据库和 pickle 模型。两个模块复用带时区的课堂片段类型，新生成的卡片保留录音与修订标识。桌面程序按相同摘录合并证据，避免单凭标题相同误合并不同定义。

## 桌面验收顺序

1. 登录本地测试账号，打开英语录音，设置课程名，完成转写和双语字幕生成。点击字幕行，检查回听起止位置。
2. 修订一个术语，保存并关闭纠错窗口。核对译文刷新及未改段落的时间戳。
3. 生成知识卡，从课程卡片查看摘录、原片段译文和回听证据。修改原文后，重新生成以更新已保存的卡片。
4. 使用包含明确作业安排的片段，填入真实课堂开始时间和时区。提取后先检查候选，逐条确认再导出日历。只讲知识的录音可能没有日程候选。
5. 重新打开同一音频，检查字幕恢复。切换到另一账号，检查课程卡片和日程隔离。

## 复测

在已配置桌面环境的仓库根目录运行。下列测试使用临时数据。日程演示仅对预设样例模拟确认，输出在 `runtime/demo/`。训练对照和数据重建也写入 `runtime/`，不会覆盖随项目提供的标注。

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q tests
python -m study.demo
python -m study.train_salience
python -m study.generate_dataset
python -m classroom_events.demo
python -m classroom_events --help
```

- 全量回归共 42 项，含 17 项知识管理原包测试、英文提示词、日程标注格式及命令行与桌面共享临时数据库的往返测试。只运行 `unittest discover` 不会收集 pytest 函数用例。
- 本地 RTX 4060 Laptop 使用仓库随附的 46.58 秒英语示例复测，两套翻译模型 OPUS-MT 和 Hy-MT2 各生成 4 段字幕。末段播放在 46.58 秒停止，重开后未重新翻译。用 `python download_models.py --profile all` 准备两套模型。较长录音的测试和质量限制见[课堂评测记录](VALIDATION.md)。
- 英文重点分类使用 360 条标注，三类各 120 条。按类别分层、随机种子 42，288 条训练、72 条留出。仅在训练集做五折交叉验证。逻辑回归与多项式朴素贝叶斯的平均验证准确率分别为 94.11% 和 83.33%，留出集分别为 95.83% 和 83.33%。这些是标注句分类指标，不能代表真实课堂或整套系统的准确率。桌面程序按需从标注训练并缓存逻辑回归模型。
- 日程命令行默认使用 `runtime/events/` 下的独立实验库，桌面主程序按账号隔离学习库。共享数据库的测试显式指定临时文件。成员 5 的 `python -m classroom_events.train_event <数据.jsonl>` 校验 text、label 和 recording_id。当前以规则提取为主，`classifier.py` 使用内置小样本提供类别提示，不能替代人工确认，也不能代表真实课堂准确率。
