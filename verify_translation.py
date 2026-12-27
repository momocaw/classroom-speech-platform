"""Score bilingual terms per clip against English reference cues, never against the hypothesis."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
from time import monotonic
from unittest.mock import patch

from classroom_translation.integration import engine, lines_from, translate_rows, review_reason

# Word boundaries are on the source side. Allow common Chinese equivalents.
TERMS = {
    "math": {
        r"linear algebra": "线性代数",
        r"equations?": "方程|等式",
        r"unknowns?": "未知数|未知量|未知变量",
        r"matri(?:x|ces)": "矩阵",
        r"columns?": "列|纵栏",
        r"rows?": "行",
        r"vectors?": "向量|矢量",
        r"origin": "原点",
        r"coordinates?": "坐标",
        r"linear combinations?": "线性组合",
        r"plane": "平面",
        r"parallel": "平行",
    },
    "econ": {
        r"microeconomics": "微观经济",
        r"scarcity": "稀缺|匮乏|短缺",
        r"constrained optimization": "约束优化|有约束的优化|受限优化",
        r"opportunity costs?": "机会成本",
        r"supply": "供给|供应|供需|供求",
        r"demand": "需求|供需|供求",
        r"markets?": "市场",
        r"prices?": "价格|价钱|定价|售价",
        r"buyers?": "买家|买方|购买者",
        r"sellers?": "卖家|卖方|销售者|卖主",
        r"equilibrium": "均衡|平衡",
        r"models?": "模型|模式",
    },
}


def score(course, samples):
    hits = total = spoken = 0
    for row in samples:
        checks = []
        for term, zh in TERMS[course].items():
            pattern = r"\b(?:" + term + r")\b"
            if re.search(pattern, row["ref"], re.I):
                total += 1
                spoken += bool(re.search(pattern, row["hyp"], re.I))
                match = bool(re.search(zh, "".join(row["translations"])))
                hits += match
                checks.append([term, match])
        row["checks"] = checks
    return dict(hits=hits, total=total, source_retained=spoken)


def run(folder, names, baseline=False, holdout=False):
    start = monotonic()
    with engine("hy-gpu", lambda: False) as translate:
        @contextmanager
        def reuse(*_):
            yield translate
        with patch("classroom_translation.integration.engine", reuse):
            for name in names:
                prefix = name + ("-holdout" if holdout else "")
                output = folder / (prefix + ("-baseline.json" if baseline else "-mt.json"))
                path = folder / (name+".json" if name == "long" else prefix+"-scores.json")
                samples = json.loads(path.read_text(encoding="utf-8"))
                if name == "long":
                    samples = [samples]
                else:
                    assert len(samples) == (6 if holdout else 30)
                for i, sample in enumerate(samples):
                    sample.setdefault("duration_s", sample["segments"][-1]["end_s"])
                    rows = lines_from(sample)
                    def progress(index, total):
                        if index % 10 == 0:
                            print(name, index, total, round(monotonic()-start), flush=True)
                    result, raw, count = translate_rows(rows, "hy-gpu", {}, progress, lambda: False,
                                                        use_context=not baseline)
                    assert len(result) == len(rows) and all(r.chinese for r in result)
                    sample["translations"] = [r.chinese for r in result]
                    sample["review"] = [review_reason(r) for r in result]
                    if (i+1) % 5 == 0:
                        print(name, i+1, round(monotonic()-start), flush=True)
                    output.write_text(json.dumps(samples[:i+1], ensure_ascii=False), encoding="utf-8")
                if name != "long":
                    print(name, score(name, samples), flush=True)
                    output.write_text(json.dumps(samples, ensure_ascii=False), encoding="utf-8")
                print(name, sum(len(s["translations"]) for s in samples), round(monotonic()-start), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--names", nargs="+", choices=["math", "econ", "long"])
    parser.add_argument("--holdout", action="store_true", help="使用另取的两门课共 12 段")
    parser.add_argument("--baseline", action="store_true", help="Use the same model without cross-segment prompts")
    args = parser.parse_args()
    names = args.names or (["math", "econ"] if args.holdout else ["long", "math", "econ"])
    if args.holdout and "long" in names:
        parser.error("--holdout 与 long 不能同时使用")
    run(args.folder, names, args.baseline, args.holdout)
