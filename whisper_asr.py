"""Local Whisper transcription with segment timestamps."""

import argparse
import json
import re
import sys
from pathlib import Path

import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import av
import numpy as np
import torch
import webrtcvad
from opencc import OpenCC
from scipy.signal import resample_poly
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor


MODEL_DIR = Path(__file__).resolve().parent / "models" / "whisper-small"
SAMPLE_RATE = 16_000
MAX_AUDIO_WINDOW_SECONDS = 15
WINDOW_OVERLAP_SECONDS = 1
VAD_FRAME_SECONDS = 0.03
MIN_FRAME_RMS = 0.002
REPEATED_PHRASE = re.compile(r"(?P<phrase>.{6,80}?)(?P=phrase){3,}")
TEXT_TOKENS = re.compile(r"[\u3400-\u9fff]|[A-Za-z0-9]+")


def remove_boundary_overlap(previous: str, current: str) -> str:
    """Remove duplicated words from adjacent audio windows with shared audio."""
    old_tokens = list(TEXT_TOKENS.finditer(previous))
    new_tokens = list(TEXT_TOKENS.finditer(current))
    limit = min(16, len(old_tokens), len(new_tokens))
    for count in range(limit, 0, -1):
        old = old_tokens[-count:]
        new = new_tokens[:count]
        if [token.group().casefold() for token in old] != [token.group().casefold() for token in new]:
            continue
        if count == 1 and len(new[0].group()) < 3:
            continue
        return current[new[-1].end():].lstrip()
    return current


def trim_decoder_loop(text: str, duration: float) -> str:
    """Collapse sustained repeats that could not fit in the audio segment."""
    characters = [(index, char.lower()) for index, char in enumerate(text) if char.isalnum()]
    normalized = "".join(char for _, char in characters)
    positions = [index for index, char in characters for _ in char]
    for match in reversed(list(REPEATED_PHRASE.finditer(normalized))):
        phrase = match.group("phrase")
        excess = match.end() - match.start() - len(phrase)
        if excess <= max(36, 20 * duration):
            continue
        keep_until = positions[match.start() + len(phrase) - 1] + 1
        trailing = normalized[match.end():]
        if trailing and phrase.startswith(trailing):
            text = text[:keep_until]
        else:
            # Retain the separator and any distinct words after the loop.
            resume = positions[match.end() - 1] + 1
            text = text[:keep_until] + text[resume:]
    return text.strip()


def speech_frames(audio: np.ndarray) -> np.ndarray:
    """Mark 30 ms frames with speech while preserving source timestamps."""
    frame_size = round(SAMPLE_RATE * VAD_FRAME_SECONDS)
    pcm = (np.clip(audio, -1, 32767 / 32768) * 32768).astype("<i2")
    pcm = np.pad(pcm, (0, -len(pcm) % frame_size))
    vad = webrtcvad.Vad(2)
    frames = pcm.reshape(-1, frame_size)
    detected = np.array([
        vad.is_speech(frame.tobytes(), SAMPLE_RATE)
        for frame in frames
    ], dtype=bool)
    # WebRTC can briefly trigger on quiet noise when its state is initialized.
    rms = np.sqrt(np.mean(np.square(frames.astype(np.float32) / 32768), axis=1))
    return detected & (rms >= MIN_FRAME_RMS)


def decode_audio(path: Path) -> np.ndarray:
    """Decode the first audio track to mono float32 at 16 kHz."""
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=SAMPLE_RATE)
    blocks = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ValueError(f"音频轨道不存在：{path}")
        for frame in container.decode(audio=0):
            blocks.extend(part.to_ndarray()[0] for part in resampler.resample(frame))
        blocks.extend(part.to_ndarray()[0] for part in resampler.resample(None))
    if not blocks:
        raise ValueError(f"音频内容为空：{path}")
    return np.concatenate(blocks)


