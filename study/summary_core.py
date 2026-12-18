# Knowledge Card Generation and Segment Summarization Module

from study.evidence_selector import build_evidence_record


def summarize_segment(segment):
    return summarize_text(segment.text)


def summarize_text(text):
    """
    Extract the main knowledge topic as a concise title.
    Preserve the original classroom content.
    """

    import re

    text = text.strip()

    if not text:
        return {
            "title": "Untitled Knowledge",
            "content": text
        }

    # Extract the first sentence
    sentence = re.split(r"[.!?。！？]", text)[0].strip()

    # Remove introductory phrases
    prefixes = [
        "The key concept of ",
        "The key idea is ",
        "The key point is ",
        "Pay special attention to ",
        "Please remember that ",
        "It is important to understand that "
    ]

    for prefix in prefixes:
        if sentence.lower().startswith(prefix.lower()):
            sentence = sentence[len(prefix):].strip()
            break

    # Remove an initial article
    sentence = re.sub(
        r"^(the|a|an)\s+",
        "",
        sentence,
        flags=re.IGNORECASE
    )

    # Keep the main subject and remove the following explanation
    sentence = re.split(
        r"\s+(?:is|are|was|were|because|which|that)\b",
        sentence,
        maxsplit=1,
        flags=re.IGNORECASE
    )[0]

    title = sentence.strip(" ,:;.")

    if not title:
        title = "Untitled Knowledge"
    else:
        title = title[:1].upper() + title[1:]

    return {
        "title": title,
        "content": text
    }

def generate_knowledge_card(segment, result):
    """
    Generate a knowledge card from a TextSegment.
    """

    # Generate summarized content
    summary = summarize_segment(segment)

    # Build the original evidence record
    evidence = build_evidence_record(segment)

    card = {
        "card_id": f"CARD_{segment.segment_id}",
        "course_id": segment.course_id,
        "source_segment_id": segment.segment_id,
        "source_segment_ids": [segment.segment_id],
        "occurred_at": segment.occurred_at.isoformat(),

        # Summary information
        "title": summary["title"],
        "content": summary["content"],

        # Recognition information
        "category": result["label"],
        "reason": result["reason"],
        "method": result.get("method", "unknown"),

        # Original evidence
        "evidence": [evidence],

        "source_type": "classroom_transcript"
    }

    return card

def generate_knowledge_cards(segments, identify_function):
    """
    Identify classroom segments and generate important knowledge cards.
    """

    cards = []

    for segment in segments:
        result = identify_function(segment.text)

        if result["label"] == "important":
            card = generate_knowledge_card(segment, result)
            cards.append(card)

    return cards

def merge_knowledge_cards(cards):
    """
    Merge knowledge cards with exactly matching titles.

    Source segment IDs and evidence records are preserved.
    """

    merged_cards = {}

    for card in cards:
        title = card["title"]

        if title not in merged_cards:
            # Copy the first card for this topic
            merged_cards[title] = card.copy()

            # Copy lists to avoid modifying original cards
            merged_cards[title]["source_segment_ids"] = list(
                card.get("source_segment_ids", [])
            )

            merged_cards[title]["evidence"] = list(
                card.get("evidence", [])
            )

        else:
            # Merge source segment IDs
            for segment_id in card.get("source_segment_ids", []):
                if segment_id not in merged_cards[title]["source_segment_ids"]:
                    merged_cards[title]["source_segment_ids"].append(segment_id)

            # Merge evidence records without duplication
            existing_ids = {
                item["segment_id"]
                for item in merged_cards[title]["evidence"]
            }

            for item in card.get("evidence", []):
                if item["segment_id"] not in existing_ids:
                    merged_cards[title]["evidence"].append(item)
                    existing_ids.add(item["segment_id"])

    return list(merged_cards.values())
