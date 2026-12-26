import csv
import tempfile
import unittest
from pathlib import Path

from auth import ADMIN, MEMBER, VIP, AccessError, AuthService
from correction_core import CLEAN, FAITHFUL, correct_text, load_model, with_segment_texts
from revision_service import RevisionService
from train_correction import DATASET, evaluate, train


def transcript(path: Path) -> dict:
    return {
        "audio": str(path),
        "device": "cpu",
        "duration_s": 20,
        "segments": [
            {"start_s": 0, "end_s": 12, "text": "嗯，递规函数不要超过 5 次。"},
            {"start_s": 12, "end_s": 20, "text": "Use num pie to create the array."},
        ],
        "text": "嗯，递规函数不要超过 5 次。 Use num pie to create the array.",
    }


class CorrectionTest(unittest.TestCase):
    def test_two_modes_keep_negation_and_times(self):
        source = "嗯，呃，递规函数不要超过 5 次。周五 15:30 之前不要提交。"
        self.assertEqual(
            correct_text(source, FAITHFUL), "嗯，呃，递归函数不要超过 5 次。周五 15:30 之前不要提交。",
        )
        self.assertEqual(
            correct_text(source, CLEAN), "递归函数不要超过 5 次。周五 15:30 之前不要提交。",
        )

    def test_ambiguous_words_and_quotes_are_kept(self):
        source = "那个，老师在白板上写了元祖。请保留“递规函数”。Use `num pie` as the array variable."
        self.assertEqual(correct_text(source, CLEAN), source)
        self.assertEqual(correct_text("Well, that is the result.", CLEAN), "Well, that is the result.")
        self.assertEqual(
            correct_text("The file name is pie thon script.", FAITHFUL),
            "The file name is pie thon script.",
        )

    def test_cloud_terms_need_matching_context_and_are_mode_independent(self):
        cached = "The cache cluster stores Metacash keys on different nodes."
        acid = "Neo4j transactions compare asset properties with ACID."
        self.assertEqual(
            correct_text(cached, FAITHFUL),
            "The cache cluster stores Memcached keys on different nodes.",
        )
        self.assertEqual(
            correct_text(acid, FAITHFUL),
            "Neo4j transactions compare ACID properties with ACID.",
        )
        self.assertEqual(
            correct_text("嗯，缓存键在 Metacash cluster。", CLEAN),
            "缓存键在 Memcached cluster。",
        )
        self.assertEqual(correct_text("Mcash attended class.", FAITHFUL),
                         "Mcash attended class.")
        quoted = 'The lecture quotes “asset properties” while discussing the database.'
        self.assertEqual(correct_text(quoted, FAITHFUL), quoted)

    def test_training_is_reproducible_and_reduces_overcorrection(self):
        with DATASET.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file, delimiter="\t"))
        model = train([row for row in rows if row["split"] == "train"])
        self.assertEqual(model, load_model())
        test = [row for row in rows if row["split"] == "test"]
        rules = evaluate(test, model, "rules")
        trained = evaluate(test, model, "trained")
        self.assertLess(trained["overcorrected"], rules["overcorrected"])
        self.assertEqual(trained["corrected"], rules["corrected"])
        self.assertEqual(trained["facts_kept"], trained["fact_rows"])


class AccountsAndRevisionsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.auth = AuthService(self.root / "classroom.sqlite3")
        self.revisions = RevisionService(self.auth)
        self.password = "test-password-1"
        self.auth.register("student", self.password)
        self.student = self.auth.login("Student", self.password)
        self.original = transcript(self.root / "lesson.wav")

    def test_password_hash_salt_change_and_logout(self):
        self.auth.register("another", self.password)
        with self.auth.connect() as db:
            rows = db.execute("SELECT salt, password_hash FROM correction_accounts").fetchall()
        self.assertNotEqual(rows[0]["salt"], rows[1]["salt"])
        self.assertNotEqual(rows[0]["password_hash"], rows[1]["password_hash"])
        self.assertNotEqual(rows[0]["password_hash"], self.password.encode())
        previous_session = self.auth.login("student", self.password)
        with self.assertRaises(AccessError):
            self.auth.change_password(self.student, "incorrect", "new-password")
        self.auth.change_password(self.student, self.password, "new-password")
        self.assertEqual(self.auth.account(self.student).username, "student")
        with self.assertRaises(AccessError):
            self.auth.account(previous_session)
        with self.assertRaises(AccessError):
            self.auth.login("student", self.password)
        token = self.auth.login("student", "new-password")
        self.auth.logout(token)
        with self.assertRaises(AccessError):
            self.auth.account(token)

    def test_mode_and_ownership_checks_apply_to_service_calls(self):
        identifier, version = self.revisions.open_transcript(self.student, self.original)
        self.assertEqual(self.auth.account(self.student).role, MEMBER)
        with self.assertRaises(AccessError):
            self.auth.set_role(self.student, "student", VIP)
        with self.assertRaises(AccessError):
            self.revisions.suggest(self.student, identifier, CLEAN)
        with self.assertRaises(AccessError):
            self.revisions.save(self.student, identifier, version.id, list(version.texts), CLEAN)
        with self.assertRaises(AccessError):
            self.revisions.open_transcript(None, self.original)
        self.auth.initialize_admin("operator", self.password)
        with self.assertRaises(AccessError):
            self.auth.initialize_admin("operator2", self.password)
        operator = self.auth.login("operator", self.password)
        self.assertEqual(self.auth.account(operator).role, ADMIN)
        with self.assertRaises(AccessError):
            self.revisions.history(operator, identifier)
        self.auth.set_role(operator, "student", VIP)
        clean = self.revisions.suggest(self.student, identifier, CLEAN)
        self.assertEqual(clean[0], "递归函数不要超过 5 次。")
        saved = self.revisions.save(self.student, identifier, version.id, clean, CLEAN)
        restored = self.revisions.restore(self.student, identifier, saved.id, version.id)
        self.auth.set_role(operator, "student", MEMBER)
        with self.assertRaises(AccessError):
            self.revisions.restore(self.student, identifier, restored.id, saved.id)

    def test_revision_round_trip_preserves_timestamps_and_detects_stale_writes(self):
        identifier, original = self.revisions.open_transcript(self.student, self.original)
        texts = self.revisions.suggest(self.student, identifier, FAITHFUL)
        self.assertEqual(self.revisions.history(self.student, identifier), [original])
        with self.assertRaises(ValueError):
            self.revisions.save(self.student, identifier, original.id, [""], FAITHFUL)
        saved = self.revisions.save(self.student, identifier, original.id, texts, FAITHFUL)
        self.assertEqual(saved.parent_id, original.id)
        self.assertEqual(self.revisions.save(self.student, identifier, saved.id, texts, FAITHFUL), saved)
        with self.assertRaises(ValueError):
            self.revisions.save(self.student, identifier, original.id, texts, FAITHFUL)
        revised = with_segment_texts(self.original, texts)
        self.assertEqual(revised["segments"][1]["start_s"], 12)
        self.assertEqual(revised["segments"][1]["end_s"], 20)
        self.assertEqual(revised["text"], " ".join(texts))
        self.assertEqual(self.original["segments"][1]["text"], "Use num pie to create the array.")
        restored = self.revisions.restore(self.student, identifier, saved.id, original.id)
        self.assertEqual(restored.source_id, original.id)
        self.assertEqual(restored.parent_id, saved.id)
        reopened_auth = AuthService(self.auth.path)
        reopened = RevisionService(reopened_auth)
        token = reopened_auth.login("student", self.password)
        self.assertEqual(reopened.open_transcript(token, self.original), (identifier, restored))
        self.assertEqual(reopened.history(token, identifier), [restored, saved, original])


if __name__ == "__main__":
    unittest.main()
