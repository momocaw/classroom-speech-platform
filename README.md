# 面向国际学院课堂的双语语音理解及学习管理平台

## 本机专项模型与工科课堂

在已配置的 Python 环境中运行 `python classroom_gui.py`。默认使用通用多语种模型。任意授课语言下都可以打开 **识别模型**。选择印度英语专项模型会自动切到英语，选择简体中文或中英混合会切回通用模型。系统不推断讲师身份。

录音时可随时切换模型。加载期间录音继续，模型就绪后用于后续实时字幕。停止时按当时的设置重新识别整段录音。文件转写开始后更改的设置将在下次转写时生效，点击 **开始转写** 即可用新模型重做。

点击 **启动设置** 可以查看下次启动与当前选择。选择 **将当前选择设为启动默认值** 才会把授课语言、识别模型和翻译模型写入本机 `data/classroom-settings.json`。选择 **清除已保存的启动设置** 会删除这个文件，当前选择保持不变。

- **模型对照** 读取本机实验结果，可按错误减少或增加筛选，回听 NPTEL 片段，或载入工作台重新识别。两个专项模型在这批印度英语样本上有改善，在两门 MIT 公开课的合计错误数都较高。专项模型的英文标点和大小写可能较少。
- **工科示例** 是本机合成的练习录音。转写后在 **术语与重点** 按专业筛选或搜索，双击回听原片段。术语译名来自词表。英文重点分类使用 360 条原标注和 180 条专业样句，辅以课堂提示词。重点标签和日程线索都需核对。普通课程可用 Hy-MT2 翻译，也可在双语字幕选择 OPUS-MT 工科版对照。
- **导出结果** 保存当前版本的 SRT 或 JSON，未翻译时导出原文。SRT 避开相邻音频窗口的交叠，JSON 保留回听范围。登录后，学习数据菜单可备份和恢复卡片与日程，不含账号、录音或字幕。应用运行且已登录时显示未来 48 小时内的已确认事务，以及今明两天的全天事务。只有工科合成示例会预填当天北京时间 09:00 作为模拟上课时间。

### 重建专项模型

先完成默认模型下载并安装 CUDA 版 PyTorch。下列命令用于**新环境**，不覆盖已有专项权重。生成合成语音需要 Windows SAPI 的两种英文桌面语音，当前使用 David 训练、Zira 测试。只做文本实验可省略 `--speech` 和语音模型训练。原始数据与训练产物只保存在本机。

```powershell
python project_cache.py -m pip install pywin32
python prepare_demo.py
python -m academic.prepare --speech
python prepare_indian_english_data.py
python train_accent.py
python train_accent.py --name india-stem --courses
python -m academic.focus
python train_correction.py
python -m classroom_events.train_event
python -u -m classroom_translation.train_translation --model-dir models/opus-mt-en-zh --device cuda --train classroom_translation/data/train.jsonl --train classroom_translation/data/open-course-train.jsonl --train classroom_translation/data/technical-train.jsonl --train data/academic/train.jsonl --eval data/academic/test.jsonl --output models/academic-opus --previous-adapter models/classroom_adapter.safetensors --batch-size 8 --steps 320 --learning-rate 0.00015
```

把 [公开课复测步骤](VALIDATION.md) 中的 math、econ 视频与字幕按原文件名放入 `data/ocw/`，再运行 `python -m academic.benchmark`。脚本按字幕边界取每门课约第 60 至 204 秒的 12 段，另检查 60 句新合成语音。专业术语已在训练中出现，测试用另一种声音和新例句。翻译训练日志里的 `reference_zh` 对这批测试是术语参考，词面命中只统计指定译名。NPTEL 沿用历史测试集，按源视频隔离，不能保证讲师隔离。请勿把合成语音成绩当成真人课堂准确率。

《Python程序设计》课程第 12 组项目。当前原型支持在 Windows 上录制课堂音频、保存 WAV，并通过本地 Whisper Small 生成带时间戳的转写。语言模式包括英语、简体中文和中英混合。录音时提供滚动字幕，停止后根据完整录音生成最终稿。

