"""Check updates while the recorder is still open, including a sliding window."""
from pathlib import Path
from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from classroom_gui import ClassroomWindow
from classroom_translation.live import translate_preview
from live_view import CaptionView
from live_transcription import PREVIEW_WINDOW_SECONDS
from live_captions import LiveCaptions, revisions


def preview(text, seconds=12):
    return dict(text=text, duration_s=seconds, segments=[
        dict(text=text, start_s=0, end_s=seconds)])


def test_revises_an_earlier_incomplete_sentence():
    captions = LiveCaptions()
    captions.update(preview("First topic. The sensor produces. Remember that a low path."), 0)
    lines = captions.update(preview(
        "The sensor produces a noisy signal. Remember that a low pass filter removes noise."), 5)
    assert [line.text for line in lines] == [
        "First topic.", "The sensor produces a noisy signal.",
        "Remember that a low pass filter removes noise."]


def test_rolling_window_keeps_the_earlier_words():
    captions = LiveCaptions()
    captions.update(preview("Take the first ten samples and compute"), 0)
    lines = captions.update(preview("ten samples and compute their mean."), 3)
    assert lines[0].text == "Take the first ten samples and compute their mean."
    assert lines[0].start_s == 0


def test_new_context_can_correct_closed_sentences_and_chinese_words():
    captions = LiveCaptions()
    captions.update(preview("We use a cash. 它会出现命中。Next"), 0)
    lines = captions.update(preview("We use a cache. 它会出现缓存命中。Next we discuss latency."), 0)
    assert [c.text for c in lines] == [
        "We use a cache.", "它会出现缓存命中。", "Next we discuss latency."]
    old = "[00:01]  We use a cash. 它会出现命中。"
    new = "[00:02]  We use a cache. 它会出现缓存命中。Next we discuss latency."
    assert [new[a:b] for a,b in revisions(old,new)] == ["cache", "缓", "存"]


def test_last_word_at_window_cut_does_not_hide_next_sentence():
    captions = LiveCaptions()
    captions.update(preview("The filter removes noise. Pay attention to the signal."), 0)
    lines = captions.update(preview("Noise. Pay attention to the signal. It is important."), 4)
    assert [line.text.lower() for line in lines] == [
        "the filter removes noise.", "pay attention to the signal.", "it is important."]


def test_six_second_window_leaves_history_intact_at_cut():
    assert PREVIEW_WINDOW_SECONDS == 6
    captions = LiveCaptions()
    original = captions.update(preview("Check the ratio. It is very important.", 6), 0)
    lines = captions.update(preview("ratio. It is very important for communication.", 6),
                            original[0].end_s + .1)
    assert lines[0] == original[0]
    assert [c.text for c in lines[1:]] == ["It is very important for communication."]


def test_translation_keeps_chinese_and_uses_course_terms():
    assert translate_preview("介绍edge computing。", lambda s: "边线计算", True) == "介绍边缘计算。"
    assert translate_preview("edge computing", lambda s: "边计算", True) == "边缘计算"


def test_cut_before_next_caption_does_not_repeat_the_previous_last_word():
    captions = LiveCaptions()
    first = "Pay attention to the signal to noise ratio."
    second = "It is very important for reliable communication"
    lines = captions.update(preview(first + " " + second, 6), 0)
    lines = captions.update(preview("ratio " + second, 6), lines[0].end_s - .3)
    assert [c.text for c in lines] == [first, second]


def test_misheard_tail_during_pause_cannot_erase_a_completed_sentence():
    for sentence, tail in [
        ("The key point is that binary search needs ordered data.", "order data."),
        ("It is very important for reliable communication.", "Thank you."),
    ]:
        captions = LiveCaptions()
        captions.update(preview(sentence, 6), 0)
        assert [c.text for c in captions.update(preview(tail, 6), 4)] == [sentence]
        lines = captions.update(preview(tail + " Next we study networks.", 6), 5)
        assert [c.text for c in lines] == [sentence, "Next we study networks."]


def test_reading_one_line_above_bottom_survives_new_captions():
    app = QApplication.instance() or QApplication([])
    for bilingual in (False, True):
        view = CaptionView(bilingual)
        view.resize(480, 180)
        view.show()
        try:
            text = "\n".join(f"[{i}]  line {i}" for i in range(60))
            view.display(text)
            app.processEvents()
            bar = view.verticalScrollBar()
            assert bar.value() == bar.maximum() > 2
            pos = bar.maximum() - 1
            bar.setValue(pos)
            view.display(text + "\n[60]  latest\n[61]  next")
            app.processEvents()
            assert bar.value() == pos and not view.follow
            view.jump_to_latest()
            view.display(text + "\n[60]  changed")
            app.processEvents()
            assert bar.value() == bar.maximum() and view.follow
            view.display(text)
            assert view.toPlainText() == text
        finally:
            view.close()


