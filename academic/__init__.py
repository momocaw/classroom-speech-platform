"""Shared course vocabulary. Keep terms separate from any verbatim transcript."""
import csv
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "academic"


def normalize(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


@lru_cache(maxsize=1)
def entries():
    with Path(__file__).with_name("terms.tsv").open(encoding="utf-8-sig", newline="") as f:
        return tuple(csv.DictReader(f, delimiter="\t"))


def matches(text, field=""):
    """Exact token sequences, treating typographic hyphens and spaces alike."""
    english = " " + normalize(text) + " "
    return [row for row in entries() if (not field or row["field"] == field)
            and (f" {normalize(row['term'])} " in english or row["zh"] in text)]

