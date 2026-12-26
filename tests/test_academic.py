"""Offline regression tests for engineering classes, including account-scoped snapshots."""
from unittest.mock import patch
from datetime import datetime
import json
import pytest
from PySide6.QtWidgets import QApplication

from academic import matches, entries
from academic.focus import annotate
from academic.prepare import build
from academic.profiles import clear_options, options, save_options, srt
from auth import AuthService
from classroom_gui import ClassroomWindow
from classroom_translation.integration import Line
from classroom_translation.course_terms import engineering_terms
from classroom_translation.train_translation import validate_split
from classroom_events.integration import EventWorkflow
from classroom_events.config import Settings
from classroom_events.classifier import examples
from correction_core import correct_text
from study.workspace import StudyWorkspace
from knowledge_cards import generate_knowledge_cards


def test_definition_at_a_window_boundary():
    segments = [dict(start_s=0, end_s=15, text="The definition of a graph is a set of"),
                dict(start_s=14, end_s=29, text="vertices and edges. Submit your homework tomorrow.")]
    sample = dict(audio="sample.wav", segments=segments)
    card = generate_knowledge_cards(sample, "r", "v")[0]
    assert card.content.endswith("of vertices and edges.")
    assert card.spans_next and [e.start_s for e in card.evidence] == [0, 14]
    segments[1]["start_s"] = 21
    assert not generate_knowledge_cards(sample, "r", "v")[0].spans_next
    segments[1].update(start_s=14, text="Submit the assignment tomorrow.")
    assert "Submit" not in generate_knowledge_cards(sample, "r", "v")[0].content


def test_term_inventory_and_split():
    assert len({e["term"] for e in entries()}) == 60
    assert len({e["field"] for e in entries()}) == 5
    train, test = build()
    validate_split(train, test)
    assert len(train) == 180 and len(test) == 60
    for row in test:
        assert row["term"] in {t["term"] for t in matches(row["en"])}
    assert matches("signal-to-noise ratio")[0]["zh"] == "信噪比"
    assert matches("We discussed bandwidth.", "计算机") == []
    assert not matches("The bandwidths are different.")


def test_annotation_keeps_source():
    sample = "Remember that a low pass filter removes noise. Your assignment is due tomorrow."
    info = list(annotate(sample))
    assert [r[2] for r in info] == ["important", "event"]
    assert " ".join(r[0] for r in info) == sample
    assert info[0][1][0]["zh"] == "低通滤波器"


def test_term_senses_and_protected_names():
    assert engineering_terms("The neural network updates weights.", "更新体重") == "更新权重"
    assert engineering_terms("Predict body weight with a neural network.", "预测体重") == "预测体重"
    assert engineering_terms("They ordered data.", "他们订购数据") == "他们订购数据"
    assert engineering_terms("Binary search needs ordered data.", "二分搜索需要订购数据") == "二分查找需要有序数据"
    assert correct_text("The processor had a cash miss.", "faithful") == "The processor had a cache miss."
    assert correct_text('The file name is "cash miss".', "faithful") == 'The file name is "cash miss".'


def test_preferences_and_srt(tmp_path):
    path = tmp_path / "settings.json"
    assert options(path) == {}
    save_options("stem", "en", "stem-cpu", path)
    assert options(path)["profile"] == "stem"
    clear_options(path)
    assert not path.exists()
    path.write_text("bad")
    with pytest.raises(ValueError):
        options(path)
    result = srt([Line("1", 0, 15000, "One", "一"), Line("2", 14000, 16001, "Two", "二")])
    assert "00:00:14,000\nOne\n一" in result
    assert "00:00:16,001\nTwo\n二" in result


def test_account_snapshots(tmp_path):
    auth = AuthService(tmp_path / "auth.sqlite3")
    users = []
    for name in ["test-1", "test-2"]:
        auth.register(name, "test-password-1")
        users.append(StudyWorkspace(auth, auth.login(name, "test-password-1")))
    a, b = users
    a.register("通信")
    path = a.snapshot()
    a.register("计算机")
    with pytest.raises(ValueError):
        b.restore_snapshot(path)
    a.restore_snapshot(path)
    assert a.courses() == ["通信"]
    assert b.courses() == []
    assert len(list(path.parent.glob("*.sqlite3"))) == 2


