from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Literal
import math

EventKind = Literal["assignment", "exam", "activity"]
Action = Literal["create", "update", "cancel"]


@dataclass(frozen=True)
class SourceEvidence:
    recording_id: str
    transcript_revision_id: str
    segment_id: str
    audio_path: str
    start_s: float
    end_s: float
    text: str
    recorded_at: str = ""

    def __post_init__(self):
        if not all((self.recording_id, self.transcript_revision_id, self.segment_id)):
            raise ValueError("来源ID不能为空")
        if not all(math.isfinite(x) for x in (self.start_s, self.end_s)) or not 0 <= self.start_s < self.end_s:
            raise ValueError("原音时间范围无效")
        if self.recorded_at and datetime.fromisoformat(self.recorded_at).utcoffset() is None:
            raise ValueError("来源课堂时间必须包含时区")


@dataclass(frozen=True)
class TextSegment:
    course_id: str
    segment_id: str
    text: str
    occurred_at: datetime  # 课堂发生时间；必须包含时区，不能用处理时间代替。
    source: SourceEvidence | None = None

    def __post_init__(self):
        if not self.course_id.strip() or not self.segment_id.strip() or not self.text.strip():
            raise ValueError("course_id、segment_id、text 不能为空")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("occurred_at 必须包含时区")


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    course_id: str
    source_segment_id: str
    source_text: str
    kind: EventKind
    action: Action
    title: str
    event_date: date | None = None
    starts_at: datetime | None = None
    time_role: Literal["start", "deadline"] = "start"
    issues: tuple[str, ...] = ()
    sources: tuple[SourceEvidence, ...] = ()

    def __post_init__(self):
        if self.kind not in ("assignment", "exam", "activity") or self.action not in ("create", "update", "cancel"):
            raise ValueError("未知事件类型或操作")
        if self.time_role not in ("start", "deadline"):
            raise ValueError("未知时间类型")
        if self.starts_at is not None:
            if self.starts_at.tzinfo is None or self.starts_at.utcoffset() is None:
                raise ValueError("提案时间必须包含时区")
            if self.starts_at.date() != self.event_date:
                raise ValueError("提案日期与时刻不一致")

    def to_dict(self) -> dict:
        result = asdict(self)
        result["event_date"] = self.event_date.isoformat() if self.event_date else None
        result["starts_at"] = self.starts_at.isoformat() if self.starts_at else None
        return result

    @classmethod
    def from_dict(cls, data: dict) -> "Proposal":
        values = dict(data)
        values["event_date"] = date.fromisoformat(values["event_date"]) if values.get("event_date") else None
        values["starts_at"] = datetime.fromisoformat(values["starts_at"]) if values.get("starts_at") else None
        values["issues"] = tuple(values.get("issues", []))
        values["sources"] = tuple(SourceEvidence(**source) for source in values.get("sources", []))
        return cls(**values)


@dataclass(frozen=True)
class Event:
    event_id: str
    course_id: str
    kind: EventKind
    title: str
    event_date: date
    starts_at: datetime | None
    time_role: Literal["start", "deadline"]
    status: Literal["confirmed", "cancelled"] = "confirmed"
    revision: int = 0
    applied_proposals: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    sources: tuple[SourceEvidence, ...] = ()

    def __post_init__(self):
        if not self.title.strip():
            raise ValueError("事件标题不能为空")
        if self.kind not in ("assignment", "exam", "activity"):
            raise ValueError("未知事件类型")
        if self.time_role not in ("start", "deadline"):
            raise ValueError("未知时间类型")
        if self.status not in ("confirmed", "cancelled") or self.revision < 0:
            raise ValueError("事件状态或版本无效")
        if self.starts_at is not None:
            if self.starts_at.tzinfo is None or self.starts_at.utcoffset() is None:
                raise ValueError("事件时间必须包含时区")
            if self.starts_at.date() != self.event_date:
                raise ValueError("event_date 与 starts_at 的日期不一致")

    def to_dict(self) -> dict:
        result = asdict(self)
        result["event_date"] = self.event_date.isoformat()
        result["starts_at"] = self.starts_at.isoformat() if self.starts_at else None
        return result

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        values = dict(data)
        values["event_date"] = date.fromisoformat(values["event_date"])
        values["starts_at"] = datetime.fromisoformat(values["starts_at"]) if values["starts_at"] else None
        values["applied_proposals"] = tuple(values.get("applied_proposals", []))
        values["evidence"] = tuple(values.get("evidence", []))
        values["sources"] = tuple(SourceEvidence(**source) for source in values.get("sources", []))
        return cls(**values)
