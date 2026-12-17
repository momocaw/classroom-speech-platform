"""课堂事件识别与日程模块；外部成员通过 ports 和 service 接入。"""

from .models import Event, Proposal, TextSegment
from .service import EventService

__all__ = ["Event", "Proposal", "TextSegment", "EventService"]
