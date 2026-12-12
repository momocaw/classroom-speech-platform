"""python -m classroom_events.demo --output runtime/demo"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from .bootstrap import build_service
from .config import Settings
from .models import TextSegment


def main():
    parser = argparse.ArgumentParser(description="独立日程演示，使用预设确认模拟GUI操作")
    parser.add_argument("--output", type=Path, default=Path("runtime/demo"))
    args = parser.parse_args()
    service = build_service(Settings(data_dir=str(args.output)))
    reference = datetime.fromisoformat("2026-12-07T09:00:00+08:00")
    samples = [
        ("s1", "第三次作业下周三晚上八点前提交。"),
        ("s2", "第三次作业改到下周五晚上八点提交。"),
        ("s3", "第三次作业取消。"),
        ("s4", "去年考试主要考了这些知识点。"),
        ("s5", "下次课答疑。"),
    ]
    target = None
    report = []
    for segment_id, text in samples:
        proposals = service.analyze(TextSegment("demo-course", segment_id, text, reference))
        for proposal in proposals:
            entry = {"text": text, "action": proposal.action, "date": str(proposal.event_date), "issues": proposal.issues}
            if segment_id == "s5":
                entry["result"] = "保留待确认，不导出日期不明确的事件"
            else:
                event = service.confirm(proposal, title="第三次作业提交", target_event_id=target if proposal.action != "create" else None, acknowledge_issues=True)
                target = event.event_id
                entry["result"] = event.to_dict()
            report.append(entry)
        if not proposals:
            report.append({"text": text, "result": "未识别为实际安排"})
    output = service.export("demo-course", args.output / "calendar.ics")
    (args.output / "demo_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"calendar": str(output), "report": str(args.output / "demo_report.json"), "cases": len(report)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
