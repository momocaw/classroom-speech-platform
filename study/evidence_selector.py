# Evidence Selection and Traceability Module

def select_evidence(segments, keywords=None):
    """
    Select classroom evidence using keywords.

    Supports both Chinese and English text.
    English keyword matching is case-insensitive.
    """

    if keywords is None:
        keywords = []

    # Normalize keywords
    normalized_keywords = [
        keyword.strip().lower()
        for keyword in keywords
        if isinstance(keyword, str) and keyword.strip()
    ]

    evidence = []

    for segment in segments:
        text = segment.text

        # Keep all segments when no keywords are provided
        if not normalized_keywords:
            evidence.append(segment)
            continue

        normalized_text = text.lower()

        # Match any keyword
        matched = any(
            keyword in normalized_text
            for keyword in normalized_keywords
        )

        if matched:
            evidence.append(segment)

    return evidence

def build_evidence_record(segment):
    """
    Convert a TextSegment into a traceable evidence record.

    Original content and timezone-aware occurrence time are preserved.
    """

    return {
        "course_id": segment.course_id,
        "segment_id": segment.segment_id,
        "occurred_at": segment.occurred_at.isoformat(),
        "content": segment.text,
        "source_type": "classroom_transcript"
    }
