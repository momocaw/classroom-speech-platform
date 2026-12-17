
import sqlite3
import json
from datetime import datetime, timezone
from contextlib import contextmanager

from .knowledge_repository import KnowledgeCardRepository


class SQLiteKnowledgeCardRepository(KnowledgeCardRepository):
    """使用 SQLite 管理课程记录和知识卡。"""

    def __init__(self, db_path="knowledge_cards.db"):
        self.db_path = db_path
        self._active = None
        self._create_table()

    @contextmanager
    def transaction(self):
        """Commit all cards for one transcript revision, or none."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._active = conn
            try:
                yield
            finally:
                self._active = None

    @contextmanager
    def _connection(self):
        """管理数据库连接，确保使用后关闭。"""
        if self._active is not None:
            yield self._active
            return
        conn = sqlite3.connect(self.db_path)

        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _create_table(self):
        """创建课程、知识卡和历史版本数据表。"""

        with self._connection() as conn:

            # 课程记录表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS courses (
                    course_id TEXT PRIMARY KEY,
                    course_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

            # 当前知识卡表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS knowledge_cards (
                    card_id TEXT PRIMARY KEY,
                    course_id TEXT NOT NULL,
                    card_data TEXT NOT NULL
                )
            """)

            # 知识卡历史版本表
            conn.execute("""
                CREATE TABLE IF NOT EXISTS knowledge_card_versions (
                    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_id TEXT NOT NULL,
                    course_id TEXT NOT NULL,
                    version_number INTEGER NOT NULL,
                    operation TEXT NOT NULL,
                    card_data TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(card_id, version_number)
                )
            """)

            # 为已有知识卡建立初始版本
            rows = conn.execute("""
                SELECT card_id, course_id, card_data
                FROM knowledge_cards
            """).fetchall()

            for card_id, course_id, card_data in rows:

                existing = conn.execute("""
                    SELECT COUNT(*)
                    FROM knowledge_card_versions
                    WHERE card_id = ?
                """, (card_id,)).fetchone()[0]

                if existing == 0:
                    conn.execute("""
                        INSERT INTO knowledge_card_versions
                        (
                            card_id,
                            course_id,
                            version_number,
                            operation,
                            card_data,
                            created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        card_id,
                        course_id,
                        1,
                        "initial",
                        card_data,
                        datetime.now(timezone.utc).isoformat()
                    ))

    # ==============================
    # 一、课程记录管理
    # ==============================

    def save_course(self, course_id: str, course_name: str) -> None:
        """新增课程记录。"""

        if not course_id.strip():
            raise ValueError("课程编号不能为空")

        if not course_name.strip():
            raise ValueError("课程名称不能为空")

        created_at = datetime.now(timezone.utc).isoformat()

        with self._connection() as conn:

            existing = conn.execute("""
                SELECT course_id
                FROM courses
                WHERE course_id = ?
            """, (course_id,)).fetchone()

            if existing:
                raise ValueError(f"课程 {course_id} 已存在")

            conn.execute("""
                INSERT INTO courses
                (course_id, course_name, created_at)
                VALUES (?, ?, ?)
            """, (course_id, course_name, created_at))

    def get_course(self, course_id: str) -> dict | None:
        """根据课程编号查询课程记录。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT course_id, course_name, created_at
                FROM courses
                WHERE course_id = ?
            """, (course_id,)).fetchone()

        if row is None:
            return None

        return {
            "course_id": row[0],
            "course_name": row[1],
            "created_at": row[2]
        }

    def list_courses(self) -> list[dict]:
        """查询全部课程记录。"""

        with self._connection() as conn:

            rows = conn.execute("""
                SELECT course_id, course_name, created_at
                FROM courses
                ORDER BY created_at
            """).fetchall()

        return [
            {
                "course_id": row[0],
                "course_name": row[1],
                "created_at": row[2]
            }
            for row in rows
        ]

    def update_course(self, course_id: str, course_name: str) -> None:
        """修改课程名称。"""

        if not course_name.strip():
            raise ValueError("课程名称不能为空")

        with self._connection() as conn:

            cursor = conn.execute("""
                UPDATE courses
                SET course_name = ?
                WHERE course_id = ?
            """, (course_name, course_id))

            if cursor.rowcount == 0:
                raise ValueError(f"课程 {course_id} 不存在")

    def delete_course(self, course_id: str) -> None:
        """删除课程记录；存在知识卡时禁止删除。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT course_id
                FROM courses
                WHERE course_id = ?
            """, (course_id,)).fetchone()

            if row is None:
                raise ValueError(f"课程 {course_id} 不存在")

            card_count = conn.execute("""
                SELECT COUNT(*)
                FROM knowledge_cards
                WHERE course_id = ?
            """, (course_id,)).fetchone()[0]

            if card_count > 0:
                raise ValueError("该课程仍有关联知识卡，不能删除")

            conn.execute("""
                DELETE FROM courses
                WHERE course_id = ?
            """, (course_id,))

    # ==============================
    # 二、知识卡新增
    # ==============================

    def save(self, card: dict) -> None:
        """新增知识卡，并保存第1版历史记录。"""

        card_data = json.dumps(card, ensure_ascii=False)

        with self._connection() as conn:

            existing = conn.execute("""
                SELECT card_id
                FROM knowledge_cards
                WHERE card_id = ?
            """, (card["card_id"],)).fetchone()

            if existing:
                raise ValueError(f"知识卡 {card['card_id']} 已存在")

            conn.execute("""
                INSERT INTO knowledge_cards
                (card_id, course_id, card_data)
                VALUES (?, ?, ?)
            """, (
                card["card_id"],
                card["course_id"],
                card_data
            ))

            conn.execute("""
                INSERT INTO knowledge_card_versions
                (
                    card_id,
                    course_id,
                    version_number,
                    operation,
                    card_data,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                card["card_id"],
                card["course_id"],
                1,
                "create",
                card_data,
                datetime.now(timezone.utc).isoformat()
            ))

    # ==============================
    # 三、知识卡修改
    # ==============================

    def update(self, card_id: str, updates: dict) -> None:
        """修改知识卡，并保存新的历史版本。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT card_data
                FROM knowledge_cards
                WHERE card_id = ?
            """, (card_id,)).fetchone()

            if row is None:
                raise ValueError(f"知识卡 {card_id} 不存在")

            if "card_id" in updates or "course_id" in updates:
                raise ValueError("不能修改卡片编号或所属课程")

            card = json.loads(row[0])
            card.update(updates)

            card_data = json.dumps(card, ensure_ascii=False)

            version_number = conn.execute("""
                SELECT MAX(version_number)
                FROM knowledge_card_versions
                WHERE card_id = ?
            """, (card_id,)).fetchone()[0]

            next_version = (version_number or 0) + 1

            conn.execute("""
                UPDATE knowledge_cards
                SET card_data = ?
                WHERE card_id = ?
            """, (card_data, card_id))

            conn.execute("""
                INSERT INTO knowledge_card_versions
                (
                    card_id,
                    course_id,
                    version_number,
                    operation,
                    card_data,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                card_id,
                card["course_id"],
                next_version,
                "update",
                card_data,
                datetime.now(timezone.utc).isoformat()
            ))

    # ==============================
    # 四、知识卡历史版本查询
    # ==============================

    def get_version(self, card_id: str, version_number: int) -> dict | None:
        """根据知识卡编号和版本号查询历史内容。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT card_data
                FROM knowledge_card_versions
                WHERE card_id = ? AND version_number = ?
            """, (card_id, version_number)).fetchone()

        return json.loads(row[0]) if row else None

    # ==============================
    # 五、知识卡删除
    # ==============================

    def delete(self, card_id: str) -> None:
        """删除当前知识卡，但保留全部历史版本。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT course_id, card_data
                FROM knowledge_cards
                WHERE card_id = ?
            """, (card_id,)).fetchone()

            if row is None:
                raise ValueError(f"知识卡 {card_id} 不存在")

            course_id, card_data = row

            version_number = conn.execute("""
                SELECT MAX(version_number)
                FROM knowledge_card_versions
                WHERE card_id = ?
            """, (card_id,)).fetchone()[0]

            next_version = (version_number or 0) + 1

            conn.execute("""
                INSERT INTO knowledge_card_versions
                (
                    card_id,
                    course_id,
                    version_number,
                    operation,
                    card_data,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                card_id,
                course_id,
                next_version,
                "delete",
                card_data,
                datetime.now(timezone.utc).isoformat()
            ))

            conn.execute("""
                DELETE FROM knowledge_cards
                WHERE card_id = ?
            """, (card_id,))

    # ==============================
    # 六、知识卡查询
    # ==============================

    def get(self, card_id: str) -> dict | None:
        """根据编号查询知识卡。"""

        with self._connection() as conn:

            row = conn.execute("""
                SELECT card_data
                FROM knowledge_cards
                WHERE card_id = ?
            """, (card_id,)).fetchone()

        return json.loads(row[0]) if row else None

    def list_for_course(self, course_id: str) -> list[dict]:
        """查询指定课程的全部知识卡。"""

        with self._connection() as conn:

            rows = conn.execute("""
                SELECT card_data
                FROM knowledge_cards
                WHERE course_id = ?
            """, (course_id,)).fetchall()

        return [
            json.loads(row[0])
            for row in rows
        ]
