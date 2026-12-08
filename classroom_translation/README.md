# 双语课伴 · 英中字幕

第 12 组的独立桌面原型。导入英文录音后，本地生成英中字幕。点击字幕或按回车可回听对应片段。组里的录音和知识卡目前从根目录的 `classroom_gui.py` 启动。

## Windows 试跑

在仓库根目录用 PowerShell 7 执行。可以使用组里已有的虚拟环境。

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r .\classroom_translation\requirements-desktop.txt
```

下载 [faster-whisper-small 的 CTranslate2 权重](https://huggingface.co/Systran/faster-whisper-small) 和 [OPUS-MT 英中模型](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)，分别放到下列目录。组里录音原型使用 Transformers 格式的 Whisper，CTranslate2 权重请单独保存。

```powershell
& $python -m classroom_translation.ui_main `
  --asr-model-dir .\models\whisper-small-ct2 `
  --model-dir .\models\opus-mt-en-zh
```

打开窗口后选「导入本地音频」，再点「生成双语字幕」。可用 `--adapter` 加载自行训练的 OPUS-MT 适配权重。

### RTX 4060 高准确率模式

准备 [Whisper Turbo CTranslate2 权重](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo)、[Hy-MT2 Q4_K_M 权重](https://huggingface.co/tencent/Hy-MT2-1.8B-GGUF) 和 [llama.cpp Windows Vulkan 包](https://github.com/ggml-org/llama.cpp/releases)。保留 llama.cpp 解压目录内的 DLL。已验证的 llama.cpp 版本为 b13045。

```powershell
& $python -m pip install 'nvidia-cublas-cu12==12.9.2.10' 'nvidia-cudnn-cu12==9.29.0.40'
& $python -m classroom_translation.ui_main --quality `
  --asr-model-dir .\models\whisper-turbo `
  --quality-model .\models\Hy-MT2-1.8B-Q4_K_M.gguf `
  --llama-server .\models\llama\llama-server.exe
```

程序通过仅监听本机的 llama.cpp 进程翻译字幕，任务完成后结束该进程。加 `--device cpu` 可在 CPU 运行高准确率模式。

## 训练与评测

`data/` 提供 AI 编写的技术训练句对和两份留出评测集。可以用 `python -m classroom_translation.train_translation --help` 查看训练参数。复现旧版与高准确率模式的翻译对比时，用 `python -m classroom_translation.evaluate_general --help` 查看参数，并用 `--adapter` 指定之前用于对照的本地适配权重。翻译评测另需安装 `sacrebleu`。

- 跨学科 30 句的预设检查从 86/112 提到 109/112；64 条 FLORES-200 devtest 的 chrF++ 从 22.44 提到 28.29。[翻译报告](runs/general-quality/translation-report.json)
- 11 段公开英文录音的词错误从 47/814 降到 28/814。样本包括 8 位朗读者及同一位 MIT 讲师的 3 段课堂录音。[转写报告](runs/general-quality/asr-report.json)

## 接入小组主程序

`classroom_gui.py` 的最终转写已经提供 `segments`，其中有 `text`、`start_s` 和 `end_s`。接入时可复用 `translation_core.py` 或 `general_translation.py`，在后台翻译，再将时间转换成毫秒传给 `subtitle_view.py`。目前使用独立窗口试跑，组内统一界面的接入待完成。
