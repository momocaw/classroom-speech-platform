"""Group the rolling ASR transcript into stable, append-only subtitle pairs."""
from difflib import SequenceMatcher
import re

from live_captions import Caption

# Keep contractions, hyphenated terms and decimals together.
WORD = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+(?:[.'’‑-][^\W_\u3400-\u9fff]+)*")
MAX_WORDS = 24
STARTERS = {"now", "so", "however", "therefore", "then", "but", "whereas",
            "suppose", "remember", "let's", "what", "why", "how", "if", "when"}
SUBJECTS = {"we", "you", "it", "they", "this", "that", "there", "i"}
VERBS = {"are", "is", "will", "can", "have", "need", "want", "would", "do", "show", "use", "makes"}
UNFINISHED = {"a", "an", "the", "of", "to", "for", "in", "on", "with", "and", "or",
              "but", "because", "if", "which", "that", "is", "are", "as", "from", "by"}


def phrase_break(words, text, spans):
    """Prefer clauses to a hard wrap when a checkpoint omits punctuation."""
    for i in range(9, min(len(words) - 1, MAX_WORDS + 1)):
        gap = text[spans[i-1].end():spans[i].start()]
        if words[i:i+2] == ["so", "that"]:
            continue
        if re.search(r"[,;:，；：]", gap):
            return i
        if words[i-1] not in UNFINISHED and (
            words[i] in STARTERS or (words[i] == "because" and i >= 16) or
            (words[i] in SUBJECTS and words[i+1] in VERBS) or
            (words[i] == "and" and words[i+1] in SUBJECTS)
        ):
            return i
    if len(words) < MAX_WORDS:
        return None
    # Leave a few words for recognition corrections in the next preview.
    for i in range(21, 14, -1):
        if words[i-1] not in UNFINISHED and words[i] not in VERBS:
            return i
    return 20


def realign(previous, current, cut, text, spans):
    """Track the first uncommitted word through insertions/deletions in ASR."""
    if not cut:
        return 0
    start = max(0, cut - 24)
    if previous[start:cut] == current[start:cut]:
        return cut
    # Match only around the boundary, not against a whole lecture.
    old = previous[start:cut+24]
    new = current[start:cut+32]
    for tag, i, j, a, b in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if i < cut - start <= j:
            if tag == "replace" and j == len(old) and b - a > j - i:
                # A correction of the last word and a brand new sentence
                # can appear as one replacement. Don't consume the new one.
                estimate = start + a + j - i
                for k in range(max(start + a + 1, estimate - 2), min(len(spans), estimate + 4)):
                    if "\n" in text[spans[k-1].end():spans[k].start()]:
                        return k
                return estimate
            if j == cut - start:
                return min(len(current), start + b)
            return min(len(current), start + a + min(cut - start - i, b - a))
    return min(cut, len(current))


class SentencePairs:
    """Only the unfinished line changes. Keep the original tab independently editable."""
    def __init__(self):
        self.fixed = []
        self.draft = None
        self.cut = 0
        self.previous = []

    def accept(self, source):
        # A punctuation-only ending can still be corrected while translation
        # is in flight. Once shown, its English and Chinese stay together.
        if self.draft and self.draft.terminal and self.draft.text == source:
            self.fixed.append(self.draft)
            self.draft = None
            self.cut = len(self.previous)

    def update(self, captions, now, silence=0):
        text = "\n".join(c.text for c in captions)
        spans = list(WORD.finditer(text))
        words = [w.group().casefold() for w in spans]
        self.cut = realign(self.previous, words, self.cut, text, spans)
        self.previous = words
        self.draft = None
        if self.cut >= len(words):
            return
        start_s = self.fixed[-1].end_s if self.fixed else captions[0].start_s
        end_s = max(start_s + .01, now - max(0, silence))
        first = self.cut
        # The original transcript already separates punctuated sentences and
        # pauses. Only the uncommitted suffix needs additional segmentation.
        while self.cut < len(words):
            i = self.cut
            start = spans[i].start()
            if not i or "\n" in text[spans[i-1].end():start]:
                start = text.rfind("\n", 0, start) + 1
            end = text.find("\n", start)
            closed = end >= 0
            if not closed:
                end = len(text)
            limit = i
            while limit < min(i + MAX_WORDS + 2, len(words)) and spans[limit].start() < end:
                limit += 1
            count = limit - i
            boundary = None
            if count >= MAX_WORDS or (not closed and not captions[-1].terminal and count >= 14):
                boundary = phrase_break(words[i:limit], text, spans[i:limit])
            if boundary:
                end = spans[i+boundary].start()
                count = boundary
                closed = True
            last = i + count
            stop = start_s + (end_s - start_s) * (last - first) / (len(words) - first)
            begin = self.fixed[-1].end_s if self.fixed else start_s
            source = text[start:end].strip()
            paused = (silence >= 1.2 or (silence >= .6 and count >= 10 and words[last-1] not in UNFINISHED)
                      or now - captions[-1].end_s >= 1)
            if not closed and not paused:
                self.draft = Caption(begin, stop, source, captions[-1].terminal)
                return
            self.fixed.append(Caption(begin, stop, source, True))
            self.cut = last
