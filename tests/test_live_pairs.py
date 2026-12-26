"""Regression checks for punctuation-free courses and stable bilingual history."""
from classroom_translation.sentences import MAX_WORDS, SentencePairs
from live_captions import Caption, LiveCaptions


def test_continuous_unpunctuated_lecture_has_bounded_stable_lines():
    words = [f"sample{i}" for i in range(200)]
    asr, pairs = LiveCaptions(), SentencePairs()
    frozen = []
    for n in range(4, len(words) + 1, 4):
        offset = max(0, n / 4 - 6)
        duration = n / 4 - offset
        sentence = " ".join(words[max(0, n - 24):n])
        rows = asr.update(dict(duration_s=duration, segments=[
            dict(start_s=0, end_s=duration, text=sentence)]), offset)
        pairs.update(rows, n / 4)
        assert pairs.fixed[:len(frozen)] == frozen
        frozen = pairs.fixed.copy()
        if pairs.draft:
            assert not pairs.draft.terminal and len(pairs.draft.text.split()) < MAX_WORDS
    pairs.update(rows, n / 4 + 2, silence=2)
    assert pairs.draft is None
    assert all(8 <= len(row.text.split()) <= MAX_WORDS for row in pairs.fixed)
    assert " ".join(row.text for row in pairs.fixed).split() == words


def test_discarded_ending_does_not_hide_new_sentence_or_change_a_displayed_pair():
    pairs = SentencePairs()
    first = Caption(0, 3, "We use cash.", True)
    pairs.update([first], 3)
    pairs.accept(first.text)
    pairs.update([Caption(0, 3.4, "We use a cache.", True),
                  Caption(3.4, 6, "Next we discuss latency.", True)], 6)
    assert pairs.fixed == [first]
    assert pairs.draft.text == "Next we discuss latency."
    pairs.accept(pairs.draft.text)
    assert len(pairs.fixed) == 2


def test_pause_waits_for_short_lead_in_then_flushes_last_sentence():
    pairs = SentencePairs()
    pairs.update([Caption(0, 2, "let's take another example")], 2, silence=.65)
    assert not pairs.fixed and not pairs.draft.terminal
    text = "let's take another example if we have something like a city map"
    pairs.update([Caption(0, 6, text)], 6, silence=.7)
    assert [line.text for line in pairs.fixed] == [text]
    other = "look at the graph"
    pairs.update([Caption(0, 9, text + " " + other)], 9, silence=1.5)
    assert [line.text for line in pairs.fixed] == [text, other]


def test_sentence_boundary_keeps_terms_and_decimals_intact():
    pairs = SentencePairs()
    first = "the low-pass filter reduces unwanted noise above 2.5 kilohertz"
    rest = "we can use the remaining signal to estimate the original waveform"
    pairs.update([Caption(0, 6, first + " " + rest)], 6)
    assert pairs.fixed[0].text == first
    assert pairs.draft.text == rest
    assert not pairs.draft.terminal
