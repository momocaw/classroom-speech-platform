"""Run on local copies of the two OCW lectures. Do not publish the raw clips or text."""
import argparse
import html
import json
from pathlib import Path
import re
from time import monotonic, sleep
from unittest.mock import patch
import wave

import numpy as np

from audio_recorder import AudioRecorder
from whisper_asr import SAMPLE_RATE, WhisperASR, decode_audio


def seconds(value):
    h, m, s = value.split(":")
    return int(h)*3600 + int(m)*60 + float(s)


def captions(path):
    cues = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig")):
        match = re.search(r"(\d+:\d+:\d+\.\d+) --> (\d+:\d+:\d+\.\d+)[^\n]*", block)
        if not match:
            continue
        content = html.unescape(block[match.end():].strip())
        content = re.sub(r"^[A-Z][A-Z .-]+:|\[[^]]*\]|<[^>]+>", "", content)
        cues.append((seconds(match[1]), seconds(match[2]), " ".join(content.split())))
    return cues


def words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("’", "'"))


def errors(a, b):
    prev = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j]+1, row[-1]+1, prev[j-1]+(x != y)))
        prev = row
    return prev[-1]


def feed_recorder(samples, folder):
    """Accelerated PCM replay into the real WAV writer in place of microphone hardware."""
    pcm = (np.clip(samples, -1, 1)*32767).astype("<i2").tobytes()
    assert len(pcm) == 1200*SAMPLE_RATE*2
    with patch("audio_recorder.sd.query_devices", return_value={"default_samplerate": SAMPLE_RATE}), \
            patch("audio_recorder.sd.RawInputStream"):
        recorder = AudioRecorder(folder, preview_seconds=12)
        try:
            for i in range(0, len(pcm), 1600):
                while recorder.blocks.qsize() > 48 and not recorder.write_error:
                    sleep(.001)
                recorder._capture(pcm[i:i+1600], 800, None, False)
        finally:
            path = recorder.finish()
    with wave.open(str(path)) as wav:
        assert wav.readframes(wav.getnframes()) == pcm and not recorder.warning
    return path


def main(folder, offsets, holdout=False):
    import torch
    started = monotonic()
    asr = WhisperASR()
    for course, offset in zip(("math", "econ"), offsets):
        src = folder / f"{course}.mp4"
        data = decode_audio(src)
        cues = captions(src.with_suffix(".vtt"))
        def clip(a, b):
            return data[round((offset+a)*SAMPLE_RATE):round((offset+b)*SAMPLE_RATE)]
        if course == "math" and not holdout:
            path = feed_recorder(clip(60, 1260), folder)
            start = monotonic()
            full = asr.transcribe(path, "en")
            full["seconds"] = monotonic()-start
            full["torch_peak_mb"] = torch.cuda.max_memory_allocated()/2**20
            (folder / "long.json").write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
            print("20min", full["duration_s"], len(full["segments"]), full["seconds"], flush=True)
        # Lock boundaries on reference cues, never select by model performance.
        first, count = (1440, 6) if holdout else (60, 30)
        suffix = "holdout-scores" if holdout else "scores"
        bounds = [min(range(len(cues)), key=lambda k: abs(cues[k][0]-t))
                  for t in range(first, first+(count+1)*36, 36)]
        if len(set(bounds)) != len(bounds):
            raise ValueError(f"{course} 参考字幕不足，无法按指定时间划分片段。")
        results = []
        for i, (left, right) in enumerate(zip(bounds, bounds[1:])):
            a, b = cues[left][0], cues[right][0]
            ref = " ".join(c[2] for c in cues[left:right])
            out = asr.transcribe_samples(clip(a, b), SAMPLE_RATE, "en", num_beams=3)
            results.append(dict(start=a, end=b, ref=ref, hyp=out["text"], segments=out["segments"],
                                words=len(words(ref)), errors=errors(words(ref), words(out["text"]))))
            if i % 5 == 0:
                print(course, i+1, results[-1]["errors"],results[-1]["words"], flush=True)
            (folder / f"{course}-{suffix}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(course, sum(r["errors"] for r in results), sum(r["words"] for r in results), monotonic()-started)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--offsets", nargs=2, type=float, default=(0, 0))
    parser.add_argument("--holdout", action="store_true", help="每门课另取第 24 分钟附近起的 6 段")
    args = parser.parse_args()
    main(args.folder, args.offsets, args.holdout)
