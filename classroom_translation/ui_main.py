"""Offline desktop workspace for importing and reviewing bilingual subtitles."""

import argparse
from pathlib import Path
import sys
from tempfile import gettempdir

from PySide6.QtCore import QSignalBlocker, Qt, QThread, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QProgressBar, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from .general_translation import open_translator
from .subtitle_view import Subtitle, SubtitleView, format_time
from .transcribe_samples import segment_rows, sentence_rows, transcribe_audio


ROOT = Path(__file__).resolve().parent
DEMO_AUDIO = ROOT / "data" / "mit6006-dfs-demo.wav"
LOCAL_MODELS = Path(gettempdir()) / "bilingual-classroom-local-runtime" / "models"
DEFAULT_ADAPTER = ROOT / "runs" / "technical-pilot" / "classroom_adapter.safetensors"

STYLE = """
QMainWindow, QWidget#workspace {
    background: #f7f6f0; color: #182e38; font-family: 'Microsoft YaHei UI'; font-size: 14px;
}
QFrame#sidebar { background: #122e37; }
QFrame#sidebar QLabel { color: #e5f1ed; }
QLabel#projectName { font-size: 29px; font-weight: 700; }
QLabel#sidebarCaption { color: #9cc1b9; font-size: 13px; }
QLabel#pageTitle { font-size: 33px; color: #142e38; font-weight: 700; }
QLabel#caption, QLabel#status { color: #415e64; font-size: 14px; }
QLabel#track { font-weight: 700; color: #17333a; }
QFrame#transport, QWidget#empty { background: #ffffff; border: 1px solid #cddbd4; border-radius: 9px; }
QPushButton {
    min-height: 38px; border-radius: 6px; padding: 0 13px; color: #17343a;
    border: 1px solid #b7cdc4; background: #ffffff; font-weight: 650;
}
QPushButton:hover { background: #e7f2eb; }
QPushButton:focus { border: 2px solid #0b8371; }
QPushButton:disabled { color: #849690; background: #f0f3ef; border-color: #d4ded8; }
QPushButton#primary { background: #00695e; border-color: #00695e; color: #ffffff; }
QPushButton#primary:hover { background: #07594f; }
QPushButton#primary:disabled { background: #466367; border-color: #466367; color: #e4edeb; }
QTableWidget {
    background: #ffffff; alternate-background-color: #f2f7f3;
    border: 1px solid #cddbd4; border-radius: 8px; color: #19343b;
    selection-background-color: #d5ede2; selection-color: #12352e;
}
QTableWidget::item { padding: 8px 12px; }
QHeaderView::section {
    background: #e4eee7; color: #17483c; font-weight: 700;
    border: none; border-bottom: 1px solid #c2d6cb; padding: 10px;
}
QSlider::groove:horizontal { height: 5px; background: #d1ded7; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #168572; border-radius: 2px; }
QSlider::handle:horizontal { background: #00695e; width: 13px; margin: -4px 0; border-radius: 6px; }
QProgressBar { height: 4px; min-height: 4px; border: none; background: #d5e4dc; }
QProgressBar::chunk { background: #147c6e; }
"""


def label(text: str, name: str) -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


class SubtitleTask(QThread):
    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, audio: Path, asr_dir: Path, mt_dir: Path, adapter: Path | None,
                 device: str = "cpu", quality: tuple[Path, Path] | None = None):
        super().__init__()
        self.audio = audio
        self.asr_dir = asr_dir
        self.mt_dir = mt_dir
        self.adapter = adapter
        self.device = device
        self.quality = quality

    def run(self):
        try:
            if not (self.asr_dir / "model.bin").is_file():
                raise FileNotFoundError(f"找不到转写模型：{self.asr_dir}")
            if self.quality is None:
                if not self.mt_dir.is_dir():
                    raise FileNotFoundError(f"找不到翻译模型：{self.mt_dir}")
                if self.adapter is not None and not self.adapter.is_file():
                    raise FileNotFoundError(f"找不到翻译适配权重：{self.adapter}")
            elif not all(path.is_file() for path in self.quality):
                raise FileNotFoundError("请检查高准确率模式的 GGUF 权重和 llama.cpp 路径。")
            device_label = "显卡" if self.device == "cuda" else "CPU"
            self.progress.emit(f"正在用{device_label}转写英文")
            segments, info = transcribe_audio(
                self.asr_dir, str(self.audio), language="en", device=self.device,
            )
            rows = []
            for row in sentence_rows(segment_rows(segments, self.audio.stem, info.language)):
                if self.isInterruptionRequested():
                    return
                rows.append(row)
            if not rows:
                raise ValueError("未识别到语音。请选择包含清晰英文讲解的录音。")
            self.progress.emit(f"已识别 {len(rows)} 段，正在本地翻译")
            english = [row["text"] for row in rows]
            chinese = self._translate(english)
            if self.isInterruptionRequested():
                return
            self.completed.emit([
                Subtitle(row["id"], row["start_ms"], row["end_ms"], row["text"], translated)
                for row, translated in zip(rows, chinese, strict=True)
            ])
        except InterruptedError:
            return
        except Exception as error:
            self.failed.emit(str(error))

    def _translate(self, english: list[str]) -> list[str]:
        if self.quality is None:
            import torch
            from .translation_core import LocalTranslator

            torch.set_num_threads(6)
            translator = LocalTranslator(self.mt_dir, "cpu", self.adapter)
            return translator.translate_many(english, course_terms=True)

        executable, model = self.quality
        chinese = []
        with open_translator(executable, model, self.device == "cuda",
                             self.isInterruptionRequested) as translator:
            for index, sentence in enumerate(english, 1):
                if self.isInterruptionRequested():
                    raise InterruptedError
                self.progress.emit(f"正在本地翻译 {index}/{len(english)}")
                chinese.append(translator.translate(sentence))
        return chinese


