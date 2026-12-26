"""Embedded subtitle view. Only the GUI thread touches Qt widgets and playback."""
from pathlib import Path
from PySide6.QtCore import QThread, QTimer, QUrl, Signal, Qt
from PySide6.QtGui import QColor
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QPushButton, QStackedLayout, QVBoxLayout, QWidget,
)

from .integration import (
    ADAPTER, STEM_ADAPTER, cache_key, hy_ready, review_reason, translate_rows, translation_failure,
)
from .subtitle_view import SubtitleView, format_time


class TranslationJob(QThread):
    ready = Signal(object, object, int)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, rows, mode, previous, revision, token, parent):
        super().__init__(parent)
        self.rows, self.mode = rows, mode
        self.revision, self.token = revision, token
        self.model_key = cache_key(mode)
        self.previous = previous
        self.cancelled = False

    def run(self):
        try:
            result = translate_rows(self.rows, self.mode, self.previous,
                                    self.progress.emit, self.isInterruptionRequested)
            self.ready.emit(*result)
        except InterruptedError:
            pass
        except Exception as exc:
            self.failed.emit(translation_failure(exc, self.mode))


class SubtitlePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.mode = QComboBox()
        self.mode.setAccessibleName("本地翻译模型")
        self.mode.addItem("Hy-MT2 · GPU", "hy-gpu")
        self.mode.addItem("Hy-MT2 · CPU", "hy-cpu")
        name = "OPUS-MT 课程版" if ADAPTER.is_file() else "OPUS-MT 基础版"
        self.mode.addItem(f"{name} · GPU", "opus-gpu")
        self.mode.addItem(f"{name} · CPU", "opus-cpu")
        if STEM_ADAPTER.is_file():
            self.mode.addItem("OPUS-MT 工科版 · GPU", "stem-gpu")
            self.mode.addItem("OPUS-MT 工科版 · CPU", "stem-cpu")
        if not hy_ready():
            self.mode.setCurrentIndex(3)
        self.start = QPushButton("生成双语字幕", objectName="record")
        self.stop = QPushButton("取消翻译")
        self.pause = QPushButton("停止回听", clicked=self.stop_audio)
        self.table = SubtitleView()
        self.table.setHorizontalHeaderLabels(["回听位置", "转写原文", "中文译文"])
        self.table.setAccessibleName("双语字幕，选择一行按回车回听")
        self.table.setStyleSheet("""
            QTableWidget {background:white; alternate-background-color:#f2f8fb;
                           border:1px solid #c4d6e0; selection-background-color:#c9e8f5;
                           selection-color:#103045;}
            QTableWidget::item {padding:6px;}
            QScrollBar:vertical {background:#eaf1f5; width:10px; margin:0;}
            QScrollBar::handle:vertical {background:#a1bac9; min-height:25px; border-radius:4px;}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
            QHeaderView::section {background:#174d68; color:white; padding:7px; border:0;}
        """)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.review_next = QPushButton("定位待核对字幕", clicked=self.next_flagged)
        self.review_next.setToolTip("逐条定位橙色译文，按回车回听当前片段")
        self.review_note = QLabel()
        self.review_note.setWordWrap(True)
        self.review_note.setStyleSheet("color: #8c4307;")
        self.table.currentCellChanged.connect(self.show_reason)
        self.position = QLabel("点击一行或按回车回听")
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        self.position.setWordWrap(True)
        bar = QHBoxLayout()
        bar.addWidget(self.mode)
        bar.addWidget(self.start)
        bar.addWidget(self.stop)
        bar.addStretch()
        bar.addWidget(self.position, 1)
        bar.addWidget(self.pause)
        self.pages = QStackedLayout(self)
        self.final_page = QWidget()
        self.pages.addWidget(self.final_page)
        layout = QVBoxLayout(self.final_page)
        layout.addLayout(bar)
        summary = QHBoxLayout()
        summary.addWidget(self.message, 1)
        summary.addWidget(self.review_next)
        layout.addLayout(summary)
        layout.addWidget(self.review_note)
        layout.addWidget(self.table, 1)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.positionChanged.connect(self.check_end)
        self.player.seekableChanged.connect(self.seekable)
        self.player.errorOccurred.connect(self.playback_error)
        self.player.mediaStatusChanged.connect(self.media_status)
        self.table.seek_requested.connect(self.play)
        self.mode.currentIndexChanged.connect(self.clear)
        self.reset()

    def reset(self):
        self.raw = {}
        self.model_key = None
        self.audio = None
        self.clear()
        self.player.setSource(QUrl())

    def clear(self):
        self.stop_audio()
        self.flagged = {}
        self.review_next.hide()
        self.review_note.clear()
        self.review_note.hide()
        self.table.show_subtitles([])
        self.message.setText("转写完成后生成字幕。登录后会将结果保存在本机。")
        self.position.setText("点击一行或按回车回听")

    def busy(self, running, available):
        self.mode.setEnabled(not running)
        self.start.setEnabled(available and not running)
        self.stop.setVisible(running)
        self.stop.setEnabled(running)

    def show_rows(self, rows, audio, count, saved):
        self.audio = Path(audio)
        self.flagged = {}
        self.review_note.hide()
        self.table.show_subtitles(rows)
        for i, row in enumerate(rows):
            reason = review_reason(row)
            if reason:
                self.flagged[i] = reason
                item = self.table.item(i, 2)
                item.setForeground(QColor("#9b4805"))
                item.setToolTip(f"请对照原声核对{reason}，译文可能改写或遗漏。")
        text = f"共 {len(rows)} 段，本次翻译 {count} 条。{saved}"
        self.review_next.setVisible(bool(self.flagged))
        if self.flagged:
            text += f" 建议回听橙色译文（{len(self.flagged)} 段）。"
        self.message.setText(text)

    def next_flagged(self):
        if not self.flagged:
            return
        self.stop_audio()
        current = self.table.currentRow()
        row = next((i for i in self.flagged if i > current), min(self.flagged))
        self.table.setCurrentCell(row, 2)
        self.table.scrollToItem(self.table.item(row, 2))
        self.table.setFocus()
        self.show_reason(row)

    def show_reason(self, row):
        reason = self.flagged.get(row)
        self.review_note.setVisible(bool(reason))
        if reason:
            self.review_note.setText(f"第 {row + 1} 段建议核对{reason}。按回车回听原声。")

    def stop_audio(self):
        self.pending = None
        self.end = None
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        self.pause.setEnabled(False)

    def play(self, start, end):
        if self.audio is None or not self.audio.is_file():
            self.position.setText("找不到原录音")
            return
        self.stop_audio()
        source = QUrl.fromLocalFile(str(self.audio.resolve()))
        self.pause.setEnabled(True)
        if self.player.source() != source or not self.player.isSeekable():
            self.pending = (start, end)
            self.player.setSource(source)
            return
        self.player.setPosition(start)
        self.end = end
        self.position.setText(f"{format_time(start)} – {format_time(end)}")
        self.player.play()

    def seekable(self, ready):
        if ready and self.pending:
            # Qt's FFmpeg backend resets position while it finishes loading.
            QTimer.singleShot(0, self.play_pending)

    def play_pending(self):
        if self.pending and self.player.isSeekable():
            self.play(*self.pending)

    def check_end(self, position):
        # At EOF allow Qt to stop naturally. Pausing at EOF can rewind to zero.
        if self.end is not None and position >= self.end and position < self.player.duration():
            self.stop_audio()

    def media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.end = None
            self.pause.setEnabled(False)

    def playback_error(self, error, message):
        self.stop_audio()
        self.position.setText("音频无法播放")
        self.position.setToolTip(message)
