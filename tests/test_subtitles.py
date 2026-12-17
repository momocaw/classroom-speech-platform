"""The main window tests use only synthetic text, no downloads or model files."""
from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from auth import AccessError, AuthService
from classroom_gui import ClassroomWindow
from correction_core import FAITHFUL
from revision_service import RevisionService
from classroom_translation.integration import (
    Line, SubtitleStore, audio_key, lines_from, model_input, review_reason, translate_rows,
)


def sample(audio):
    return {"audio": str(audio), "duration_s": 16.5, "device": "cpu", "text": "",
            "segments": [{"start_s": 0, "end_s": 15, "text": "In the database."},
                         {"start_s": 14, "end_s": 16.5, "text": "A transaction."}]}


class RowTests(unittest.TestCase):
    def test_overlap_missing_end_and_invalid_intervals(self):
        src = sample("lecture.wav")
        self.assertEqual([(r.start_ms, r.end_ms) for r in lines_from(src)],
                         [(0, 15000), (14000, 16500)])
        for s in src["segments"]:
            s["end_s"] = None
        self.assertEqual([r.end_ms for r in lines_from(src)], [14000, 16500])
        for invalid in (-1, 14, float("nan"), 20):
            src["segments"][1]["end_s"] = invalid
            with self.assertRaises(ValueError):
                lines_from(src)

    def test_math_and_review(self):
        self.assertEqual(model_input("A subset of X cross Y."), "A subset of X × Y.")
        self.assertEqual(model_input("Can I cross a road?"), "Can I cross a road?")
        self.assertIn("数学符号", review_reason(Line("1", 0, 2, "A set V cross V", "集合")))
        row = Line("1", 0, 1, "Do not submit only 3 pages.", "请交作业。")
        self.assertEqual(review_reason(row), "数字、否定、限定词")

    def test_repeated_rows_chinese_and_context(self):
        rows = lines_from(sample("a.wav")) + [Line("3", 15000, 16000, "A transaction."),
                                              Line("4", 16000, 16500, "课后复习。")]
        calls = []

        def translate(s):
            calls.append(s)
            return "交易" if "transaction" in s else "数据库"

        with patch("classroom_translation.integration.engine", return_value=nullcontext(translate)):
            result, raw, count = translate_rows(rows, "test", {}, lambda *_: None, lambda: False)
            self.assertEqual((len(calls), count, len(result)), (2, 2, 4))
            self.assertEqual([r.chinese for r in result], ["数据库", "事务", "交易", "课后复习。"])
            rows[0] = Line("1", 0, 15000, "你好")
            result, _, count = translate_rows(rows, "test", raw, lambda *_: None, lambda: False)
            self.assertEqual((count, result[1].chinese), (0, "交易"))

    def test_cancellation_discards_batch(self):
        with patch("classroom_translation.integration.engine", return_value=nullcontext(str)):
            with self.assertRaises(InterruptedError):
                translate_rows(lines_from(sample("a")), "test", {}, lambda *_: None, lambda: True)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.audio = root / "课堂.wav"
        self.audio.write_bytes(b"test")
        self.auth = AuthService(root / "test.sqlite")
        with patch("classroom_gui.input_devices", return_value=[]):
            self.w = ClassroomWindow()
        self.addCleanup(self.w.close)
        self.w.auth = self.auth
        self.w.revisions = RevisionService(self.auth)
        self.panel = self.w.subtitles
        self.calls = []
        context = patch("classroom_translation.integration.engine",
                        side_effect=lambda *_: nullcontext(self.translate))
        context.start()
        self.addCleanup(context.stop)
        self.w.set_audio(self.audio)

    def translate(self, text):
        self.calls.append(text)
        return "交易" if "transaction" in text else "示例"

    def finish(self):
        job = self.w.job
        self.assertIsNotNone(job)
        loop = QEventLoop()
        job.finished.connect(loop.quit)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(5000)
        if job.isRunning():
            loop.exec()
        self.app.processEvents()
        self.assertIsNone(self.w.job)

    def test_guest_and_stale_results(self):
        self.assertFalse(self.panel.start.isEnabled())
        self.w.show_result(sample(self.audio))
        self.w.sync_buttons()
        self.panel.start.click()
        self.assertFalse(self.w.open.isEnabled())
        self.w.revision_id = "newer"
        self.finish()
        self.assertEqual(self.panel.table.rowCount(), 0)
        self.panel.start.click()
        self.finish()
        self.assertIn("访客", self.panel.message.text())
        self.assertFalse(self.auth.path.exists())
        self.w.set_audio(self.audio)
        self.assertFalse(self.panel.raw)
        self.assertEqual(self.panel.table.rowCount(), 0)

    def test_revise_restore_isolation_and_logout(self):
        for user in ("student-a", "student-b"):
            self.auth.register(user, "test-password")
        token = self.w.session_token = self.auth.login("student-a", "test-password")
        self.w.show_result(sample(self.audio))
        self.w.sync_buttons()
        self.panel.start.click()
        self.finish()
        self.assertEqual(self.panel.table.item(1, 2).text(), "事务")
        self.calls.clear()

        def edit():
            dialog = QApplication.activeModalWidget()
            dialog.editor.setPlainText("In the market.")
            dialog.save_button.click()
            dialog.done(0)

        QTimer.singleShot(0, edit)
        self.w.correction_button.click()
        self.finish()
        self.assertEqual(self.calls, ["In the market."])
        self.assertEqual(self.panel.table.item(1, 2).text(), "交易")
        self.assertEqual(self.panel.table._rows[1].start_ms, 14000)
        self.calls.clear()
        self.w.set_audio(self.audio)
        self.w.restore_subtitles()
        self.finish()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.panel.table.item(0, 1).text(), "In the market.")
        store = SubtitleStore(self.auth)
        other = self.auth.login("student-b", "test-password")
        self.assertIsNone(store.load(other, audio_key(self.audio)))
        with patch("classroom_gui.account_dialog", return_value=None):
            self.w.show_account()
        self.assertIsNone(self.w.final_transcript)
        self.assertFalse(self.panel.raw)
        self.auth.logout(token)
        with self.assertRaises(AccessError):
            store.load(token, audio_key(self.audio))

    def test_cancel_error_and_retry(self):
        self.w.show_result(sample(self.audio))
        self.w.sync_buttons()
        self.panel.start.click()
        self.panel.stop.click()
        self.finish()
        self.assertIn("取消", self.panel.message.text())
        self.assertEqual(self.panel.table.rowCount(), 0)
        with patch("classroom_translation.integration.engine", side_effect=FileNotFoundError("缺少权重")):
            self.panel.start.click()
            self.finish()
            self.assertIn("缺少权重", self.panel.message.text())
        self.panel.start.click()
        self.finish()
        self.assertEqual(self.panel.table.rowCount(), 2)
        self.panel.mode.setCurrentIndex((self.panel.mode.currentIndex()+1) % 4)
        self.assertEqual(self.panel.table.rowCount(), 0)
