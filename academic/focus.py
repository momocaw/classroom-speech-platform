"""Sentence-level emphasis, evaluated on independently worded classroom examples."""
import csv
import json
import re
from functools import lru_cache
from pathlib import Path

from study.salience_core import load_labels, build_model
from . import entries, matches, DATA


DEFINITION = re.compile(
    r"\bdefinition of (?:an? |the )?([a-z0-9 -]{1,48}?) (?:is|means)\b"
    r"|\b(?:an? |the )([a-z][a-z -]{0,36}?) is (?:defined as|a pair of|a set of)\b"
    r"|([\u4e00-\u9fff]{2,12})的定义是", re.I)


def continuation(segments, index):
    """Return the next sentence fragment only for an unfinished definition at a touching cut."""
    if index+1 >= len(segments):
        return ""
    current, following = segments[index:index+2]
    last = re.split(r"[.!?。！？]", current["text"].strip())[-1]
    if not DEFINITION.search(last) or current.get("end_s") is None:
        return ""
    start, end = following.get("start_s"), following.get("end_s")
    if start is None or end is None or not current["start_s"] < start < end or start > current["end_s"] + .5:
        return ""
    fragment = re.match(r"[^.!?。！？\n]{1,180}[.!?。！？]", following["text"].strip())
    if not fragment or re.search(r"\b(?:submit|deadline|assignment|quiz|exam|homework)\b|作业|考试", fragment[0], re.I):
        return ""
    return fragment[0]


def training():
    x, y = load_labels(True)
    normal = ("Here is an example of {}.", "We mentioned {} earlier.",
              "Let's look at a diagram of {}.", "We will discuss {} later.")
    event = ("The quiz on {} starts tomorrow.", "Submit your assignment on {} by Monday.",
             "The report on {} is due this week.", "Our exam on {} will be held next Friday.")
    for i, row in enumerate(entries()):
        term = row["term"]
        x.extend((row["definition"], normal[i % 4].format(term), event[i % 4].format(term)))
        y.extend(("important", "normal", "event"))
    return x, y


@lru_cache(maxsize=1)
def classifier():
    return build_model(True).fit(*training())


def annotate(text):
    """Keep an exact excerpt for every result. Chinese and mixed sentences use existing rules."""
    from knowledge_cards import IMPORTANT_CUE, EVENT_CUE
    from study.salience_core import identify_salience
    for sentence in re.split(r"(?<=[.!?])\s+|(?<=[。！？])|\n+", text):
        sentence = sentence.strip()
        if not any(c.isalnum() for c in sentence):
            continue
        terms = matches(sentence)
        if EVENT_CUE.search(sentence) or re.search(
                r"\b(?:submit|deadline|quiz|assignment|exam|homework)\b|提交|作业|截止日期", sentence, re.I):
            label, reason = "event", "事务线索"
        elif DEFINITION.search(sentence):
            label, reason = "important", "定义句"
        elif IMPORTANT_CUE.search(sentence) or re.search(r"\bremember that\b", sentence, re.I):
            label, reason = "important", "课堂强调语"
        elif terms and not re.search(r"[\u3400-\u9fff]", sentence):
            model = classifier()
            probabilities = model.predict_proba([sentence])[0]
            i = int(probabilities.argmax())
            label, reason = str(model.classes_[i]), f"专业句分类 · 模型分值 {probabilities[i]:.0%}"
        else:
            info = identify_salience(sentence)
            label, reason = info["label"], info["reason"]
        yield sentence, terms, label, reason


def evaluate():
    base = build_model(True).fit(*load_labels(True))
    model = classifier()
    results = []
    with Path(__file__).with_name("focus_check.tsv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            field = row.pop("field")
            for label, text in row.items():
                results.append(dict(field=field, text=text, expected=label,
                                    base=base.predict([text])[0], trained=model.predict([text])[0],
                                    pipeline=next(annotate(text))[2]))
    summary = {name:sum(r[name] == r["expected"] for r in results)
               for name in ("base", "trained", "pipeline")}
    summary.update(test=len(results), train=len(training()[0]))
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "focus.json").write_text(json.dumps(dict(summary=summary, rows=results),
                                                ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    evaluate()
