"""Display bilingual subtitle segments and emit the selected playback range."""

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from .integration import Line as Subtitle


def format_time(ms: int) -> str:
    minutes, seconds = divmod(max(ms, 0) // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


class SubtitleView(QTableWidget):
    seek_requested = Signal(int, int)

    def __init__(self):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels(["回听位置", "英文原文", "中文译文"])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(51)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(0, 108)
        self._rows: list[Subtitle] = []
        self._fit_rows = QTimer(self)
        self._fit_rows.setSingleShot(True)
        self._fit_rows.setInterval(60)
        self._fit_rows.timeout.connect(self.resizeRowsToContents)
        self.cellClicked.connect(self._request_row)

    def sizeHintForRow(self, row):
        # Allow for the style's cell padding after the vertical scrollbar appears.
        return super().sizeHintForRow(row) + 12

    @property
    def rows(self):
        return tuple(self._rows)

    def show_subtitles(self, rows: list[Subtitle]):
        self.clearContents()
        self._rows = rows
        self.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [
                f"{format_time(row.start_ms)}.{row.start_ms % 1000 // 100}",
                row.english,
                row.chinese,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignVCenter | (
                        Qt.AlignmentFlag.AlignHCenter if column == 0 else Qt.AlignmentFlag.AlignLeft
                    )
                )
                if column == 0:
                    item.setToolTip("点击回听这一条字幕")
                else:
                    item.setToolTip(value)
                self.setItem(index, column, item)
        self._fit_rows.start()

    def _request_row(self, row: int, column: int = 0):
        if 0 <= row < len(self._rows):
            subtitle = self._rows[row]
            self.seek_requested.emit(subtitle.start_ms, subtitle.end_ms)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._request_row(self.currentRow())
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rows.start()
