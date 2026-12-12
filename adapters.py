"""本地替代实现。第4人接入时，用自己的仓储替换即可。"""
import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from .models import Event, TextSegment


class ListTextSource:
    def __init__(self, items: Iterable[TextSegment]):
        self.items = list(items)

    def segments(self) -> Iterable[TextSegment]:
        return iter(self.items)


class MemoryEventRepository:
    def __init__(self):
        self._events: dict[str, Event] = {}

    def get(self, event_id: str) -> Event | None:
        return self._events.get(event_id)

    def save(self, event: Event) -> None:
        self._events[event.event_id] = event

    def list_for_course(self, course_id: str) -> list[Event]:
        return [event for event in self._events.values() if event.course_id == course_id]


class JsonEventRepository(MemoryEventRepository):
    """单进程演示仓储；正式并发应用应换成数据库事务。"""
    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        if path.exists():
            for data in json.loads(path.read_text(encoding="utf-8")):
                event = Event.from_dict(data)
                self._events[event.event_id] = event

    def save(self, event: Event) -> None:
        updated = {**self._events, event.event_id: event}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump([item.to_dict() for item in updated.values()], stream, ensure_ascii=False, indent=2)
            os.replace(temp_name, self.path)
        finally:
            Path(temp_name).unlink(missing_ok=True)
        self._events = updated
