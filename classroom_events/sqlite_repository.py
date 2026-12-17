"""独立事件表，可与成员4知识卡表共处一个SQLite文件。"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .models import Event, Proposal


class ConcurrentUpdateError(ValueError):
    """数据已被另一操作修改，调用方应刷新后重试。"""


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


class SQLiteEventRepository:
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS classroom_event_records (
                    event_id TEXT PRIMARY KEY, course_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, data TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS classroom_event_course ON classroom_event_records(course_id);
                CREATE TABLE IF NOT EXISTS classroom_event_versions (
                    event_id TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(event_id, revision));
                CREATE TABLE IF NOT EXISTS classroom_event_proposals (
                    proposal_id TEXT PRIMARY KEY, course_id TEXT NOT NULL,
                    data TEXT NOT NULL, dismissed INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS classroom_event_applied (
                    proposal_id TEXT PRIMARY KEY, event_id TEXT NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES classroom_event_records(event_id));
            """)

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get(self, event_id: str) -> Event | None:
        with self.connection() as conn:
            row = conn.execute("SELECT data FROM classroom_event_records WHERE event_id=?", (event_id,)).fetchone()
        return Event.from_dict(json.loads(row[0])) if row else None

    def list_for_course(self, course_id: str) -> list[Event]:
        with self.connection() as conn:
            rows = conn.execute("SELECT data FROM classroom_event_records WHERE course_id=? ORDER BY event_id", (course_id,)).fetchall()
        return [Event.from_dict(json.loads(row[0])) for row in rows]

    def save(self, event: Event) -> None:
        data = encode(event.to_dict())
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT revision,data FROM classroom_event_records WHERE event_id=?", (event.event_id,)).fetchone()
            if row and row[1] == data:
                return
            if (row and event.revision != row[0] + 1) or (not row and event.revision != 0):
                raise ConcurrentUpdateError("日程版本已变化，请刷新后重试")
            if row:
                old = Event.from_dict(json.loads(row[1]))
                if old.course_id != event.course_id or not set(old.applied_proposals).issubset(event.applied_proposals):
                    raise ValueError("不能改变课程或丢失已应用提案")
            for proposal_id in event.applied_proposals:
                staged = conn.execute("SELECT dismissed,course_id FROM classroom_event_proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
                if staged and (staged[0] or staged[1] != event.course_id):
                    raise ConcurrentUpdateError("提案已忽略或所属课程不一致，请刷新")
                applied = conn.execute("SELECT event_id FROM classroom_event_applied WHERE proposal_id=?", (proposal_id,)).fetchone()
                if applied and applied[0] != event.event_id:
                    raise ConcurrentUpdateError("该提案已应用到其他日程")
            conn.execute("INSERT INTO classroom_event_records VALUES (?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET revision=excluded.revision,data=excluded.data",
                         (event.event_id, event.course_id, event.revision, data))
            conn.execute("INSERT INTO classroom_event_versions VALUES (?,?,?,?)",
                         (event.event_id, event.revision, data, datetime.now(timezone.utc).isoformat()))
            for proposal_id in event.applied_proposals:
                conn.execute("INSERT OR IGNORE INTO classroom_event_applied VALUES (?,?)", (proposal_id, event.event_id))

    def stage(self, proposals: list[Proposal], *, replace_source=None, course_id=None) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if replace_source:
                # Supersede pending candidates only. Never alter confirmed events.
                rows = conn.execute(
                    "SELECT p.data FROM classroom_event_proposals p "
                    "LEFT JOIN classroom_event_applied a USING(proposal_id) "
                    "WHERE p.course_id=? AND p.dismissed=0 AND a.event_id IS NULL",
                    (course_id,)).fetchall()
                for (data,) in rows:
                    old = Proposal.from_dict(json.loads(data))
                    if any(s.recording_id == replace_source.recording_id and
                           (s.transcript_revision_id != replace_source.transcript_revision_id
                            or s.recorded_at != replace_source.recorded_at) for s in old.sources):
                        conn.execute("UPDATE classroom_event_proposals SET dismissed=1 WHERE proposal_id=?",
                                     (old.proposal_id,))
            for proposal in proposals:
                existing = conn.execute("SELECT data FROM classroom_event_proposals WHERE proposal_id=?", (proposal.proposal_id,)).fetchone()
                data = encode(proposal.to_dict())
                if existing and existing[0] != data:
                    raise ValueError("同一提案ID的内容发生冲突，请使用新的转写版本")
                conn.execute("INSERT OR IGNORE INTO classroom_event_proposals(proposal_id,course_id,data) VALUES (?,?,?)",
                             (proposal.proposal_id, proposal.course_id, data))

    def get_proposal(self, proposal_id: str) -> Proposal:
        with self.connection() as conn:
            row = conn.execute("SELECT data FROM classroom_event_proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
        if not row:
            raise ValueError("提案不存在")
        return Proposal.from_dict(json.loads(row[0]))

    def proposal_status(self, proposal_id: str) -> str:
        with self.connection() as conn:
            row = conn.execute("SELECT p.dismissed,a.event_id FROM classroom_event_proposals p LEFT JOIN classroom_event_applied a USING(proposal_id) WHERE p.proposal_id=?", (proposal_id,)).fetchone()
        if not row:
            raise ValueError("提案不存在")
        return "applied" if row[1] else "dismissed" if row[0] else "pending"

    def list_proposals(self, course_id: str, status: str = "pending") -> list[Proposal]:
        clauses = {"pending": "a.event_id IS NULL AND p.dismissed=0", "applied": "a.event_id IS NOT NULL",
                   "dismissed": "a.event_id IS NULL AND p.dismissed=1", "all": "1=1"}
        if status not in clauses:
            raise ValueError("未知提案状态")
        with self.connection() as conn:
            rows = conn.execute("SELECT p.data FROM classroom_event_proposals p LEFT JOIN classroom_event_applied a USING(proposal_id) WHERE p.course_id=? AND " + clauses[status] + " ORDER BY p.rowid", (course_id,)).fetchall()
        return [Proposal.from_dict(json.loads(row[0])) for row in rows]

    def dismiss(self, proposal_id: str) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM classroom_event_applied WHERE proposal_id=?", (proposal_id,)).fetchone():
                raise ValueError("已确认提案不能忽略；请通过取消流程修改日程")
            cursor = conn.execute("UPDATE classroom_event_proposals SET dismissed=1 WHERE proposal_id=?", (proposal_id,))
            if cursor.rowcount == 0:
                raise ValueError("提案不存在")

    def history(self, event_id: str) -> list[Event]:
        with self.connection() as conn:
            rows = conn.execute("SELECT data FROM classroom_event_versions WHERE event_id=? ORDER BY revision", (event_id,)).fetchall()
        return [Event.from_dict(json.loads(row[0])) for row in rows]

    def backup(self, output: str | Path) -> Path:
        output = Path(output).resolve()
        if output == self.path:
            raise ValueError("备份路径不能与数据库相同")
        output.parent.mkdir(parents=True, exist_ok=True)
        # 独占新建目标，防止误覆盖已有数据库。
        with output.open("xb"):
            pass
        try:
            with self.connection() as source:
                destination = sqlite3.connect(output)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
        except Exception:
            output.unlink(missing_ok=True)
            raise
        return output
