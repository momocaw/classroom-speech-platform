import logging
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from .models import Event, Proposal, TextSegment
from .ports import CalendarExporter, EventExtractor, EventRepository, TextSource


class EventService:
    def __init__(self, extractor: EventExtractor, repository: EventRepository,
                 exporter: CalendarExporter, logger: logging.Logger | None = None):
        self.extractor = extractor
        self.repository = repository
        self.exporter = exporter
        self.logger = logger or logging.getLogger(__name__)

    def analyze(self, segment: TextSegment) -> list[Proposal]:
        proposals = self.extractor.extract(segment)
        self.logger.info("analyze course=%s segment=%s count=%d", segment.course_id, segment.segment_id, len(proposals))
        return proposals

    def analyze_source(self, source: TextSource) -> list[Proposal]:
        return [proposal for segment in source.segments() for proposal in self.analyze(segment)]

    def confirm(self, proposal: Proposal, *, title: str | None = None,
                event_date: date | None = None, starts_at: datetime | None = None,
                all_day: bool = False, target_event_id: str | None = None,
                acknowledge_issues: bool = False, time_role: str | None = None) -> Event:
        """仅由明确的用户确认动作调用；analyze 永远不会保存日程。

        修改标题/时间通过显式参数；all_day=True 可移除推断时刻。
        改期/取消必须传 target_event_id，不按文本模糊匹配。
        """
        if proposal.action not in ("create", "update", "cancel"):
            raise ValueError("未知操作类型")
        if proposal.action == "create" and target_event_id is not None:
            raise ValueError("新建事件不能指定旧事件ID")
        if proposal.action != "create" and not target_event_id:
            raise ValueError("改期或取消必须指定 target_event_id")
        for existing in self.repository.list_for_course(proposal.course_id):
            if proposal.proposal_id in existing.applied_proposals:
                if target_event_id and target_event_id != existing.event_id:
                    raise ValueError("该确认已应用到另一个事件")
                return existing  # 重复确认不产生新事件，也不回滚后续修改。
        if proposal.issues and not acknowledge_issues:
            raise ValueError("请先核对 issues，再设置 acknowledge_issues=True")
        if target_event_id:
            old = self.repository.get(target_event_id)
            if old is None or old.course_id != proposal.course_id:
                raise ValueError("目标事件不存在或不属于当前课程")
            if old.kind != proposal.kind:
                raise ValueError("目标事件类型不匹配")
            if old.status == "cancelled":
                raise ValueError("目标事件已取消；恢复功能尚未实现")
        else:
            old = None
        evidence = f"{proposal.source_segment_id}: {proposal.source_text}"
        if proposal.action == "cancel":
            event = replace(old, status="cancelled", revision=old.revision + 1,
                            applied_proposals=old.applied_proposals + (proposal.proposal_id,),
                            evidence=old.evidence + (evidence,),
                            sources=old.sources + proposal.sources)
        else:
            if all_day and starts_at is not None:
                raise ValueError("all_day 和 starts_at 不能同时指定")
            when = None if all_day else starts_at if starts_at is not None else proposal.starts_at
            day = event_date or (when.date() if when else proposal.event_date)
            if day is None:
                raise ValueError("日期尚未明确，请传入 event_date 或 starts_at")
            event = Event(
                event_id=old.event_id if old else "event-" + proposal.proposal_id,
                course_id=proposal.course_id, kind=proposal.kind,
                title=title if title is not None else old.title if old else proposal.title,
                event_date=day, starts_at=when, time_role=time_role or proposal.time_role,
                revision=old.revision + 1 if old else 0,
                applied_proposals=(old.applied_proposals if old else ()) + (proposal.proposal_id,),
                evidence=(old.evidence if old else ()) + (evidence,),
                sources=(old.sources if old else ()) + proposal.sources,
            )
        self.repository.save(event)
        self.logger.info("confirm course=%s event=%s action=%s revision=%d", event.course_id, event.event_id, proposal.action, event.revision)
        return event

    def export(self, course_id: str, output: Path) -> Path:
        content = self.exporter.render(self.repository.list_for_course(course_id))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content.encode("utf-8"))
        self.logger.info("export course=%s output=%s", course_id, output)
        return output
