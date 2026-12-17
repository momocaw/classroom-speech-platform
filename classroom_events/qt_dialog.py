"""可选PySide6确认窗口。核心包和CLI不依赖Qt。"""
import argparse
import copy
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from .config import Settings
from .integration import EventWorkflow

KIND_LABELS = {"assignment": "作业", "exam": "考试/测验", "activity": "课程活动"}
ACTION_LABELS = {"create": "新建", "update": "改期", "cancel": "取消"}


class EventExtractionJob(QThread):
    result_ready = Signal(list)
    failed = Signal(str)

    def __init__(self, workflow, transcript, context, parent=None):
        super().__init__(parent)
        self.workflow, self.transcript, self.context = workflow, transcript, context

    def run(self):
        try:
            self.result_ready.emit(self.workflow.ingest_transcript(self.transcript, **self.context))
        except Exception as exc:
            self.workflow.service.logger.exception("event extraction failed")
            self.failed.emit(str(exc))


class EventReviewDialog(QDialog):
    def __init__(self, transcript: dict, parent=None, *, audio_path=None,
                 course_id="", recorded_at=None, recording_id=None,
                 revision_id=None, database=None, data_dir="runtime/events"):
        super().__init__(parent)
        self.setWindowTitle("课堂事务与日程确认")
        self.resize(1040, 760)
        self.setMinimumSize(860, 660)
        self.transcript = copy.deepcopy(transcript)
        self.audio_path = audio_path
        self.recording_id, self.revision_id = recording_id, revision_id
        self.workflow = EventWorkflow(Settings(data_dir=str(data_dir)), database)
        self.job = None
        self.active_course = None

        self.course = QLineEdit(course_id)
        self.course.setPlaceholderText("必填：与团队课程表一致的ID，例如COURSE_001")
        self.recorded = QLineEdit(recorded_at.isoformat() if recorded_at else "")
        self.recorded.setPlaceholderText("必填：真实课堂开始时间，例如2026-12-07T09:00:00+08:00")
        metadata = QFormLayout()
        metadata.addRow("课程ID", self.course)
        metadata.addRow("课堂开始时间", self.recorded)
        self.analyze_button = QPushButton("提取待确认事务", clicked=self.start_analysis)
        self.load_button = QPushButton("读取该课程已存记录", clicked=self.load_course)
        top_buttons = QHBoxLayout()
        top_buttons.addWidget(self.analyze_button)
        top_buttons.addWidget(self.load_button)
        self.status = QLabel("填写真实课程和课堂时间。提取只保存候选，不会自动创建日程。")
        self.status.setWordWrap(True)

        self.pending = QListWidget()
        self.pending.currentRowChanged.connect(self.select_proposal)
        self.events = QListWidget()
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("待确认候选"))
        left_layout.addWidget(self.pending, 2)
        left_layout.addWidget(QLabel("已确认 / 已取消日程（含ID）"))
        left_layout.addWidget(self.events, 1)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.title = QLineEdit()
        self.day = QLineEdit()
        self.day.setPlaceholderText("YYYY-MM-DD；日期不明时须人工填写")
        self.at = QLineEdit()
        self.at.setPlaceholderText("可选：2026-12-16T20:00:00+08:00")
        self.all_day = QCheckBox("按全天保存（不指定具体时刻）")
        self.all_day.toggled.connect(lambda checked: self.at.setEnabled(not checked))
        self.role = QComboBox()
        self.role.addItem("活动开始", "start")
        self.role.addItem("提交截止", "deadline")
        self.target = QComboBox()
        self.acknowledge = QCheckBox("已核对原文、日期及下列问题；确认本次操作")
        self.confirm_button = QPushButton("确认保存", clicked=self.confirm_selected)
        self.dismiss_button = QPushButton("忽略该候选", clicked=self.dismiss_selected)
        fields = QFormLayout()
        fields.addRow("标题", self.title)
        fields.addRow("日期", self.day)
        fields.addRow("具体时刻", self.at)
        fields.addRow("", self.all_day)
        fields.addRow("时间用途", self.role)
        fields.addRow("改期/取消目标", self.target)
        review_buttons = QHBoxLayout()
        review_buttons.addWidget(self.confirm_button)
        review_buttons.addWidget(self.dismiss_button)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel("原文、来源和待核对问题"))
        right_layout.addWidget(self.detail, 1)
        right_layout.addLayout(fields)
        right_layout.addWidget(self.acknowledge)
        right_layout.addLayout(review_buttons)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([340, 650])
        self.export_button = QPushButton("导出该课程日历 .ics", clicked=self.export_calendar)
        self.close_button = QPushButton("关闭", clicked=self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.export_button)
        bottom.addStretch()
        bottom.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addLayout(metadata)
        layout.addLayout(top_buttons)
        layout.addWidget(self.status)
        layout.addWidget(splitter, 1)
        layout.addLayout(bottom)
        self.proposals = []
        self.set_busy(False)

    def fail(self, error):
        self.status.setText(str(error))
        QMessageBox.warning(self, "操作未完成", str(error))

    def set_busy(self, busy):
        for widget in (self.course, self.recorded, self.analyze_button, self.load_button,
                       self.pending, self.confirm_button, self.dismiss_button,
                       self.export_button, self.close_button):
            widget.setEnabled(not busy)

    def load_course(self):
        course = self.course.text().strip()
        if not course:
            self.fail("请先填写课程ID")
            return
        self.active_course = course
        self.refresh()

    def start_analysis(self):
        try:
            course = self.course.text().strip()
            recorded_at = datetime.fromisoformat(self.recorded.text().strip())
            if not course or recorded_at.utcoffset() is None:
                raise ValueError("课程ID必填，课堂开始时间必须带时区")
        except ValueError as exc:
            self.fail(f"课堂信息有误：{exc}")
            return
        self.active_course = course
        context = dict(course_id=course, recorded_at=recorded_at, recording_id=self.recording_id,
                       revision_id=self.revision_id, audio_path=self.audio_path)
        self.job = EventExtractionJob(self.workflow, self.transcript, context, self)
        self.job.result_ready.connect(self.analysis_ready)
        self.job.failed.connect(self.fail)
        self.job.finished.connect(self.analysis_finished)
        self.set_busy(True)
        self.status.setText("正在读取最终转写并提取候选…")
        self.job.start()

    def analysis_ready(self, proposals):
        self.refresh()
        self.status.setText(f"本次识别 {len(proposals)} 条候选。请逐条核对；重新分析相同输入不会重复创建日程。")

    def analysis_finished(self):
        job, self.job = self.job, None
        if job:
            job.deleteLater()
        self.set_busy(False)

    def refresh(self):
        self.proposals = [
            p for p in self.workflow.repository.list_proposals(self.active_course)
            if not any(s.recording_id == self.recording_id and self.revision_id
                       and s.transcript_revision_id != self.revision_id for s in p.sources)
        ]
        self.pending.clear()
        for proposal in self.proposals:
            self.pending.addItem(f"[{ACTION_LABELS[proposal.action]}·{KIND_LABELS[proposal.kind]}] {proposal.title}")
        self.events.clear()
        for event in self.workflow.repository.list_for_course(self.active_course):
            status = "已取消" if event.status == "cancelled" else "已确认"
            self.events.addItem(f"{event.title}\n{event.event_date} · {status} · v{event.revision}\n{event.event_id}")
        if self.proposals:
            self.pending.setCurrentRow(0)
        else:
            self.detail.clear()
            self.title.clear()
            self.day.clear()
            self.at.clear()
            self.target.clear()

    def select_proposal(self, index):
        if not 0 <= index < len(self.proposals):
            return
        proposal = self.proposals[index]
        sources = [f"录音: {s.audio_path}\n范围: {s.start_s:.2f}–{s.end_s:.2f}秒\n来源ID: {s.segment_id}" for s in proposal.sources]
        self.detail.setPlainText(proposal.source_text + "\n\n" + "\n".join(sources) + "\n\n待核对：\n" + "\n".join(proposal.issues))
        self.title.setText(proposal.title)
        self.day.setText(proposal.event_date.isoformat() if proposal.event_date else "")
        self.at.setText(proposal.starts_at.isoformat() if proposal.starts_at else "")
        self.all_day.setChecked(proposal.starts_at is None)
        self.at.setEnabled(not self.all_day.isChecked())
        self.role.setCurrentIndex(self.role.findData(proposal.time_role))
        self.target.clear()
        self.target.addItem("请选择原日程", None)
        if proposal.action != "create":
            for event in self.workflow.repository.list_for_course(proposal.course_id):
                if event.kind == proposal.kind and event.status == "confirmed":
                    self.target.addItem(f"{event.title} · {event.event_date} · {event.event_id}", event.event_id)
        self.target.setEnabled(proposal.action != "create")
        self.acknowledge.setChecked(False)

    def selected(self):
        index = self.pending.currentRow()
        if not 0 <= index < len(self.proposals):
            raise ValueError("请先选择待确认候选")
        return self.proposals[index]

    def confirm_selected(self):
        try:
            proposal = self.selected()
            if proposal.course_id != self.course.text().strip():
                raise ValueError("课程已更改，请重新读取或分析")
            if not self.acknowledge.isChecked():
                raise ValueError("请先核对并勾选确认")
            values = dict(title=self.title.text().strip(), target_event_id=self.target.currentData(),
                          acknowledge_issues=True, time_role=self.role.currentData())
            if proposal.action != "cancel":
                values.update(event_date=date.fromisoformat(self.day.text().strip()) if self.day.text().strip() else None,
                              starts_at=datetime.fromisoformat(self.at.text().strip()) if self.at.text().strip() and not self.all_day.isChecked() else None,
                              all_day=self.all_day.isChecked())
            event = self.workflow.confirm(proposal.proposal_id, **values)
            self.refresh()
            self.status.setText(f"已保存：{event.title} · 版本 {event.revision}")
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.fail(exc)

    def dismiss_selected(self):
        try:
            self.workflow.dismiss(self.selected().proposal_id)
            self.refresh()
            self.status.setText("已忽略候选，未创建日程。")
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.fail(exc)

    def export_calendar(self):
        if not self.active_course or self.active_course != self.course.text().strip():
            self.fail("请先读取或分析一个课程")
            return
        filename, _ = QFileDialog.getSaveFileName(self, "导出日历", "classroom.ics", "日历文件 (*.ics)")
        if filename:
            try:
                self.workflow.export(self.active_course, filename)
                self.status.setText(f"日历已导出：{filename}")
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.fail(exc)

    def reject(self):
        if self.job is not None:
            self.status.setText("正在处理，请等待当前任务结束后关闭。")
            return
        super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


def show_events_dialog(transcript: dict, parent=None, **kwargs):
    """从队友窗口按钮回调调用；使用现有QApplication，不另建应用。"""
    dialog = EventReviewDialog(transcript, parent, **kwargs)
    return dialog.exec()


def main():
    parser = argparse.ArgumentParser(description="独立打开事务确认窗口")
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--recording-id")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    transcript = json.loads(args.transcript.read_text(encoding="utf-8-sig"))
    audio = args.audio or Path(transcript["audio"])
    if not args.audio and not audio.is_absolute():
        audio = args.transcript.resolve().parent / audio
    app = QApplication.instance() or QApplication([])
    show_events_dialog(transcript, audio_path=audio, recording_id=args.recording_id, database=args.database)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
