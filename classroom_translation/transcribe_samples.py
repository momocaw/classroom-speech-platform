"""Extract a window and transcribe it locally into timestamped English draft text."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
import sysconfig


def read_window(path: Path, start: float, duration: float | None):
    import av
    import numpy as np

    rate = 16_000
    begin = round(start * rate)
    end = round((start + duration) * rate) if duration is not None else None
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=rate)
    chunks = []
    cursor = 0

    def collect(frames):
        nonlocal cursor
        for frame in frames:
            next_cursor = cursor + frame.samples
            left = max(begin - cursor, 0)
            right = min(end - cursor, frame.samples) if end is not None else frame.samples
            if right > left:
                chunks.append(frame.to_ndarray().reshape(-1)[left:right])
            cursor = next_cursor

    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            collect(resampler.resample(frame))
            if end is not None and cursor >= end:
                break
        else:
            collect(resampler.resample(None))
    if not chunks:
        raise ValueError("选定时间范围内没有音频")
    return np.concatenate(chunks)


def configure_windows_cuda():
    """Expose DLLs from NVIDIA's wheels to CTranslate2 in this process."""
    packages = Path(sysconfig.get_path("purelib")) / "nvidia"
    search_path = os.environ.get("PATH", "").split(os.pathsep)
    bins = [packages / package / "bin" for package in ("cublas", "cudnn", "cuda_nvrtc")]
    additions = [str(path) for path in bins if path.is_dir() and str(path) not in search_path]
    if additions:
        os.environ["PATH"] = os.pathsep.join(additions + search_path)


def transcribe_audio(model_dir: Path, audio, *, language: str | None = None, device: str = "cpu"):
    """Start local recognition of a file path or a waveform."""
    if device == "cuda" and sys.platform == "win32":
        configure_windows_cuda()
    from faster_whisper import WhisperModel

    if isinstance(audio, (str, Path)):
        audio = read_window(Path(audio), 0, None)
    compute_type = "float16" if device == "cuda" else "int8"
    model = WhisperModel(str(model_dir), device=device, compute_type=compute_type,
                         cpu_threads=6, local_files_only=True)
    return model.transcribe(
        audio, language=language, beam_size=3,
        vad_filter=True, condition_on_previous_text=False,
    )


def segment_rows(segments, recording_id: str, language: str, start: float = 0):
    """Map recognition output to stable millisecond offsets shared with playback."""
    for segment in segments:
        text = segment.text.strip()
        if text:
            start_ms = round((start + segment.start) * 1000)
            yield {
                "id": f"{recording_id}-{start_ms:07d}",
                "recording_id": recording_id,
                "start_ms": start_ms,
                "end_ms": round((start + segment.end) * 1000),
                "language": language,
                "text": text,
                "avg_logprob": round(segment.avg_logprob, 3),
            }


def sentence_rows(rows, *, max_gap_ms: int = 900, max_duration_ms: int = 15_000):
    """Join adjacent incomplete recognition segments for subtitle translation."""
    pending = None
    for row in rows:
        if pending is None:
            pending = dict(row)
            continue
        complete = re.search(r"""[.!?…]["'’”)]*$""", pending["text"])
        gap = row["start_ms"] - pending["end_ms"]
        duration = row["end_ms"] - pending["start_ms"]
        if (not complete and row["recording_id"] == pending["recording_id"]
                and gap <= max_gap_ms and duration <= max_duration_ms):
            pending["text"] += " " + row["text"]
            pending["end_ms"] = row["end_ms"]
            continue
        yield pending
        pending = dict(row)
    if pending is not None:
        yield pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--recording-id", required=True)
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--duration", type=float, default=110)
    parser.add_argument("--language", default=None)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.start < 0 or args.duration <= 0:
        parser.error("--start 必须非负且 --duration 必须为正数")
    if args.output.exists():
        parser.error("输出已存在，请使用新的文件名")

    audio = read_window(args.audio, args.start, args.duration)
    segments, info = transcribe_audio(
        args.model_dir, audio, language=args.language, device=args.device,
    )
    print(f"language={info.language}; probability={info.language_probability:.3f}", file=sys.stderr)
    rows = list(segment_rows(segments, args.recording_id, info.language, args.start))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} segments → {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
