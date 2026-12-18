"""Reproduce member 4's English salience experiment using the desktop feature pipeline."""
import argparse
from collections import Counter
from pathlib import Path

import joblib
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.naive_bayes import MultinomialNB

from .salience_core import build_model, load_labels

LABELS = ["important", "normal", "event"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runtime/salience_model.pkl"))
    options = parser.parse_args()
    texts, labels = load_labels(english=True)
    if set(labels) != set(LABELS):
        raise ValueError(f"Expected labels: {LABELS}")
    print("Samples:", Counter(labels))
    train_x, test_x, train_y, test_y = train_test_split(
        texts, labels, test_size=0.2, random_state=42, stratify=labels)
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    candidates = {"LogisticRegression": build_model(True),
                  "MultinomialNB": build_model(True, MultinomialNB())}
    scores = {}
    for name, model in candidates.items():
        folds = cross_val_score(model, train_x, train_y, cv=cv, scoring="accuracy")
        scores[name] = folds.mean()
        predictions = model.fit(train_x, train_y).predict(test_x)
        print(f"{name}: CV {folds.mean():.4f} ± {folds.std():.4f}, "
              f"test {accuracy_score(test_y, predictions):.4f}")
        print(classification_report(test_y, predictions, labels=LABELS, zero_division=0))
        print(confusion_matrix(test_y, predictions, labels=LABELS))
    selected = max(scores, key=scores.get)
    options.output.parent.mkdir(exist_ok=True, parents=True)
    joblib.dump(candidates[selected].fit(texts, labels), options.output)
    print("Selected by cross-validation:", selected, options.output)


if __name__ == "__main__":
    main()
