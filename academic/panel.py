"""Review focus labels beside the evidence. All model annotations stay outside the transcript."""
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import entries
from .focus import annotate, continuation
from classroom_translation.subtitle_view import format_time

LABELS = {"important": "重点", "normal": "讲解", "event": "事务线索"}


class StudyPanel(QWidget):
    seek = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.rows = []
        self.field = QComboBox()
        self.field.addItem("全部专业", "")
        try:
            for field in dict.fromkeys(r["field"] for r in entries()):
                self.field.addItem(field, field)
        except (OSError, ValueError, KeyError):
            self.field.setItemText(0, "检查专业词表")
        self.category = QComboBox()
        self.category.addItem("全部片段", "")
        for code, label in LABELS.items():
            self.category.addItem(label, code)
        self.query = QLineEdit(placeholderText="搜索原话或中英术语")
        self.query.setClearButtonEnabled(True)
        self.count = QLabel()
        self.count.setStyleSheet("color:#086859;font-weight:bold")
        self.stop = QPushButton("停止回听")
        bar = QHBoxLayout()
        for widget in (self.field, self.category, self.query, self.count, self.stop):
            bar.addWidget(widget, int(widget is self.query))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["回听", "标注", "术语对照", "课堂原话"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(1, 95)
        self.table.setColumnWidth(2, 265)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet("""
            QTableWidget {background:white;alternate-background-color:#f3f8fb;border:0;
            selection-background-color:#cfebe6;selection-color:#113848;}
            QTableWidget::item {padding:7px;}
            QHeaderView::section {background:#174d68;color:white;border:0;padding:9px;}
        """)
        self.note = QLabel("双击任意行回听该段。术语译名来自课程词表，重点由模型与提示词标注。")
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        self.table.itemActivated.connect(lambda item: self.play(item.row(), item.column()))
        self.table.currentCellChanged.connect(self.describe)
        self.field.currentIndexChanged.connect(self.filter)
        self.category.currentIndexChanged.connect(self.filter)
        self.query.textChanged.connect(self.filter)

    def reset(self, result=None):
        self.rows = []
        self.table.clearContents()
        self.table.setRowCount(0)
        self.note.setText("双击回听原片段。术语译名来自课程词表，模型标注仅供复习参考。")
        self.field.setCurrentIndex(0)
        self.category.setCurrentIndex(0)
        self.query.clear()
        segments = (result or {}).get("segments", [])
        skip = ""
        for index, segment in enumerate(segments):
            start = round(segment["start_s"]*1000)
            end = round((segment.get("end_s") or result["duration_s"])*1000)
            text = segment["text"].strip().removeprefix(skip).strip()
            skip = continuation(segments, index)
            if skip:
                text += " " + skip
            for sentence, terms, label, reason in annotate(text):
                until = end
                if skip and sentence.endswith(skip):
                    until = round(segments[index+1]["end_s"]*1000)
                    reason += " · 跨段回听"
                self.rows.append((start, until, sentence, terms, label, reason))
        self.table.setRowCount(len(self.rows))
        for i, (start, end, sentence, terms, label, reason) in enumerate(self.rows):
            glossary = "\n".join(r["zh"] + "  " + r["term"] for r in terms)
            for j, text in enumerate((format_time(start), LABELS[label], glossary or "—", sentence)):
                item = QTableWidgetItem(text)
                if j == 1:
                    item.setForeground(QColor({"important":"#006450","normal":"#516779",
                                               "event":"#904000"}[label]))
                    item.setToolTip(reason)
                self.table.setItem(i, j, item)
        self.filter()
        self.table.resizeRowsToContents()

    def filter(self):
        field, category = self.field.currentData(), self.category.currentData()
        query = self.query.text().strip().casefold()
        seen, focus, shown = set(), 0, 0
        for i, (_, _, text, terms, label, _) in enumerate(self.rows):
            relevant = [t for t in terms if not field or t["field"] == field]
            visible = ((not field or relevant) and (not category or label == category)
                       and query in (text + " " + self.table.item(i, 2).text()).casefold())
            self.table.setRowHidden(i, not visible)
            if visible:
                shown += 1
                seen.update(t["term"] for t in relevant)
                focus += label == "important"
        self.count.setText(f"{shown} 句   {len(seen)} 个术语   {focus} 句重点")

    def describe(self, index, *_):
        if 0 <= index < len(self.rows):
            terms, _, reason = self.rows[index][3:]
            fields = "、".join(dict.fromkeys(t["field"] for t in terms))
            self.note.setText(f"{fields}   {reason}    双击回听原片段。")

    def play(self, index, column):
        if 0 <= index < len(self.rows):
            self.seek.emit(*self.rows[index][:2])

    def showEvent(self, event):
        super().showEvent(event)
        self.table.resizeRowsToContents()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.table.resizeRowsToContents()

