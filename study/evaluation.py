def evaluate_important_coverage(segments, identify_function, true_labels):
    """
    计算重点覆盖率。

    参数：
        segments：课堂片段列表
        identify_function：重点识别函数
        true_labels：人工标注结果，格式为
                     {segment_id: label}

    返回：
        人工标注为 important 的片段中，
        被模型正确识别为 important 的比例。
    """

    important_total = 0
    important_detected = 0

    for segment in segments:
        true_label = true_labels.get(segment.segment_id)

        if true_label != "important":
            continue

        important_total += 1

        result = identify_function(segment.text)

        if result["label"] == "important":
            important_detected += 1

    coverage = (
        important_detected / important_total
        if important_total > 0
        else 0
    )

    return {
        "important_total": important_total,
        "important_detected": important_detected,
        "coverage_rate": coverage
    }


def evaluate_source_support(cards, segments):
    """
    计算知识卡来源支持率。

    检查每张知识卡是否具有能够对应到
    原始课堂片段的证据记录。
    """

    segment_map = {
        segment.segment_id: segment
        for segment in segments
    }

    total_cards = len(cards)
    supported_cards = 0

    for card in cards:
        evidence_list = card.get("evidence", [])

        has_valid_evidence = False

        for evidence in evidence_list:
            segment_id = evidence.get("segment_id")

            if segment_id not in segment_map:
                continue

            source = segment_map[segment_id]

            if (
                evidence.get("course_id") == source.course_id
                and evidence.get("content") == source.text
                and evidence.get("occurred_at")
                == source.occurred_at.isoformat()
            ):
                has_valid_evidence = True
                break

        if has_valid_evidence:
            supported_cards += 1

    support_rate = (
        supported_cards / total_cards
        if total_cards > 0
        else 0
    )

    return {
        "total_cards": total_cards,
        "supported_cards": supported_cards,
        "support_rate": support_rate
    }
