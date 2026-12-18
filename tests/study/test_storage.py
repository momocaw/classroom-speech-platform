from study.storage import SQLiteKnowledgeCardRepository


def create_test_card():
    return {
        "card_id": "CARD_TEST",
        "course_id": "COURSE_TEST",
        "title": "速度计算公式",
        "content": "速度等于路程除以时间"
    }


def test_save_and_get_card(tmp_path):
    """测试新增和查询知识卡。"""
    db_path = str(tmp_path / "test_storage.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    card = create_test_card()
    repo.save(card)

    saved_card = repo.get("CARD_TEST")

    assert saved_card is not None
    assert saved_card["card_id"] == "CARD_TEST"
    assert saved_card["title"] == "速度计算公式"


def test_update_and_version_history(tmp_path):
    """测试修改知识卡及历史版本查询。"""
    db_path = str(tmp_path / "test_storage.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save(create_test_card())

    repo.update(
        "CARD_TEST",
        {"title": "速度的计算方法"}
    )

    updated_card = repo.get("CARD_TEST")

    assert updated_card["title"] == "速度的计算方法"

    version1 = repo.get_version("CARD_TEST", 1)
    version2 = repo.get_version("CARD_TEST", 2)

    assert version1["title"] == "速度计算公式"
    assert version2["title"] == "速度的计算方法"


def test_delete_card_preserves_history(tmp_path):
    """测试删除知识卡后仍然保留历史记录。"""
    db_path = str(tmp_path / "test_storage.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save(create_test_card())

    repo.update(
        "CARD_TEST",
        {"title": "速度的计算方法"}
    )

    repo.delete("CARD_TEST")

    # 当前知识卡应当不存在
    assert repo.get("CARD_TEST") is None

    # 删除操作对应的历史版本仍然保留
    version3 = repo.get_version("CARD_TEST", 3)

    assert version3 is not None
    assert version3["title"] == "速度的计算方法"
