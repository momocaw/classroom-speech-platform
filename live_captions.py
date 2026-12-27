"""Keep earlier captions while re-aligning sentences in the latest recognition window."""

from dataclasses import dataclass, replace
from difflib import SequenceMatcher
import re


SENTENCE_PAUSE_SECONDS = 1.0
TIMESTAMP_TOLERANCE = 0.25
SENTENCE_END = re.compile(r"""(?:[。！？!?…]+|\.{3,}|\.(?![\w.]))[”’」』"']*""")
TOKENS = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+")


def revisions(before: str, after: str):
    """Return changed word spans, ignoring clock shifts and ordinary new suffixes."""
    def tokens(value):
        words = []
        for line in re.finditer(r"^\[[^\n]*?\]  (.+)$", value, re.M):
            words.extend((m.group().casefold(), m.start(), m.end())
                         for m in TOKENS.finditer(value, line.start(1), line.end(1)))
        return words[-220:]

    old, new = tokens(before), tokens(after)
    diff = SequenceMatcher(None, [t[0] for t in old], [t[0] for t in new], autojunk=False)
    for tag, i, j, a, b in diff.get_opcodes():
        if tag == "replace" or (tag == "insert" and 0 < i < len(old)):
            if j == len(old):
                # Do not highlight a long new continuation as an edit.
                b = min(b, a + j - i + 1)
            for _, start, end in new[a:b]:
                yield start, end


@dataclass(frozen=True)
class Caption:
    start_s: float
    end_s: float
    text: str
    terminal: bool = False


def join_text(left: str, right: str) -> str:
    if not left or not right:
        return left + right
    if left[-1].isascii() and right[0].isascii() and right[0].isalnum():
        return f"{left} {right}"
    return left + right


def sentences(segments: list[dict], offset: float) -> list[Caption]:
    """Group ASR fragments by punctuation or pauses, ignoring update boundaries."""
    lines = []
    pending = None
    for segment in segments:
        start, end = segment["start_s"], segment["end_s"]
        text = segment["text"].strip()
        if not text or start is None or end is None or end <= start:
            continue
        cursor = 0
        boundaries = [(match.end(), True) for match in SENTENCE_END.finditer(text)]
        if not boundaries or boundaries[-1][0] < len(text):
            boundaries.append((len(text), False))
        for boundary, terminal in boundaries:
            part = text[cursor:boundary].strip()
            # Whisper timestamps the whole fragment. Interior punctuation
            # positions only estimate where live display lines divide.
            part_start = offset + start + (end - start) * cursor / len(text)
            part_end = offset + start + (end - start) * boundary / len(text)
            cursor = boundary
            if not part:
                continue
            if pending and (pending.terminal or part_start - pending.end_s >= SENTENCE_PAUSE_SECONDS):
                lines.append(pending)
                pending = None
            if pending:
                pending = Caption(pending.start_s, part_end, join_text(pending.text, part), terminal)
            else:
                pending = Caption(part_start, part_end, part, terminal)
    if pending:
        lines.append(pending)
    return lines


def carry_prefix(previous: Caption, current: Caption) -> Caption | None:
    """Splice at a shared word when the start of a sentence leaves the window."""
    old = list(TOKENS.finditer(previous.text))
    new = list(TOKENS.finditer(current.text))
    old_tokens = [token.group().casefold() for token in old]
    new_tokens = [token.group().casefold() for token in new]
    for size in range(min(len(old), len(new)), 0, -1):
        if old_tokens[-size:] == new_tokens[:size]:
            text = previous.text[:old[-size].start()] + current.text
            return replace(current, start_s=previous.start_s, text=text)
    if current.start_s >= previous.end_s - TIMESTAMP_TOLERANCE:
        return replace(current, start_s=previous.start_s, text=join_text(previous.text, current.text))
    # Preserve the sentence if this window supplies no reliable splice point.
    return None


