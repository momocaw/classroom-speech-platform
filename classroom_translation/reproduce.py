"""Repeat one OPUS-MT training experiment without replacing published weights."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys


RUNS = ("classroom-pilot", "open-course-pilot", "technical-pilot")
ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    run = RUNS[args.round - 1]
    report = ROOT / "classroom_translation" / "runs" / run / "report.json"
    original = json.loads(report.read_text(encoding="utf-8"))
    config = original["settings"]
    paths = config["train"]
    if isinstance(paths, str):
        paths = [paths]
    output = Path("runtime") / (run + datetime.now().strftime("-%Y%m%d-%H%M%S-%f"))
    cmd = [sys.executable, "-m", "classroom_translation.train_translation",
           "--model-dir", "models/opus-mt-en-zh", "--device", args.device,
           "--eval", config["eval"], "--output", str(output)]
    for path in paths:
        cmd.extend(("--train", path))
    if config.get("previous_adapter"):
        cmd.extend(("--previous-adapter", config["previous_adapter"]))
    for key in ("steps", "batch_size", "learning_rate", "seed", "threads"):
        cmd.extend(("--" + key.replace("_", "-"), str(config[key])))
    subprocess.run(cmd, cwd=ROOT, check=True)
    print("原实验词面检查", original["literal_check_summary"])
    print("本次实验目录", output)


if __name__ == "__main__":
    main()
