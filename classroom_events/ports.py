"""待协商接口 v0.1：仅描述能力，不依赖 GUI、ASR 或数据库实现。"""
from collections.abc import Iterable
from typing import Protocol

from .models import Event, Proposal, TextSegment


class TextSource(Protocol):
    def segments(self) -> Iterable[TextSegment]: ...


class EventExtractor(Protocol):
    def extract(self, segment: TextSegment) -> list[Proposal]: ...


class EventRepository(Protocol):
    def get(self, event_id: str) -> Event | None: ...
    def save(self, event: Event) -> None: ...
    def list_for_course(self, course_id: str) -> list[Event]: ...


class CalendarExporter(Protocol):
    def render(self, events: Iterable[Event]) -> str: ...
