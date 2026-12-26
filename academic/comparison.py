"""Display paired local measurements and let the user audit each NPTEL clip."""
import json
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QDialog, QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QTableWidget, QTableWidgetItem, QHeaderView,
                               QAbstractItemView, QPlainTextEdit)

from . import DATA, ROOT
from .profiles import PROFILES

SPEECH = ROOT / "data" / "indian_english"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def results():
    paths = {"base": "accent-v2/test-base.json", "india": "accent-v2/test-adapted.json",
             "stem": "india-stem/test-adapted.json"}
    scores = {}
    if not (SPEECH / paths["base"]).exists():
        return scores
    for key, path in paths.items():
        if not (SPEECH / path).exists():
            continue
        report = read(SPEECH / path)
        lines = {r["id"]: r for r in report["items"]}
        if len(lines) != report["clips"]:
            raise ValueError("实验记录条数不一致。")
        if scores:
            ref = scores["base"]["lines"]
            if lines.keys() != ref.keys() or any(r["reference"] != ref[k]["reference"] for k,r in lines.items()):
                raise ValueError("测试集不一致，不能进行配对比较。")
        extra = DATA / f"{key}.json"
        scores[key] = dict(report=report, lines=lines,
                           extra=read(extra)["summary"] if extra.exists() else {})
    return scores


class ComparisonDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("本机模型对照")
        self.resize(990, 710)
        self.scores = results()
        if "base" not in self.scores or len(self.scores) < 2:
            raise ValueError("请先完成通用模型与印度英语的配对测试。")
        self.paths = {r["id"]:Path(r["audio"]) for r in read(SPEECH / "nptel_pure_manifest.json")}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.addWidget(QLabel("不同课堂的识别表现", objectName="title"))
        layout.addWidget(QLabel("前三组语音的词错误率越低越好。最后一列统计合成语音中的指定术语，命中越多越好。"))
        table = QTableWidget(len(self.scores), 5)
        table.setHorizontalHeaderLabels(["语音模型", "印度英语", "MIT 线性代数", "MIT 微观经济学", "合成语音术语"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().hide()
        table.setStyleSheet("QHeaderView::section{background:#174d68;color:white;border:0;padding:8px;}"
                            "QTableWidget{background:white;border:0;} QTableWidget::item{padding:8px;}")
        for i, (key, info) in enumerate(self.scores.items()):
            extra = info["extra"]
            columns = [PROFILES[key][0], f"{info['report']['wer']:.2%}"]
            for course in ("math", "econ"):
                columns.append(f"{extra[course]['wer']:.2%}" if course in extra else "待评测")
            syn = extra.get("synthetic")
            columns.append(f"{syn['hits']} / {syn['clips']}" if syn else "待评测")
            for j, value in enumerate(columns):
                table.setItem(i, j, QTableWidgetItem(value))
            table.setRowHeight(i, 41)
        table.setFixedHeight(44+41*len(self.scores))
        layout.addWidget(table)
        layout.addWidget(QLabel("NPTEL 按来源视频划分，测试集曾用于历史实验。MIT 每门课取 12 段。合成测试使用已学术语和新句子。"))
        bar = QHBoxLayout()
        self.model, self.filter, self.index = QComboBox(), QComboBox(), QComboBox()
        for key in self.scores:
            if key != "base":
                self.model.addItem(PROFILES[key][0], key)
        self.filter.addItems(["全部片段","错误减少","错误增加","错误数相同"])
        self.play_button = QPushButton("回听样本", objectName="record", clicked=self.play)
        self.open_button = QPushButton("在工作台打开", clicked=self.accept)
        for widget in (self.model, self.filter, self.index, self.play_button, self.open_button):
            bar.addWidget(widget, int(widget is self.index))
        self.stats = QLabel()
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setStyleSheet("font-size:16px")
        layout.addSpacing(12)
        layout.addWidget(self.stats)
        layout.addLayout(bar)
        layout.addWidget(self.details)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.model.currentIndexChanged.connect(self.refresh)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.index.currentIndexChanged.connect(self.describe)
        self.finished.connect(lambda _: self.player.stop())
        self.refresh()

    def refresh(self):
        old = self.scores["base"]["lines"]
        new = self.scores[self.model.currentData()]["lines"]
        self.index.clear()
        counts = [len(old), 0, 0, 0]
        for i, (key, row) in enumerate(old.items(), 1):
            before, after = row["errors"], new[key]["errors"]
            group = 1 if before > after else 2 if before < after else 3
            counts[group] += 1
            if self.filter.currentIndex() in (0, group):
                self.index.addItem(f"样本 {i:02}    通用 {before} 处错误    专项 {after} 处错误", key)
        self.stats.setText(f"印度英语逐条对照    共 {counts[0]} 段，改善 {counts[1]} 段，退步 {counts[2]} 段，持平 {counts[3]} 段")
        self.describe()

    def describe(self):
        self.player.stop()
        key = self.index.currentData()
        self.details.clear()
        self.play_button.setEnabled(bool(key and self.paths.get(key) and self.paths[key].is_file()))
        self.open_button.setEnabled(self.play_button.isEnabled())
        if key:
            old = self.scores["base"]["lines"][key]
            new = self.scores[self.model.currentData()]["lines"][key]
            self.details.setPlainText(f"人工参考\n{old['reference'].lower()}\n\n通用模型\n{old['hypothesis']}"
                                      f"\n\n专项模型\n{new['hypothesis']}")

    def play(self):
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(self.paths[self.index.currentData()])))
        self.player.play()
