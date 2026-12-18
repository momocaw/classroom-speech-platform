"""Offline regression tests across ASR snapshots, revisions, cards and calendars."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from auth import AccessError, AuthService
from classroom_gui import ClassroomWindow
from classroom_events.config import Settings
from classroom_events.cli import main as events_cli
from classroom_events.train_event import validate_dataset
from study.salience_core import identify_salience
from classroom_events.integration import EventWorkflow
from classroom_events.qt_dialog import EventReviewDialog
from classroom_events.sqlite_repository import SQLiteEventRepository
from classroom_translation.integration import Line, review_reason, translate_rows
from knowledge_cards import generate_knowledge_cards, train_salience_model
from revision_service import RevisionService
from study.workspace import StudyWorkspace
from study.backup import restore_database
from study.storage import SQLiteKnowledgeCardRepository


def lesson(text):
    return dict(audio="lesson.wav", duration_s=15, device="cpu", text=text,
                segments=[dict(start_s=0, end_s=15, text=text)])


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.auth = AuthService(self.folder/"classroom.sqlite3")
        self.auth.register("alice", "local-test")
        self.token = self.auth.login("alice", "local-test")
        self.space = StudyWorkspace(self.auth, self.token)
        self.ctx = dict(course_id="CS", recording_id="a", revision_id="r1",
                        recorded_at=datetime.fromisoformat("2026-12-14T09:00:00+08:00"))
        self.wf = EventWorkflow(Settings(str(self.space.folder)), self.space.database)
        for handler in self.wf.service.logger.handlers:
            self.addCleanup(handler.close)

    def test_cards_and_schedule_share_revision_and_restore(self):
        src = lesson("The key idea is hashing. Submit the report this Friday by 5 pm.")
        cards = generate_knowledge_cards(src, "a", "r1")
        self.assertEqual(len(cards), 1)
        self.assertNotIn("Submit", cards[0].content)
        proposals = self.wf.ingest_transcript(src, **self.ctx)
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0].sources[0].transcript_revision_id,
                         cards[0].evidence[0].transcript_revision_id)
        self.assertFalse(self.wf.repository.list_for_course("CS"))
        with self.assertRaises(ValueError):
            self.wf.confirm(proposals[0].proposal_id)
        item = self.wf.confirm(proposals[0].proposal_id, acknowledge_issues=True)
        self.assertEqual(item.starts_at.isoformat(), "2026-12-18T17:00:00+08:00")
        self.wf.confirm(proposals[0].proposal_id, acknowledge_issues=True)
        self.assertEqual(len(self.wf.repository.list_for_course("CS")), 1)
        self.space.sync_cards("CS", "a", "r1", cards, {})
        copy = self.wf.repository.backup(self.folder/"copy.db")
        target = self.folder/"recovered.db"
        restore_database(copy, target)
        self.assertEqual(len(SQLiteKnowledgeCardRepository(target).list_for_course("CS")), 1)
        self.assertEqual(SQLiteEventRepository(target).list_for_course("CS")[0].event_id, item.event_id)
        for i, change in enumerate(["The report is moved to next Monday at 6 pm.",
                                    "The report is cancelled."], start=2):
            self.ctx["revision_id"] = f"r{i}"
            candidate = self.wf.ingest_transcript(lesson(change), **self.ctx)[0]
            with self.assertRaises(ValueError):
                self.wf.confirm(candidate.proposal_id, acknowledge_issues=True)
            item = self.wf.confirm(candidate.proposal_id, acknowledge_issues=True,
                                   target_event_id=item.event_id)
        self.assertEqual(len(self.wf.repository.history(item.event_id)), 3)
        self.assertEqual(item.status, "cancelled")
        self.assertEqual(item.starts_at.isoformat(), "2026-12-21T18:00:00+08:00")
        out = self.folder / "course.ics"
        self.wf.export("CS", out)
        self.assertIn(b"STATUS:CANCELLED\r\n", out.read_bytes())

    def test_pending_revision_replaced_even_when_no_new_event(self):
        original = lesson("Submit the report this Friday by 5 pm.")
        first = self.wf.ingest_transcript(original, **self.ctx)[0]
        self.wf.ingest_transcript(original, **self.ctx)
        self.assertEqual(len(self.wf.repository.list_proposals("CS")), 1)
        self.ctx["revision_id"] = "r2"
        self.wf.ingest_transcript(lesson("No homework this week."), **self.ctx)
        self.assertFalse(self.wf.repository.list_proposals("CS"))
        with self.assertRaises(ValueError):
            self.wf.confirm(first.proposal_id, acknowledge_issues=True)

    def test_card_history_and_account_separation(self):
        for rev, word in [("v1", "arrays"), ("v1", "arrays"), ("v2", "lists")]:
            cards = generate_knowledge_cards(lesson(f"The key idea is {word}."), "rec", rev)
            self.space.sync_cards("CS", "rec", rev, cards, {"1": "示例译文"})
        stored = self.space.repo.list_for_course("CS")
        self.assertEqual(len(stored), 1)
        key = stored[0]["card_id"]
        self.assertEqual(self.space.repo.get_version(key, 1)["revision"], "v1")
        self.assertEqual(self.space.repo.get_version(key, 2)["revision"], "v2")
        self.assertIsNone(self.space.repo.get_version(key, 3))
        self.assertIn("示例译文", self.space.cards("CS")[0].content)
        self.assertIn("请重新生成", self.space.cards("CS", "rec", "v3")[0].reason)
        self.space.sync_cards("another", "rec", "v2", cards, {})
        self.space.sync_cards("CS", "rec", "v3", [], {})
        self.assertFalse(self.space.cards("CS"))
        self.assertTrue(self.space.cards("another"))
        self.auth.register("bob", "test-password")
        other = StudyWorkspace(self.auth, self.auth.login("bob", "test-password"))
        self.assertNotEqual(other.database, self.space.database)
        self.assertFalse(other.cards("another"))
        self.auth.logout(self.token)
        with self.assertRaises(AccessError):
            self.space.cards("another")

    def test_comparison_is_flagged_without_rewriting(self):
        row = Line("1", 0, 1000, "Water is more abundant than diamonds.", "水比钻石稀少。")
        self.assertEqual(review_reason(row), "比较方向")
        self.assertEqual(row.chinese, "水比钻石稀少。")
        self.assertIn("比较方向", review_reason(
            Line("2", 1000, 2000, "Supply is even more relative to demand.", "供给更少。")))
        self.assertFalse(review_reason(Line("3", 2000, 3000, "One more example.", "再举一个例子。")))

    def test_english_salience_model_loads(self):
        model = train_salience_model(english=True)
        self.assertIn("important", model.classes_)
        self.assertAlmostEqual(model.predict_proba(["An application uses memory."])[0].sum(), 1)

    def test_context_recomputes_only_dependent_rows(self):
        calls = []
        def fake(source, **context):
            calls.append((source, context))
            return "译文"
        rows = [Line("1", 0, 1000, "The first"),
                Line("2", 1000, 2000, "column is zero."),
                Line("3", 2000, 3000, "Separate sentence.")]
        with patch("classroom_translation.integration.engine", return_value=nullcontext(fake)):
            _, raw, _ = translate_rows(rows, "hy-gpu", {}, lambda *_: None, lambda: False)
            self.assertEqual(calls[1][1]["before"], "The first")
            self.assertFalse(calls[2][1])
            rows[0] = Line("1", 0, 1000, "The second")
            result, _, count = translate_rows(rows, "hy-gpu", raw, lambda *_: None, lambda: False)
            self.assertEqual(count, 2)
            self.assertEqual(result[1].start_ms, 1000)

    def test_member4_english_rules_and_audio_evidence(self):
        examples = [
            ("This concept is very important for the examination.", "important"),
            ("Please submit your laboratory report by Friday.", "event"),
            ("For example, a binary search tree can improve searching efficiency.", "normal"),
            ("The cloud computing project presentation will be held next week.", "event"),
            ("Process synchronization is essential for preventing race conditions.", "important"),
        ]
        for text, expected in examples:
            self.assertEqual(identify_salience(text)["label"], expected)
        self.assertEqual(identify_salience("The time complexity of binary search is O(log n).")["method"],
                         "machine_learning")
        mixed = examples[-1][0] + " The report is due this Friday."
        cards = generate_knowledge_cards(lesson(mixed), "a", "r1")
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].title, "Process synchronization")
        self.assertEqual(cards[0].content, examples[-1][0])
        self.assertEqual(cards[0].evidence[0].text, mixed)

    def test_member5_dataset_validation(self):
        path = self.folder / "labels.jsonl"
        row = dict(text="Final exam next Tuesday.", recording_id="a", label="exam")
        path.write_text(json.dumps(row), encoding="utf8")
        self.assertEqual(validate_dataset(path), {"exam": 1})
        for invalid in ([], dict(row, recording_id=""), dict(row, label=["exam"])):
            path.write_text(json.dumps(invalid), encoding="utf8")
            with self.assertRaises(ValueError):
                validate_dataset(path)

    def test_cli_to_desktop_and_back(self):
        config = self.folder / "settings.json"
        config.write_text(json.dumps({"data_dir": str(self.space.folder)}), encoding="utf8")
        def invoke(*args):
            with redirect_stdout(StringIO()) as output:
                result = events_cli(["--config", str(config), "--database", str(self.space.database), *args])
            self.assertEqual(result, 0)
            return json.loads(output.getvalue())

        transcript = lesson("Submit the report this Friday by 5 pm.")
        path = self.folder / "input.json"
        path.write_text(json.dumps(transcript), encoding="utf8")
        candidates = invoke("analyze", str(path), "--course", "CS", "--recording-id", "a",
                            "--revision-id", "r1", "--recorded-at", self.ctx["recorded_at"].isoformat())
        self.assertEqual(len(candidates), 1)
        self.assertEqual(invoke("events", "--course", "CS"), [])
        dlg = EventReviewDialog(transcript, data_dir=self.space.folder, database=self.space.database,
                                course_id="CS", recording_id="a", revision_id="r1")
        self.addCleanup(dlg.close)
        dlg.load_course()
        self.assertEqual(dlg.selected().proposal_id, candidates[0]["proposal_id"])
        dlg.acknowledge.setChecked(True)
        with patch.object(dlg, "fail", side_effect=AssertionError):
            dlg.confirm_selected()
        self.assertEqual(dlg.pending.count(), 0)
        records = invoke("events", "--course", "CS")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["starts_at"], "2026-12-18T17:00:00+08:00")
        self.assertEqual(invoke("events", "--course", "other"), [])

    def test_main_window_sends_current_text_and_selected_course(self):
        with patch("classroom_gui.input_devices", return_value=[]):
            w = ClassroomWindow()
        self.addCleanup(w.close)
        w.auth, w.revisions, w.session_token = self.auth, RevisionService(self.auth), self.token
        w.set_audio(Path("lesson.wav"))
        w.show_result(lesson("The key idea is a stack."))
        w.course.setCurrentText("CS")
        w.sync_buttons()
        dialogs = []
        with patch.object(EventReviewDialog, "exec", lambda dlg: dialogs.append(dlg)):
            w.events.click()
            dialog = dialogs[0]
            self.assertEqual(dialog.revision_id, w.revision_id)
            self.assertEqual(dialog.transcript, w.final_transcript)
            self.assertEqual(dialog.active_course, "CS")
            self.assertEqual(dialog.workflow.repository.path, self.space.database)
        with patch("knowledge_card_dialog.KnowledgeCardDialog.open"):
            w.show_knowledge_cards(generate_knowledge_cards(w.final_transcript, w.recording_id, w.revision_id))
            self.assertEqual(len(self.space.cards("CS")), 1)
            w.browse_cards()
