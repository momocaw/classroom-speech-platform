"""Session-only English-to-Chinese previews, independent of final subtitles."""
import logging
import re
from threading import Condition

from PySide6.QtCore import QThread, Signal

from .course_terms import apply_course_terms, engineering_terms
from .integration import STEM_ADAPTER, engine, model_input, translation_failure

LOGGER = logging.getLogger(__name__)
ENGLISH = re.compile("[a-zA-Z]")
CHINESE = re.compile(r"([\u3400-\u9fff，。！？、；：]+)")


def translate_preview(source, translate, stem):
    # Keep any Chinese spans intact in a mixed-language lecture.
    pieces = CHINESE.split(source)
    for i, part in enumerate(pieces):
        if not ENGLISH.search(part):
            continue
        # Bound input even when a lecturer speaks without sentence breaks.
        chunks = []
        remaining = part.strip()
        while remaining:
            stop = len(remaining)
            if stop > 150:
                stop = remaining.rfind(" ", 75, 150)
                if stop < 0:
                    stop = 150
            chunk, remaining = remaining[:stop], remaining[stop:].lstrip()
            target = translate(model_input(chunk)).strip()
            target = apply_course_terms(chunk, target)
            chunks.append(engineering_terms(chunk, target) if stem else target)
        pieces[i] = "".join(chunks)
    return "".join(pieces)


class LiveTranslationJob(QThread):
    ready = Signal(str, str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.condition = Condition()
        self.pending = []
        self.stopping = False

    def offer(self, sources):
        with self.condition:
            # Translate in reading order, dropping any superseded ending.
            self.pending = list(reversed(dict.fromkeys(sources)))
            self.condition.notify()

    def shutdown(self):
        with self.condition:
            self.stopping = True
            self.pending.clear()
            self.condition.notify()

    def run(self):
        mode = "opus-cpu"
        try:
            import torch
            delivered = set()
            stem = STEM_ADAPTER.is_file()
            mode = ("stem" if stem else "opus") + ("-gpu" if torch.cuda.is_available() else "-cpu")
            with engine(mode, lambda: self.stopping) as translate:
                while True:
                    with self.condition:
                        self.condition.wait_for(lambda: self.stopping or self.pending)
                        if self.stopping:
                            return
                        source = self.pending.pop()
                    if source in delivered:
                        continue
                    try:
                        target = translate_preview(source, translate, stem)
                    except Exception:
                        LOGGER.exception("Could not translate a live caption")
                        target = ""
                    with self.condition:
                        if self.stopping:
                            return
                    delivered.add(source)
                    self.ready.emit(source, target or "本句暂时无法翻译")
        except Exception as exc:
            LOGGER.exception("Could not start live translation")
            self.failed.emit(translation_failure(exc, mode))
