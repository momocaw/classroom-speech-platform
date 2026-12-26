"""Desktop entry point for recording, live captions, and local transcription."""

import logging
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import sounddevice as sd
from PySide6.QtCore import QElapsedTimer, QSignalBlocker, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QMenu,
    QProgressBar, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from audio_recorder import AudioRecorder, input_devices
from auth import ROLE_NAMES, AccessError, AuthService
from correction_core import with_segment_texts
from correction_dialog import CorrectionDialog, UI_ERRORS, account_dialog
from knowledge_cards import generate_knowledge_cards
from live_captions import LiveCaptions
from live_view import CaptionView
from live_transcription import LiveTranscriptionJob, PREVIEW_INTERVAL_SECONDS, PREVIEW_WINDOW_SECONDS
from revision_service import Revision, RevisionService
from classroom_translation.integration import SubtitleStore, audio_key, lines_from, whisper_missing
from classroom_translation.panel import SubtitlePanel, TranslationJob
from classroom_translation.live import ENGLISH, LiveTranslationJob
from classroom_translation.sentences import SentencePairs
from study.workspace import StudyWorkspace, recording_key
from academic.panel import StudyPanel
from academic.profiles import PROFILES, clear_options, installed, options, save_options, srt, recognizer


RECORDINGS = Path(__file__).resolve().parent / "recordings"
WINDOW_TITLE = "双语课堂工作台"
LOGGER = logging.getLogger(__name__)

