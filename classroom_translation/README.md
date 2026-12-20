# 双语课伴 · 英中字幕

小组集成版从根目录的 `classroom_gui.py` 启动，详见[主程序联调说明](../README.md)。以下是保留的独立字幕原型，用于对照实验。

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

组员请先查看[三轮适配权重、脱敏数据与复现方式](EXPERIMENTS.md)。整合版在项目根目录使用 `python download_models.py` 安装默认模型。下列独立原型使用另一种转写模型格式。

`data/` 提供 AI 编写的技术训练句对和两份留出评测集。可以用 `python -m classroom_translation.train_translation --help` 查看训练参数。复现旧版与高准确率模式的翻译对比时，用 `python -m classroom_translation.evaluate_general --help` 查看参数，并用 `--adapter` 指定之前用于对照的本地适配权重。翻译评测另需安装 `sacrebleu`。

- 跨学科 30 句的预设检查从 86/112 提到 109/112；64 条 FLORES-200 devtest 的 chrF++ 从 22.44 提到 28.29。[翻译报告](runs/general-quality/translation-report.json)
- 11 段公开英文录音的词错误从 47/814 降到 28/814。样本包括 8 位朗读者及同一位 MIT 讲师的 3 段课堂录音。[转写报告](runs/general-quality/asr-report.json)

## 接入小组主程序

`integration.py` 读取主程序最终稿或修订稿的 `segments`，保留每段原文和原有时间范围。`panel.py` 在后台执行翻译，完成后交给 `subtitle_view.py` 显示并回听。译文按输入段落对应，语音分段跨越句子时仍需人工复核。
