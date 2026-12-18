from study.summary_core import merge_knowledge_cards


def create_test_cards():
    """构造两张主题相同的测试知识卡。"""
    return [
        {
            "card_id": "CARD_S003",
            "course_id": "COURSE_001",
            "title": "速度计算公式",
            "content": "速度等于路程除以时间。",
            "category": "important",
            "source_segment_ids": ["S003"],
            "evidence": [
                {
                    "course_id": "COURSE_001",
                    "segment_id": "S003",
                    "content": "这里的核心公式是：速度等于路程除以时间。"
                }
            ]
        },
        {
            "card_id": "CARD_S007",
            "course_id": "COURSE_001",
            "title": "速度计算公式",
            "content": "速度的计算需要使用路程除以时间。",
            "category": "important",
            "source_segment_ids": ["S007"],
            "evidence": [
                {
                    "course_id": "COURSE_001",
                    "segment_id": "S007",
                    "content": "计算速度时，需要用路程除以时间。"
                }
            ]
        }
    ]


def test_merge_same_title_cards():
    """测试相同主题的知识卡能否合并。"""
    cards = create_test_cards()

    merged_cards = merge_knowledge_cards(cards)

    assert len(merged_cards) == 1

    merged = merged_cards[0]

    assert merged["title"] == "速度计算公式"
    assert set(merged["source_segment_ids"]) == {"S003", "S007"}

    evidence_ids = {
        item["segment_id"] for item in merged["evidence"]
    }
    assert evidence_ids == {"S003", "S007"}


def test_different_title_cards_are_not_merged():
    """测试不同主题的知识卡不会被合并。"""
    cards = create_test_cards()

    cards[1]["title"] = "路程计算公式"

    merged_cards = merge_knowledge_cards(cards)

    assert len(merged_cards) == 2
