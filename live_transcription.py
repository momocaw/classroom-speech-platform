"""Run rolling-window Whisper inference and the final pass on one worker."""

import logging
from pathlib import Path
from threading import Condition

import numpy as np
from PySide6.QtCore import QThread, Signal


LOGGER = logging.getLogger(__name__)
PREVIEW_WINDOW_SECONDS = 6
PREVIEW_INTERVAL_SECONDS = 1.5


class LiveTranscriptionJob(QThread):
    preview_ready = Signal(dict, float)
    result_ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, sample_rate: int, language: str, parent=None):
        super().__init__(parent)
        self.sample_rate = sample_rate
        self.language = language
        self.condition = Condition()
        self.pending = None
        self.final_path = None
        self.stopping = False

    def offer(self, samples: np.ndarray, offset: float):
        with self.condition:
            # Keep only the freshest preview if the model is still processing.
            self.pending = (samples, offset)
            self.condition.notify()

    def finish_recording(self, path: Path | None):
        with self.condition:
            self.stopping = True
            self.final_path = path
            self.pending = None
            self.condition.notify()

    def run(self):
        try:
            from whisper_asr import WhisperASR

            model = WhisperASR()
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.stopping or self.pending is not None)
                    if self.stopping:
                        break
                    (samples, offset), self.pending = self.pending, None
                result = model.transcribe_samples(samples, self.sample_rate, self.language)
                self.preview_ready.emit(result, offset)
            if self.final_path is not None:
                self.result_ready.emit(model.transcribe(self.final_path, self.language))
        except Exception as exc:
            LOGGER.exception("Live transcription failed")
            self.failed.emit(str(exc))
