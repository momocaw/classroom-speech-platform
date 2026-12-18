from study.storage import SQLiteKnowledgeCardRepository


def test_save_and_get_course(tmp_path):
    """测试新增和查询课程。"""
    db_path = str(tmp_path / "test_courses.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save_course("COURSE_001", "计算机网络")

    course = repo.get_course("COURSE_001")

    assert course is not None
    assert course["course_id"] == "COURSE_001"
    assert course["course_name"] == "计算机网络"


def test_list_courses(tmp_path):
    """测试查询全部课程。"""
    db_path = str(tmp_path / "test_courses.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save_course("COURSE_001", "计算机网络")
    repo.save_course("COURSE_002", "数据结构")

    courses = repo.list_courses()

    assert len(courses) == 2
    course_ids = {course["course_id"] for course in courses}

    assert course_ids == {"COURSE_001", "COURSE_002"}


def test_update_course(tmp_path):
    """测试修改课程名称。"""
    db_path = str(tmp_path / "test_courses.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save_course("COURSE_001", "计算机网络")
    repo.update_course("COURSE_001", "计算机网络课程")

    course = repo.get_course("COURSE_001")

    assert course["course_name"] == "计算机网络课程"


def test_delete_course(tmp_path):
    """测试删除课程。"""
    db_path = str(tmp_path / "test_courses.db")
    repo = SQLiteKnowledgeCardRepository(db_path)

    repo.save_course("COURSE_001", "计算机网络")
    repo.delete_course("COURSE_001")

    assert repo.get_course("COURSE_001") is None
