"""Compare an untouched local Marian model with an adapted decoder block."""

import argparse
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import time
import unicodedata


def normalized(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def load_pairs(path: Path) -> list[dict]:
    pairs = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            for key in ("id", "recording_id", "en", "zh"):
                if not isinstance(row.get(key), str) or not row[key].strip():
                    raise ValueError(f"{key} 必须为非空字符串")
            for alternatives in row.get("checks", []):
                if (not isinstance(alternatives, list) or not alternatives
                        or not all(isinstance(term, str) and term.strip() for term in alternatives)):
                    raise ValueError("每个检查项必须包含至少一个可接受的字符串")
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"{path}:{number}: {error}") from error
        pairs.append(row)
    if not pairs or len({row["id"] for row in pairs}) != len(pairs):
        raise ValueError(f"{path} 为空或存在重复样例 ID")
    return pairs


def validate_split(train: list[dict], evaluate: list[dict]):
    if {row["recording_id"] for row in train} & {row["recording_id"] for row in evaluate}:
        raise ValueError("按录音划分训练集和评测集，每个 recording_id 只能出现在一侧")
    if {normalized(row["en"]) for row in train} & {normalized(row["en"]) for row in evaluate}:
        raise ValueError("训练集和评测集存在相同英文原文")


def compare_outputs(pairs: list[dict], baseline: list[str], adapted: list[str]) -> tuple[dict, list[dict]]:
    def count_hits(text, groups):
        text = normalized(text)
        return sum(any(normalized(term) in text for term in options) for options in groups)

    details = []
    sums = {"checks": 0, "baseline_hits": 0, "adapted_hits": 0, "changed_sentences": 0}
    for row, before, after in zip(pairs, baseline, adapted, strict=True):
        groups = row.get("checks", [])
        before_count = count_hits(before, groups)
        after_count = count_hits(after, groups)
        sums["checks"] += len(groups)
        sums["baseline_hits"] += before_count
        sums["adapted_hits"] += after_count
        sums["changed_sentences"] += normalized(before) != normalized(after)
        details.append({
            "id": row["id"], "recording_id": row["recording_id"],
            "en": row["en"], "reference_zh": row["zh"],
            "baseline_zh": before, "adapted_zh": after,
            "checks": groups, "baseline_hits": before_count, "adapted_hits": after_count,
        })
    return sums, details


def train_block(translator, pairs, steps, batch_size, learning_rate, seed):
    import torch

    translator.model.requires_grad_(False)
    translator.adaptation_layer.requires_grad_(True)
    optimizer = torch.optim.AdamW(translator.adaptation_layer.parameters(), lr=learning_rate)
    rng = random.Random(seed)
    order = rng.sample(pairs, len(pairs))
    cursor = 0
    losses = []
    translator.model.train()
    for step in range(steps):
        batch = order[cursor:cursor + batch_size]
        cursor += len(batch)
        if cursor == len(order):
            order = rng.sample(pairs, len(pairs))
            cursor = 0
        inputs = translator.encode([row["en"] for row in batch])
        targets = translator.tokenizer(
            text_target=[row["zh"] for row in batch],
            padding=True, truncation=True, max_length=192, return_tensors="pt",
        )["input_ids"].to(translator.device)
        targets.masked_fill_(targets == translator.tokenizer.pad_token_id, -100)
        optimizer.zero_grad(set_to_none=True)
        loss = translator.model(**inputs, labels=targets, use_cache=False).loss
        if not torch.isfinite(loss).item():
            raise RuntimeError(f"第 {step + 1} 步损失出现非有限值")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(translator.adaptation_layer.parameters(), 1.0)
        optimizer.step()
        losses.append(round(loss.item(), 5))
        print(f"step {step + 1}/{steps}: loss={losses[-1]:.5f}", flush=True)
    return losses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--train", required=True, type=Path, action="append",
                        help="训练句对 JSONL，可重复传入多个文件")
    parser.add_argument("--eval", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--previous-adapter", type=Path,
                        help="可选的旧版权重，在同一评测集上对比")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--learning-rate", type=float, default=3e-5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.steps < 1 or args.batch_size < 1 or args.threads < 1 or args.learning_rate <= 0:
        parser.error("训练步数、批大小、线程数和学习率必须为正值")
    if args.output.exists():
        parser.error("输出目录已存在，请为每次实验使用独立目录")
    train_pairs = [row for path in args.train for row in load_pairs(path)]
    if len({row["id"] for row in train_pairs}) != len(train_pairs):
        parser.error("多个训练文件之间存在重复样例 ID")
    eval_pairs = load_pairs(args.eval)
    validate_split(train_pairs, eval_pairs)

    import torch
    from safetensors.torch import save_file

    from .translation_core import LocalTranslator

    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    device = ("cuda" if torch.cuda.is_available() else "cpu") if args.device == "auto" else args.device
    if device == "cuda" and not torch.cuda.is_available():
        parser.error("当前 PyTorch 构建无法使用 CUDA，可改为 --device cpu")

    translator = LocalTranslator(args.model_dir, device=device)
    english = [row["en"] for row in eval_pairs]
    baseline = translator.translate_many(english)
    started = time.perf_counter()
    losses = train_block(translator, train_pairs, args.steps, args.batch_size,
                        args.learning_rate, args.seed)
    elapsed = time.perf_counter() - started
    adapted = translator.translate_many(english)
    comparison, details = compare_outputs(eval_pairs, baseline, adapted)
    previous_comparison = None
    if args.previous_adapter:
        previous = LocalTranslator(args.model_dir, device=device, adapter=args.previous_adapter)
        previous_outputs = previous.translate_many(english)
        previous_comparison, previous_details = compare_outputs(eval_pairs, baseline, previous_outputs)
        for row, old in zip(details, previous_details, strict=True):
            row["previous_zh"] = old["adapted_zh"]
            row["previous_hits"] = old["adapted_hits"]
    adapter = {name: value.detach().cpu().contiguous()
               for name, value in translator.adaptation_layer.state_dict().items()}
    settings = vars(args).copy()
    for key in ("model_dir", "eval", "output"):
        settings[key] = str(settings[key])
    settings["train"] = [str(path) for path in args.train]
    settings["previous_adapter"] = str(args.previous_adapter) if args.previous_adapter else None
    report = {
        "settings": settings, "device": device, "torch_version": torch.__version__,
        "train_pairs": len(train_pairs), "eval_pairs": len(eval_pairs),
        "trainable_parameters": sum(p.numel() for p in translator.model.parameters() if p.requires_grad),
        "total_parameters": sum(p.numel() for p in translator.model.parameters()),
        "training_seconds": round(elapsed, 2), "training_loss": losses,
        "literal_check_summary": comparison, "comparison": details,
    }
    if previous_comparison is not None:
        report["previous_literal_check_summary"] = previous_comparison
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".training-", dir=args.output.parent) as staging:
        staged = Path(staging) / "result"
        staged.mkdir()
        save_file(adapter, staged / "classroom_adapter.safetensors")
        (staged / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        staged.rename(args.output)
    print(json.dumps(comparison, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
