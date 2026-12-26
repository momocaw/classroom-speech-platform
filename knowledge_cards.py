"""Member 4's salience baseline adapted to timestamped ASR results."""

from dataclasses import dataclass
from pathlib import Path
import re

from study.salience_core import identify_salience, train_salience_model
from study.summary_core import summarize_text
from academic import matches
from academic.focus import annotate, continuation, DEFINITION


EVENT_CUE = re.compile(
    r"截止日期|考试时间|上课时间|(?:考试|测验)安排|(?:提交|上传).{0,12}(?:作业|报告)"
    r"|\b(?:deadline|due date|exam date|exam time|submit (?:the |your )?(?:assignment|report)"
    r"|(?:assignment|report|project|homework|quiz|exam)\s+(?:is\s+)?(?:due(?!\s+to)|scheduled for))\b",
    re.IGNORECASE,
)
IMPORTANT_CUE = re.compile(
    r"非常重要|经常会考|考试的重点|重点|核心(?:公式|内容|概念)|特别注意|不能忽略|必须掌握|"
    r"非常关键|特别记住|\b(?:key (?:point|idea|formula|concept)|important to remember|"
    r"very important|must remember|pay (?:special |close )?attention)\b",
    re.IGNORECASE,
)
NORMAL_CUE = re.compile(r"例如|比如|帮助大家理解|我们来看|举个例子")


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
    spans_next: bool = False


def generate_knowledge_cards(
    transcript: dict, recording_id: str, revision_id: str
) -> list[KnowledgeCard]:
    """Select and merge exact excerpts within a single transcript revision."""
    grouped: dict[str, list[Evidence]] = {}
    reasons: dict[str, str] = {}
    joined = set()
    audio_path = Path(transcript["audio"])
    for index, segment in enumerate(transcript["segments"], start=1):
        original = segment["text"]
        text = original.strip()
        start, end = segment["start_s"], segment["end_s"]
        if not text or start is None or end is None or not 0 <= start < end:
            continue
        if matches(text) or DEFINITION.search(text):
            # Keep only the important sentences, never attach the glossary as a quotation.
            tail = continuation(transcript["segments"], index-1)
            if tail:
                text += " " + tail
            selected = [(sentence, terms, reason)
                        for sentence, terms, label, reason in annotate(text) if label == "important"]
            if not selected:
                continue
            text = " ".join(s[0] for s in selected)
            reason = selected[0][2]
            terms = list(dict.fromkeys(t["zh"] for s in selected for t in s[1]))
            if terms:
                reason += " · " + "、".join(terms)
            reasons.setdefault(text, reason)
            grouped.setdefault(text, []).append(Evidence(
                recording_id, revision_id, f"{revision_id}:{index}",
                audio_path, start, end, original,
            ))
            if tail and text.endswith(tail):
                joined.add(text)
                following = transcript["segments"][index]
                grouped[text].append(Evidence(
                    recording_id, revision_id, f"{revision_id}:{index+1}",
                    audio_path, following["start_s"], following["end_s"], following["text"],
                ))
                reasons[text] += " · 跨段定义，请核对两段录音"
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
        elif NORMAL_CUE.search(text):
            continue
        else:
            decision = identify_salience(text)
            if decision["label"] != "important":
                continue
            reason = decision["reason"]
        reasons.setdefault(text, reason)
        grouped.setdefault(text, []).append(Evidence(
            recording_id, revision_id, f"{revision_id}:{index}",
            audio_path, start, end, original,
        ))
    cards = []
    for text, evidence in grouped.items():
        title = summarize_text(text)["title"]
        if terms := matches(text):
            title = terms[0]["zh"] + "  " + terms[0]["term"]
        elif definition := DEFINITION.search(text):
            title = "定义  " + next(part for part in definition.groups() if part)
        if title == "Untitled Knowledge":
            title = text
        cards.append(KnowledgeCard(title if len(title) <= 32 else title[:32] + "…",
                                   text, reasons[text], tuple(evidence), text in joined))
    return cards
