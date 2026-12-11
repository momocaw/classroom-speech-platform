"""Fit and evaluate the edit decision model using the checked-in paired data."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from correction_core import MODEL_PATH, THRESHOLD, candidates, correct_text


DATASET = MODEL_PATH.with_name("pairs.tsv")


def gold_edits(row: dict) -> list[tuple[str, bool]]:
    """Align annotated text against the source and each allowed candidate edit."""
    source, target = row["source"], row["target"]
    paths = {0: []}
    previous_end = 0
    for edit in candidates(source, row["mode"]):
        next_paths = {}
        prefix = source[previous_end:edit.start]
        original = source[edit.start:edit.end]
        for position, labels in paths.items():
            for accepted, value in ((False, original), (True, edit.replacement)):
                fragment = prefix + value
                if target.startswith(fragment, position):
                    next_paths[position + len(fragment)] = labels + [(edit, accepted)]
        paths = next_paths
        previous_end = edit.end
    labels = paths.get(len(target) - len(source[previous_end:]))
    if labels is None or not target.endswith(source[previous_end:]):
        raise ValueError(f"{row['id']} 的训练目标无法由候选编辑生成。")
    if any(edit.protected and accepted for edit, accepted in labels):
        raise ValueError(f"{row['id']} 的训练目标涉及保护内容。")
    return [(edit.feature, accepted) for edit, accepted in labels if not edit.protected]


def train(rows: list[dict]) -> dict:
    counts = defaultdict(Counter)
    for row in rows:
        for feature, accepted in gold_edits(row):
            counts[feature][accepted] += 1
    scores = {
        feature: (counter[True] + 1) / (sum(counter.values()) + 2)
        for feature, counter in sorted(counts.items())
    }
    return {"version": 1, "scores": scores}


def evaluate(rows: list[dict], model: dict, method: str) -> dict:
    metrics = Counter(
        rows=len(rows), exact=0, needs_edit=0, corrected=0,
        should_keep=0, overcorrected=0, fact_rows=0, facts_kept=0,
    )
    for row in rows:
        source, target = row["source"], row["target"]
        if method == "raw":
            output = source
        else:
            output = correct_text(source, row["mode"], model=model, rules_only=method == "rules")
        metrics["exact"] += output == target
        if source != target:
            metrics["needs_edit"] += 1
            metrics["corrected"] += output == target
        else:
            metrics["should_keep"] += 1
            metrics["overcorrected"] += output != source
        if row["facts"]:
            metrics["fact_rows"] += 1
            position = 0
            for fact in row["facts"].split("|"):
                index = output.find(fact, position)
                if index == -1:
                    break
                position = index + len(fact)
            else:
                metrics["facts_kept"] += 1
    return dict(metrics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=MODEL_PATH)
    args = parser.parse_args()
    with args.data.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    splits = {key: [row for row in rows if row["split"] == key] for key in ("train", "validation", "test")}
    if any(not split for split in splits.values()) or sum(map(len, splits.values())) != len(rows):
        parser.error("数据应包含且仅包含 train、validation 和 test 三个分组。")
    if len({row["id"] for row in rows}) != len(rows):
        parser.error("样本 ID 必须唯一。")
    model = train(splits["train"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    report = {"splits": {key: len(value) for key, value in splits.items()}, "threshold": THRESHOLD}
    for split in ("validation", "test"):
        report[split] = {method: evaluate(splits[split], model, method) for method in ("raw", "rules", "trained")}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
