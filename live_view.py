"""Scrollable, read-only caption history shared by both live tabs."""
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

from live_captions import revisions


class SubtitleColors(QSyntaxHighlighter):
    def highlightBlock(self, text):
        if text.startswith("    "):
            self.setFormat(0, len(text), QColor("#086757"))
        elif text.startswith("["):
            self.setFormat(0, text.find("]") + 1, QColor("#516c80"))


class CaptionView(QPlainTextEdit):
    def __init__(self, bilingual=False):
        super().__init__(readOnly=True)
        self.setUndoRedoEnabled(False)
        self.setObjectName("original")
        self.follow = True
        self.updating = False
        self.bilingual = bilingual
        if bilingual:
            self.colors = SubtitleColors(self.document())
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def _scrolled(self, position):
        if not self.updating:
            self.follow = position == self.verticalScrollBar().maximum()

    def jump_to_latest(self):
        self.follow = True
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def showEvent(self, event):
        super().showEvent(event)
        if self.follow:
            self.jump_to_latest()

    def display(self, text):
        before = self.toPlainText()
        if text == before:
            return
        bar = self.verticalScrollBar()
        position = bar.value()
        self.updating = True
        try:
            # Keep unchanged blocks (and selections in them) in the document.
            old_lines, lines = before.split("\n"), text.split("\n")
            common = 0
            for old, new in zip(old_lines, lines):
                if old != new:
                    break
                common += 1
            cursor = QTextCursor(self.document())
            if common == len(old_lines):
                cursor.movePosition(QTextCursor.MoveOperation.End)
                cursor.insertText("\n" + "\n".join(lines[common:]))
            else:
                cursor.setPosition(self.document().findBlockByNumber(common).position())
                if common == len(lines):
                    cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter)
                cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
                cursor.insertText("\n".join(lines[common:]))
            if not self.bilingual:
                self.highlight_revisions(before, text)
            bar.setValue(bar.maximum() if self.follow else position)
        finally:
            self.updating = False

    def highlight_revisions(self, before, text):
        changes = []
        for start, end in revisions(before, text):
            selection = QTextEdit.ExtraSelection()
            selection.cursor = self.textCursor()
            # Qt cursor offsets count UTF-16 units, unlike Python string offsets.
            selection.cursor.setPosition(len(text[:start].encode("utf-16-le")) // 2)
            selection.cursor.setPosition(len(text[:end].encode("utf-16-le")) // 2,
                                         QTextCursor.MoveMode.KeepAnchor)
            selection.format.setBackground(QColor("#ffebaf"))
            changes.append(selection)
        self.setExtraSelections(changes)
