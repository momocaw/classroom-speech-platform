"""Browse extracted knowledge cards and replay their source ranges."""

from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QTextBrowser, QVBoxLayout

from knowledge_cards import Evidence, KnowledgeCard


def format_offset(seconds: float) -> str:
    minutes, milliseconds = divmod(round(seconds * 1000), 60_000)
    return f"{minutes:02d}:{milliseconds / 1000:06.3f}"


class KnowledgeCardDialog(QDialog):
    def __init__(self, cards: list[KnowledgeCard], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("课堂知识卡")
        self.resize(690, 540)
        self.links: dict[str, Evidence] = {}
        self.pending: Evidence | None = None
        self.seek_ms: int | None = None
        self.end_ms: int | None = None

        self.output = QAudioOutput(self)
        self.player: QMediaPlayer | None = None

        browser = QTextBrowser()
        browser.setAccessibleName("知识卡和原音证据")
        browser.setOpenLinks(False)
        browser.anchorClicked.connect(self.play_evidence)
        browser.setHtml(self.render_cards(cards))
        self.status = QLabel("点击时间范围回听原录音。" if cards else "未从本次转写中识别到重点候选。")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.stop_button = controls.addButton("停止回听", QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_playback)
        controls.rejected.connect(self.reject)
        self.finished.connect(self.stop_playback)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{len(cards)} 张知识卡 · 课堂原文摘录"))
        layout.addWidget(browser, 1)
        layout.addWidget(self.status)
        layout.addWidget(controls)

    def render_cards(self, cards: list[KnowledgeCard]) -> str:
        blocks = []
        for card in cards:
            links = []
            for evidence in card.evidence:
                key = str(len(self.links))
                self.links[key] = evidence
                interval = f"{format_offset(evidence.start_s)} → {format_offset(evidence.end_s)}"
                links.append(f'<a href="evidence:{key}">{interval}</a>')
            blocks.append(
                f'<h3 style="color:#174d68">{escape(card.title)}</h3>'
                f'<p style="white-space:pre-wrap">{escape(card.content)}</p>'
                f'<p style="color:#304f63">{escape(card.reason)}</p>'
                f'<p>原音证据　{"　".join(links)}</p><hr>'
            )
        return "".join(blocks)

    def play_evidence(self, url: QUrl):
        evidence = self.links.get(url.path()) if url.scheme() == "evidence" else None
        if evidence is None:
            return
        self.stop_playback()
        path = Path(evidence.audio_path)
        if not path.is_file():
            self.status.setText(f"找不到原录音。{path}")
            return
        self.pending = evidence
        self.status.setText("正在打开原录音…")
        self.stop_button.setEnabled(True)
        # Qt delivers seek and position updates asynchronously. A fresh player
        # prevents signals from the previous range from ending the next one.
        player = QMediaPlayer(self)
        self.player = player
        player.setAudioOutput(self.output)
        player.mediaStatusChanged.connect(self.media_status_changed)
        player.positionChanged.connect(self.position_changed)
        player.errorOccurred.connect(self.playback_failed)
        player.setSource(QUrl.fromLocalFile(str(path.resolve())))

    def media_status_changed(self, status):
        if self.sender() is not self.player:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.end_ms is not None:
            self.stop_playback()
        ready = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
                 QMediaPlayer.MediaStatus.EndOfMedia)
        if self.pending is None or self.seek_ms is not None or status not in ready:
            return
        evidence = self.pending
        start_ms = round(evidence.start_s * 1000)
        if not self.player.isSeekable() or start_ms >= self.player.duration():
            self.stop_playback()
            self.status.setText("录音无法定位到这条证据的时间。")
            return
        self.seek_ms = start_ms
        player = self.player
        player.setPosition(start_ms)
        if self.player is player:
            self.apply_position(player.position())

    def position_changed(self, position: int):
        if self.sender() is not self.player:
            return
        self.apply_position(position)

    def apply_position(self, position: int):
        if self.seek_ms is not None:
            if abs(position - self.seek_ms) > 20:
                return
            evidence, self.pending = self.pending, None
            self.seek_ms = None
            self.start_playback(evidence)
        elif self.end_ms is not None and position >= self.end_ms:
            self.stop_playback()

    def start_playback(self, evidence: Evidence):
        self.end_ms = round(evidence.end_s * 1000)
        self.status.setText(
            f"正在回听 {format_offset(evidence.start_s)} → {format_offset(evidence.end_s)}"
        )
        self.player.play()

    def stop_playback(self):
        self.pending = None
        self.seek_ms = None
        self.end_ms = None
        player, self.player = self.player, None
        if player is not None:
            player.stop()
            player.deleteLater()
        self.stop_button.setEnabled(False)
        self.status.setText("点击时间范围回听原录音。")

    def playback_failed(self, error, message: str):
        if self.sender() is not self.player:
            return
        self.stop_playback()
        self.status.setText(f"回听失败。{message}")
