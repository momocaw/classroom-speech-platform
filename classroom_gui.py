"""Desktop entry point for recording, live captions, and local transcription."""

import logging
from pathlib import Path
from uuid import uuid4

import sounddevice as sd
from PySide6.QtCore import QElapsedTimer, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from audio_recorder import AudioRecorder, input_devices
from auth import ROLE_NAMES, AccessError, AuthService
from correction_core import with_segment_texts
from correction_dialog import CorrectionDialog, UI_ERRORS, account_dialog
from knowledge_cards import generate_knowledge_cards
from live_captions import LiveCaptions
from live_transcription import LiveTranscriptionJob, PREVIEW_INTERVAL_SECONDS, PREVIEW_WINDOW_SECONDS
from revision_service import Revision, RevisionService


RECORDINGS = Path(__file__).resolve().parent / "recordings"
WINDOW_TITLE = "课堂录音与转写"
LOGGER = logging.getLogger(__name__)

STYLE = """
QWidget { background: #edf3f7; color: #142d3e; font-family: "Microsoft YaHei UI"; font-size: 14px; }
QLabel#title { font-size: 26px; font-weight: bold; }
QLabel#clock { font-family: Consolas; font-size: 36px; font-weight: bold; color: #174d68; }
QLabel#status { color: #304f63; }
QPushButton, QComboBox {
    background: #fff; border: 1px solid #a9bdcb; border-radius: 6px; padding: 9px 14px;
}
QPushButton:focus, QComboBox:focus { border: 2px solid #176284; }
QPushButton#record { background: #174d68; color: white; }
QPushButton#record:hover { background: #206988; }
QPushButton#stop:enabled { background: #9d352d; border-color: #9d352d; color: white; }
QPushButton:disabled, QPushButton#record:disabled { background: #dde6ec; color: #526879; }
QProgressBar { background: #d2dfe8; border: none; border-radius: 4px; }
QProgressBar::chunk { background: #21836f; border-radius: 4px; }
QPlainTextEdit { background: white; border: 1px solid #a9bdcb; border-radius: 8px; padding: 12px; }
"""


def timestamp(seconds: float, precise: bool = False) -> str:
    total_ms = round(seconds * 1000)
    minutes, remainder = divmod(total_ms, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    clock = f"{minutes:02d}:{whole_seconds:02d}"
    return f"{clock}.{millis:03d}" if precise else clock


class TranscriptionJob(QThread):
    result_ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, audio: Path, language: str | None, parent: QWidget):
        super().__init__(parent)
        self.audio = audio
        self.language = language

    def run(self):
        try:
            from whisper_asr import WhisperASR

            result = WhisperASR().transcribe(self.audio, self.language)
            self.result_ready.emit(result)
        except Exception as exc:
            LOGGER.exception("Transcription failed for %s", self.audio)
            self.failed.emit(str(exc))


class KnowledgeCardJob(QThread):
    result_ready = Signal(list)
    failed = Signal(str)

    def __init__(self, transcript: dict, recording_id: str, revision_id: str, parent: QWidget):
        super().__init__(parent)
        self.transcript = transcript
        self.recording_id = recording_id
        self.revision_id = revision_id

    def run(self):
        try:
            self.result_ready.emit(
                generate_knowledge_cards(self.transcript, self.recording_id, self.revision_id)
            )
        except Exception as exc:
            LOGGER.exception("Knowledge card generation failed")
            self.failed.emit(str(exc))


class ClassroomWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(780, 570)
        self.setMinimumSize(620, 450)
        self.recorder = None
        self.audio = None
        self.job = None
        self.recording_id = None
        self.final_transcript = None
        self.revision_id = None
        self.original_transcript = None
        self.original_revision_id = None
        self.auth = AuthService()
        self.revisions = RevisionService(self.auth)
        self.session_token = None
        self.live_captions = LiveCaptions()
        self.next_preview_frame = 0
        self.close_after_job = False
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self, interval=80)
        self.timer.timeout.connect(self.update_recording)

        title = QLabel("课堂录音与转写", objectName="title")
        self.clock = QLabel("00:00", objectName="clock")
        self.level = QProgressBar()
        self.level.setAccessibleName("麦克风音量")
        self.level.setTextVisible(False)
        self.level.setFixedHeight(8)
        self.level.setValue(0)
        self.status = QLabel("点击开始录音，或打开已有音频。", objectName="status")
        self.status.setWordWrap(True)
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.transcript = QPlainTextEdit(readOnly=True)
        self.transcript.setAccessibleName("带时间戳的转写结果")
        self.transcript.setPlaceholderText("转写结果会显示在这里，可选中文字复制。")

        self.record = QPushButton("开始录音", objectName="record", clicked=self.start_recording)
        self.stop = QPushButton("停止并保存", objectName="stop", clicked=self.stop_recording)
        self.open = QPushButton("打开音频", clicked=self.open_audio)
        self.transcribe = QPushButton("开始转写", clicked=self.start_transcription)
        self.knowledge_cards = QPushButton("生成知识卡", clicked=self.start_knowledge_cards)
        self.account_button = QPushButton("登录 / 注册", clicked=self.show_account)
        self.correction_button = QPushButton("纠错与修订", clicked=self.show_correction)
        self.language = QComboBox()
        self.language.setAccessibleName("转写语言")
        self.language.addItem("英语", "en")
        self.language.addItem("简体中文", "zh")
        self.language.addItem("中英混合", "mixed")
        self.language.setCurrentIndex(2)
        self.microphone = QComboBox()
        self.microphone.setAccessibleName("录音输入设备")
        self.microphone.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.microphone.setMinimumContentsLength(20)
        self.microphone.addItem("系统默认输入", None)
        try:
            for index, name in input_devices():
                self.microphone.addItem(name, index)
        except Exception:
            LOGGER.exception("Could not list microphone devices")

        controls = QHBoxLayout()
        for widget in (self.record, self.stop, self.open):
            controls.addWidget(widget)
        controls.addStretch()
        controls.addWidget(self.account_button)

        input_controls = QHBoxLayout()
        input_controls.addWidget(QLabel("录音输入"))
        input_controls.addWidget(self.microphone, 1)

        transcript_controls = QHBoxLayout()
        transcript_controls.addWidget(QLabel("转写结果"))
        transcript_controls.addStretch()
        transcript_controls.addWidget(self.language)
        transcript_controls.addWidget(self.transcribe)
        transcript_controls.addWidget(self.correction_button)
        transcript_controls.addWidget(self.knowledge_cards)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        for widget in (title, self.clock, self.level):
            layout.addWidget(widget)
        layout.addLayout(input_controls)
        layout.addLayout(controls)
        layout.addWidget(self.status)
        layout.addWidget(self.source)
        layout.addLayout(transcript_controls)
        layout.addWidget(self.transcript, 1)
        self.sync_buttons()

    def sync_buttons(self):
        idle = self.recorder is None and self.job is None
        self.record.setEnabled(idle)
        self.stop.setEnabled(self.recorder is not None)
        self.open.setEnabled(idle)
        self.microphone.setEnabled(idle)
        self.language.setEnabled(idle)
        self.transcribe.setEnabled(idle and self.audio is not None)
        has_segments = idle and self.final_transcript is not None and bool(self.final_transcript["segments"])
        self.knowledge_cards.setEnabled(has_segments)
        self.correction_button.setEnabled(has_segments)
        self.account_button.setEnabled(idle)

    def set_audio(self, path: Path):
        self.audio = path
        self.recording_id = uuid4().hex
        self.final_transcript = None
        self.revision_id = None
        self.original_transcript = None
        self.original_revision_id = None
        self.source.setText(str(path))
        self.transcript.clear()
        self.sync_buttons()

    def start_recording(self):
        try:
            self.recorder = AudioRecorder(
                RECORDINGS, self.microphone.currentData(), PREVIEW_WINDOW_SECONDS
            )
        except Exception as exc:
            LOGGER.exception("Could not start microphone")
            self.status.setText(f"无法打开当前输入。请选择其他录音设备，或检查 Windows 麦克风权限。\n{exc}")
            return
        self.set_audio(self.recorder.path)
        self.live_captions = LiveCaptions()
        self.next_preview_frame = round(PREVIEW_INTERVAL_SECONDS * self.recorder.sample_rate)
        self.job = LiveTranscriptionJob(self.recorder.sample_rate, self.language.currentData(), self)
        self.job.preview_ready.connect(self.show_preview)
        self.job.result_ready.connect(self.show_result)
        self.job.failed.connect(self.show_transcription_error)
        self.job.finished.connect(self.finish_transcription)
        self.job.start()
        self.elapsed.start()
        self.clock.setText("00:00")
        self.setWindowTitle(f"正在录音 · {WINDOW_TITLE}")
        self.status.setText("正在录音 · 最小化窗口后会继续录音")
        self.timer.start()
        self.sync_buttons()

    def update_recording(self):
        recorder = self.recorder
        if recorder is None:
            return
        if recorder.write_error is not None:
            self.stop_recording()
            return
        try:
            active = recorder.stream.active
        except sd.PortAudioError:
            LOGGER.exception("Could not read microphone stream state")
            active = False
        if not active:
            recorder.warning = "麦克风已停止采集。"
            self.stop_recording()
            return
        frames, level = recorder.activity()
        self.level.setValue(level)
        self.clock.setText(timestamp(self.elapsed.elapsed() / 1000))
        if self.job is not None and frames >= self.next_preview_frame:
            self.job.offer(*recorder.preview_samples())
            interval = round(recorder.sample_rate * PREVIEW_INTERVAL_SECONDS)
            self.next_preview_frame = (frames // interval + 1) * interval
        if recorder.warning:
            self.status.setText(recorder.warning)

    def stop_recording(self):
        self.timer.stop()
        recorder, self.recorder = self.recorder, None
        self.setWindowTitle(WINDOW_TITLE)
        self.level.setValue(0)
        try:
            path = recorder.finish()
        except Exception as exc:
            LOGGER.exception("Could not finish recording")
            self.audio = None
            self.source.clear()
            if self.job is not None:
                self.job.finish_recording(None)
            self.status.setText(f"保存失败，录音可能未完整写入。\n{exc}")
            self.sync_buttons()
            return False
        self.audio = path
        self.clock.setText(timestamp(recorder.frames / recorder.sample_rate))
        if self.job is not None:
            self.status.setText(f"录音已保存 · 正在整理完整转写… {recorder.warning}".strip())
            self.job.finish_recording(path)
        else:
            self.status.setText(f"录音已保存。{recorder.warning}可点击开始转写。")
        self.sync_buttons()
        return True

    def open_audio(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "打开音频", str(RECORDINGS.parent),
            "音频 (*.wav *.flac *.mp3 *.m4a *.ogg *.opus *.aac);;所有文件 (*)",
        )
        if filename:
            self.clock.setText("00:00")
            self.set_audio(Path(filename))
            self.status.setText("音频已打开，可以开始转写。")

    def start_transcription(self):
        self.job = TranscriptionJob(self.audio, self.language.currentData(), self)
        self.job.result_ready.connect(self.show_result)
        self.job.failed.connect(self.show_transcription_error)
        self.job.finished.connect(self.finish_transcription)
        self.status.setText("正在加载本地模型并转写音频…")
        self.sync_buttons()
        self.job.start()

    def show_transcription_error(self, error: str):
        if self.status.text().startswith("保存失败"):
            return
        if self.recorder is not None:
            self.status.setText(f"实时转写失败，录音仍在进行。\n{error}")
        else:
            self.status.setText(f"转写失败。\n{error}")

    def show_preview(self, result: dict, offset: float):
        if self.recorder is None:
            return
        captions = self.live_captions.update(result, offset)
        text = "\n".join(
            f"[{timestamp(line.start_s, precise=True)} → {timestamp(line.end_s, precise=True)}]  {line.text}"
            for line in captions
        )
        if self.transcript.toPlainText() == text:
            return
        self.transcript.setPlainText(text)
        scrollbar = self.transcript.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    @staticmethod
    def format_segments(segments: list) -> str:
        lines = []
        for segment in segments:
            start = timestamp(segment["start_s"], precise=True)
            end = segment["end_s"]
            end_label = timestamp(end, precise=True) if end is not None else "—"
            lines.append(f"[{start} → {end_label}]  {segment['text']}")
        return "\n\n".join(lines)

    def show_result(self, result: dict):
        self.original_transcript = result
        self.original_revision_id = uuid4().hex
        self.apply_revision(None)
        self.clock.setText(timestamp(result["duration_s"]))
        self.status.setText(f"转写完成 · {result['device'].upper()}")
        if self.session_token and result["segments"]:
            self.load_revision()

    def apply_revision(self, revision: Revision | None):
        if self.original_transcript is None:
            return
        self.final_transcript = self.original_transcript
        self.revision_id = self.original_revision_id
        if revision is not None:
            self.final_transcript = with_segment_texts(self.original_transcript, list(revision.texts))
            self.revision_id = revision.id
        result = self.final_transcript
        self.transcript.setPlainText(
            self.format_segments(result["segments"]) or result["text"] or "未识别到语音。"
        )

    def load_revision(self) -> str | None:
        try:
            transcript_id, revision = self.revisions.open_transcript(
                self.session_token, self.original_transcript,
            )
        except UI_ERRORS as exc:
            self.status.setText(f"无法读取本地修订。\n{exc}")
            return None
        self.apply_revision(revision)
        if revision.action != "original":
            self.status.setText("已载入此账号的最新修订。")
        return transcript_id

    def show_account(self):
        try:
            if self.session_token is not None:
                try:
                    self.auth.account(self.session_token)
                except AccessError:
                    self.auth.logout(self.session_token)
                    self.session_token = None
                    self.apply_revision(None)
                    self.status.setText("登录已失效，请重新登录。")
            self.session_token = account_dialog(self, self.auth, self.session_token)
            if self.session_token is None:
                self.account_button.setText("登录 / 注册")
                self.apply_revision(None)
                if self.original_transcript is not None:
                    self.status.setText("当前显示原始转写。")
            else:
                account = self.auth.account(self.session_token)
                self.account_button.setText(f"账号 · {ROLE_NAMES[account.role]}")
                if self.original_transcript is not None and self.original_transcript["segments"]:
                    self.load_revision()
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "账号操作失败", str(exc))

    def show_correction(self):
        try:
            self.auth.account(self.session_token)
        except AccessError:
            self.show_account()
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法打开纠错", str(exc))
            return
        if self.session_token is None:
            return
        transcript_id = self.load_revision()
        if transcript_id is None:
            return
        try:
            dialog = CorrectionDialog(
                self, self.revisions, self.session_token, self.auth.account(self.session_token),
                transcript_id, self.original_transcript["segments"],
                lambda seconds: timestamp(seconds, precise=True), self.apply_revision,
            )
            dialog.exec()
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法打开纠错", str(exc))

    def start_knowledge_cards(self):
        self.job = KnowledgeCardJob(self.final_transcript, self.recording_id, self.revision_id, self)
        self.job.result_ready.connect(self.show_knowledge_cards)
        self.job.failed.connect(self.show_knowledge_card_error)
        self.job.finished.connect(self.finish_transcription)
        self.status.setText("正在从最终转写中提取重点…")
        self.sync_buttons()
        self.job.start()

    def show_knowledge_cards(self, cards: list):
        if self.close_after_job:
            return
        try:
            from knowledge_card_dialog import KnowledgeCardDialog

            dialog = KnowledgeCardDialog(cards, self)
            dialog.open()
        except Exception as exc:
            LOGGER.exception("Could not open knowledge cards")
            self.show_knowledge_card_error(str(exc))
            return
        self.status.setText(f"已生成 {len(cards)} 张知识卡")

    def show_knowledge_card_error(self, error: str):
        self.status.setText(f"无法生成或显示知识卡。\n{error}")

    def finish_transcription(self):
        self.job.deleteLater()
        self.job = None
        self.sync_buttons()
        if self.close_after_job:
            self.close()

    def closeEvent(self, event):
        if self.recorder is not None:
            answer = QMessageBox.question(self, "正在录音", "停止录音并保存后关闭窗口？")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if not self.stop_recording():
                event.ignore()
                return
        if self.job is not None:
            self.close_after_job = True
            event.ignore()
            return
        super().closeEvent(event)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication([])
    app.setStyleSheet(STYLE)
    window = ClassroomWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
