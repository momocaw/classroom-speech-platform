"""Speaker-grouped PyTorch full fine-tuning experiment for Indian English ASR."""

import argparse
import json
import logging
import random
import string
import time
from pathlib import Path

import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import numpy as np
import torch

from whisper_asr import MODEL_DIR, SAMPLE_RATE, decode_audio


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "indian_english"
MANIFEST = DATA_DIR / "nptel_pure_manifest.json"
SPLITS = DATA_DIR / "speaker_splits.json"
BASELINE_DIR = DATA_DIR / "baseline"
MODEL_OUTPUT = ROOT / "models" / "whisper-small-indian-english"
CHECKPOINT_DIR = MODEL_OUTPUT / "checkpoints"
SEED = 42
LANGUAGE = "en"
LOGGER = logging.getLogger("indian_english_experiment")


def load_manifest():
    items = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for item in items:
        if not {"id", "audio", "text", "source_video_id"} <= item.keys():
            raise ValueError(f"不完整的语料清单记录：{item.get('id')}")
        if not Path(item["audio"]).is_file():
            raise FileNotFoundError(item["audio"])
    return items


def split_by_group(items):
    groups = {}
    for item in items:
        groups.setdefault(item["source_video_id"], []).append(item)
    keys = sorted(groups)
    random.Random(SEED).shuffle(keys)
    test_count = max(1, round(len(keys) * 0.10))
    validation_count = max(1, round(len(keys) * 0.10))
    test_keys = set(keys[:test_count])
    validation_keys = set(keys[test_count:test_count + validation_count])
    selected = {
        "train": set(keys) - test_keys - validation_keys,
        "validation": validation_keys,
        "test": test_keys,
    }
    result = {
        name: [item for item in items if item["source_video_id"] in groups_for_split]
        for name, groups_for_split in selected.items()
    }
    SPLITS.write_text(
        json.dumps({name: [x["id"] for x in rows] for name, rows in result.items()},
                   ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return result


def load_splits():
    items = load_manifest()
    if not SPLITS.is_file():
        return split_by_group(items)
    by_id = {item["id"]: item for item in items}
    ids = json.loads(SPLITS.read_text(encoding="utf-8"))
    result = {name: [by_id[key] for key in rows] for name, rows in ids.items()}
    group_owner = {}
    for name, rows in result.items():
        for item in rows:
            previous = group_owner.setdefault(item["source_video_id"], name)
            if previous != name:
                raise ValueError(f"来源视频组跨集合：{item['source_video_id']}")
    if sum(map(len, result.values())) != len(items):
        raise ValueError("数据划分和语料清单记录数不一致。")
    return result


def normalize_text(text):
    return text.lower().replace("’", "'").translate(str.maketrans("", "", string.punctuation)).split()


def edit_distance(reference, hypothesis):
    previous = list(range(len(hypothesis) + 1))
    for row, expected in enumerate(reference, start=1):
        current = [row]
        for column, actual in enumerate(hypothesis, start=1):
            current.append(min(current[-1] + 1, previous[column] + 1,
                               previous[column - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def evaluate(model_dir, rows, label, prompt="", num_beams=1):
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.float16 if device.type == "cuda" else torch.float32
    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
    processor.tokenizer.set_prefix_tokens(language=LANGUAGE, task="transcribe")
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        model_dir, use_safetensors=True, local_files_only=True, dtype=dtype,
    ).to(device).eval()
    references, hypotheses = [], []
    start_time = time.perf_counter()
    for index, item in enumerate(rows, start=1):
        audio = decode_audio(Path(item["audio"]))
        features = processor.feature_extractor(
            audio, sampling_rate=SAMPLE_RATE, return_attention_mask=True, return_tensors="pt",
        )
        attention_mask = features.attention_mask.to(device)
        features = features.input_features.to(device=device, dtype=dtype)
        with torch.inference_mode(), torch.autocast(
            device.type, dtype=dtype, enabled=device.type == "cuda",
        ):
            options = {
                "attention_mask": attention_mask, "max_new_tokens": 225,
                "language": LANGUAGE, "task": "transcribe", "num_beams": num_beams,
            }
            if prompt:
                options["prompt_ids"] = processor.get_prompt_ids(prompt, return_tensors="pt").to(device)
            tokens = model.generate(features, **options)
        prediction = processor.tokenizer.batch_decode(tokens, skip_special_tokens=True)[0]
        references.append(item["text"])
        hypotheses.append(prediction)
        if index % 20 == 0 or index == len(rows):
            LOGGER.info("%s %d/%d clips", label, index, len(rows))
    words = sum(len(normalize_text(text)) for text in references)
    errors = sum(edit_distance(normalize_text(ref), normalize_text(hyp))
                 for ref, hyp in zip(references, hypotheses))
    report = {
        "model": label, "clips": len(rows), "reference_words": words,
        "word_errors": errors, "wer": errors / words if words else None,
        "elapsed_seconds": round(time.perf_counter() - start_time, 2),
        "items": [{"id": item["id"], "reference": ref, "hypothesis": hyp}
                  for item, ref, hyp in zip(rows, references, hypotheses)],
    }
    del model
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return report


def train(epochs, learning_rate, output_dir):
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    from transformers.optimization import Adafactor

    splits = load_splits()
    output_dir = Path(output_dir).resolve()
    checkpoint_dir = output_dir / "checkpoints"
    if not torch.cuda.is_available():
        raise RuntimeError("全参数微调需要 CUDA，本机未检测到可用的 NVIDIA GPU。")
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    device = torch.device("cuda")
    LOGGER.info("CUDA device %s", torch.cuda.get_device_name(0))
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        MODEL_DIR, use_safetensors=True, local_files_only=True, dtype=torch.float32,
    ).to(device)
    model.config.use_cache = False
    model.gradient_checkpointing_enable(
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )
    LOGGER.info("Full fine-tuning %d parameters on %d clips from %d source groups",
                sum(p.numel() for p in model.parameters()), len(splits["train"]),
                len({item["source_video_id"] for item in splits["train"]}))
    processor = AutoProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    processor.tokenizer.set_prefix_tokens(language=LANGUAGE, task="transcribe")
    optimizer = Adafactor(model.parameters(), lr=learning_rate, scale_parameter=False,
                          relative_step=False, warmup_init=False)
    rng = random.Random(SEED)
    best_wer = float("inf")
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    history = []

    for epoch in range(1, epochs + 1):
        model.train()
        rows = list(splits["train"])
        rng.shuffle(rows)
        optimizer.zero_grad(set_to_none=True)
        losses = []
        for step, item in enumerate(rows, start=1):
            audio = decode_audio(Path(item["audio"]))
            features = processor.feature_extractor(
                audio, sampling_rate=SAMPLE_RATE, return_tensors="pt",
            ).input_features.to(device=device, dtype=torch.float32)
            labels = processor.tokenizer(item["text"], return_tensors="pt").input_ids[:, 1:].to(device)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = model(input_features=features, labels=labels).loss
            (loss / 8).backward()
            losses.append(loss.detach().float().item())
            if step % 8 == 0 or step == len(rows):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
            if step % 100 == 0 or step == len(rows):
                LOGGER.info("epoch %d/%d clip %d/%d loss %.4f peak_VRAM %.2f GiB",
                            epoch, epochs, step, len(rows), float(np.mean(losses[-100:])),
                            torch.cuda.max_memory_allocated() / 1024**3)
        model.config.use_cache = True
        epoch_dir = checkpoint_dir / f"epoch-{epoch:02d}"
        model.save_pretrained(epoch_dir, safe_serialization=True)
        processor.save_pretrained(epoch_dir)
        validation = evaluate(epoch_dir, splits["validation"], f"epoch {epoch}")
        history.append({"epoch": epoch, "train_loss": float(np.mean(losses)),
                        "validation_wer": validation["wer"],
                        "peak_vram_gib": round(torch.cuda.max_memory_allocated() / 1024**3, 3)})
        (checkpoint_dir / "training_history.json").write_text(
            json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
        if validation["wer"] < best_wer:
            best_wer = validation["wer"]
            model.save_pretrained(output_dir, safe_serialization=True)
            processor.save_pretrained(output_dir)
            (output_dir / "validation.json").write_text(
                json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
        model.config.use_cache = False


def compare():
    splits = load_splits()
    BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    before_path = BASELINE_DIR / "test.json"
    before = (json.loads(before_path.read_text(encoding="utf-8")) if before_path.is_file()
              else evaluate(MODEL_DIR, splits["test"], "Whisper Small baseline"))
    before_path.write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
    after = evaluate(MODEL_OUTPUT, splits["test"], "Indian-English full fine-tune")
    (MODEL_OUTPUT / "test.json").write_text(
        json.dumps(after, ensure_ascii=False, indent=2), encoding="utf-8")
    delta = before["wer"] - after["wer"]
    result = {
        "dataset": "AI4Bharat NPTEL2020 Indian-English Pure Set",
        "split": "grouped by NPTEL source-video id", "seed": SEED,
        "train_clips": len(splits["train"]), "validation_clips": len(splits["validation"]),
        "test_clips": len(splits["test"]), "baseline_wer": before["wer"],
        "fine_tuned_wer": after["wer"], "absolute_wer_reduction": delta,
        "relative_wer_reduction": delta / before["wer"] if before["wer"] else None,
    }
    (DATA_DIR / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Baseline WER %.4f; fine-tuned WER %.4f; absolute reduction %.4f",
                before["wer"], after["wer"], delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("split", "baseline", "train", "compare"), default="split")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--learning-rate", type=float, default=1e-5)
    parser.add_argument("--output-dir", type=Path, default=MODEL_OUTPUT)
    parser.add_argument("--force-split", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.mode == "split":
        splits = split_by_group(load_manifest()) if args.force_split else load_splits()
        for name, rows in splits.items():
            LOGGER.info("%s: %d clips, %d source groups", name, len(rows),
                        len({row["source_video_id"] for row in rows}))
    elif args.mode == "baseline":
        splits = load_splits()
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        report = evaluate(MODEL_DIR, splits["test"], "Whisper Small baseline")
        (BASELINE_DIR / "test.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        LOGGER.info("Baseline test WER %.4f", report["wer"])
    elif args.mode == "train":
        train(args.epochs, args.learning_rate, args.output_dir)
    else:
        compare()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
