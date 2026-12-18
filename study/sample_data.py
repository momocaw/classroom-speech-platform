from datetime import datetime, timezone, timedelta
from classroom_events.models import TextSegment

# 课程统一编号
COURSE_ID = "COURSE_001"

# 模拟课程发生时间所使用的时区：UTC+8
TZ = timezone(timedelta(hours=8))

# 模拟课堂文本片段
classroom_segments = [
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S001",
        text="注意，这个概念非常重要，考试中经常会考到。",
        occurred_at=datetime(2026, 12, 7, 9, 1, 20, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S002",
        text="我们先来看一下今天课程的整体安排。",
        occurred_at=datetime(2026, 12, 7, 9, 3, 15, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S003",
        text="这里的核心公式是：速度等于路程除以时间。",
        occurred_at=datetime(2026, 12, 7, 9, 5, 40, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S004",
        text="下周一之前，请大家提交实验报告。",
        occurred_at=datetime(2026, 12, 7, 9, 8, 10, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S005",
        text="特别注意，这个条件不能忽略，否则计算结果会出错。",
        occurred_at=datetime(2026, 12, 7, 9, 10, 25, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S006",
        text="这个例子主要是帮助大家理解刚才讲的知识。",
        occurred_at=datetime(2026, 12, 7, 9, 12, 30, tzinfo=TZ)
    )
]
