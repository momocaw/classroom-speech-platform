"""Run rolling-window Whisper inference and the final pass on one worker."""

import logging
from pathlib import Path
from threading import Condition

import numpy as np
from PySide6.QtCore import QThread, Signal


LOGGER = logging.getLogger(__name__)
PREVIEW_WINDOW_SECONDS = 6
PREVIEW_INTERVAL_SECONDS = 1


class LiveTranscriptionJob(QThread):
    listening = Signal()
    selection_applied = Signal(str, str, str, str)
    preview_ready = Signal(dict, float)
    result_ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, sample_rate: int, language: str, parent=None):
        super().__init__(parent)
        self.sample_rate = sample_rate
        self.language = language
        self.profile = "base"
        self.warm_model = None
        self.condition = Condition()
        self.pending = None
        self.requested = None
        self.final_path = None
        self.stopping = False

    def offer(self, samples: np.ndarray, offset: float):
        with self.condition:
            # Keep only the freshest preview if the model is still processing.
            self.pending = (samples, offset)
            self.condition.notify()

    def select_model(self, profile: str, language: str):
        with self.condition:
            if not self.stopping:
                self.requested = (profile, language)
                self.condition.notify()

    def finish_recording(self, path: Path | None):
        with self.condition:
            self.stopping = True
            self.final_path = path
            self.pending = None
            self.condition.notify()

    def run(self):
        try:
            from academic.profiles import recognizer

            def load(key):
                if self.warm_model is not None and key == self.profile:
                    try:
                        return self.warm_model.result()
                    except Exception:
                        LOGGER.exception("Preload failed, retrying live model")
                return recognizer(key)

            profile, language = self.profile, self.language
            model = load(profile)
            self.listening.emit()
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.stopping or self.pending is not None
                                            or self.requested is not None)
                    requested, self.requested = self.requested, None
                    if requested is None and self.stopping:
                        break
                    if requested is None:
                        (samples, offset), self.pending = self.pending, None
                if requested is not None:
                    # Load outside the lock. Capture keeps running and newer
                    # audio can replace the pending window during the switch.
                    try:
                        if requested[0] != profile:
                            model = load(requested[0])
                        profile, language = requested
                    except Exception:
                        LOGGER.exception("Keeping the previous live recognizer")
                    self.selection_applied.emit(*requested, profile, language)
                    continue
                # Re-decode the recent audio together, including earlier sentences.
                # Keep CPU previews greedy so a slow inference never queues up.
                beams = 2 if model.device == "cuda" else 1
                result = model.transcribe_samples(samples, self.sample_rate, language,
                                                  num_beams=beams, live=True)
                self.preview_ready.emit(dict(result, live_profile=profile, live_language=language), offset)
            if self.final_path is not None:
                result = model.transcribe(self.final_path, language)
                if profile != "base":
                    result["profile"] = profile
                self.result_ready.emit(result)
        except Exception as exc:
            LOGGER.exception("Live transcription failed")
            self.failed.emit(str(exc))
