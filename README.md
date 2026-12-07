# 面向国际学院课堂的双语语音理解及学习管理平台

《Python程序设计》课程第 12 组项目。当前原型支持在 Windows 上录制课堂音频、保存 WAV，并通过本地 Whisper Small 生成带时间戳的转写。语言模式包括英语、简体中文和中英混合。录音时提供滚动字幕，停止后根据完整录音生成最终稿。

## 本地运行

已在 Windows、Python 3.13 和 PyTorch 2.9.1 上验证。新环境可在 PowerShell 中运行以下命令。另有 NVIDIA GPU 时，可使用 PyTorch 官方安装指引选择和驱动兼容的 CUDA 版本。

```powershell
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install 'torch==2.9.1'
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\hf.exe download openai/whisper-small --revision 973afd24965f72e36ca33b3055d56a652f456b4d --local-dir models/whisper-small --include '*.json' '*.txt' 'model.safetensors'
& .\.venv\Scripts\python.exe .\classroom_gui.py
```

已有项目环境时，可直接用该环境的 Python 运行 `classroom_gui.py`。模型下载完成后，录音与转写可离线运行。程序会自动选择可用的 CUDA 或 CPU。

选择录音输入和语言模式后，点击 **开始录音**。录音可以在窗口最小化时继续。点击 **停止并保存** 后，音频保存在 `recordings/`，最终转写显示在窗口中。也可以通过 **打开音频** 转写已有文件。

命令行也支持转写，`--language` 可取 `en`、`zh` 或 `mixed`。

```powershell
& .\.venv\Scripts\python.exe .\whisper_asr.py .\your-audio.wav --language mixed
```

实时字幕每秒提交一次更新，当前句会随新语音补全或修订，句末或明显停顿后换行。显示时机取决于模型推理速度。完成最终转写后，点击 **生成知识卡** 查看重点原文摘录和判断依据。点击卡片中的时间范围，可回听对应录音片段。同一转写版本中正文相同的摘录共享一张卡，保留各次出现的证据。

知识卡采用成员 4 提供的 36 条中文标注训练重点分类基线，英语提示词用于辅助筛选。卡片当前随窗口会话使用。

模型权重和课堂录音保存在本机。Whisper Small 模型及其 Apache-2.0 许可见 [模型主页](https://huggingface.co/openai/whisper-small)。
