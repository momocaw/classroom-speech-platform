"""Member 4's salience baseline adapted to timestamped ASR results."""

from csv import DictReader
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re


EVENT_CUE = re.compile(
    r"截止日期|考试时间|上课时间|(?:考试|测验)安排|(?:提交|上传).{0,12}(?:作业|报告)"
    r"|\b(?:deadline|due date|exam date|exam time|submit (?:the |your )?(?:assignment|report))\b",
    re.IGNORECASE,
)
IMPORTANT_CUE = re.compile(
    r"非常重要|经常会考|考试的重点|重点|核心(?:公式|内容|概念)|特别注意|不能忽略|必须掌握|"
    r"非常关键|特别记住|\b(?:key (?:point|idea|formula|concept)|important to remember|"
    r"very important|must remember|pay (?:special |close )?attention)\b",
    re.IGNORECASE,
)
NORMAL_CUE = re.compile(r"例如|比如|帮助大家理解|我们来看|举个例子")
HAN = re.compile(r"[\u3400-\u9fff]")


@dataclass(frozen=True)
class Evidence:
    recording_id: str
    transcript_revision_id: str
    segment_id: str
    audio_path: Path
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class KnowledgeCard:
    title: str
    content: str
    reason: str
    evidence: tuple[Evidence, ...]


@lru_cache(maxsize=2)
def train_salience_model(english=False):
    """Fit the selected TF-IDF/logistic baseline using Member 4's labels."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    labels = "study/labeled_data.csv" if english else "salience_labels.csv"
    with (Path(__file__).parent / labels).open(encoding="utf-8-sig", newline="") as file:
        rows = list(DictReader(file))
    model = make_pipeline(
        (TfidfVectorizer(ngram_range=(1, 2), stop_words="english") if english
         else TfidfVectorizer(analyzer="char", ngram_range=(1, 2))),
        LogisticRegression(max_iter=1000, class_weight="balanced"),
    )
    return model.fit([row["text"] for row in rows], [row["label"] for row in rows])


def generate_knowledge_cards(
    transcript: dict, recording_id: str, revision_id: str
) -> list[KnowledgeCard]:
    """Select and merge exact excerpts within a single transcript revision."""
    grouped: dict[str, list[Evidence]] = {}
    reasons: dict[str, str] = {}
    audio_path = Path(transcript["audio"])
    for index, segment in enumerate(transcript["segments"], start=1):
        original = segment["text"]
        text = original.strip()
        start, end = segment["start_s"], segment["end_s"]
        if not text or start is None or end is None or not 0 <= start < end:
            continue
        if EVENT_CUE.search(text):
            # A single ASR chunk can contain both a definition and an assignment.
            sentences = re.split(r"(?<=[.!?])\s+|(?<=[。！？])", text)
            text = " ".join(s.strip() for s in sentences if not EVENT_CUE.search(s)).strip()
            if not text:
                continue
        cue = IMPORTANT_CUE.search(text)
        if cue:
            reason = f"重点提示词「{cue.group()}」"
        elif not NORMAL_CUE.search(text) and HAN.search(text):
            if train_salience_model().predict([text])[0] != "important":
                continue
            reason = "中文重点分类模型判定，待核对"
        elif re.search(r"[a-zA-Z]", text):
            model = train_salience_model(english=True)
            probabilities = dict(zip(model.classes_, model.predict_proba([text])[0]))
            if probabilities["important"] < 0.60:
                continue
            reason = "英文重点分类模型判定，待核对"
        else:
            continue
        reasons.setdefault(text, reason)
        grouped.setdefault(text, []).append(Evidence(
            recording_id, revision_id, f"{revision_id}:{index}",
            audio_path, start, end, original,
        ))
    return [
        KnowledgeCard(text if len(text) <= 32 else text[:32] + "…", text, reasons[text], tuple(evidence))
        for text, evidence in grouped.items()
    ]
