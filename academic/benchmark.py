"""Paired comparisons on two real lectures and a held-out synthetic voice."""
import json
import argparse
from . import ROOT, DATA, matches
from .prepare import build
from verify_lectures import captions, words, errors
from whisper_asr import WhisperASR, SAMPLE_RATE, MODEL_DIR, decode_audio


def clips():
    """Cut 12 consecutive intervals per lecture on fixed caption boundaries near 12 s."""
    for course in ("math", "econ"):
        src = ROOT / "data" / "ocw" / f"{course}.mp4"
        cues = captions(src.with_suffix(".vtt"))
        data = decode_audio(src)
        bounds = [min(range(len(cues)), key=lambda i: abs(cues[i][0]-t))
                  for t in range(60, 205, 12)]
        if len(set(bounds)) != 13 or len(data) < cues[bounds[-1]][0]*SAMPLE_RATE:
            raise ValueError(f"Incomplete lecture or captions: {course}")
        for left, right in zip(bounds, bounds[1:]):
            a, b = cues[left][0], cues[right][0]
            yield course, data[round(a*SAMPLE_RATE):round(b*SAMPLE_RATE)], " ".join(
                c[2] for c in cues[left:right]), None
    for item in build()[1]:
        yield "synthetic", decode_audio(DATA / (item["id"]+".wav")), item["en"], item


def benchmark(name, source, samples):
    asr = WhisperASR(source)
    items = []
    for group, audio, ref, item in samples:
        out = asr.transcribe_samples(audio, SAMPLE_RATE, "en", num_beams=3)["text"]
        entry = dict(group=group, reference=ref, hypothesis=out, words=len(words(ref)),
                     errors=errors(words(ref), words(out)))
        if item:
            entry.update(field=item["field"], term=item["term"],
                         hit=any(r["term"] == item["term"] for r in matches(out)))
        items.append(entry)
    summary = {}
    for group in ("math", "econ", "synthetic"):
        rows = [r for r in items if r["group"] == group]
        count = sum(r["words"] for r in rows)
        wrong = sum(r["errors"] for r in rows)
        summary[group] = dict(clips=len(rows), words=count, errors=wrong, wer=wrong/count)
        if group == "synthetic":
            summary[group]["hits"] = sum(r["hit"] for r in rows)
    print(name, summary, flush=True)
    (DATA / f"{name}.json").write_text(json.dumps(
        dict(summary=summary, items=items), ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    models = {"base": MODEL_DIR, "india": MODEL_DIR.parent/"whisper-small-nptel-v2",
              "stem": MODEL_DIR.parent/"whisper-small-india-stem"}
    parser.add_argument("models", nargs="*", default=list(models))
    args = parser.parse_args()
    samples = list(clips())
    for name in args.models:
        benchmark(name, models[name], samples)

