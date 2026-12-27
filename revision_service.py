"""Account-scoped transcript snapshots and append-only revision history."""

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from auth import ADMIN, VIP, AccessError, AuthService
from correction_core import CLEAN, MODES, correct_text, with_segment_texts


@dataclass(frozen=True)
class Revision:
    id: str
    parent_id: str | None
    source_id: str | None
    action: str
    mode: str | None
    created_at: str
    texts: tuple[str, ...]


class RevisionService:
    def __init__(self, auth: AuthService):
        self.auth = auth

    @staticmethod
    def _schema(db):
        db.execute(
            """CREATE TABLE IF NOT EXISTS correction_transcripts (
                   id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES correction_accounts(id),
                   fingerprint TEXT NOT NULL, original TEXT NOT NULL, UNIQUE(owner, fingerprint)
               )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS correction_revisions (
                   id TEXT PRIMARY KEY,
                   transcript_id TEXT NOT NULL REFERENCES correction_transcripts(id),
                   parent_id TEXT REFERENCES correction_revisions(id),
                   source_id TEXT REFERENCES correction_revisions(id),
                   action TEXT NOT NULL,
                   mode TEXT,
                   created_at TEXT NOT NULL,
                   texts TEXT NOT NULL
               )"""
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS correction_revision_transcript ON correction_revisions(transcript_id)"
        )

    @staticmethod
    def _snapshot(transcript: dict) -> str:
        audio = Path(transcript["audio"]).resolve()
        return json.dumps(
            {
                "audio": os.path.normcase(str(audio)),
                "segments": transcript["segments"],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    @staticmethod
    def _revision(row) -> Revision:
        return Revision(
            row["id"], row["parent_id"], row["source_id"], row["action"], row["mode"],
            row["created_at"], tuple(json.loads(row["texts"])),
        )

    @staticmethod
    def _owned(db, owner: int, transcript_id: str):
        row = db.execute(
            "SELECT original FROM correction_transcripts WHERE id = ? AND owner = ?",
            (transcript_id, owner),
        ).fetchone()
        if row is None:
            raise AccessError("当前账号无法访问该转写。")
        return json.loads(row["original"])

    @staticmethod
    def _latest(db, transcript_id: str):
        return db.execute(
            "SELECT * FROM correction_revisions WHERE transcript_id = ? ORDER BY rowid DESC LIMIT 1",
            (transcript_id,),
        ).fetchone()

    @staticmethod
    def _check_mode(role: str, mode: str):
        if mode not in MODES:
            raise ValueError("未知纠错模式。")
        if mode == CLEAN and role not in (VIP, ADMIN):
            raise AccessError("个人清洁模式需要 VIP 或管理员账号。")

    def open_transcript(self, token: str, transcript: dict) -> tuple[str, Revision]:
        original_texts = [segment["text"] for segment in transcript["segments"]]
        if not original_texts:
            raise ValueError("当前转写没有可修订的段落。")
        snapshot = self._snapshot(transcript)
        fingerprint = hashlib.sha256(snapshot.encode()).hexdigest()
        with self.auth.connect(write=True) as db:
            account = self.auth.require(db, token)
            self._schema(db)
            row = db.execute(
                "SELECT id FROM correction_transcripts WHERE owner = ? AND fingerprint = ?",
                (account.id, fingerprint),
            ).fetchone()
            if row:
                return row["id"], self._revision(self._latest(db, row["id"]))
            identifier = uuid4().hex
            db.execute(
                "INSERT INTO correction_transcripts VALUES (?, ?, ?, ?)",
                (identifier, account.id, fingerprint, snapshot),
            )
            return identifier, self._append(db, identifier, None, None, "original", None, original_texts)

    def history(self, token: str, transcript_id: str) -> list[Revision]:
        with self.auth.connect() as db:
            account = self.auth.require(db, token)
            self._schema(db)
            self._owned(db, account.id, transcript_id)
            return [self._revision(row) for row in db.execute(
                "SELECT * FROM correction_revisions WHERE transcript_id = ? ORDER BY rowid DESC",
                (transcript_id,),
            )]

    def suggest(self, token: str, transcript_id: str, mode: str) -> list[str]:
        with self.auth.connect() as db:
            account = self.auth.require(db, token)
            self._check_mode(account.role, mode)
            self._schema(db)
            original = self._owned(db, account.id, transcript_id)
        return [correct_text(segment["text"], mode) for segment in original["segments"]]

    def save(
        self, token: str, transcript_id: str, expected_id: str,
        texts: list[str], mode: str,
    ) -> Revision:
        with self.auth.connect(write=True) as db:
            account = self.auth.require(db, token)
            self._check_mode(account.role, mode)
            self._schema(db)
            original = self._owned(db, account.id, transcript_id)
            with_segment_texts(original, texts)
            current = self._current(db, transcript_id, expected_id)
            if current.texts == tuple(texts):
                return current
            return self._append(db, transcript_id, current.id, None, "edit", mode, texts)

    def restore(
        self, token: str, transcript_id: str, expected_id: str, source_id: str,
    ) -> Revision:
        with self.auth.connect(write=True) as db:
            account = self.auth.require(db, token)
            self._schema(db)
            self._owned(db, account.id, transcript_id)
            current = self._current(db, transcript_id, expected_id)
            row = db.execute(
                "SELECT * FROM correction_revisions WHERE transcript_id = ? AND id = ?",
                (transcript_id, source_id),
            ).fetchone()
            if row is None:
                raise ValueError("未找到该修订版本。")
            source = self._revision(row)
            if source.mode is not None:
                self._check_mode(account.role, source.mode)
            if current.id == source.id:
                return current
            return self._append(
                db, transcript_id, current.id, source.id, "restore", source.mode, source.texts,
            )

    def _current(self, db, transcript_id: str, expected_id: str) -> Revision:
        current = self._revision(self._latest(db, transcript_id))
        if current.id != expected_id:
            raise ValueError("已有更新的修订。请复制当前草稿后关闭窗口，再重新打开。")
        return current

    @staticmethod
    def _append(db, transcript_id, parent_id, source_id, action, mode, texts) -> Revision:
        revision = Revision(
            uuid4().hex, parent_id, source_id, action, mode,
            datetime.now(timezone.utc).isoformat(timespec="seconds"), tuple(texts),
        )
        db.execute(
            """INSERT INTO correction_revisions
               (id, transcript_id, parent_id, source_id, action, mode, created_at, texts)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (revision.id, transcript_id, parent_id, source_id, action, mode,
             revision.created_at, json.dumps(revision.texts, ensure_ascii=False)),
        )
        return revision
