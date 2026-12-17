"""Offline integration check with a real recording, one ASR pass and isolated test data."""
import argparse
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
    w.transcribe.click()
    wait_for_job(w)
    assert w.final_transcript and w.final_transcript["segments"], w.status.text()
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
    with patch("classroom_translation.integration.engine", side_effect=AssertionError("unexpected inference")):
        w.set_audio(audio)
        w.restore_subtitles()
        wait_for_job(w)
        assert panel.table.rowCount() == len(segments)
    w.close()
    print("PASS: transcription, bilingual rows, playback and local restore")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--modes", nargs="+", default=["opus-cpu"],
                        choices=["opus-cpu", "opus-gpu", "hy-gpu", "hy-cpu"])
    parser.add_argument("--output", type=Path)
    with TemporaryDirectory() as directory:
        run(parser.parse_args(), Path(directory))