class WhisperASR:
    """Keep the model loaded while processing multiple recordings."""

    def __init__(self, model_dir: Path = MODEL_DIR, device: str | None = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        if self.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA 不可用，请检查 PyTorch 环境和显卡驱动。")
        dtype = torch.float16 if self.device == "cuda" else torch.float32
        self.simplifier = OpenCC("t2s.json")
        processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_dir, local_files_only=True, use_safetensors=True, dtype=dtype
        )
        self.processor = processor
        self.model = model.to(self.device).eval()

    def transcribe(
        self, audio_path: Path, language: str | None = None, num_beams: int = 3
    ) -> dict:
        """Return the transcript and time offsets in seconds within the source file."""
        result = self.transcribe_samples(
            decode_audio(audio_path), SAMPLE_RATE, language, num_beams=num_beams,
        )
        return {"audio": str(audio_path.resolve()), **result}

    def transcribe_samples(
        self, audio: np.ndarray, sample_rate: int, language: str | None = None,
        num_beams: int = 1, *, live: bool = False,
    ) -> dict:
        """Transcribe mono float32 samples without writing a temporary audio file."""
        if sample_rate != SAMPLE_RATE:
            audio = resample_poly(audio, SAMPLE_RATE, sample_rate)
        return self._transcribe(audio, language, num_beams=num_beams, live=live)

    def _transcribe(
        self, audio: np.ndarray, language: str | None, *,
        retry: bool = False, num_beams: int = 1, live: bool = False,
    ) -> dict:
        duration = len(audio) / SAMPLE_RATE
        output = {"duration_s": duration, "device": self.device, "text": "", "segments": []}
        width = round(SAMPLE_RATE * MAX_AUDIO_WINDOW_SECONDS)
        overlap = round(SAMPLE_RATE * WINDOW_OVERLAP_SECONDS)
        stride = width - overlap
        for begin in range(0, len(audio), stride):
            end = min(begin + width, len(audio))
            chunk_audio = audio[begin:end]
            voiced = speech_frames(chunk_audio)
            if live:
                speech = np.flatnonzero(voiced)
                last = (speech[-1] + 1) * VAD_FRAME_SECONDS if len(speech) else 0
                output["silence_s"] = max(0., len(chunk_audio) / SAMPLE_RATE - float(last))
            if np.count_nonzero(voiced) < 3:
                continue
            features = self.processor.feature_extractor(
                chunk_audio, sampling_rate=SAMPLE_RATE,
                return_attention_mask=True, return_tensors="pt",
            )
            input_features = features.input_features.to(
                self.device, dtype=self.model.dtype,
            )
            attention_mask = features.attention_mask.to(self.device)
            options = {"task": "transcribe", "num_beams": 2 if retry else num_beams}
            if language and language != "mixed":
                options["language"] = language
            if retry:
                options["no_repeat_ngram_size"] = 8
                options["max_new_tokens"] = min(240, max(24, round(duration * 12)))
            with torch.inference_mode():
                tokens = self.model.generate(
                    input_features, attention_mask=attention_mask, **options,
                )
            text = self.processor.tokenizer.batch_decode(
                tokens, skip_special_tokens=True,
            )[0].strip()
            text = self.simplifier.convert(text)
            if not any(char.isalnum() and not "\u0250" <= char <= "\u02ff" for char in text):
                continue
            cleaned = trim_decoder_loop(text, (end - begin) / SAMPLE_RATE)
            if retry and cleaned != text:
                continue
            if cleaned != text and not retry:
                recovered = self._transcribe(chunk_audio, language, retry=True)["segments"]
                if recovered:
                    for segment in recovered:
                        segment["start_s"] += begin / SAMPLE_RATE
                        segment["end_s"] += begin / SAMPLE_RATE
                    output["segments"].extend(recovered)
                    continue
            if output["segments"]:
                previous_text = output["segments"][-1]["text"]
                cleaned = remove_boundary_overlap(previous_text, cleaned)
            if not cleaned:
                continue
            output["segments"].append({
                "start_s": begin / SAMPLE_RATE,
                "end_s": end / SAMPLE_RATE,
                "text": cleaned,
            })
        output["text"] = " ".join(segment["text"] for segment in output["segments"])
        return output


def main() -> int:
    parser = argparse.ArgumentParser(description="本地 Whisper Small 语音转写")
    parser.add_argument("audio", type=Path, help="音频文件路径")
    parser.add_argument("--language", help="语言代码，例如 en、zh 或 mixed，省略时自动检测")
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--device", choices=("cuda", "cpu"))
    parser.add_argument("--output", type=Path, help="保存 UTF-8 JSON 结果")
    args = parser.parse_args()

    try:
        if not args.audio.is_file():
            raise FileNotFoundError(args.audio)
        asr = WhisperASR(args.model_dir, args.device)
        result = asr.transcribe(args.audio, args.language)
        serialized = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8") as output:
                output.write(serialized + "\n")
        print(serialized)
    except (OSError, ValueError, RuntimeError, av.FFmpegError) as exc:
        print(f"转写失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
