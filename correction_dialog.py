"""Qt account and transcript revision controls."""

import difflib
import sqlite3
from datetime import datetime
from typing import Callable

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from auth import ADMIN, MEMBER, ROLE_NAMES, VIP, Account, AuthService
from correction_core import CLEAN, FAITHFUL
from revision_service import Revision, RevisionService


UI_ERRORS = (ValueError, OSError, sqlite3.Error)
MODE_NAMES = {FAITHFUL: "课堂忠实", CLEAN: "个人清洁"}
ACTION_NAMES = {"original": "原始转写", "edit": "已保存", "restore": "已恢复"}


def account_dialog(parent: QWidget, auth: AuthService, token: str | None) -> str | None:
    dialog = QDialog(parent, windowTitle="账号")
    layout = QFormLayout(dialog)
    result = token

    def submit(operation):
        try:
            operation()
        except UI_ERRORS as exc:
            QMessageBox.warning(dialog, "操作失败", str(exc))
            return
        dialog.accept()

    def field(label: str, *, password: bool = False) -> QLineEdit:
        widget = QLineEdit()
        widget.setMaxLength(128 if password else 32)
        if password:
            widget.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow(label, widget)
        return widget

    if token is None:
        username = field("用户名")
        password = field("密码")

        def sign_in():
            nonlocal result
            result = auth.login(username.text(), password.text())

        def register():
            auth.register(username.text(), password.text())
            sign_in()

        layout.addRow(
            QPushButton("登录", clicked=lambda: submit(sign_in)),
            QPushButton("注册并登录", clicked=lambda: submit(register)),
        )
    else:
        account = auth.account(token)
        layout.addRow(QLabel(f"{account.username} · {ROLE_NAMES[account.role]}"))
        old_password = field("当前密码", password=True)
        new_password = field("新密码", password=True)
        layout.addRow(QPushButton(
            "修改密码",
            clicked=lambda: submit(lambda: auth.change_password(token, old_password.text(), new_password.text())),
        ))
        if account.role == ADMIN:
            target = field("要调整权限的用户名")
            role = QComboBox()
            for key in (MEMBER, VIP):
                role.addItem(ROLE_NAMES[key], key)
            layout.addRow("角色", role)
            layout.addRow(QPushButton(
                "更新角色", clicked=lambda: submit(lambda: auth.set_role(token, target.text(), role.currentData())),
            ))

        def sign_out():
            nonlocal result
            auth.logout(token)
            result = None

        layout.addRow(QPushButton("退出登录", clicked=lambda: submit(sign_out)))
    dialog.exec()
    return result