STYLE = """
QWidget { background: #edf3f7; color: #142d3e; font-family: "Microsoft YaHei UI"; font-size: 14px; }
QLabel#title { font-size: 26px; font-weight: bold; }
QLabel#clock { font-family: Consolas; font-size: 36px; font-weight: bold; color: #174d68; }
QLabel#status { color: #304f63; }
QPushButton, QComboBox, QLineEdit {
    background: #fff; border: 2px solid #617e91; border-radius: 6px; padding: 7px 10px;
}
QPushButton:hover, QComboBox:hover { background: #e6f6f2; border-color:#137366; }
QPushButton:pressed { background:#c9e9e2; border-color:#08554c; }
QPushButton#demo { background:#096758;color:white;border-color:#075348; }
QPushButton#demo:hover { background:#0a7866; }
QPlainTextEdit#original { font-size:16px; }
QComboBox { padding-right: 40px; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 32px; border-left: 2px solid #617e91;
    border-top-right-radius:4px; border-bottom-right-radius:4px; background:#e0edf5;
}
QComboBox::drop-down:hover, QComboBox::drop-down:on { background:#bfe4df; border-left-color:#137366; }
QComboBox::down-arrow { image: url("__CHEVRON__"); width:16px; height:16px; }
QComboBox QLineEdit { padding:0; border:none; }
QComboBox QAbstractItemView { background:white; selection-background-color:#14596b; selection-color:white; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color:#0065ad; }
QPushButton#record { background: #174d68; color: white; border-color:#103d54; font-weight:bold; }
QPushButton#record:hover { background: #206988; }
QPushButton#stop:enabled { background: #9d352d; border-color: #9d352d; color: white; }
QPushButton:disabled, QPushButton#record:disabled, QPushButton#demo:disabled, QComboBox:disabled {
    background: #e2e9ef; color: #536877; border-color:#8094a2;
}
QComboBox::drop-down:disabled { background:#d6e1e8; border-left-color:#8094a2; }
QLabel#live { background:#e0f4ef; border:1px solid #44867d; border-radius:6px;
    padding:9px 12px; font-size:16px; color:#074e45; }
QProgressBar { background: #d2dfe8; border: none; border-radius: 4px; }
QProgressBar::chunk { background: #21836f; border-radius: 4px; }
QPlainTextEdit { background: white; border: 1px solid #a9bdcb; border-radius: 8px; padding: 12px; }
QPlainTextEdit QScrollBar:vertical { width:16px; background:#e1eaf0; margin:0; }
QPlainTextEdit QScrollBar::handle:vertical { background:#617e91; min-height:32px; border-radius:6px; }
QPlainTextEdit QScrollBar::handle:vertical:hover { background:#096758; }
QPlainTextEdit QScrollBar::add-line:vertical, QPlainTextEdit QScrollBar::sub-line:vertical { height:0; }
QTabWidget::pane { border:0; padding-top:6px; }
QTabBar::tab {
    padding:8px 20px; margin-right:7px; background:white; color:#24465b;
    border:2px solid #617e91; border-radius:6px; font-weight:bold;
}
QTabBar::tab:disabled { background:#e2e9ef; color:#526675; border-color:#788f9f; }
QTabBar::tab:!selected:hover { background:#dbf1ed; border-color:#137366; }
QTabBar::tab:selected { color:white; background:#096758; border-color:#064c42; }
""".replace("__CHEVRON__", (RECORDINGS.parent / "assets/chevron-down.svg").as_posix())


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
        self.profile = "base"

    def run(self):
        try:
            result = recognizer(self.profile).transcribe(self.audio, self.language)
            if self.profile != "base":
                result["profile"] = self.profile
            self.result_ready.emit(result)
        except Exception as exc:
            LOGGER.exception("Transcription failed for %s", self.audio)
            self.failed.emit(type(exc).__name__ + ": " + str(exc))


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
        self.resize(1180, 800)
        self.setMinimumSize(800, 580)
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
        self.live_translator = None
        self.translation_workers = set()
        self.live_pairs = SentencePairs()
        self.live_targets = {}
        self.live_translation_error = ""
        self.next_preview_frame = 0
        self.close_after_job = False
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self, interval=80)
        self.timer.timeout.connect(self.update_recording)

        title = QLabel(WINDOW_TITLE, objectName="title")
        self.clock = QLabel("00:00", objectName="clock")
        self.level = QProgressBar()
        self.level.setAccessibleName("麦克风音量")
        self.level.setTextVisible(False)
        self.level.setFixedHeight(8)
        self.level.setValue(0)
        self.status = QLabel("选择录音输入和授课语言，点击「开始录音并实时转写」即可边录边看。", objectName="status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.reminder = QLabel()
        self.reminder.setTextFormat(Qt.TextFormat.PlainText)
        self.reminder.setWordWrap(True)
        self.reminder.setStyleSheet("color:#804410;background:#fff2d8;padding:7px;border-radius:5px")
        self.reminder.hide()
        self.reminder_timer = QTimer(self, interval=60_000)
        self.reminder_timer.timeout.connect(self.refresh_reminders)
        self.reminder_timer.start()
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.transcript = CaptionView()
        self.transcript.setAccessibleName("带时间戳的转写结果")
        self.idle_hint = ("实时录音时，字幕会在这里自动刷新。停止并保存后将生成完整转写。"
                          "\n\n已有录音可通过「打开音频」导入，再点击「开始转写」。")
        self.transcript.setPlaceholderText(self.idle_hint)
        self.live_line = QLabel(objectName="live")
        self.live_line.setTextFormat(Qt.TextFormat.PlainText)
        self.live_line.setWordWrap(True)
        self.live_line.hide()
        self.jump = QPushButton("回到最新", clicked=self.jump_to_latest)
        self.jump.setToolTip("滚动到最后一行，继续自动跟随实时字幕")
        self.jump.hide()
        self.warm_model = None
        self.tabs = QTabWidget()
        self.subtitles = SubtitlePanel()
        self.live_bilingual = CaptionView(bilingual=True)
        self.live_bilingual.setAccessibleName("实时双语字幕，英文原文与中文译文")
        self.live_bilingual.setPlaceholderText("正在等待语音。英文成句后在下方显示中文，已显示的译文保持不变。")
        self.subtitles.pages.addWidget(self.live_bilingual)
        self.tabs.addTab(self.transcript, "课堂原文")
        self.tabs.addTab(self.subtitles, "双语字幕")
        self.study_panel = StudyPanel()
        self.tabs.addTab(self.study_panel, "术语与重点")
        self.study_panel.seek.connect(self.play_evidence)
        self.study_panel.stop.clicked.connect(self.subtitles.stop_audio)
        self.tabs.currentChanged.connect(self.on_tab)
        self.subtitles.mode.currentIndexChanged.connect(self.model_changed)
        self.subtitles.start.clicked.connect(self.start_translation)
        self.subtitles.stop.clicked.connect(self.cancel_translation)
        self.restored = False
        self.audio_key = None

        self.record = QPushButton("开始录音并实时转写", objectName="record", clicked=self.start_recording)
        self.record.setToolTip("立即录音，约每秒提交一次字幕预览。停止后自动生成完整稿。")
        self.stop = QPushButton("停止并保存", objectName="stop", clicked=self.stop_recording)
        self.open = QPushButton("打开音频", clicked=self.open_audio)
        self.transcribe = QPushButton("开始转写", clicked=self.start_transcription)
        self.knowledge_cards = QPushButton("生成知识卡", clicked=self.start_knowledge_cards)
        self.course = QComboBox()
        self.course.setEditable(True)
        self.course.setAccessibleName("课程名称或编号")
        self.course.lineEdit().setPlaceholderText("课程名称或编号")
        self.course.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.course.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.course.setMinimumContentsLength(10)
        self.course.setMaxVisibleItems(10)
        self.archive = QPushButton("课程卡片", clicked=self.browse_cards)
        self.events = QPushButton("课堂日程", clicked=self.open_events)
        self.account_button = QPushButton("登录 / 注册", clicked=self.show_account)
        self.correction_button = QPushButton("纠错与修订", clicked=self.show_correction)
        self.language = QComboBox()
        self.language.setAccessibleName("转写语言")
        self.language.addItem("英语", "en")
        self.language.addItem("简体中文", "zh")
        self.language.addItem("中英混合", "mixed")
        self.language.setCurrentIndex(2)
        self.profile = QComboBox()
        self.profile.setAccessibleName("语音识别模型")
        for key, (caption, _) in PROFILES.items():
            if key == "base" or installed(key):
                self.profile.addItem(caption, key)
        self.profile.setToolTip("选择印度英语模型会自动切到英语。录音中可切换，已完成的转写需重新运行才会更新。")
        self.language.setToolTip("选择简体中文或中英混合会自动使用通用多语种模型。")
        self.language.currentIndexChanged.connect(self.language_changed)
        self.profile.currentIndexChanged.connect(self.profile_changed)
        self.export_button = QPushButton("导出结果", clicked=self.export_lesson)
        self.settings_button = QPushButton("启动设置")
        settings = QMenu(self.settings_button)
        settings.aboutToShow.connect(self.populate_settings)
        self.settings_button.setMenu(settings)
        self.compare_button = QPushButton("模型对照", clicked=self.compare_models)
        self.data_button = QPushButton("学习数据")
        menu = QMenu(self.data_button)
        menu.addAction("备份卡片与日程", self.backup_study)
        menu.addAction("从本账号备份恢复", self.restore_study)
        self.data_button.setMenu(menu)
        self.settings_button.setToolTip("查看、保存或清除下次启动时的授课语言、识别模型和翻译模型")
        self.lab_audio = RECORDINGS.parent / "samples/engineering-lab.wav"
        self.lab_button = QPushButton("工科示例", objectName="demo", clicked=self.open_lab)
        self.lab_button.setToolTip("本机合成的六段英语课堂，涵盖五个专业和作业安排")
        self.lab_button.setVisible(self.lab_audio.is_file())
        self.microphone = QComboBox()
        self.microphone.setAccessibleName("录音输入设备")
        self.microphone.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.microphone.setMinimumContentsLength(20)
        self.microphone.addItem("系统默认输入", None)
        try:
            for index, name in input_devices():
                self.microphone.addItem(name, index)
            default = sd.query_devices(kind="input")
            self.microphone.setItemText(0, "系统默认 · " + default["name"])
            self.microphone.setToolTip("若要直接录制人声，请选择麦克风。虚拟声卡只接收路由到它的音频。")
        except Exception:
            LOGGER.exception("Could not list microphone devices")

        controls = QHBoxLayout()
        for widget in (self.record, self.stop, self.open):
            controls.addWidget(widget)
        self.demo_audio = RECORDINGS.parent / "classroom_translation/data/mit6006-dfs-demo.wav"
        if self.demo_audio.is_file():
            self.demo_button = QPushButton("示例录音", clicked=self.open_demo)
            controls.addWidget(self.demo_button)
        controls.addStretch()
        controls.addWidget(self.lab_button)
        controls.addWidget(self.export_button)

        input_controls = QHBoxLayout()
        input_controls.addWidget(QLabel("录音输入"))
        input_controls.addWidget(self.microphone, 1)
        input_controls.addWidget(QLabel("课程"))
        input_controls.addWidget(self.course, 1)
        input_controls.addWidget(self.archive)
        input_controls.addWidget(self.events)

        transcript_controls = QHBoxLayout()
        transcript_controls.addWidget(QLabel("授课语言"))
        transcript_controls.addWidget(self.language)
        transcript_controls.addWidget(QLabel("识别模型"))
        transcript_controls.addWidget(self.profile)
        transcript_controls.addWidget(self.transcribe)
        transcript_controls.addStretch()
        transcript_controls.addWidget(self.correction_button)
        transcript_controls.addWidget(self.knowledge_cards)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(title)
        heading.addStretch()
        heading.addWidget(self.clock)
        heading.addSpacing(20)
        heading.addWidget(self.compare_button)
        heading.addWidget(self.settings_button)
        heading.addWidget(self.data_button)
        heading.addWidget(self.account_button)
        layout.addLayout(heading)
        layout.addWidget(self.level)
        layout.addLayout(input_controls)
        layout.addLayout(controls)
        layout.addWidget(self.reminder)
        layout.addWidget(self.status)
        layout.addWidget(self.source)
        layout.addLayout(transcript_controls)
        live_bar = QHBoxLayout()
        live_bar.addWidget(self.live_line, 1)
        live_bar.addWidget(self.jump)
        layout.addLayout(live_bar)
        layout.addWidget(self.tabs, 1)
        self.restore_preferences()
        self.sync_buttons()

    def refresh_reminders(self):
        self.reminder.clear()
        self.reminder.hide()
        if not self.session_token:
            return
        try:
            now = datetime.now(timezone(timedelta(hours=8)))
            events = StudyWorkspace(self.auth, self.session_token).upcoming(now)
            if events:
                first = events[0]
                when = (first.starts_at.astimezone(now.tzinfo).strftime("%m月%d日 %H:%M 北京时间")
                        if first.starts_at else f"{first.event_date} 全天")
                self.reminder.setText(f"近期日程 {len(events)} 项    {when}    "
                                      f"{first.course_id[:24]}    {first.title[:60]}")
                self.reminder.show()
        except (KeyError, TypeError, *UI_ERRORS):
            LOGGER.exception("Could not load reminders")

    def compare_models(self):
        from academic.comparison import ComparisonDialog
        self.subtitles.stop_audio()
        try:
            dialog = ComparisonDialog(self)
            if dialog.exec():
                profile = self.profile.findData(dialog.model.currentData())
                if profile < 0:
                    raise ValueError("该实验模型尚未安装。")
                self.set_audio(dialog.paths[dialog.index.currentData()])
                self.clock.setText("00:00")
                self.language.setCurrentIndex(0)
                self.profile.setCurrentIndex(profile)
                self.course.setCurrentText("NPTEL 印度英语")
                self.status.setText("已载入实验录音。点击开始转写可复测，或切换模型对照。")
            dialog.deleteLater()
        except (KeyError, OSError, ValueError) as exc:
            self.status.setText(f"无法读取本机实验。{exc}")

    def backup_study(self):
        try:
            workspace = StudyWorkspace(self.auth, self.session_token)
            path = workspace.snapshot()
            self.status.setText(f"已备份本账号卡片与日程至 {path.name}。不含录音、密码与字幕。")
        except UI_ERRORS as exc:
            self.status.setText(f"无法备份学习数据。{exc}")

    def restore_study(self):
        try:
            workspace = StudyWorkspace(self.auth, self.session_token)
            folder = workspace.folder / "snapshots"
            if not folder.exists():
                self.status.setText("本账号暂无学习数据备份。")
                return
            name, _ = QFileDialog.getOpenFileName(self, "选择本账号备份", str(folder), "备份 (*.sqlite3)")
            if not name:
                return
            if QMessageBox.question(self, "恢复卡片和日程",
                    "将覆盖本账号的卡片和日程。恢复前会保留当前快照。继续吗？") != QMessageBox.StandardButton.Yes:
                return
            workspace.restore_snapshot(Path(name))
            self.refresh_reminders()
            current = self.course.currentText()
            self.course.clear()
            self.course.addItems(workspace.courses())
            self.course.setCurrentText(current)
            self.status.setText("已恢复卡片和日程，当前音频与字幕保持不变。")
        except UI_ERRORS as exc:
            self.status.setText(f"未能恢复备份。{exc}")

    def populate_settings(self):
        menu = self.settings_button.menu()
        menu.clear()
        boxes = ((self.language, "language"), (self.profile, "profile"),
                 (self.subtitles.mode, "translation"))
        try:
            saved = options()
            previous = " · ".join(box.itemText(box.findData(saved[key])) or "不可用"
                                  for box, key in boxes) if saved else "使用默认设置"
        except (OSError, ValueError, TypeError):
            saved = True
            previous = "无法读取已保存的设置"
        menu.addAction(f"下次启动    {previous}").setEnabled(False)
        menu.addSeparator()
        current = " · ".join(box.currentText() for box, _ in boxes)
        menu.addAction(f"当前选择    {current}").setEnabled(False)
        menu.addAction("将当前选择设为启动默认值", self.remember)
        menu.addAction("清除已保存的启动设置", self.forget_preferences).setEnabled(bool(saved))

    def forget_preferences(self):
        try:
            clear_options()
            self.status.setText("已清除本机启动设置，下次启动恢复默认值。当前选择保持不变。")
        except OSError as exc:
            self.status.setText(f"无法清除启动设置。{exc}")

    def remember(self):
        try:
            save_options(self.profile.currentData(), self.language.currentData(),
                         self.subtitles.mode.currentData())
            self.status.setText(f"下次启动将使用 {self.language.currentText()} · "
                                f"{self.profile.currentText()} · {self.subtitles.mode.currentText()}")
        except OSError as exc:
            self.status.setText(f"无法保存偏好。{exc}")

    def restore_preferences(self):
        from classroom_translation.integration import opus_ready, hy_ready
        try:
            saved = options()
            for box, name in ((self.language, "language"), (self.profile, "profile"),
                              (self.subtitles.mode, "translation")):
                if saved:
                    index = box.findData(saved[name])
                    if index < 0:
                        raise ValueError("已保存的模型不可用")
                    box.setCurrentIndex(index)
        except (OSError, ValueError, TypeError):
            self.status.setText("无法完整读取偏好，请核对当前模型并重新保存。")
        if whisper_missing():
            self.status.setText("未找到通用识别模型。请运行 python download_models.py 补齐本地资源。")
        elif not (opus_ready() or hy_ready()):
            self.status.setText("转写可用。翻译前请运行 python download_models.py 补齐翻译模型。")

    def language_changed(self):
        if self.language.currentData() != "en" and self.profile.currentData() != "base":
            with QSignalBlocker(self.profile):
                self.profile.setCurrentIndex(self.profile.findData("base"))
        self.recognition_changed()

    def profile_changed(self):
        if self.profile.currentData() != "base" and self.language.currentData() != "en":
            with QSignalBlocker(self.language):
                self.language.setCurrentIndex(self.language.findData("en"))
        self.recognition_changed()

    def recognition_changed(self):
        choice = f"{self.language.currentText()} · {self.profile.currentText()}"
        if self.recorder is not None and isinstance(self.job, LiveTranscriptionJob):
            self.job.select_model(self.profile.currentData(), self.language.currentData())
            self.status.setText(f"正在切换到 {choice}，录音继续。")
        elif self.job is not None:
            self.status.setText(f"当前任务继续使用原设置，下次转写将使用 {choice}。")
        elif self.final_transcript:
            self.status.setText(f"已选择 {choice}。点击「开始转写」重新识别，当前仍显示上一次结果。")
        elif not self.recorder:
            self.status.setText(f"已选择 {choice}。可以开始录音或打开音频。")

    def live_selection_applied(self, requested, requested_language, profile, language):
        if (self.recorder is None or self.sender() is not self.job
                or (requested, requested_language) != (self.profile.currentData(), self.language.currentData())):
            return
        if (profile, language) != (requested, requested_language):
            with QSignalBlocker(self.language), QSignalBlocker(self.profile):
                self.language.setCurrentIndex(self.language.findData(language))
                self.profile.setCurrentIndex(self.profile.findData(profile))
            self.status.setText(f"切换失败，录音和实时转写继续使用 {self.profile.currentText()}。")
        else:
            self.status.setText(f"录音中 · {self.language.currentText()} · {self.profile.currentText()}"
                                " · 停止时将按当前设置整理整段录音")

    def play_evidence(self, start, end):
        if self.audio and self.audio.is_file():
            self.subtitles.audio = self.audio
            self.subtitles.play(start, end)
        else:
            self.status.setText("找不到原录音，请重新打开音频文件。")

    def export_lesson(self):
        path, kind = QFileDialog.getSaveFileName(
            self, "导出当前修订", self.audio.stem, "双语字幕 (*.srt);;课堂记录 (*.json)")
        if not path:
            return
        try:
            rows = list(self.subtitles.table.rows) or lines_from(self.final_transcript)
            if "json" in kind:
                content = json.dumps(dict(course=self.course.currentText(), revision=self.revision_id,
                                          model=self.final_transcript.get("profile", "base"),
                                          segments=[vars(row) for row in rows],
                                          annotations=[dict(start_ms=a, end_ms=b, text=text,
                                              terms=[t["term"] for t in terms], label=label, reason=reason)
                                              for a,b,text,terms,label,reason in self.study_panel.rows]),
                                     ensure_ascii=False, indent=2)
            else:
                content = srt(rows)
            target = Path(path)
            if target.suffix.lower() != (".json" if "json" in kind else ".srt"):
                raise ValueError("文件后缀需和所选格式一致。")
            target.write_text(content, encoding="utf-8")
            self.status.setText(f"已导出 {len(rows)} 段到 {target.name}。" +
                                ("" if self.subtitles.table.rows else "当前版本还没有译文。"))
        except (OSError, ValueError) as exc:
            self.status.setText(f"无法导出。{exc}")

    def sync_buttons(self):
        idle = self.recorder is None and self.job is None
        self.record.setEnabled(idle)
        self.stop.setEnabled(self.recorder is not None)
        self.open.setEnabled(idle)
        self.settings_button.setEnabled(idle)
        self.compare_button.setEnabled(idle)
        self.data_button.setEnabled(idle and self.session_token is not None)
        self.lab_button.setEnabled(idle)
        if hasattr(self, "demo_button"):
            self.demo_button.setEnabled(idle)
        self.microphone.setEnabled(idle)
        self.transcribe.setEnabled(idle and self.audio is not None)
        has_segments = idle and self.final_transcript is not None and bool(self.final_transcript["segments"])
        self.knowledge_cards.setEnabled(has_segments)
        self.export_button.setEnabled(has_segments)
        self.course.setEnabled(idle)
        self.archive.setEnabled(idle)
        self.events.setEnabled(idle)
        self.correction_button.setEnabled(has_segments)
        self.account_button.setEnabled(idle)
        self.tabs.setTabEnabled(1, self.recorder is not None or
                               bool(self.final_transcript and self.final_transcript["segments"]))
        self.tabs.setTabEnabled(2, bool(self.final_transcript and self.final_transcript["segments"]))
        self.subtitles.busy(isinstance(self.job, TranslationJob), has_segments)

    def set_audio(self, path: Path):
        self.recording_retry = ""
        self.tabs.setCurrentIndex(0)
        self.subtitles.reset()
        self.restored = False
        self.audio_key = None
        self.audio = path
        self.course.setCurrentText(path.stem)
        self.recording_id = uuid4().hex
        self.final_transcript = None
        self.revision_id = None
        self.original_transcript = None
        self.original_revision_id = None
        self.source.setText(path.name)
        self.source.setToolTip(str(path))
        self.transcript.clear()
        self.study_panel.reset()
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
        course = self.course.currentText().strip()
        previous_stem = self.audio.stem if self.audio else ""
        self.set_audio(self.recorder.path)
        if course and course != previous_stem:
            self.course.setCurrentText(course)
        self.live_captions = LiveCaptions()
        self.tabs.setTabText(0, "课堂原文 · 实时")
        self.tabs.setTabText(1, "双语字幕 · 实时")
        self.subtitles.pages.setCurrentWidget(self.live_bilingual)
        self.transcript.jump_to_latest()
        self.live_bilingual.jump_to_latest()
        self.jump.show()
        self.transcript.setPlaceholderText("检测到语音后，这里将连续显示带时间的字幕。")
        self.live_line.setText("正在准备本地识别模型，录音已开始…")
        self.live_line.show()
        self.last_voice_frame = 0
        self.live_ready = False
        self.next_preview_frame = round(PREVIEW_INTERVAL_SECONDS * self.recorder.sample_rate)
        self.job = LiveTranscriptionJob(self.recorder.sample_rate, self.language.currentData(), self)
        self.job.profile = self.profile.currentData()
        if self.warm_model and self.warm_model[0] == self.job.profile:
            self.job.warm_model = self.warm_model[1]
        self.job.listening.connect(self.live_listening)
        self.job.selection_applied.connect(self.live_selection_applied)
        self.job.preview_ready.connect(self.show_preview)
        self.job.result_ready.connect(self.show_result)
        self.job.failed.connect(self.show_transcription_error)
        self.job.finished.connect(self.finish_transcription)
        self.job.start()
        self.elapsed.start()
        self.clock.setText("00:00")
        self.setWindowTitle(f"正在录音 · {WINDOW_TITLE}")
        self.status.setText(f"录音中 · 最近 {PREVIEW_WINDOW_SECONDS} 秒可补正，改词标黄 · 点击「双语字幕 · 实时」开启英译中 · 上滑可回看")
        self.timer.start()
        self.sync_buttons()

    def live_listening(self):
        if self.recorder is not None:
            self.live_ready = True
            self.live_line.setText("实时转写已就绪，正在等待语音…")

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
        if level > 0:
            self.last_voice_frame = frames
        if self.live_ready and frames - self.last_voice_frame >= 4 * recorder.sample_rate:
            self.live_line.setText("暂未检测到声音，请检查录音输入。直接说话时请选择麦克风阵列。")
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
        self.live_line.hide()
        self.live_line.clear()
        self.jump.hide()
        if self.live_translator:
            self.live_translator.shutdown()
            self.live_translator = None
        self.tabs.setCurrentIndex(0)
        self.tabs.setTabText(1, "双语字幕")
        self.subtitles.pages.setCurrentWidget(self.subtitles.final_page)
        self.live_bilingual.clear()
        self.live_targets.clear()
        self.live_pairs = SentencePairs()
        self.live_translation_error = ""
        self.transcript.setExtraSelections([])
        self.tabs.setTabText(0, "课堂原文")
        self.transcript.setPlaceholderText(self.idle_hint)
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
            retry = self.recording_retry or "可点击开始转写。"
            self.status.setText(f"录音已保存。{recorder.warning}{retry}")
        self.sync_buttons()
        return True

    def open_lab(self):
        self.set_audio(self.lab_audio)
        self.clock.setText("00:00")
        self.language.setCurrentIndex(0)
        self.course.setCurrentText("智能感知系统")
        self.status.setText("已打开工科合成课堂 · 选择开始转写，再查看术语与重点。")
        self.restore_subtitles()

    def open_demo(self):
        self.set_audio(self.demo_audio)
        self.clock.setText("00:00")
        self.language.setCurrentIndex(0)
        self.status.setText("已打开 MIT 算法课示例，请点击开始转写。")
        self.restore_subtitles()

    def open_audio(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "打开音频", str(RECORDINGS.parent),
            "音频 (*.wav *.flac *.mp3 *.m4a *.ogg *.opus *.aac);;所有文件 (*)",
        )
        if filename:
            self.clock.setText("00:00")
            self.set_audio(Path(filename))
            self.status.setText("音频已打开，可以开始转写。")
            self.restore_subtitles()

    def start_transcription(self):
        self.tabs.setCurrentIndex(0)
        self.job = TranscriptionJob(self.audio, self.language.currentData(), self)
        self.job.profile = self.profile.currentData()
        self.job.result_ready.connect(self.show_result)
        self.job.failed.connect(self.show_transcription_error)
        self.job.finished.connect(self.finish_transcription)
        self.status.setText("正在加载本地模型并转写音频…")
        self.sync_buttons()
        self.job.start()

    def show_transcription_error(self, error: str):
        if self.status.text().startswith("保存失败"):
            return
        # Both the live and file workers log backend details. Never render them here.
        if whisper_missing():
            message = "未找到完整的 Whisper 模型。请补齐 models/whisper-small 后点击“开始转写”。"
        elif self.audio and not self.audio.is_file() and self.recorder is None:
            message = "找不到录音，请重新打开音频文件。"
        elif error.startswith("InvalidDataError:") or "音频轨道不存在" in error or "音频内容为空" in error:
            message = "音频解码失败。请检查文件是否完整，或将可播放部分另存为 WAV 后重新打开。"
        elif "out of memory" in error.lower():
            message = "内存或显存不足，请关闭占用资源的程序后点击“开始转写”。"
        else:
            message = "请检查音频能否播放及 Whisper 模型是否完整，然后点击“开始转写”。"
        if self.recorder is not None:
            self.live_ready = False
            self.live_line.setText("实时转写已暂停。录音仍在保存，停止后可重新转写。")
            self.recording_retry = message
            self.status.setText(f"实时转写失败，录音仍在进行。请先停止录音并保存。\n{message}")
        else:
            self.status.setText(f"转写失败。{message}")

    def show_preview(self, result: dict, offset: float):
        if self.recorder is None:
            return
        if "live_profile" in result and (result["live_profile"], result["live_language"]) != (
                self.profile.currentData(), self.language.currentData()):
            return
        captions = self.live_captions.update(result, offset)
        self.live_pairs.update(captions, offset + result["duration_s"], result.get("silence_s", 0))
        last = captions[-1] if captions else None
        if self.tabs.currentIndex() == 1:
            last = self.live_pairs.draft or (self.live_pairs.fixed[-1] if self.live_pairs.fixed else last)
        latest = last.text if last and result.get("text", "").strip() else ""
        if latest:
            suffix = latest
            if len(suffix) > 150:
                suffix = suffix[-150:]
                boundary = max(suffix.find(" "), 0)
                suffix = "…" + (suffix[boundary+1:] if 0 < boundary < 30 else suffix)
            self.live_line.setText(f"实时转写  {timestamp(offset + result['duration_s'])}    {suffix}")
        elif self.level.value():
            self.live_line.setText("实时转写中，正在等待清晰语音…")
        self.transcript.display("\n".join(self.caption_text(line) for line in captions))
        if self.tabs.currentIndex() == 1 or self.live_translator:
            self.update_bilingual()

    @staticmethod
    def caption_text(line):
        return f"[{timestamp(line.start_s, precise=True)} → {timestamp(line.end_s, precise=True)}]  {line.text}"

    def jump_to_latest(self):
        view = self.live_bilingual if self.tabs.currentIndex() == 1 else self.transcript
        view.jump_to_latest()

    def update_bilingual(self, *, enqueue=True):
        missing = []
        lines = []
        pairs = self.live_pairs
        if pairs.draft and pairs.draft.text in self.live_targets:
            pairs.accept(pairs.draft.text)
        for line in pairs.fixed + ([pairs.draft] if pairs.draft else []):
            source = line.text
            lines.append(self.caption_text(line))
            if line.terminal and ENGLISH.search(source):
                if source not in self.live_targets:
                    missing.append(source)
                lines.append("    " + self.live_targets.get(
                    source, "翻译已暂停" if self.live_translation_error else "正在翻译…"))
        self.live_bilingual.display("\n".join(lines))
        if not enqueue or self.live_translation_error:
            return
        if missing and not self.live_translator:
            worker = LiveTranslationJob(self)
            self.translation_workers.add(worker)
            self.live_translator = worker
            worker.ready.connect(self.show_live_target)
            worker.failed.connect(self.live_translation_failed)
            worker.finished.connect(self.translation_worker_finished)
            worker.start()
        if self.live_translator:
            self.live_translator.offer(missing)

    def show_live_target(self, source, target):
        if self.sender() is self.live_translator and self.recorder is not None:
            # Match the exact hypothesis, never a row number reused by a correction.
            self.live_targets[source] = target
            self.live_pairs.accept(source)
            self.update_bilingual(enqueue=False)

    def live_translation_failed(self, error):
        if self.sender() is self.live_translator and self.recorder is not None:
            self.live_translation_error = error
            self.status.setText(f"录音和转写仍在继续。实时翻译不可用。{error}")
            self.update_bilingual()

    def translation_worker_finished(self):
        worker = self.sender()
        self.translation_workers.discard(worker)
        if worker is self.live_translator:
            self.live_translator = None
        worker.deleteLater()
        if self.close_after_job and not self.job and not self.translation_workers:
            self.close()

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
        self.subtitles.reset()
        self.restored = False
        try:
            self.audio_key = audio_key(result["audio"])
            self.recording_id = recording_key(self.audio_key)
        except OSError:
            self.audio_key = None
        self.original_transcript = result
        self.original_revision_id = uuid4().hex
        self.apply_revision(None)
        self.clock.setText(timestamp(result["duration_s"]))
        profile = result.get("profile", "base")
        if result["segments"]:
            self.status.setText(f"转写完成 · {PROFILES[profile][0]} · {result['device'].upper()} · "
                                f"{len(result['segments'])} 段")
        else:
            self.status.setText("未识别到语音。请检查录音输入和语言设置，或换一段清晰的录音。")
        if self.session_token and result["segments"]:
            self.load_revision()
        warnings = result.get("audio_warnings", [])
        if warnings:
            self.status.setText(self.status.text() + "\n" + " ".join(warnings))

    def apply_revision(self, revision: Revision | None):
        if self.original_transcript is None:
            return
        previous_id = self.revision_id
        self.final_transcript = self.original_transcript
        self.revision_id = self.original_revision_id
        if revision is not None:
            self.final_transcript = with_segment_texts(self.original_transcript, list(revision.texts))
            self.revision_id = revision.id
        result = self.final_transcript
        if previous_id != self.revision_id:
            self.subtitles.clear()
            self.subtitles.message.setText("可根据当前原文生成字幕。已翻译过的相同原文会自动复用。")
        self.transcript.setPlainText(
            self.format_segments(result["segments"]) or result["text"] or "未识别到语音。"
        )
        try:
            self.study_panel.reset(result)
        except (OSError, ImportError, ValueError, KeyError) as exc:
            LOGGER.exception("Could not annotate transcript")
            self.study_panel.reset()
            self.study_panel.note.setText(f"未能标注，请检查专业词表和训练数据。{exc}")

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
        self.subtitles.stop_audio()
        previous_token = self.session_token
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
            if self.session_token != previous_token:
                self.subtitles.reset()
                self.course.clear()
                self.course.setCurrentIndex(-1)
                if self.session_token:
                    self.course.addItems(StudyWorkspace(self.auth, self.session_token).courses())
                if self.audio:
                    self.course.setCurrentText(self.audio.stem)
                if self.restored:
                    self.set_audio(self.audio)
                    self.clock.setText("00:00")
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
                elif self.audio is not None:
                    self.restore_subtitles()
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "账号操作失败", str(exc))
        finally:
            self.sync_buttons()
            self.refresh_reminders()

    def show_correction(self):
        self.subtitles.stop_audio()
        refresh = self.subtitles.table.rowCount() > 0
        previous_id = self.revision_id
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
            if refresh and self.revision_id != previous_id:
                self.start_translation()
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法打开纠错", str(exc))

    def on_tab(self, index):
        self.subtitles.stop_audio()
        if self.recorder is not None and index == 1:
            if not self.live_translation_error and not self.recorder.warning:
                self.status.setText("录音中 · 英文成句后逐句翻译，译文固定 · 上滑可回看，点击「回到最新」恢复跟随")
            self.update_bilingual()

    def model_changed(self):
        if self.final_transcript:
            self.status.setText("已切换翻译模型，请生成双语字幕。")

    def restore_subtitles(self):
        if not self.session_token or not self.audio.is_file():
            return
        try:
            entry = SubtitleStore(self.auth).load(self.session_token, audio_key(self.audio))
            if not entry:
                return
            original, mode, model_key, raw = entry
            if original.get("profile", "base") != self.profile.currentData():
                self.status.setText("已存字幕来自其他识别模型。请重新转写，或换回原模型后再次打开。")
                return
            lines_from(original)
            self.show_result(original)
            self.restored = True
            self.sync_buttons()
            panel = self.subtitles
            panel.mode.setCurrentIndex(max(0, panel.mode.findData(mode)))
            panel.model_key, panel.raw = model_key, raw
            self.status.setText("已恢复本机课程，正在核对当前版本的字幕。")
            self.start_translation()
        except (KeyError, TypeError, *UI_ERRORS) as exc:
            self.status.setText(f"无法恢复字幕，可重新转写。{exc}")

    def start_translation(self):
        if self.job or self.recorder or not self.final_transcript:
            return
        panel = self.subtitles
        self.tabs.setCurrentWidget(panel)
        panel.clear()
        try:
            if self.session_token:
                self.auth.account(self.session_token)
            if self.audio_key and audio_key(self.audio) != self.audio_key:
                raise ValueError("录音已更改，请重新转写。")
            rows = lines_from(self.final_transcript)
            job = TranslationJob(rows, panel.mode.currentData(), panel.raw,
                                 self.revision_id, self.session_token, self)
        except AccessError:
            panel.message.setText("登录失效，请重新登录。")
            return
        except (KeyError, TypeError, *UI_ERRORS):
            LOGGER.exception("Could not prepare subtitles")
            panel.message.setText("无法开始翻译。请检查原录音和分段时间，录音已更改时请重新转写。")
            return
        if job.model_key != panel.model_key:
            job.previous = {}
        self.job = job
        panel.message.setText("正在核对已有字幕并准备本地模型…")
        job.ready.connect(self.translation_ready)
        job.progress.connect(self.translation_progress)
        job.failed.connect(self.translation_error)
        job.finished.connect(self.finish_transcription)
        self.sync_buttons()
        job.start()

    def translation_progress(self, index, total):
        if not self.job.cancelled:
            self.subtitles.message.setText(f"正在本地翻译第 {index} / {total} 条新原文…")

    def translation_error(self, error):
        if not self.job.cancelled:
            self.subtitles.message.setText(f"翻译失败，已保留原文。{error}")

    def translation_ready(self, rows, raw, count):
        job = self.job
        if job.cancelled or self.close_after_job:
            return
        if (self.revision_id, self.session_token) != (job.revision, job.token):
            self.subtitles.message.setText("原文或账号已切换，请重新翻译。")
            return
        saved = "访客结果仅在当前窗口保留。"
        if job.token:
            try:
                SubtitleStore(self.auth).save(job.token, self.audio_key, self.original_transcript,
                                              job.mode, job.model_key, raw)
                saved = "已保存到当前账号。"
            except AccessError:
                self.subtitles.reset()
                self.subtitles.message.setText("登录失效，请重新登录。")
                return
            except UI_ERRORS as exc:
                saved = f"未能保存到本机。{exc}"
        self.subtitles.model_key, self.subtitles.raw = job.model_key, raw
        self.subtitles.show_rows(rows, self.audio, count, saved)
        self.status.setText("已生成当前版本的双语字幕。")

    def cancel_translation(self):
        if isinstance(self.job, TranslationJob):
            self.job.cancelled = True
            self.job.requestInterruption()
            self.subtitles.stop.setEnabled(False)
            self.subtitles.message.setText("翻译已取消，正在释放模型。")

    def study_context(self):
        if not self.session_token:
            self.status.setText("请先登录，再管理课程卡片和日程。")
            return None
        course = self.course.currentText().strip()
        if not course:
            self.status.setText("请填写课程名称或编号。")
            self.course.setFocus()
            return None
        workspace = StudyWorkspace(self.auth, self.session_token)
        workspace.register(course)
        if self.course.findText(course) < 0:
            self.course.addItem(course)
        return workspace, course

    def browse_cards(self):
        self.subtitles.stop_audio()
        try:
            context = self.study_context()
            if context:
                from knowledge_card_dialog import KnowledgeCardDialog
                workspace, course = context
                cards = workspace.cards(course, self.recording_id, self.revision_id)
                dialog = KnowledgeCardDialog(cards, self)
                dialog.setWindowTitle(f"{course} · 课程卡片")
                dialog.open()
        except UI_ERRORS as exc:
            self.show_knowledge_card_error(str(exc))

    def open_events(self):
        self.subtitles.stop_audio()
        try:
            context = self.study_context()
            if not context:
                return
            from classroom_events.qt_dialog import EventReviewDialog
            workspace, course = context
            dialog = EventReviewDialog(
                self.final_transcript or {}, self, course_id=course,
                recorded_at=(datetime.now(timezone(timedelta(hours=8))).replace(
                    hour=9, minute=0, second=0, microsecond=0) if self.audio == self.lab_audio else None),
                recording_id=self.recording_id, revision_id=self.revision_id,
                audio_path=self.audio, database=workspace.database, data_dir=workspace.folder,
            )
            dialog.course.setReadOnly(True)
            dialog.load_course()
            if not self.final_transcript or not self.final_transcript["segments"]:
                dialog.analyze_button.setEnabled(False)
                dialog.status.setText("正在浏览已存日程。请先完成转写再提取新事务。")
            dialog.exec()
            dialog.deleteLater()
            self.refresh_reminders()
        except UI_ERRORS as exc:
            self.status.setText(f"无法打开日程。{exc}")

    def start_knowledge_cards(self):
        self.subtitles.stop_audio()
        if self.session_token and not self.course.currentText().strip():
            self.status.setText("请填写课程名称或编号。")
            return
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

            saved = False
            if self.session_token:
                context = self.study_context()
                if not context:
                    return
                workspace, course = context
                translations = {row.segment_id: row.chinese for row in self.subtitles.table.rows}
                workspace.sync_cards(course, self.recording_id, self.revision_id, cards, translations)
                saved = True
            dialog = KnowledgeCardDialog(cards, self)
            dialog.open()
        except Exception as exc:
            LOGGER.exception("Could not open knowledge cards")
            self.show_knowledge_card_error(str(exc))
            return
        self.status.setText(f"已生成 {len(cards)} 张知识卡。" +
                            ("已保存到课程卡片。" if saved else "登录后再生成可保存到本机。"))

    def show_knowledge_card_error(self, error: str):
        self.status.setText(f"无法生成或显示知识卡。\n{error}")

    def finish_transcription(self):
        if isinstance(self.job, TranslationJob) and self.job.cancelled:
            self.subtitles.message.setText("翻译已取消，可重新生成。")
        self.job.deleteLater()
        self.job = None
        self.sync_buttons()
        if self.close_after_job:
            self.close()

    def closeEvent(self, event):
        self.subtitles.stop_audio()
        self.cancel_translation()
        if self.recorder is not None:
            answer = QMessageBox.question(self, "正在录音", "停止录音并保存后关闭窗口？")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if not self.stop_recording():
                event.ignore()
                return
        if self.job is not None or self.translation_workers:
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
    # Load weights in the background. Only the recording button opens an audio stream.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-warmup") as pool:
        profile = window.profile.currentData()
        if installed(profile):
            window.warm_model = (profile, pool.submit(recognizer, profile))
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