class ClassroomWindow(QMainWindow):
    def __init__(self, asr_dir: Path, mt_dir: Path, adapter: Path | None,
                 device: str = "cpu", quality: tuple[Path, Path] | None = None):
        super().__init__()
        self.asr_dir = asr_dir
        self.mt_dir = mt_dir
        self.adapter = adapter
        self.device = device
        self.quality = quality
        self.audio: Path | None = None
        self.task: SubtitleTask | None = None
        self.closing = False
        self.clip_end: int | None = None
        self.pending_clip: tuple[int, int] | None = None

        self.setWindowTitle("双语课伴")
        self.resize(1150, 735)
        self.setMinimumSize(820, 530)
        self.setStyleSheet(STYLE)
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.positionChanged.connect(self._position_changed)
        self.player.seekableChanged.connect(self._seekable_changed)
        self.player.playbackStateChanged.connect(self._playback_changed)
        self.player.errorOccurred.connect(self._playback_error)
        self._build_view()

    def _build_view(self):
        frame = QWidget()
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(frame)

        sidebar = QFrame(objectName="sidebar")
        sidebar.setFixedWidth(204)
        actions = QVBoxLayout(sidebar)
        actions.setContentsMargins(22, 32, 22, 23)
        actions.setSpacing(12)
        actions.addWidget(label("双语课伴", "projectName"))
        actions.addWidget(label("课堂录音与双语字幕", "sidebarCaption"))
        actions.addSpacing(22)
        self.import_button = QPushButton("导入本地音频")
        self.import_button.clicked.connect(self._choose_audio)
        self.demo_button = QPushButton("打开演示录音")
        self.demo_button.clicked.connect(self.open_demo)
        self.demo_button.setVisible(DEMO_AUDIO.is_file())
        self.start_button = QPushButton("生成双语字幕", objectName="primary")
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_translation)
        for button in (self.import_button, self.demo_button, self.start_button):
            actions.addWidget(button)
        actions.addStretch()
        actions.addWidget(label("本地转写与翻译", "sidebarCaption"))
        layout.addWidget(sidebar)

        workspace = QWidget(objectName="workspace")
        desk = QVBoxLayout(workspace)
        desk.setContentsMargins(29, 26, 29, 17)
        desk.setSpacing(12)
        desk.addWidget(label("双语字幕", "pageTitle"))
        desk.addWidget(label("选择一条字幕即可回听，键盘可用回车。", "caption"))
        desk.addWidget(self._make_transport())

        self.subtitles = SubtitleView()
        self.subtitles.seek_requested.connect(self._seek_subtitle)
        empty = QWidget(objectName="empty")
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch()
        self.empty_text = label("导入音频后生成英文转写和中文译文", "caption")
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_text.setWordWrap(True)
        empty_layout.addWidget(self.empty_text)
        empty_layout.addStretch()
        self.stack = QStackedWidget()
        self.stack.addWidget(empty)
        self.stack.addWidget(self.subtitles)
        desk.addWidget(self.stack, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        desk.addWidget(self.progress)
        self.status = label("可打开演示录音或导入自己的课堂音频。", "status")
        self.status.setWordWrap(True)
        desk.addWidget(self.status)
        layout.addWidget(workspace, 1)

    def _make_transport(self):
        transport = QFrame(objectName="transport")
        player_layout = QVBoxLayout(transport)
        player_layout.setContentsMargins(15, 11, 15, 11)
        self.track = label("未选择音频", "track")
        self.track.setWordWrap(True)
        player_layout.addWidget(self.track)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.play_button = QPushButton("播放")
        self.play_button.setFixedWidth(76)
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self._toggle_playback)
        controls.addWidget(self.play_button)
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setAccessibleName("录音播放进度")
        self.position_slider.setEnabled(False)
        self.position_slider.actionTriggered.connect(self._slider_action)
        controls.addWidget(self.position_slider, 1)
        self.time = label("00:00 / 00:00", "caption")
        controls.addWidget(self.time)
        player_layout.addLayout(controls)
        return transport

    def _choose_audio(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择课堂录音", "", "音频文件 (*.wav *.mp3 *.m4a *.flac *.ogg)",
        )
        if filename:
            self.load_audio(Path(filename))

    def open_demo(self):
        if self.load_audio(DEMO_AUDIO):
            self.start_translation()

    def load_audio(self, path: Path) -> bool:
        if self.task is not None:
            return False
        if not path.is_file():
            self.status.setText("音频文件不存在。")
            return False
        self.audio = path.resolve()
        self.clip_end = None
        self.pending_clip = None
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(self.audio)))
        self.track.setText(self.audio.name)
        self.subtitles.show_subtitles([])
        self.stack.setCurrentIndex(0)
        self.empty_text.setText("录音已载入，点击「生成双语字幕」开始。")
        self.status.setText("音频已载入。")
        self.start_button.setEnabled(True)
        return True

    def start_translation(self):
        if self.audio is None or self.task is not None:
            return
        self.task = SubtitleTask(
            self.audio, self.asr_dir, self.mt_dir, self.adapter, self.device, self.quality,
        )
        self.task.progress.connect(self.status.setText)
        self.task.completed.connect(self._show_result)
        self.task.failed.connect(lambda error: self.status.setText(f"字幕生成失败。{error}"))
        self.task.finished.connect(self._task_finished)
        for button in (self.import_button, self.demo_button, self.start_button):
            button.setEnabled(False)
        self.status.setText("正在准备本地模型")
        self.progress.show()
        self.task.start()

    def _show_result(self, rows: list[Subtitle]):
        self.subtitles.show_subtitles(rows)
        self.stack.setCurrentWidget(self.subtitles)
        self.status.setText(f"已生成 {len(rows)} 条双语字幕。")

    def _task_finished(self):
        self.task.deleteLater()
        self.task = None
        self.progress.hide()
        for button in (self.import_button, self.demo_button, self.start_button):
            button.setEnabled(True)
        if self.closing:
            self.close()

    def _duration_changed(self, duration: int):
        self.position_slider.setRange(0, duration)
        self._position_changed(self.player.position())

    def _position_changed(self, position: int):
        with QSignalBlocker(self.position_slider):
            if not self.position_slider.isSliderDown():
                self.position_slider.setValue(position)
        self.time.setText(f"{format_time(position)} / {format_time(self.player.duration())}")
        if self.clip_end is not None and position >= self.clip_end:
            self.clip_end = None
            self.player.pause()

    def _seekable_changed(self, seekable: bool):
        self.position_slider.setEnabled(seekable)
        self.play_button.setEnabled(seekable)
        if seekable and self.pending_clip is not None:
            clip = self.pending_clip
            self.pending_clip = None
            self._seek_subtitle(*clip)

    def _seek_transport(self, ms: int):
        self.clip_end = None
        self.player.setPosition(ms)

    def _slider_action(self, action: int):
        self._seek_transport(self.position_slider.sliderPosition())

    def _seek_subtitle(self, start: int, end: int):
        if not self.player.isSeekable():
            self.pending_clip = (start, end)
            return
        self.clip_end = None
        self.player.setPosition(start)
        self.clip_end = min(end, self.player.duration())
        self.player.play()

    def _toggle_playback(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.clip_end = None
            self.player.play()

    def _playback_changed(self, state):
        self.play_button.setText(
            "暂停" if state == QMediaPlayer.PlaybackState.PlayingState else "播放"
        )

    def _playback_error(self, error, message: str):
        self.pending_clip = None
        self.status.setText(f"无法回听此音频。{message}")

    def closeEvent(self, event):
        if self.task is not None:
            self.closing = True
            self.task.requestInterruption()
            self.status.setText("正在结束后台任务")
            event.ignore()
            return
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asr-model-dir", type=Path)
    parser.add_argument("--model-dir", type=Path, default=LOCAL_MODELS / "opus-mt-en-zh")
    parser.add_argument("--adapter", type=Path,
                        default=DEFAULT_ADAPTER if DEFAULT_ADAPTER.is_file() else None)
    parser.add_argument("--quality", action="store_true", help="使用 Whisper Turbo 和 Hy-MT2")
    parser.add_argument("--device", choices=("cpu", "cuda"))
    parser.add_argument("--llama-server", type=Path,
                        default=LOCAL_MODELS.parent / "llama-vulkan" / "llama-server.exe")
    parser.add_argument("--quality-model", type=Path,
                        default=LOCAL_MODELS / "Hy-MT2-1.8B-Q4_K_M.gguf")
    args = parser.parse_args()
    asr_dir = args.asr_model_dir or LOCAL_MODELS / ("whisper-turbo" if args.quality else "whisper-small")
    quality = (args.llama_server, args.quality_model) if args.quality else None
    device = args.device or ("cuda" if args.quality else "cpu")
    app = QApplication(sys.argv[:1])
    window = ClassroomWindow(asr_dir, args.model_dir, args.adapter, device, quality)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
