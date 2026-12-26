"""Persistence shared by the knowledge and event views of one signed-in user."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from contextlib import closing
from datetime import datetime, timedelta
import sqlite3

from knowledge_cards import KnowledgeCard, Evidence
from .storage import SQLiteKnowledgeCardRepository


def recording_key(identity):
    return sha256(identity.encode("utf-8")).hexdigest()


class StudyWorkspace:
    def __init__(self, auth, token):
        self.auth, self.token = auth, token
        owner = auth.account(token).id
        self.folder = auth.path.parent / "study" / str(owner)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.database = self.folder / "study.sqlite3"
        self.repo = SQLiteKnowledgeCardRepository(self.database)

    def courses(self):
        self.auth.account(self.token)
        return [row["course_id"] for row in self.repo.list_courses()]

    def register(self, course):
        self.auth.account(self.token)
        if not self.repo.get_course(course):
            self.repo.save_course(course, course)

    def upcoming(self, now):
        """Return only confirmed items due within 48 hours, plus today/tomorrow all-day items."""
        from classroom_events.models import Event
        import json
        self.auth.account(self.token)
        with closing(sqlite3.connect(self.database)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                              "AND name='classroom_event_records'").fetchone():
                return []
            rows = db.execute("SELECT data FROM classroom_event_records")
            events = [Event.from_dict(json.loads(row[0])) for row in rows]
        pending = []
        for event in events:
            if event.status != "confirmed":
                continue
            if event.starts_at:
                if now <= event.starts_at <= now + timedelta(hours=48):
                    pending.append(event)
            elif now.date() <= event.event_date <= now.date() + timedelta(days=1):
                pending.append(event)
        return sorted(pending, key=lambda e: e.starts_at or datetime.combine(
            e.event_date, datetime.min.time(), tzinfo=now.tzinfo))

    def snapshot(self):
        """Create a new per-account SQLite snapshot, without account credentials."""
        from .backup import backup_database
        owner = self.auth.account(self.token).id
        path = self.folder / "snapshots" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".sqlite3")
        backup_database(self.database, path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshot_owner(id INTEGER PRIMARY KEY)")
            db.execute("INSERT OR IGNORE INTO snapshot_owner VALUES (?)", (owner,))
        return path

    def restore_snapshot(self, path):
        """Validate scope and integrity before replacing this user's learning records."""
        owner = self.auth.account(self.token).id
        path = path.resolve(strict=True)
        if path.parent != (self.folder / "snapshots").resolve() or path.suffix != ".sqlite3":
            raise ValueError("请选择当前账号的快照文件。")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
            if src.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("备份文件损坏。")
            if src.execute("SELECT id FROM snapshot_owner").fetchall() != [(owner,)]:
                raise ValueError("备份与当前账号不匹配。")
            src.execute("SELECT course_id FROM courses LIMIT 1")
            src.execute("SELECT card_id FROM knowledge_cards LIMIT 1")
            self.snapshot()
            with closing(sqlite3.connect(self.database)) as target:
                src.backup(target)

    def sync_cards(self, course, recording, revision, cards, subtitles):
        self.auth.account(self.token)
        with self.repo.transaction():
            self.register(course)
            existing = {c["card_id"]: c for c in self.repo.list_for_course(course)
                        if c["recording"] == recording}
            for card in cards:
                first = card.evidence[0]
                index = first.segment_id.rsplit(":", 1)[-1]
                key = recording_key(f"{course}\0{recording}\0{index}")
                old = existing.pop(key, None)
                payload = asdict(card)
                payload["evidence"] = [
                    {**asdict(e), "audio_path": str(e.audio_path)} for e in card.evidence]
                translation = subtitles.get(index, "")
                if card.spans_next and len(card.evidence) >= 2:
                    next_index = card.evidence[1].segment_id.rsplit(":", 1)[-1]
                    translation = " ".join(filter(None, (translation, subtitles.get(next_index, ""))))
                if old and old["revision"] == revision and not translation:
                    translation = old.get("translation", "")
                payload.update(recording=recording, revision=revision, active=True,
                               translation=translation)
                if old is None:
                    self.repo.save(dict(card_id=key, course_id=course, **payload))
                elif any(old.get(k) != v for k, v in payload.items()):
                    self.repo.update(key, payload)
            for key, previous in existing.items():
                if previous["active"]:
                    self.repo.update(key, {"active": False})

    def cards(self, course, recording=None, revision=None):
        self.auth.account(self.token)
        cards = []
        for item in self.repo.list_for_course(course):
            if not item["active"]:
                continue
            note = item["reason"]
            if item["recording"] == recording and item["revision"] != revision:
                note += " · 原文已修订，请重新生成"
            evidence = tuple(Evidence(**{**row, "audio_path": Path(row["audio_path"])})
                             for row in item["evidence"])
            text = item["content"]
            if item.get("translation") and item["translation"] != text:
                text += "\n原片段译文  " + item["translation"]
            cards.append(KnowledgeCard(item["title"], text, note, evidence, item.get("spans_next", False)))
        return cards
