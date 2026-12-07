"""Keep a revisable sentence separate from the completed live captions."""

from dataclasses import dataclass, replace
import re


SENTENCE_PAUSE_SECONDS = 1.0
TIMESTAMP_TOLERANCE = 0.25
SENTENCE_END = re.compile(r"""(?:[。！？!?…]+|\.{3,}|\.(?![\w.]))[”’」』"']*""")
TOKENS = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+")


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
                    candidates = []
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
