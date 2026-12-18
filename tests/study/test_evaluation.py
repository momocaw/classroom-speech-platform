from study.sample_data import classroom_segments
from study.salience_core import identify_salience
from study.summary_core import generate_knowledge_cards
from study.evaluation import (
    evaluate_important_coverage,
    evaluate_source_support
)

def get_true_labels():
    return {
        "S001": "important",
        "S002": "normal",
        "S003": "important",
        "S004": "event",
        "S005": "important",
        "S006": "normal"
    }

def test_important_coverage():
    """测试重点覆盖率评测功能。"""
    result = evaluate_important_coverage(
        classroom_segments,
        identify_salience,
        get_true_labels()
    )

    assert result["important_total"] == 3
    assert result["important_detected"] == 3
    assert result["coverage_rate"] == 1.0

def test_source_support():
    """测试知识卡来源支持率评测功能。"""
    cards = generate_knowledge_cards(
        classroom_segments,
        identify_salience
    )

    result = evaluate_source_support(cards, classroom_segments)

    assert result["total_cards"] == 3
    assert result["supported_cards"] == 3
    assert result["support_rate"] == 1.0
