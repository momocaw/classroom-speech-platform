import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

from auth import AuthService
from revision_service import RevisionService
from test_correction import transcript


@unittest.skipIf(QApplication is None, "PySide6 is needed for GUI tests")
class CorrectionGuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import classroom_gui

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        auth = AuthService(self.root / "classroom.sqlite3")
        auth.register("student", "test-password-1")
        self.gui = classroom_gui
        with patch.object(classroom_gui, "input_devices", return_value=[]):
            self.window = classroom_gui.ClassroomWindow()
        self.addCleanup(self.window.close)
        self.window.auth = auth
        self.window.revisions = RevisionService(auth)
        self.window.session_token = auth.login("student", "test-password-1")
        self.source = self.root / "lesson.wav"
        fake_whisper = SimpleNamespace(
            WhisperASR=lambda: SimpleNamespace(transcribe=lambda path, lang: transcript(path)),
        )
        fake_asr = patch.dict("sys.modules", whisper_asr=fake_whisper)
        fake_asr.start()
        self.addCleanup(fake_asr.stop)

    def wait_for_result(self):
        for _ in range(200):
            if self.window.job is None:
                break
            QTest.qWait(10)
        if self.window.job is not None:
            self.window.job.wait(1000)
            QTest.qWait(10)
            self.fail("Transcription worker failed to finish")
        self.assertTrue(self.window.correction_button.isEnabled(), self.window.status.text())

    def test_import_save_review_restore_and_sign_out(self):
        with patch.object(self.gui.QFileDialog, "getOpenFileName", return_value=(str(self.source), "")):
            self.window.open.click()
        self.window.transcribe.click()
        self.wait_for_result()
        errors = []

        def interact():
            dialog = QApplication.activeModalWidget()
            try:
                self.assertIsInstance(dialog, self.gui.CorrectionDialog)
                self.assertEqual(dialog.mode.count(), 1)
                dialog.generate.click()
                self.assertIn("递规", dialog.original.toPlainText())
                self.assertIn("递归", dialog.editor.toPlainText())
                self.assertTrue(dialog.editor.extraSelections())
                dialog.segment.setCurrentIndex(1)
                dialog.editor.setPlainText("Open NumPy and create the array.")
                dialog.save_button.click()
                self.assertIn("递归", self.window.transcript.toPlainText())
                self.assertEqual(self.window.final_transcript["segments"][1]["start_s"], 12)
                self.assertEqual(dialog.history.count(), 2)
                dialog.history.setCurrentIndex(1)
                self.assertTrue(dialog.editor.isReadOnly())
                dialog.restore_button.click()
                self.assertIn("递规", self.window.transcript.toPlainText())
                self.assertEqual(dialog.history.count(), 3)
                dialog.editor.setPlainText("Use NumPy to create the array.")
                dialog.save_button.click()
            except Exception as exc:
                errors.append(exc)
            finally:
                if dialog:
                    dialog.done(0)

        QTimer.singleShot(0, interact)
        self.window.correction_button.click()
        if errors:
            raise errors[0]
        self.assertIn("NumPy", self.window.transcript.toPlainText())
        with patch.object(self.gui, "account_dialog", return_value=None):
            self.window.account_button.click()
        self.assertIn("num pie", self.window.transcript.toPlainText())

    def test_stop_recording_delivers_a_correctable_final_transcript(self):
        recorder = SimpleNamespace(
            path=self.source, finish=lambda: self.source, sample_rate=16000, frames=320000, warning="",
        )
        with patch.object(self.gui, "AudioRecorder", return_value=recorder):
            self.window.record.click()
            self.window.stop.click()
        self.wait_for_result()
        self.assertEqual(self.window.original_transcript, transcript(self.source))
        transcript_id = self.window.load_revision()
        self.assertEqual(
            len(self.window.revisions.history(self.window.session_token, transcript_id)), 1,
        )

    def test_transcription_warning_is_visible_after_revision_load(self):
        result = transcript(self.source)
        result["audio_warnings"] = ["解码时跳过 1 个损坏音频包，首个位置约为 20.00 秒。"]
        self.window.show_result(result)
        self.assertIn("损坏音频包", self.window.status.text())
        self.assertIn("20.00 秒", self.window.status.text())