五人合并版统一从 `classroom_gui.py` 启动。首次运行请先按[本地运行](#本地运行)和[离线模型](#离线模型)配置环境。各成员的代码位置、复测命令和限制见[全组验收记录](TEAM_INTEGRATION.md)。

## 组员快速开始

从 GitHub 克隆或下载默认分支 `main`，进入含有 `classroom_gui.py` 的项目根目录。首次使用请按[本地运行](#本地运行)创建环境、安装依赖并启动。已配置好环境的组员可直接在该环境中运行以下命令。

```powershell
python download_models.py
python classroom_gui.py
```

默认约下载 1.29 GB，安装 Whisper Small 和 OPUS-MT 英中基座，并将仓库内的第三轮适配权重复制到本机 `models/`。点击 **示例录音 → 开始转写 → 双语字幕**，选择 **OPUS-MT 课程版 · CPU**，点击 **生成双语字幕**。如需使用 Hy-MT2 等其他组合，下表列出安装命令。

| 用途 | 命令 |
|---|---|
| 安装两套翻译及识别模型，含 Windows x64 Vulkan 运行文件，共约 2.46 GB 下载量 | `python download_models.py --profile all` |
| 仅安装 Whisper 和 Hy-MT2，含 Windows x64 Vulkan 运行文件 | `python download_models.py --profile hy` |
| 只做翻译训练，安装 OPUS-MT 和第三轮适配权重 | `python download_models.py --profile opus` |
| 已有基座，仅从仓库复制第三轮适配权重 | `python download_models.py --profile adapter` |
| 离线校验默认配置或完整配置 | `python download_models.py --check` 或 `python download_models.py --profile all --check` |

脚本只用 Python 标准库。配置和权重来自 Hugging Face 或 ModelScope，Windows 运行包来自 llama.cpp 的 GitHub Releases。每个文件按 [SHA-256 清单](model_checksums.json)校验，已有正确文件会跳过，失败时重新运行即可。遇到同名但内容不同的文件会保留原件并报错，请先自行备份并移出冲突文件。可用 `--dir` 指定独立下载目录，主程序仍从项目的 `models/` 读取。文件检查不测试显卡驱动或推理功能。

三轮训练、数据来源及复现命令见[翻译实验记录](classroom_translation/EXPERIMENTS.md)。新版术语评测和限制见[课堂复测](VALIDATION.md)。

## 双语字幕联调

运行入口为 `classroom_gui.py`。在主窗口打开英语录音，选择英语并点击 **开始转写**。完成后进入 **双语字幕**，选择本地模型，点击 **生成双语字幕**。点击字幕行或按回车可回听原片段。

录音中点击 **双语字幕 · 实时**，会在本机用 OPUS-MT 将英语译成中文，优先使用已安装的工科适配权重。正在说的英文先单独显示，成句后在下方显示一行中文。模型缺少标点时，系统结合停顿、分句提示词和词数断句，连续长句通常在 24 个词以内分段。已显示的英中句对会固定保留。**课堂原文 · 实时** 仍可根据后文补正。切回原文仍会继续翻译。中文原话直接保留。停止后清空临时译文，可根据完整转写重新生成正式字幕。缺少 OPUS-MT 时，录音与原文转写仍可用。

### 本地缓存

上位机、模型训练和测试进程使用项目根目录下的 `.cache/`，涵盖临时录音、模型库、编译和绘图库缓存。项目移动后路径随之更新。模型权重保存在 `models/`，用户录音保存在 `recordings/`。环境变量仅在当前进程及其子进程生效，系统环境和已有的共享缓存保持原样。

安装依赖时可用 `python project_cache.py -m pip install -r requirements.txt`，让 pip 缓存和安装临时文件也留在项目目录。直接运行 `python project_cache.py` 可查看缓存根目录。

登录后，系统按账号把原始转写和译文保存在 `data/classroom.sqlite3`。用同一账号重新打开未变动的原文件，可以恢复最新修订与字幕。文件路径、大小或修改时间变动后需重新转写。访客的翻译只在当前会话保留。

字幕生成后进入 **纠错与修订**，保存修改并关闭修订窗口。Hy-MT2 遇到疑似被切开的句子，会参考相邻片段的短句。修订后重新翻译改动段和引用了改动内容的相邻段，保留原有回听时间。其他段复用译文，再按上下文检查术语。鼠标悬停在橙色译文上可查看数字、否定、限定词、数学符号或比较方向等复核提示。提示仅供回听时参考。

出现橙色字幕时，点击 **定位待核对字幕** 可逐条查看原因，按回车回听，最后一条之后会回到第一条。条件、数量界限、比较方向、术语及原文重复等提示只用于筛查，未标记的字幕也可能有误。Hy-MT2 只在翻译输入中整理部分口语表达，课堂原文与时间戳保持不变。

转写失败时，先区分音频解码失败和模型缺失。前者可将可播放部分另存为 WAV 再打开，后者按下方清单补齐 `models/whisper-small` 后点击 **开始转写**。翻译失败时保留当前原文，按提示补齐模型或选择已安装的另一套模型，重新点击 **生成双语字幕**。备用提示只检查主要文件是否存在且非空，实际运行还依赖驱动和运行库。

### 课程卡片与课堂日程

登录后在 **课程** 栏输入或选择课程名。同一门课的多次录音使用相同名称，默认值取自文件名。两个入口共用当前修订稿，学习记录按账号保存到 `data/study/<账号编号>/study.sqlite3`。

1. **生成知识卡** 会按当前修订稿更新该录音的卡片。先生成双语字幕，再生成卡片，即可在 **课程卡片** 查看原片段译文和回听证据。原片段可能还包含摘录之外的内容。修订后请重新生成卡片。
2. 点击 **课堂日程**，填写带时区的实际授课开始时间，如 `2026-12-14T09:00:00+08:00`。选择 **提取待确认事务** 后，逐项核对原文、时间和提示，再确认或忽略。改期和取消需选择原日程。可把已确认记录导出为 .ics 文件。

知识库和英文标注来自成员 4，日程工作流基于成员 5 的 `member5-yinjinxi` 分支（`b701a37`）。此处接入规则提取，未评测日程识别准确率。代码层的备份恢复测试覆盖卡片和日程数据库，不包含原始音频和账号库。测试方法和结果见[课堂评测记录](VALIDATION.md)。

### 离线模型

主程序只使用一次下方说明中的 Whisper Small 转写。翻译模型选用以下任一套，均可切换 CPU 或 GPU。

| 方案 | 本地文件 |
| --- | --- |
| OPUS-MT | 将 [英中模型](https://modelscope.cn/models/Helsinki-NLP/opus-mt-en-zh) 的 PyTorch 权重、词表、配置及两个 spm 文件放入 `models/opus-mt-en-zh/`。将第三轮适配权重放在 `models/classroom_adapter.safetensors` 可启用课程版。无适配权重时使用基础版。GPU 模式需要 CUDA 版 PyTorch。 |
| Hy-MT2 | 将 [Q4_K_M 权重](https://modelscope.cn/models/Tencent-Hunyuan/Hy-MT2-1.8B-GGUF) 放到 `models/Hy-MT2-1.8B-Q4_K_M.gguf`。把 [llama.cpp b13045](https://github.com/ggml-org/llama.cpp/releases/tag/b13045) 的 Windows Vulkan 包解压到 `models/llama-vulkan/`，保留 llama-server.exe 和同目录 DLL。GPU 模式使用 Vulkan0。 |

基础模型、个人录音和数据库保存在本机。仓库附带的 **示例录音** 取自 MIT OpenCourseWare 的 [6.006 第 10 讲](https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/resources/lecture-10-depth-first-search/)，Justin Solomon 授课，截取 01:13.660 至 02:00.240 转为单声道 WAV，按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 分享，仅用于非商业课程演示。

### 联调测试

在已激活项目环境的根目录执行。下列命令安装测试依赖，运行全组自动化测试，再用默认下载的 OPUS-MT 课程版做桌面联调。脚本使用临时账号，模拟模型缺失和恢复，检查字幕、静音回听、知识卡、日程候选及再次打开时的译文复用。已安装完整模型且有可用 GPU 时可将最后的 `opus-cpu` 改为 `opus-gpu hy-gpu`。

```powershell
python project_cache.py -m pip install -r requirements-test.txt
python project_cache.py -m pytest -q tests
python verify_subtitles.py .\classroom_translation\data\mit6006-dfs-demo.wav --workflow --modes opus-cpu
```

## 本地运行

已在 Windows、Python 3.13 和 PyTorch 2.9.1 上验证。新环境可在 PowerShell 中运行以下命令。另有 NVIDIA GPU 时，可使用 PyTorch 官方安装指引选择和驱动兼容的 CUDA 版本。

```powershell
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe project_cache.py -m pip install 'torch==2.9.1'
& .\.venv\Scripts\python.exe project_cache.py -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe .\download_models.py
& .\.venv\Scripts\python.exe .\classroom_gui.py
```

已有项目环境时，可直接用该环境的 Python 运行 `classroom_gui.py`。模型下载完成后，录音与转写可离线运行。程序会自动选择可用的 CUDA 或 CPU。

选择录音输入和语言模式后，点击 **开始录音并实时转写**。直接说话时请选择麦克风，虚拟声卡只接收路由到它的音频。窗口最小化后录音继续。点击 **停止并保存** 后，音频保存在 `recordings/`，最终转写显示在窗口中。也可以通过 **打开音频** 转写已有文件。

命令行也支持转写，`--language` 可取 `en`、`zh` 或 `mixed`。

```powershell
& .\.venv\Scripts\python.exe .\whisper_asr.py .\your-audio.wav --language mixed
```

实时字幕每秒提交一次更新，取最近 6 秒的语音结合后文重新识别。原文用浅黄色标出改词。原文和双语字幕可以分别上下滚动。上滑时暂停自动跟随，滚到底部或点击 **回到最新** 即可恢复。

预览在 CUDA 上用 2 束搜索，CPU 上用贪心解码。预览时间为估算值，停止后用 3 束搜索重新识别整段录音，按 15 秒音频块定位。完成最终转写后，点击 **生成知识卡** 查看重点原文摘录和判断依据。点击卡片中的时间范围可回听对应录音片段。同一转写版本中正文相同的摘录共享一张卡，保留各次出现的证据。

知识卡结合提示词与分类模型筛选重点。中文和英文分别使用 36 条和 360 条标注，以 TF-IDF 表示词语特征，再用逻辑回归分类。访客生成的卡片只在当前会话中查看。

模型权重和课堂录音保存在本机。Whisper Small 模型及其 Apache-2.0 许可见 [模型主页](https://huggingface.co/openai/whisper-small)。

## 受约束纠错与修订

在主窗口点击 **登录 / 注册** 创建本地普通账号。停止录音或打开音频完成转写后，点击 **纠错与修订 → 生成建议**。按时间段对照识别原文和修订文本，可手工编辑后保存。保存后主窗口和新生成的知识卡会使用当前修订。可在 **版本** 下拉框查看历史，选择 **恢复此版本** 会新增一条修订记录。

普通用户可使用 **课堂忠实** 模式，它保留口语表达，仅建议修改具有课程上下文支持的术语。VIP 和管理员还可选择 **个人清洁** 模式，去除明显的口头填充词。术语候选按词条和上下文分别计分，已补入 Memcached、ACID properties 的云计算术语候选。语境不足或疑似引文时保留原文。自动建议有事实和引文检查，人工编辑由用户确认。录音中显示的实时预览仍使用原始转写。

本机维护者可以通过以下命令一次性初始化管理员。命令会交互式读取密码。管理员登录后可在 **账号** 窗口把已有普通账号设为 VIP，也可调回普通账号。各角色只能查看自己账号的修订记录。密码采用独立随机盐和 PBKDF2-SHA256 存储。

```powershell
& .\.venv\Scripts\python.exe .\auth.py init-admin classroom-admin
```

账户与修订保存在已被 Git 忽略的本地 `data/classroom.sqlite3`。同一账号打开相同路径的音频，得到相同的分段原文和时间戳时，会恢复该转写的历史。模型参数已随项目附带，可离线使用。复现训练和运行验收测试的命令如下。

```powershell
& .\.venv\Scripts\python.exe .\train_correction.py
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

[纠错数据与实验报告](experiments/correction/REPORT.md)

音频解码会跳过无法读取的数据包，并在最终转写状态中显示其数量和位置。转写时间按成功解码的样本计算。可在带损坏音频包的文件上直接验证这一处理。

## 印度英语适配实验

全参数微调实验脚本为 `indian_english_experiment.py`。它使用 AI4Bharat 发布的 NPTEL2020 Indian-English Pure Set，按源视频 ID 划分训练、验证和测试集合，三组不共享源视频。该 Pure Set 含 1,000 条人工校对片段，压缩包约 189 MB。实验权重、语料、划分、逐条预测和结果均保存在被 Git 忽略的本地目录 `data/` 和 `models/`，不会进入版本库。

```powershell
& .\.venv\Scripts\python.exe .\prepare_indian_english_data.py
& .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode split
& .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode baseline
& .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode train --epochs 3
& .\.venv\Scripts\python.exe .\indian_english_experiment.py --mode compare
```

在本机 RTX 4070 上的全参数实验更新了约 242M 个参数，采用 BF16 混合精度、梯度检查点和 3 轮训练。另将应用最终转写改为直接生成及 3-beam 解码。在 99 条 NPTEL 测试片段上，原模型 WER 从贪心解码的 16.91% 降至 15.06%，耗时从约 27 秒增至 36 秒。微调检查点在同一解码设置下 WER 为 19.94%，因此没有替换应用默认模型。详细数值和限制见 [印度英语适配实验记录](experiments/indian_english/REPORT.md)。
