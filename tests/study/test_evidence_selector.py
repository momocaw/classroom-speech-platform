from study.sample_data import classroom_segments
from study.evidence_selector import (
    select_evidence,
    build_evidence_record
)


def test_select_evidence():
    """测试根据关键词筛选课堂片段。"""
    evidence = select_evidence(
        classroom_segments,
        keywords=["速度", "公式"]
    )

    assert len(evidence) == 1
    assert evidence[0].segment_id == "S003"


def test_build_evidence_record():
    """测试生成证据记录。"""
    segment = classroom_segments[2]

    record = build_evidence_record(segment)

    assert record["course_id"] == segment.course_id
    assert record["segment_id"] == segment.segment_id
    assert record["occurred_at"] == segment.occurred_at.isoformat()
    assert record["content"] == segment.text
    assert record["source_type"] == "classroom_transcript"