class CorrectionDialog(QDialog):
    def __init__(
        self, parent: QWidget, service: RevisionService, token: str,
        account: Account, transcript_id: str, segments: list[dict],
        format_time: Callable[[float], str], apply_revision: Callable[[Revision], None],
    ):
        super().__init__(parent, windowTitle="受约束纠错")
        self.resize(870, 530)
        self.service = service
        self.token = token
        self.transcript_id = transcript_id
        self.segments = segments
        self.apply_revision = apply_revision
        self.revisions = self.service.history(token, transcript_id)
        self.draft = list(self.revisions[0].texts)
        self.index = 0

        self.history = QComboBox()
        self.history.setAccessibleName("修订历史")
        self.segment = QComboBox()
        self.segment.setAccessibleName("转写段落")
        for index, segment in enumerate(segments, start=1):
            start, end = segment["start_s"], segment["end_s"]
            start_label = format_time(start) if start is not None else "—"
            end_label = format_time(end) if end is not None else "—"
            self.segment.addItem(f"第 {index} 段   {start_label} → {end_label}")
        self.mode = QComboBox()
        self.mode.setAccessibleName("纠错模式")
        self.mode.addItem(MODE_NAMES[FAITHFUL], FAITHFUL)
        if account.role in (VIP, ADMIN):
            self.mode.addItem(MODE_NAMES[CLEAN], CLEAN)
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.revisions[0].mode)))
        self.generate = QPushButton("生成建议", clicked=self.suggest)
        self.original = QPlainTextEdit(readOnly=True)
        self.original.setAccessibleName("转写原文")
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("修订文本")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.save_button = QPushButton("保存修订", clicked=self.save_revision)
        self.restore_button = QPushButton("恢复此版本", clicked=self.restore_revision)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.addButton(self.save_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.restore_button, QDialogButtonBox.ButtonRole.ActionRole)

        navigation = QFormLayout()
        navigation.addRow("版本", self.history)
        navigation.addRow("时间段", self.segment)
        navigation.addRow("模式", self.mode)
        navigation.addRow(self.generate)
        columns = QHBoxLayout()
        for label, widget in (("识别原文", self.original), ("修订文本", self.editor)):
            column = QVBoxLayout()
            column.addWidget(QLabel(label))
            column.addWidget(widget)
            columns.addLayout(column, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(navigation)
        layout.addLayout(columns, 1)
        layout.addWidget(self.status)
        layout.addWidget(buttons)
        self.refresh_history()
        self.history.currentIndexChanged.connect(self.show_version)
        self.segment.currentIndexChanged.connect(self.show_segment)
        self.editor.textChanged.connect(self.mark_edits)
        self.show_version()

    def refresh_history(self):
        self.history.blockSignals(True)
        self.history.clear()
        for index, revision in enumerate(self.revisions):
            mode = f" · {MODE_NAMES[revision.mode]}" if revision.mode else ""
            when = datetime.fromisoformat(revision.created_at).astimezone().strftime("%Y-%m-%d %H:%M:%S")
            prefix = "当前 · " if index == 0 else ""
            self.history.addItem(f"{prefix}{when} · {ACTION_NAMES[revision.action]}{mode}")
        self.history.blockSignals(False)

    def show_version(self):
        is_current = self.history.currentIndex() == 0
        self.editor.setReadOnly(not is_current)
        self.mode.setEnabled(is_current)
        self.generate.setEnabled(is_current)
        self.restore_button.setEnabled(not is_current)
        self.show_segment(self.segment.currentIndex())

    def show_segment(self, index: int):
        self.index = index
        self.original.setPlainText(self.segments[index]["text"])
        selected = self.history.currentIndex()
        self.editor.setPlainText(self.draft[index] if selected == 0 else self.revisions[selected].texts[index])
        self.mark_edits()

    def mark_edits(self):
        before, after = self.original.toPlainText(), self.editor.toPlainText()
        if self.history.currentIndex() == 0:
            self.draft[self.index] = after
        left, right = [], []
        if before != after:
            changes = difflib.SequenceMatcher(None, before, after).get_opcodes()
            for tag, start, end, revised_start, revised_end in changes:
                if tag != "equal":
                    left.append((start, end))
                    right.append((revised_start, revised_end))
        self.highlight(self.original, before, left, "#ffebd1")
        self.highlight(self.editor, after, right, "#d9f2e3")
        changed = sum(a != b for a, b in zip(self.revisions[0].texts, self.draft))
        self.mode.setEnabled(self.history.currentIndex() == 0 and changed == 0)
        self.save_button.setEnabled(self.history.currentIndex() == 0 and changed > 0)
        if self.history.currentIndex() == 0:
            self.status.setText(f"{changed} 段尚未保存。请对照原文核对后保存。")
        else:
            self.status.setText("正在预览历史版本。恢复后会新增一条修订记录。")

    @staticmethod
    def highlight(widget: QPlainTextEdit, text: str, spans: list, color: str):
        selections = []
        for start, end in spans:
            if start == end:
                continue
            cursor = QTextCursor(widget.document())
            cursor.setPosition(len(text[:start].encode("utf-16-le")) // 2)
            cursor.setPosition(len(text[:end].encode("utf-16-le")) // 2, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = QTextCharFormat()
            selection.format.setBackground(QColor(color))
            selections.append(selection)
        widget.setExtraSelections(selections)

    def confirm_discard(self) -> bool:
        return tuple(self.draft) == self.revisions[0].texts or QMessageBox.question(
            self, "未保存的编辑", "放弃当前草稿？",
        ) == QMessageBox.StandardButton.Yes

    def suggest(self):
        if not self.confirm_discard():
            return
        mode = self.mode.currentData()
        try:
            suggested = self.service.suggest(self.token, self.transcript_id, mode)
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法生成建议", str(exc))
            return
        self.draft = suggested
        self.show_segment(self.index)
        changed = sum(segment["text"] != text for segment, text in zip(self.segments, self.draft))
        self.status.setText(f"自动建议涉及 {changed} 段。")

    def save_revision(self):
        try:
            revision = self.service.save(
                self.token, self.transcript_id, self.revisions[0].id, self.draft, self.mode.currentData(),
            )
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法保存修订", str(exc))
            return
        self.accept_revision(revision)

    def restore_revision(self):
        if not self.confirm_discard():
            return
        try:
            revision = self.service.restore(
                self.token, self.transcript_id, self.revisions[0].id,
                self.revisions[self.history.currentIndex()].id,
            )
        except UI_ERRORS as exc:
            QMessageBox.warning(self, "无法恢复修订", str(exc))
            return
        self.accept_revision(revision)

    def accept_revision(self, revision: Revision):
        if self.revisions[0].id != revision.id:
            self.revisions.insert(0, revision)
        self.draft = list(revision.texts)
        self.mode.setCurrentIndex(max(0, self.mode.findData(revision.mode)))
        self.apply_revision(revision)
        self.refresh_history()
        self.show_version()
        self.status.setText("修订已保存，并已应用到主窗口。")

    def reject(self):
        if self.confirm_discard():
            super().reject()