def test_live_translation_does_not_reuse_a_superseded_hypothesis(tmp_path):
    app = QApplication.instance() or QApplication([])
    started, release = Event(), Event()

    def translate(text):
        if "cash" in text:
            started.set()
            release.wait(5)
            return "现金"
        return "缓存"

    source = tmp_path / "preview.wav"
    source.touch()
    mic = SimpleNamespace(path=source, sample_rate=16000, frames=0, warning="",
                          finish=lambda: source)
    model = SimpleNamespace(transcribe=lambda *_: dict(preview("Final."), audio=str(source), device="cpu"))
    with patch("classroom_gui.AudioRecorder", return_value=mic), \
            patch("academic.profiles.recognizer", return_value=model), \
            patch("classroom_translation.live.engine", return_value=nullcontext(translate)):
        w = ClassroomWindow()
        try:
            w.record.click()
            w.timer.stop()
            w.show_preview(preview("We use cash.", 4), 0)
            assert w.tabs.isTabEnabled(1)
            w.tabs.setCurrentIndex(1)
            assert started.wait(10)
            w.show_preview(preview("We use cache.", 5), 0)
            assert "cache" in w.live_bilingual.toPlainText()
            release.set()
            for _ in range(150):
                QTest.qWait(10)
                assert "现金" not in w.live_bilingual.toPlainText()
                if "缓存" in w.live_bilingual.toPlainText():
                    break
            assert "缓存" in w.live_bilingual.toPlainText()
            assert w.recorder is mic and w.final_transcript is None
        finally:
            release.set()
            w.stop.click()
            for worker in list(w.translation_workers) + ([w.job] if w.job else []):
                worker.wait(5000)
            app.processEvents()
            w.close()
        assert not w.translation_workers and not w.live_targets
        assert w.subtitles.pages.currentWidget() == w.subtitles.final_page


def test_record_button_displays_text_before_stop(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "test.wav"
    source.touch()
    mic = SimpleNamespace(path=source, sample_rate=16000, frames=16000,
        stream=SimpleNamespace(active=True), write_error=None, warning="",
        activity=lambda: (16000, 25), finish=lambda: source,
        preview_samples=lambda: (np.zeros(16000, dtype=np.float32), 0.0))
    engine = SimpleNamespace(device="cpu",
        transcribe_samples=lambda *_, **kw: preview("Live preview", 1),
        transcribe=lambda *_: dict(preview("Final text.", 1), audio=str(source), device="cpu"))
    with patch("classroom_gui.AudioRecorder", return_value=mic), \
            patch("academic.profiles.recognizer", return_value=engine):
        window = ClassroomWindow()
        try:
            window.record.click()
            window.update_recording()
            for _ in range(200):
                if "Live preview" in window.transcript.toPlainText():
                    break
                QTest.qWait(10)
            assert window.recorder is mic and window.stop.isEnabled()
            assert "Live preview" in window.live_line.text()
            assert "Live preview" in window.transcript.toPlainText()
        finally:
            window.stop.click()
            if window.job:
                window.job.wait(3000)
            app.processEvents()
            window.close()
        assert "Final text." in window.transcript.toPlainText()
        assert window.live_line.isHidden()


def test_switch_during_capture_and_keep_working_model_on_failure(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "switch.wav"
    path.touch()
    mic = SimpleNamespace(path=path, sample_rate=16000, frames=0, warning="", finish=lambda: path)

    def load(key):
        if key == "stem":
            raise FileNotFoundError("missing checkpoint")
        return SimpleNamespace(device="cpu",
            transcribe_samples=lambda x, rate, lang, **kw: preview(f"{key} {lang}.", 1),
            transcribe=lambda _, lang: dict(preview(f"{key} {lang}.", 1), audio=str(path), device="cpu"))

    def until(condition):
        for _ in range(200):
            if condition():
                return
            QTest.qWait(10)
        assert condition()

    with patch("classroom_gui.options", return_value={}), \
            patch("classroom_gui.installed", return_value=True), \
            patch("classroom_gui.AudioRecorder", return_value=mic), \
            patch("academic.profiles.recognizer", side_effect=load):
        w = ClassroomWindow()
        try:
            w.record.click()
            w.timer.stop()
            assert w.profile.isEnabled()
            w.profile.setCurrentIndex(w.profile.findData("india"))
            w.job.offer(np.zeros(16000, dtype=np.float32), 0)
            until(lambda: "india en." in w.transcript.toPlainText())
            w.show_preview(dict(preview("stale", 1), live_profile="base", live_language="mixed"), 0)
            assert "stale" not in w.transcript.toPlainText()
            w.profile.setCurrentIndex(w.profile.findData("stem"))
            until(lambda: w.profile.currentData() == "india")
            assert w.recorder is mic and w.stop.isEnabled()
            w.stop.click()
            until(lambda: w.job is None)
            assert w.final_transcript["profile"] == "india"
            assert w.profile.isEnabled()
        finally:
            if w.recorder:
                w.stop.click()
            if w.job:
                w.job.wait(3000)
            app.processEvents()
            w.close()
