"""可替换的规则基线：单个文本片段对应至多一个待确认事件。"""
import hashlib
import re
from datetime import date, datetime, time, timedelta, tzinfo

from .models import Proposal, TextSegment

KINDS = {
    "assignment": r"作业|实验报告|课程报告|\b(?:assignment|homework|report|project proposal)\b",
    "exam": r"考试|测验|小测|期中考|期末考|\b(?:exam(?:ination)?|quiz|midterm|final exam)\b",
    "activity": r"答疑|汇报|补课|研讨|讲座|\b(?:office hours|review session|presentation|demonstration|seminar|workshop|lecture)\b",
}
WEEKDAYS = {char: index for index, char in enumerate("一二三四五六日")}
WEEKDAYS["天"] = 6
EN_DAYS = {name: index for index, name in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))}


def parse_english_date(text: str, reference: date) -> tuple[date | None, list[str]]:
    lowered = text.lower()
    matches = list(re.finditer(r"\b(?:(this|next)\s+)?(" + "|".join(EN_DAYS) + r")\b|\b(today|tomorrow|the day after tomorrow)\b", lowered))
    # 无年份英文月份不擅自补年份。
    if re.search(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d", lowered):
        return None, ["英文月份日期暂需人工输入完整日期"]
    iso = list(re.finditer(r"\d{4}-\d{1,2}-\d{1,2}", text))
    if len(matches) + len(iso) != 1:
        return None, ["时间缺失或包含多个日期，请人工确认"]
    if iso:
        try:
            return date(*map(int, iso[0].group().split("-"))), []
        except ValueError:
            return None, ["日期无效，请人工确认"]
    week, weekday, relative = matches[0].groups()
    if relative:
        return reference + timedelta(days={"today": 0, "tomorrow": 1, "the day after tomorrow": 2}[relative]), []
    if not week:
        return None, ["英文星期缺少this/next限定，请人工确认日期"]
    monday = reference - timedelta(days=reference.weekday())
    value = monday + timedelta(days=EN_DAYS[weekday], weeks=week == "next")
    issues = ["英文next星期有歧义；当前候选按下一个自然周计算，请核对"] if week == "next" else []
    return value, issues


def parse_date(text: str, reference: date) -> tuple[date | None, list[str]]:
    if re.search(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|january|february|march|april|may|june|july|august|september|october|november|december)\b", text, re.I):
        # 混合语言出现两个时间表达时不只取其一。
        if re.search(r"今天|明天|后天|(?:周|星期)[一二三四五六日天]|\d+月\d+", text):
            return None, ["包含中英文多个日期表达，请人工确认"]
        return parse_english_date(text, reference)
    patterns = [
        r"\d{4}-\d{1,2}-\d{1,2}",
        r"(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]",
        r"(?:下下|下|本|这)?(?:周|星期)[一二三四五六日天]",
        r"今天|明天|后天",
    ]
    matches = [(match.group(), index) for index, pattern in enumerate(patterns)
               for match in re.finditer(pattern, text)]
    if len(matches) != 1:
        return None, ["时间缺失或包含多个日期，请人工确认"]
    value, index = matches[0]
    try:
        if index == 0:
            year, month, day = map(int, value.split("-"))
            return date(year, month, day), []
        if index == 1:
            numbers = list(map(int, re.findall(r"\d+", value)))
            if len(numbers) == 2:
                return None, ["日期缺少年份，请人工确认"]
            return date(*numbers), []
        if index == 2:
            if not value.startswith(("下", "本", "这")):
                return None, ["星期缺少本周/下周限定，请人工确认"]
            weeks = 2 if value.startswith("下下") else 1 if value.startswith("下") else 0
            monday = reference - timedelta(days=reference.weekday())
            return monday + timedelta(weeks=weeks, days=WEEKDAYS[value[-1]]), []
        offset = {"今天": 0, "明天": 1, "后天": 2}[value]
        return reference + timedelta(days=offset), []
    except ValueError:
        return None, ["日期无效，请人工确认"]


def chinese_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    digits = {char: index for index, char in enumerate("零一二三四五六七八九")}
    digits["两"] = 2
    if "十" in value:
        tens, units = value.split("十", 1)
        return digits.get(tens, 1) * 10 + digits.get(units, 0)
    return digits[value]


def parse_time(text: str) -> tuple[time | None, list[str]]:
    english_times = list(re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b", text, re.I))
    if english_times:
        extra_clocks = [m for m in re.finditer(r"\b\d{1,2}:\d{2}\b", text)
                        if not any(t.start() <= m.start() < t.end() for t in english_times)]
        if len(english_times) != 1 or extra_clocks or re.search(r"[零一二三四五六七八九十两\d]点", text):
            return None, ["包含多个时刻，请人工选择"]
        hour, minute, period = english_times[0].groups()
        hour, minute = int(hour), int(minute or 0)
        if not 1 <= hour <= 12 or not 0 <= minute < 60:
            return None, ["时刻无效，请人工确认"]
        return time(hour % 12 + (12 if period.lower().startswith("p") else 0), minute), []
    expression = r"(凌晨|早上|上午|中午|下午|晚上)?\s*([0-9零一二三四五六七八九十两]{1,3})(?:点|:|：)(半|[0-9零一二三四五六七八九十两]{1,3}分?)?"
    matches = list(re.finditer(expression, text))
    if not matches:
        return None, ["缺少具体时刻，按全天事件待确认"]
    if len(matches) != 1:
        return None, ["包含多个时刻，请人工选择"]
    part, hour_text, minute_text = matches[0].groups()
    try:
        hour = chinese_number(hour_text)
        minute = 30 if minute_text == "半" else chinese_number(minute_text.rstrip("分")) if minute_text else 0
        if part in ("晚上", "上午", "早上") and hour == 12:
            return None, ["十二点的日期或时段有歧义，请人工确认"]
        if part in ("下午", "晚上") and 1 <= hour < 12:
            hour += 12
        elif part == "中午" and 1 <= hour < 11:
            return None, ["中午时刻存在歧义，请人工确认"]
        elif part == "凌晨" and hour == 12:
            hour = 0
        if part is None and 1 <= hour < 12:
            return None, ["时刻缺少上午/下午限定，请人工确认"]
        return time(hour, minute), []
    except (ValueError, KeyError):
        return None, ["时刻无效，请人工确认"]


class RuleEventExtractor:
    def __init__(self, timezone: tzinfo):
        self.timezone = timezone

    def extract(self, segment: TextSegment) -> list[Proposal]:
        text = segment.text.strip()
        kinds = [kind for kind, pattern in KINDS.items() if re.search(pattern, text, re.I)]
        if not kinds:
            return []
        # 这些是教学讨论或非实际安排的保守排除规则，仍需用真实数据评估。
        if re.search(r"去年|举例|例如|假如|假设|考试题|考试范围|不用交|无需交|没有作业|不安排|不考试|不举行|\b(?:last year|for example|for instance|suppose|hypothetically|no homework|no assignment|no exam|no quiz|not required to submit|do not submit|don't submit|not cancel(?:led|ed)?|exam question|exam scope)\b", text, re.I):
            return []
        action = "cancel" if re.search(r"取消|不再举行|\b(?:cancelled|canceled|cancel|called off|will not be held)\b", text, re.I) else "update" if re.search(r"改到|改为|改成|推迟|提前|延期|\b(?:rescheduled|postponed|moved to|extended to|brought forward)\b", text, re.I) else "create"
        if action == "create" and not re.search(r"提交|上交|截止|交作业|交报告|考试|测验|小测|举行|安排|答疑|汇报|补课|讲座|研讨|\b(?:submit|upload|due|deadline|scheduled|will be held|will take place|office hours|review session|presentation|quiz|exam(?:ination)?)\b", text, re.I):
            return []
        reference = segment.occurred_at.astimezone(self.timezone).date()
        event_date, issues = parse_date(text, reference)
        event_time, time_issues = parse_time(text)
        issues.extend(time_issues)
        if len(kinds) > 1:
            issues.append("同一片段包含多种事件，请拆分后重新处理")
        if re.search(r"(?:点|分|:\d{2}|：\d{2})\s*(?:至|到)|持续|每周|每月|每天|之前|以后|左右|大概|可能|\b(?:every|weekly|monthly|around|approximately|might|may|before|after)\b", text, re.I):
            issues.append("包含时间范围、重复或不确定表达，请人工核对")
        starts_at = datetime.combine(event_date, event_time, self.timezone) if event_date and event_time else None
        fingerprint = "\0".join((segment.course_id, segment.segment_id, text, segment.occurred_at.isoformat()))
        proposal_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]
        role = "deadline" if kinds[0] == "assignment" or re.search(r"截止|\b(?:ddl|deadline|due|submit|upload)\b", text, re.I) else "start"
        return [Proposal(proposal_id, segment.course_id, segment.segment_id, text,
                         kinds[0], action, text, event_date, starts_at, role, tuple(issues),
                         (segment.source,) if segment.source else ())]
