from study.sample_data import classroom_segments
from study.salience_core import identify_salience
from study.summary_core import (
    generate_knowledge_cards,
    generate_knowledge_card
)


def test_generate_knowledge_cards():
    """测试批量生成重点知识卡。"""
    cards = generate_knowledge_cards(
        classroom_segments,
        identify_salience
    )

    assert len(cards) == 3

    card_ids = [card["card_id"] for card in cards]

    assert "CARD_S001" in card_ids
    assert "CARD_S003" in card_ids
    assert "CARD_S005" in card_ids

    for card in cards:
        assert card["category"] == "important"
        assert card["title"]
        assert card["content"]
        assert card["reason"]
        assert card["evidence"]


def test_knowledge_card_source_traceability():
    """测试知识卡是否保留原始来源信息。"""
    segment = classroom_segments[0]
    result = identify_salience(segment.text)

    card = generate_knowledge_card(segment, result)

    assert card["course_id"] == segment.course_id
    assert card["source_segment_id"] == segment.segment_id
    assert card["occurred_at"] == segment.occurred_at.isoformat()

    evidence = card["evidence"][0]

    assert evidence["segment_id"] == segment.segment_id
    assert evidence["content"] == segment.text
    assert evidence["occurred_at"] == segment.occurred_at.isoformat()
