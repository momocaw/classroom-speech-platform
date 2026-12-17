"""Compare the desktop translation engines on fixed general and course text."""

import argparse
import json
from pathlib import Path
from random import Random
import tarfile
from time import perf_counter

from .general_translation import open_translator
from .train_translation import compare_outputs, load_pairs
from .translation_core import LocalTranslator


ROOT = Path(__file__).resolve().parent


def flores_subset(archive: Path) -> tuple[list[int], list[str], list[str]]:
    from io import TextIOWrapper

    with tarfile.open(archive, "r:gz") as tar:
        members = {member.name.removeprefix("./"): member for member in tar.getmembers()}
        reference = []
        for language in ("eng_Latn", "zho_Hans"):
            member = f"flores200_dataset/devtest/{language}.devtest"
            with TextIOWrapper(tar.extractfile(members[member]), encoding="utf-8") as text:
                reference.append(text.read().splitlines())
    en, zh = reference
    if len(en) != 1012 or len(zh) != len(en):
        raise ValueError("需要原版 FLORES-200 devtest 的 1,012 条对齐句对")
    indices = sorted(Random(42).sample(range(len(en)), 64))
    return [i + 1 for i in indices], [en[i] for i in indices], [zh[i] for i in indices]


def main():
    import torch
    from sacrebleu.metrics import CHRF

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flores", type=Path, required=True)
    parser.add_argument("--model-root", type=Path, required=True)
    parser.add_argument("--adapter", type=Path,
                        default=ROOT / "runs" / "technical-pilot" / "classroom_adapter.safetensors")
    parser.add_argument("--llama-server", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.adapter.is_file():
        parser.error("请通过 --adapter 指定用于对照的本地第三轮适配权重")

    indices, en, zh = flores_subset(args.flores)
    suites = {
        name: load_pairs(ROOT / "data" / f"{name}.jsonl")
        for name in ("cross-course-eval", "technical-eval")
    }
    torch.set_num_threads(6)
    base = LocalTranslator(args.model_root / "opus-mt-en-zh", "cpu", args.adapter)
    flores_base = base.translate_many(en, course_terms=True)
    course_base = {
        name: base.translate_many([row["en"] for row in pairs], course_terms=True)
        for name, pairs in suites.items()
    }
    del base
    model = args.model_root / "Hy-MT2-1.8B-Q4_K_M.gguf"
    with open_translator(args.llama_server, model, gpu=True) as translator:
        translator.translate("The lecture will begin shortly.")
        start = perf_counter()
        flores_quality = [translator.translate(sentence) for sentence in en]
        gpu_seconds = perf_counter() - start
        print(f"GPU produced {len(en)} FLORES translations in {gpu_seconds:.2f}s", flush=True)
        course_quality = {
            name: [translator.translate(row["en"]) for row in pairs]
            for name, pairs in suites.items()
        }
    metric = CHRF(word_order=2)
    base_score = metric.corpus_score(flores_base, [zh]).score
    quality_score = metric.corpus_score(flores_quality, [zh]).score
    speed_subset = en[:12]
    timing = {}
    for gpu in (False, True):
        with open_translator(args.llama_server, model, gpu=gpu) as translator:
            translator.translate("The lecture will begin shortly.")
            start = perf_counter()
            for sentence in speed_subset:
                translator.translate(sentence)
            timing["vulkan" if gpu else "cpu"] = round(perf_counter() - start, 3)

    report = {
        "comparison": ["OPUS-MT round 3 with glossary", "Hy-MT2-1.8B Q4_K_M"],
        "flores_200": {
            "source": "https://github.com/facebookresearch/flores/tree/main/flores200",
            "split": "devtest",
            "seed": 42,
            "line_numbers_1_based": indices,
            "metric": str(metric.get_signature()),
            "baseline_chrf_plus_plus": round(base_score, 2),
            "quality_chrf_plus_plus": round(quality_score, 2),
        },
        "hy_mt2_warm_timing_seconds": {"sentences": len(speed_subset), **timing},
        "course_checks": {},
    }
    for name, pairs in suites.items():
        summary, details = compare_outputs(pairs, course_base[name], course_quality[name])
        report["course_checks"][name] = {"summary": summary, "items": details}
        print(name, summary, flush=True)
    print(report["flores_200"], timing, flush=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
