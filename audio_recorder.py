"""Capture a microphone directly to a local PCM WAV file."""

from datetime import datetime
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
import wave

import numpy as np
import sounddevice as sd


def input_devices():
    """List input devices with their host APIs to distinguish duplicate names."""
    apis = sd.query_hostapis()
    return [
        (index, f"{device['name']} · {apis[device['hostapi']]['name']}")
        for index, device in enumerate(sd.query_devices())
        if device["max_input_channels"] > 0
    ]


class AudioRecorder:
    def __init__(self, directory: Path, device_index: int | None = None, preview_seconds: int = 0):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.path = directory / f"recording-{stamp}.wav"
        self.partial_path = self.path.with_suffix(".wav.partial")
        self.blocks = Queue(maxsize=64)
        self.warning = ""
        self.frames = 0
        self.level = 0
        self.write_error = None
        self.state_lock = Lock()
        self.capture_finished = Event()

        device = sd.query_devices(device_index, kind="input")
        self.sample_rate = round(device["default_samplerate"])
        self.preview_limit = preview_seconds * self.sample_rate * 2
        self.preview = bytearray()
        self.stream = sd.RawInputStream(
            device=device_index, samplerate=self.sample_rate, channels=1, dtype="int16",
            blocksize=round(self.sample_rate / 20), callback=self._capture,
        )
        self.wav = None
        try:
            self.wav = wave.open(str(self.partial_path), "wb")
            self.wav.setparams((1, 2, self.sample_rate, 0, "NONE", "not compressed"))
            self.stream.start()
            self.writer = Thread(target=self._write_blocks, name="wav-writer")
            self.writer.start()
        except Exception:
            self.stream.close()
            if self.wav is not None:
                self.wav.close()
                self.partial_path.unlink(missing_ok=True)
            raise

    def _capture(self, data, frames, time_info, status):
        if status:
            self.warning = "麦克风采集出现中断，录音可能缺少少量片段。"
        try:
            self.blocks.put_nowait(bytes(data))
        except Full:
            self.warning = "录音缓冲区已满，录音可能缺少少量片段。"

    def _write_blocks(self):
        """Keep draining microphone buffers even if the window stops updating."""
        try:
            while True:
                finished = self.capture_finished.is_set()
                try:
                    block = self.blocks.get(timeout=0 if finished else 0.1)
                except Empty:
                    if finished:
                        return
                    continue
                self.wav.writeframesraw(block)
                samples = np.frombuffer(block, dtype=np.int16)
                peak = max(int(samples.max()), -int(samples.min()))
                with self.state_lock:
                    if self.preview_limit:
                        self.preview.extend(block)
                        del self.preview[:max(0, len(self.preview) - self.preview_limit)]
                    self.frames += len(samples)
                    self.level = round(peak * 100 / 32768)
        except Exception as exc:
            self.write_error = exc

    def activity(self) -> tuple[int, int]:
        with self.state_lock:
            return self.frames, self.level

    def preview_samples(self) -> tuple[np.ndarray, float]:
        """Return an independent sample window and its offset in the saved WAV."""
        with self.state_lock:
            pcm, frames = bytes(self.preview), self.frames
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        return samples / 32768, (frames - len(samples)) / self.sample_rate

    def finish(self) -> Path:
        try:
            try:
                if self.stream.active:
                    self.stream.stop()
            finally:
                self.stream.close()
        except sd.PortAudioError as exc:
            self.warning = f"麦克风连接中断，已保存已采集的音频。{exc}"
        finally:
            self.capture_finished.set()
            self.writer.join()
            self.wav.close()
        if self.write_error is not None:
            raise RuntimeError(f"无法继续写入 {self.partial_path}：{self.write_error}") from self.write_error
        if not self.frames:
            self.partial_path.unlink(missing_ok=True)
            raise ValueError("未采集到声音数据，请检查麦克风后重新录音。")
        self.partial_path.replace(self.path)
        return self.path
