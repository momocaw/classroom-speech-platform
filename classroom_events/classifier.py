"""Advisory classification only. Never write calendar entries from predictions."""
import csv
from functools import lru_cache
from pathlib import Path


def examples():
    with Path(__file__).with_name("lessons.tsv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            group = int(row.pop("lesson"))
            for label, text in row.items():
                yield group, text, label


@lru_cache(maxsize=1)
def model():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.pipeline import make_pipeline
    from sklearn.svm import LinearSVC
    x, y = zip(*[(text, label) for group, text, label in examples() if group <= 12])
    return make_pipeline(TfidfVectorizer(analyzer="char", ngram_range=(1, 5), sublinear_tf=True),
                         LinearSVC(random_state=42)).fit(x, y)


def classify(text):
    return str(model().predict([text])[0])


def evaluate():
    from datetime import datetime, timezone
    from .event_core import RuleEventExtractor
    from .models import TextSegment
    baseline = RuleEventExtractor(timezone.utc)
    rows = []
    for group, text, label in examples():
        if group <= 12:
            continue
        segment = TextSegment("lab", str(group), text, datetime(2026, 12, 1, tzinfo=timezone.utc))
        proposals = baseline.extract(segment)
        rows.append(dict(text=text, label=label, prediction=classify(text),
                         rule=proposals[0].kind if proposals else "non_event"))
    return dict(train=48, test=len(rows), **{
        key:sum(row[key] == row["label"] for row in rows) for key in ("prediction", "rule")
    }, rows=rows)
