"""Persistence shared by the knowledge and event views of one signed-in user."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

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
            cards.append(KnowledgeCard(item["title"], text, note, evidence))
        return cards
