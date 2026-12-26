"""Controlled full Whisper training. Use the desktop decoding path for selection and testing."""
import argparse
import json
import math
import random
from pathlib import Path
from time import perf_counter

import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import numpy as np
import torch
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

from indian_english_experiment import DATA_DIR, SEED, load_splits, normalize_text, edit_distance
from whisper_asr import MODEL_DIR, SAMPLE_RATE, WhisperASR, decode_audio

OUTPUT = MODEL_DIR.parent / "whisper-small-nptel-v2"
RUN = DATA_DIR / "accent-v2"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".tmp").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    path.with_suffix(".tmp").replace(path)


def label(text):
    """Give Whisper a natural word boundary instead of learning the corpus's ALL CAPS style."""
    words = text.strip().lower().split()
    return " " + " ".join("I" if word == "i" else word for word in words)


def add_course_audio(splits):
    """Only append definition and focus sentences. The probe voice and wording stay unseen."""
    from academic import DATA
    from academic.prepare import build
    for row in build()[0]:
        if row["id"].endswith("-2"):
            continue
        path = DATA / (row["id"] + ".wav")
        if not path.is_file():
            raise FileNotFoundError("Run python -m academic.prepare --speech first")
        splits["train"].append(dict(audio=str(path), text=row["en"], id=row["id"],
                                    source_video_id="synthetic-David"))


def score(path, rows, name):
    engine = WhisperASR(path, "cuda")
    start = perf_counter()
    results = []
    for row in rows:
        prediction = engine.transcribe(Path(row["audio"]), "en", num_beams=3)["text"]
        ref = normalize_text(row["text"])
        results.append(dict(id=row["id"], reference=row["text"], hypothesis=prediction,
                            words=len(ref), errors=edit_distance(ref, normalize_text(prediction))))
    words = sum(r["words"] for r in results)
    errors = sum(r["errors"] for r in results)
    metrics = dict(name=name, clips=len(rows), errors=errors, words=words, wer=errors/words,
                   seconds=round(perf_counter()-start, 2))
    save(RUN / (name + ".json"), dict(**metrics, items=results))
    print(metrics, flush=True)
    return metrics


def train(splits, epochs, lr, encoder_only=False):
    torch.manual_seed(SEED)
    rng = random.Random(SEED)
    processor = AutoProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    processor.tokenizer.set_prefix_tokens(language="en", task="transcribe")
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        MODEL_DIR, use_safetensors=True, local_files_only=True, dtype=torch.float32).cuda()
    if encoder_only:
        model.model.decoder.requires_grad_(False)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=lr, fused=True, weight_decay=0.01)
    rows = list(splits["train"])
    batch, accumulation = 4, 4
    steps = epochs * math.ceil(len(rows)/(batch*accumulation))
    history = dict(epochs=epochs, lr=lr, seed=SEED, train_clips=len(rows), batch=batch,
                   accumulation=accumulation, encoder_only=encoder_only,
                   parameters=sum(p.numel() for p in params), history=[])
    print(history, flush=True)
    best, update = math.inf, 0
    start = perf_counter()
    for epoch in range(1, epochs + 1):
        model.train()
        rng.shuffle(rows)
        losses = []
        for i in range(0, len(rows), batch):
            subset = rows[i:i+batch]
            samples = [decode_audio(Path(r["audio"])) for r in subset]
            x = processor.feature_extractor(samples, sampling_rate=SAMPLE_RATE,
                                            return_tensors="pt").input_features.cuda()
            y = processor.tokenizer([" " + r["text"] if r["id"].startswith("stem-")
                                     else label(r["text"]) for r in subset], padding=True,
                                    return_tensors="pt")
            targets = y.input_ids.masked_fill(y.attention_mask == 0, -100)[:, 1:].cuda()
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = model(input_features=x, labels=targets, use_cache=False).loss
            remaining = len(rows) - (i//(batch*accumulation))*batch*accumulation
            (loss * (len(subset)/min(batch*accumulation, remaining))).backward()
            losses.append(loss.item())
            if (i//batch+1) % accumulation == 0 or i+batch >= len(rows):
                update += 1
                warm = max(1, steps//10)
                factor = min(1., update/warm, (steps-update+1)/max(1, steps-warm))
                optimizer.param_groups[0]["lr"] = lr*factor
                torch.nn.utils.clip_grad_norm_(params, 1., error_if_nonfinite=True)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
            if (i+batch) % 100 == 0:
                print(epoch, i+batch, np.mean(losses[-25:]), round(perf_counter()-start, 1), flush=True)
        candidate = RUN / "candidate"
        model.save_pretrained(candidate)
        processor.save_pretrained(candidate)
        result = score(candidate, splits["validation"], f"validation-{epoch}")
        result.update(loss=float(np.mean(losses)), epoch=epoch,
                      peak_gib=round(torch.cuda.max_memory_allocated()/1024**3, 3))
        history["history"].append(result)
        if result["wer"] < best:
            history["best_epoch"], best = epoch, result["wer"]
            model.save_pretrained(OUTPUT)
            processor.save_pretrained(OUTPUT)
        save(RUN / "history.json", history)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--lr", type=float, default=3e-6)
    parser.add_argument("--encoder-only", action="store_true")
    parser.add_argument("--courses", action="store_true")
    parser.add_argument("--name", default="accent-v2")
    args = parser.parse_args()
    if not args.name.isidentifier() and not args.name.replace("-", "_").isidentifier():
        parser.error("Use a run name without path separators")
    RUN = DATA_DIR / args.name
    if args.name != "accent-v2":
        OUTPUT = MODEL_DIR.parent / ("whisper-small-" + args.name)
    if (RUN / "history.json").exists() or OUTPUT.exists():
        parser.error("Please choose an unused --name to preserve previous runs.")
    torch.set_num_threads(4)
    splits = load_splits()
    if args.courses:
        add_course_audio(splits)
    train(splits, args.epochs, args.lr, args.encoder_only)
    for name, path in [("base", MODEL_DIR), ("adapted", OUTPUT)]:
        score(path, splits["test"], "test-" + name)

