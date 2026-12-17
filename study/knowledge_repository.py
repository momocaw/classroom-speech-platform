
from typing import Protocol

class KnowledgeCardRepository(Protocol):
    """知识卡存储接口。"""

    def save(self, card: dict) -> None:
        """新增知识卡。"""
        ...

    def update(self, card_id: str, updates: dict) -> None:
        """修改知识卡。"""
        ...

    def get(self, card_id: str) -> dict | None:
        """根据编号查询知识卡。"""
        ...

    def delete(self, card_id: str) -> None:
        """删除知识卡。"""
        ...

    def get_version(
        self,
        card_id: str,
        version_number: int
    ) -> dict | None:
        """查询指定历史版本。"""
        ...

    def list_for_course(self, course_id: str) -> list[dict]:
        """查询某门课程的全部知识卡。"""
        ...

class CourseRepository(Protocol):
    """课程记录存储接口。"""

    def save_course(self, course_id: str, course_name: str) -> None:
        """新增课程。"""
        ...

    def get_course(self, course_id: str) -> dict | None:
        """查询单门课程。"""
        ...

    def list_courses(self) -> list[dict]:
        """查询全部课程。"""
        ...

    def update_course(self, course_id: str, course_name: str) -> None:
        """修改课程名称。"""
        ...

    def delete_course(self, course_id: str) -> None:
        """删除课程。"""
        ...