def test_classifier_cannot_confirm_without_user(tmp_path):
    data = list(examples())
    assert len(data) == 64
    assert not ({s for i,s,_ in data if i<=12} & {s for i,s,_ in data if i>12})
    auth = AuthService(tmp_path / "auth.sqlite3")
    auth.register("student", "test-password-1")
    space = StudyWorkspace(auth, auth.login("student", "test-password-1"))
    workflow = EventWorkflow(Settings(data_dir=str(tmp_path)), space.database)
    try:
        transcript = dict(audio="lab.wav", segments=[dict(start_s=0, end_s=8,
                          text="Your programming assignment is due tomorrow at 5 p.m.")])
        pending = workflow.ingest_transcript(transcript, course_id="lab", recording_id="rec",
                      recorded_at=datetime.fromisoformat("2026-12-26T09:00:00+08:00"))
        assert len(pending) == 1 and not workflow.repository.list_for_course("lab")
        now = datetime.fromisoformat("2026-12-26T09:00:00+08:00")
        assert not space.upcoming(now)
        assert pending[0].starts_at.isoformat() == "2026-12-27T17:00:00+08:00"
        with pytest.raises(ValueError):
            workflow.confirm(pending[0].proposal_id)
        workflow.confirm(pending[0].proposal_id, acknowledge_issues=True)
        assert len(space.upcoming(now)) == 1
        assert not space.upcoming(datetime.fromisoformat("2026-12-28T09:00:00+08:00"))
        path = tmp_path / "test.ics"
        workflow.export("lab", path)
        assert "BEGIN:VEVENT" in path.read_text(encoding="utf-8")
    finally:
        logger = workflow.service.logger
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()


def test_startup_menu_is_read_only_until_save(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.json"
    with patch("classroom_gui.options", side_effect=lambda: options(path)), \
            patch("classroom_gui.save_options", side_effect=lambda *args: save_options(*args, path=path)), \
            patch("classroom_gui.clear_options", side_effect=lambda: clear_options(path)), \
            patch("classroom_gui.installed", return_value=True):
        w = ClassroomWindow()
        try:
            w.profile.setCurrentIndex(w.profile.findData("india"))
            w.populate_settings()
            actions = w.settings_button.menu().actions()
            assert not actions[-1].isEnabled() and not path.exists()
            actions[-2].trigger()
            assert options(path)["profile"] == "india"
            w.populate_settings()
            actions = w.settings_button.menu().actions()
            assert "印度英语" in actions[0].text()
            actions[-1].trigger()
            assert not path.exists() and w.profile.currentData() == "india"
        finally:
            w.close()
            app.processEvents()


def test_profile_filter_export_reset(tmp_path):
    app = QApplication.instance() or QApplication([])
    with patch("classroom_gui.installed", return_value=True), patch("classroom_gui.options", return_value={}), \
            patch("classroom_gui.input_devices", return_value=[]):
        window = ClassroomWindow()
    audio = tmp_path / "sample.wav"
    audio.touch()
    try:
        window.set_audio(audio)
        assert window.language.currentData() == "mixed" and window.profile.isEnabled()
        window.profile.setCurrentIndex(2)
        assert window.profile.currentData() == "stem" and window.language.currentData() == "en"
        window.language.setCurrentIndex(1)
        assert window.profile.currentData() == "base" and window.profile.isEnabled()
        window.profile.setCurrentIndex(1)
        assert window.language.currentData() == "en"
        window.language.setCurrentIndex(2)
        assert window.profile.currentData() == "base" and window.profile.isEnabled()
        window.show_result(dict(audio=str(audio), duration_s=8, device="cpu", segments=[
            dict(start_s=0, end_s=8, text="Remember that binary search requires sorted data.")]))
        window.sync_buttons()
        assert window.profile.isEnabled()
        window.profile.setCurrentIndex(1)
        assert window.language.currentData() == "en" and window.final_transcript
        assert window.study_panel.table.rowCount() == 1
        window.study_panel.query.setText("傅里叶")
        assert window.study_panel.table.isRowHidden(0)
        path = tmp_path / "export.json"
        with patch("classroom_gui.QFileDialog.getSaveFileName", return_value=(str(path), "课堂记录 (*.json)")):
            window.export_lesson()
        assert json.loads(path.read_text(encoding="utf-8"))["annotations"][0]["terms"] == ["binary search"]
        window.set_audio(audio)
        assert not window.study_panel.rows and not window.export_button.isEnabled()
    finally:
        window.close()
        app.processEvents()
