from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from .models import Event


def escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")


def fold(line: str) -> str:
    """RFC 5545：每行不超过75个字节，且不切断 UTF-8 字符。"""
    result, current = [], ""
    for char in line:
        if len((current + char).encode("utf-8")) > 75:
            result.append(current)
            current = " "
        current += char
    result.append(current)
    return "\r\n".join(result)


class IcsCalendarExporter:
    def __init__(self, duration_minutes: int = 60):
        if duration_minutes <= 0:
            raise ValueError("duration_minutes 必须大于零")
        self.duration = timedelta(minutes=duration_minutes)

    def render(self, events: Iterable[Event]) -> str:
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Classroom Events//CN", "CALSCALE:GREGORIAN"]
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for event in sorted(events, key=lambda item: (item.event_date, item.event_id)):
            title = ("[截止] " if event.time_role == "deadline" else "") + event.title
            lines.extend(["BEGIN:VEVENT", f"UID:{event.event_id}@classroom-events.local",
                          f"DTSTAMP:{stamp}", f"SEQUENCE:{event.revision}",
                          "STATUS:" + ("CANCELLED" if event.status == "cancelled" else "CONFIRMED"),
                          "SUMMARY:" + escape(title),
                          "DESCRIPTION:" + escape("课程: " + event.course_id + "\n" + "\n".join(event.evidence))])
            if event.starts_at:
                start = event.starts_at.astimezone(timezone.utc)
                # 截止时间是一个时间点，不人为虚构一小时的作业活动。
                lines.append("DTSTART:" + start.strftime("%Y%m%dT%H%M%SZ"))
                if event.time_role != "deadline":
                    lines.append("DTEND:" + (start + self.duration).strftime("%Y%m%dT%H%M%SZ"))
            else:
                lines.extend(["DTSTART;VALUE=DATE:" + event.event_date.strftime("%Y%m%d"),
                              "DTEND;VALUE=DATE:" + (event.event_date + timedelta(days=1)).strftime("%Y%m%d")])
            lines.append("END:VEVENT")
        lines.append("END:VCALENDAR")
        return "\r\n".join(fold(line) for line in lines) + "\r\n"
