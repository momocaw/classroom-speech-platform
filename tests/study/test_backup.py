import sqlite3

from study.storage import SQLiteKnowledgeCardRepository
from study.backup import backup_database, restore_database


def test_backup_and_restore_database(tmp_path):
    """测试数据库备份、数据恢复和历史版本恢复。"""

    # 1. 创建测试数据库
    db_path = str(tmp_path / "test.db")
    backup_path = str(tmp_path / "backup.db")
    restore_path = str(tmp_path / "restore.db")

    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save_course("COURSE_001", "计算机网络")

    card = {
        "card_id": "CARD_S001",
        "course_id": "COURSE_001",
        "title": "网络体系结构",
        "content": "计算机网络采用分层体系结构。"
    }

    repo.save(card)

    # 修改一次知识卡，产生第2个历史版本
    repo.update(
        "CARD_S001",
        {"title": "计算机网络体系结构"}
    )

    # 2. 备份数据库
    backup_database(db_path, backup_path)

    assert tmp_path.joinpath("backup.db").exists()

    # 3. 删除原始数据库中的知识卡和课程
    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM knowledge_cards")
        conn.execute("DELETE FROM courses")

    repo = SQLiteKnowledgeCardRepository(db_path)

    assert repo.get_course("COURSE_001") is None
    assert repo.get("CARD_S001") is None

    # 4. 恢复数据库到另一个文件
    restore_database(backup_path, restore_path)

    restored_repo = SQLiteKnowledgeCardRepository(restore_path)

    # 检查课程是否恢复
    restored_course = restored_repo.get_course("COURSE_001")

    assert restored_course is not None
    assert restored_course["course_name"] == "计算机网络"

    # 检查知识卡是否恢复
    restored_card = restored_repo.get("CARD_S001")

    assert restored_card is not None
    assert restored_card["title"] == "计算机网络体系结构"

    # 5. 检查历史版本是否恢复
    version1 = restored_repo.get_version("CARD_S001", 1)
    version2 = restored_repo.get_version("CARD_S001", 2)

    assert version1 is not None
    assert version1["title"] == "网络体系结构"

    assert version2 is not None
    assert version2["title"] == "计算机网络体系结构"
