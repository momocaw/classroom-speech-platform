"""Prepare bilingual pairs and local synthetic speech. No generated speech is Indian training data."""
import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import json
import argparse
from . import DATA, entries


def build():
    train, test = [], []
    for i, row in enumerate(entries()):
        term, zh = row["term"], row["zh"]
        for j, (en, cn) in enumerate((
            (row["definition"], row["translation"]),
            (f"The key concept here is {term}.", f"这里的核心概念是{zh}。"),
            (f"Let us review {term} in detail.", f"我们来详细回顾{zh}。"),
        )):
            train.append(dict(id=f"stem-{i}-{j}", recording_id="stem-train", en=en, zh=cn))
        test.append(dict(id=f"probe-{i}", recording_id="stem-test", en=row["probe"],
                         zh=zh, checks=[[zh]], field=row["field"], term=term))
    return train, test


def synthesize(rows, speaker):
    from win32com.client import Dispatch
    voice = Dispatch("SAPI.SpVoice")
    voice.Voice = voice.GetVoices("Language=409").Item(speaker)
    print(voice.Voice.GetDescription(), flush=True)
    for row in rows:
        path = DATA / (row["id"] + ".wav")
        stream = Dispatch("SAPI.SpFileStream")
        stream.Open(str(path), 3)
        voice.AudioOutputStream = stream
        voice.Speak(row["en"])
        stream.Close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speech", action="store_true")
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True, parents=True)
    train, test = build()
    for name, rows in (("train", train), ("test", test)):
        (DATA / (name+".jsonl")).write_text(
            "".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows), encoding="utf-8")
    if args.speech:
        synthesize([r for r in train if not r["id"].endswith("-2")], 0)
        synthesize(test, 1)


if __name__ == "__main__":
    main()