class LiveCaptions:
    def __init__(self):
        self.completed: list[Caption] = []
        self.active: Caption | None = None

    def update(self, result: dict, offset: float) -> list[Caption]:
        window_end = offset + result["duration_s"]
        candidates = sentences(result["segments"], offset)
        if candidates:
            # Whisper can finish or correct multiple sentences in a single update.
            # Keep older lines and replace the overlapping suffix as a whole.
            start = self._align(candidates, offset)
            if start is not None:
                # Existing sentence boundaries should not drift on every new word.
                for n, line in enumerate(candidates[:-1]):
                    if start + n >= len(self.completed):
                        break
                    old = self.completed[start + n]
                    if old.text != line.text or old.end_s > candidates[n+1].start_s:
                        break
                    candidates[n] = old
                if start and candidates[0].start_s < self.completed[start-1].end_s:
                    prev = self.completed[start-1]
                    if prev.start_s < candidates[0].start_s:
                        self.completed[start-1] = replace(prev, end_s=candidates[0].start_s)
                self.completed[start:] = candidates[:-1]
                self.active = candidates[-1]
                return self.completed + [self.active]
        if self.completed:
            last = self.completed[-1]
            # Find the last completed sentence by text near its time boundary,
            # since estimated punctuation timestamps can drift between windows.
            previous = [token.casefold() for token in TOKENS.findall(last.text)]
            for index, candidate in enumerate(candidates):
                if not previous or not candidate.start_s < last.end_s <= candidate.end_s + 2:
                    continue
                tokens = list(TOKENS.finditer(candidate.text))
                current = [token.group().casefold() for token in tokens]
                if current[:len(previous)] != previous:
                    continue
                remaining = candidate.text[tokens[len(previous)].start():] if len(tokens) > len(previous) else ""
                candidates = candidates[index + 1:]
                if remaining and candidate.end_s > last.end_s:
                    candidates.insert(0, replace(candidate, start_s=last.end_s, text=remaining))
                break
            else:
                candidates = [
                    candidate for candidate in candidates
                    if candidate.start_s >= last.end_s - TIMESTAMP_TOLERANCE
                ]
        if candidates and self.active:
            first = candidates[0]
            if first.start_s - self.active.end_s >= SENTENCE_PAUSE_SECONDS:
                self.completed.append(self.active)
                self.active = None
            elif offset > self.active.start_s + TIMESTAMP_TOLERANCE:
                joined = carry_prefix(self.active, first)
                if joined is None:
                    if self.active.end_s <= offset + TIMESTAMP_TOLERANCE:
                        self.completed.append(self.active)
                    elif ((self.active.terminal or len(TOKENS.findall(first.text)) <= 2) and
                          len(TOKENS.findall(first.text)) * 2 <= len(TOKENS.findall(self.active.text))):
                        # At the end of a pause the window can contain only a
                        # misheard tail. It cannot replace a whole sentence.
                        candidates.pop(0)
                        if candidates:
                            self.completed.append(replace(
                                self.active, end_s=min(self.active.end_s, candidates[0].start_s)))
                else:
                    candidates[0] = joined
            elif candidates[-1].end_s < self.active.end_s - TIMESTAMP_TOLERANCE:
                candidates = []
        if candidates:
            self.completed.extend(candidates[:-1])
            self.active = candidates[-1]
        if self.active and window_end - self.active.end_s >= SENTENCE_PAUSE_SECONDS:
            self.completed.append(self.active)
            self.active = None
        return self.completed + ([self.active] if self.active else [])

    def _align(self, candidates: list[Caption], offset: float) -> int | None:
        """Find a word anchor instead of trusting interpolated sentence times."""
        if offset <= TIMESTAMP_TOLERANCE:
            return 0
        first = candidates[0]
        words = list(TOKENS.finditer(first.text))
        new = [m.group().casefold() for m in words]
        best = None
        for i in range(len(self.completed), -1, -1):
            line = self.active if i == len(self.completed) else self.completed[i]
            if line is None:
                continue
            if line.end_s <= offset:
                # Interpolated sentence times can put the last word just
                # outside the audio window. Use the next sentence to confirm
                # the overlap without rewriting the frozen line.
                if (offset - line.end_s < SENTENCE_PAUSE_SECONDS and len(candidates) > 1
                        and first.terminal and new and self.active):
                    old = TOKENS.findall(line.text.casefold())
                    following = (self.completed[i+1] if i+1 < len(self.completed)
                                 else self.active)
                    anchor = TOKENS.findall(following.text.casefold())[:3]
                    if (len(old) > len(new) and old[-len(new):] == new and len(anchor) >= 2
                            and TOKENS.findall(candidates[1].text.casefold())[:len(anchor)] == anchor):
                        candidates.pop(0)
                        return i + 1
                break
            old_words = list(TOKENS.finditer(line.text))
            old = [m.group().casefold() for m in old_words]
            match = SequenceMatcher(None, old, new, autojunk=False).find_longest_match()
            # At the cut, a single trailing word ("noise.") may precede
            # several newer sentences. Keep it attached to its original line.
            last_word = (len(new) == 1 and len(old) > 1 and new == old[-1:]
                         and line.start_s < offset and first.terminal)
            if (match.size < 2 and not last_word) or match.b > max(3, len(new)//2):
                continue
            if best is None or match.size > best[0]:
                best = (match.size, i, line, old_words, match)
        if best is None:
            return None
        _, i, line, old_words, match = best
        if i and not match.a and match.b and line.start_s <= offset + SENTENCE_PAUSE_SECONDS:
            # A cut just before the next caption can echo the previous
            # sentence's tail without punctuation ("ratio it is ...").
            previous = TOKENS.findall(self.completed[i-1].text.casefold())
            if previous[-match.b:] == new[:match.b]:
                candidates[0] = replace(first, start_s=line.start_s,
                                        text=first.text[words[match.b].start():])
                return i
        if match.a > match.b and line.start_s <= offset + TIMESTAMP_TOLERANCE:
            prefix = line.text[:old_words[match.a].start()]
            candidates[0] = replace(first, start_s=line.start_s,
                                    text=prefix + first.text[words[match.b].start():])
        elif not match.a and not match.b:
            candidates[0] = replace(first, start_s=min(line.start_s, first.start_s))
        return i
