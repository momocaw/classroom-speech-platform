"""Offline integration check with a real recording, one ASR pass and isolated test data."""
import argparse
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
import json

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from classroom_gui import ClassroomWindow, STYLE
from auth import AuthService
from revision_service import RevisionService


def wait_for_job(window):
    started = monotonic()
    if window.job:
        loop = QEventLoop()
        window.job.finished.connect(loop.quit)
        if window.job.isRunning():
            loop.exec()
        QApplication.processEvents()
    print(f"{monotonic()-started:.2f}s", window.status.text(), window.subtitles.message.text(), flush=True)
    assert window.job is None


def verify_missing_asr(w, root):
    import whisper_asr
    from classroom_translation import integration

    audio = w.audio
    missing = partial(whisper_asr.WhisperASR, model_dir=root/"whisper-small")
    with patch.object(integration, "MODELS", root), patch.object(whisper_asr, "WhisperASR", missing), \
            patch("classroom_gui.LOGGER.exception"):
        w.transcribe.click()
        wait_for_job(w)
    assert w.audio == audio and w.transcribe.isEnabled() and w.final_transcript is None
    assert "models/whisper-small" in w.status.text() and str(root) not in w.status.text()


def verify_missing_translation(w, root):
    from classroom_translation import integration
    from correction_dialog import CorrectionDialog

    with patch.object(CorrectionDialog, "exec", lambda dialog: dialog.generate.click()):
        w.correction_button.click()
    dialog = w.findChildren(CorrectionDialog)[-1]
    print("纠错", dialog.status.text())
    dialog.close()  # Keep the original unless a user explicitly accepts suggestions.
    original = w.final_transcript
    panel = w.subtitles
    with patch.object(integration, "GGUF", root/"absent.gguf"), patch.object(integration, "OPUS", root/"empty"):
        for mode in ("opus-cpu", "hy-gpu"):
            panel.mode.setCurrentIndex(panel.mode.findData(mode))
            panel.start.click()
            wait_for_job(w)
            message = panel.message.text()
            assert "已保留原文" in message and "也可选择" not in message and str(root) not in message
            assert panel.start.isEnabled() and panel.mode.isEnabled() and w.final_transcript is original


def verify_study(w):
    from classroom_events.qt_dialog import EventReviewDialog
    from knowledge_card_dialog import KnowledgeCardDialog

    revision = w.revision_id
    with patch.object(KnowledgeCardDialog, "open", lambda dialog: None):
        w.knowledge_cards.click()
        wait_for_job(w)
    assert "已生成" in w.status.text()
    statuses = []

    def analyze(dialog):
        # Fixed test date. No reminders are confirmed or exported.
        dialog.recorded.setText("2026-12-03T09:00:00+08:00")
        dialog.analyze_button.click()
        if dialog.job:
            loop = QEventLoop()
            dialog.job.finished.connect(loop.quit)
            if dialog.job.isRunning():
                loop.exec()
            QApplication.processEvents()
        statuses.append(dialog.status.text())
        # The temporary account owns these handlers. Release the file before Windows cleanup.
        logger = dialog.workflow.service.logger
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()
        return 0

    with patch.object(EventReviewDialog, "exec", analyze):
        w.events.click()
    assert statuses and "本次识别" in statuses[0] and w.revision_id == revision, statuses
    print(statuses[0])


def run(args, root):
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    w = ClassroomWindow()
    w.auth = AuthService(root / "audit.sqlite3")
    w.revisions = RevisionService(w.auth)
    w.auth.register("test-user", "temporary-test")
    w.session_token = w.auth.login("test-user", "temporary-test")
    w.account_button.setText("账号 · 普通用户")
    w.ensurePolished()
    ticks = [monotonic()]
    heartbeat = QTimer()
    heartbeat.timeout.connect(lambda: ticks.append(monotonic()))
    heartbeat.start(100)
    audio = args.audio.resolve()
    w.set_audio(audio)
    w.language.setCurrentIndex(0)
    if args.workflow:
        verify_missing_asr(w, root)
    w.transcribe.click()
    wait_for_job(w)
    assert w.final_transcript and w.final_transcript["segments"], w.status.text()
    if args.workflow:
        verify_missing_translation(w, root)
    if args.output:
        args.output.mkdir(exist_ok=True, parents=True)
        w.tabs.setCurrentWidget(w.study_panel)
        w.layout().activate()
        w.grab()
        w.study_panel.table.resizeRowsToContents()
        app.processEvents()
        w.grab().save(str(args.output / "focus.png"))
        print("标注", w.study_panel.count.text(), flush=True)
    panel = w.subtitles
    panel.output.setMuted(True)
    segments = w.final_transcript["segments"]
    for mode in args.modes:
        panel.mode.setCurrentIndex(panel.mode.findData(mode))
        panel.start.click()
        wait_for_job(w)
        assert panel.table.rowCount() == len(segments), panel.message.text()
        result = []
        for i, s in enumerate(segments):
            row = panel.table.rows[i]
            assert row.start_ms == round(1000*s["start_s"])
            assert row.end_ms == round(1000*s["end_s"])
            assert row.english == s["text"].strip() and row.chinese
            result.append(vars(row))
        if args.output:
            args.output.mkdir(exist_ok=True, parents=True)
            (args.output / f"{mode}.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            w.layout().activate()
            w.grab()
            panel.table.resizeRowsToContents()
            app.processEvents()
            w.grab().save(str(args.output / f"{mode}.png"))
        print(mode, len(result), "rows", flush=True)
    if args.workflow and panel.flagged:
        panel.review_next.click()
        assert panel.table.currentRow() == min(panel.flagged)
        row = panel.table.rows[panel.table.currentRow()]
        panel.table._request_row(panel.table.currentRow())
    else:
        panel.table._request_row(len(segments)-1)
    heartbeat.stop()
    print("GUI heartbeat (100 ms):", len(ticks)-1, "ticks; max gap (ms)",
          round(max((b-a for a,b in zip(ticks, ticks[1:])), default=0)*1000))
    loop = QEventLoop()
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(max(23000, row.end_ms-row.start_ms+8000))
    tick = QTimer()
    tick.timeout.connect(lambda: loop.quit() if not panel.pause.isEnabled() else None)
    tick.start(50)
    loop.exec()
    tick.stop()
    print("playback stopped at", panel.player.position(), "expected", row.end_ms)
    assert not panel.pause.isEnabled() and abs(panel.player.position()-row.end_ms) < 350
    if args.workflow:
        verify_study(w)
    saved = panel.table.rows
    with patch("classroom_translation.integration.engine", side_effect=AssertionError("unexpected inference")):
        w.set_audio(audio)
        w.restore_subtitles()
        wait_for_job(w)
        assert panel.table.rows == saved and "本次翻译 0 条" in panel.message.text()
    w.close()
    print("PASS: transcription, bilingual rows, playback and local restore")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--modes", nargs="+", default=["opus-cpu"],
                        choices=["opus-cpu", "opus-gpu", "hy-gpu", "hy-cpu", "stem-cpu", "stem-gpu"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workflow", action="store_true", help="检查模型缺失恢复、纠错、字幕复核、知识卡与日程候选")
    with TemporaryDirectory() as directory:
        run(parser.parse_args(), Path(directory))
