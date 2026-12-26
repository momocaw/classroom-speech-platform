"""Train the classroom classifier or validate an external JSONL corpus."""
import argparse
import json
from collections import Counter
from pathlib import Path

LABELS = {"assignment", "exam", "activity", "non_event"}


def validate_dataset(path: Path) -> dict[str, int]:
    counts = Counter()
    if not path.is_file():
        raise FileNotFoundError(path)
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError(f"第{index}行：样本必须为 JSON 对象")
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise ValueError(f"第{index}行：text 必须是非空字符串")
        if not isinstance(item.get("label"), str) or item["label"] not in LABELS:
            raise ValueError(f"第{index}行：未知 label")
        if not isinstance(item.get("recording_id"), str) or not item["recording_id"].strip():
            raise ValueError(f"第{index}行：需要 recording_id，以便按课堂划分数据集")
        counts[item["label"]] += 1
    if not counts:
        raise ValueError("数据集为空")
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, nargs="?")
    args = parser.parse_args()
    if args.dataset:
        result = {"mode": "validate_only", "counts": validate_dataset(args.dataset)}
    else:
        from .classifier import evaluate
        result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
