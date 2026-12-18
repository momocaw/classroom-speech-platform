import argparse
import json
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

from .config import load_settings
from .integration import EventWorkflow
from .logger import export_logs, query_logs


def main(argv=None):
    parser = argparse.ArgumentParser(description="课堂事务：最终转写导入、人工确认与日历导出")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--database", type=Path, help="可使用成员4的SQLite文件；只新增classroom_event_*表")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("analyze", help="读取队友转写JSON，只保存待确认候选")
    ingest.add_argument("transcript", type=Path)
    ingest.add_argument("--course", required=True)
    ingest.add_argument("--recorded-at", required=True, help="课堂开始时间，例如2026-12-07T09:00:00+08:00")
    ingest.add_argument("--recording-id")
    ingest.add_argument("--revision-id")
    ingest.add_argument("--audio", type=Path, help="覆盖JSON内路径；相对路径按当前目录解析")
    for name in ("pending", "events"):
        child = sub.add_parser(name)
        child.add_argument("--course", required=True)
    confirm = sub.add_parser("confirm", help="用户核对后确认单条候选")
    confirm.add_argument("proposal_id")
    confirm.add_argument("--title")
    confirm.add_argument("--date", type=date.fromisoformat)
    confirm.add_argument("--at", type=datetime.fromisoformat)
    confirm.add_argument("--all-day", action="store_true")
    confirm.add_argument("--target", help="改期/取消必须指定原日程ID")
    confirm.add_argument("--time-role", choices=("start", "deadline"))
    confirm.add_argument("--acknowledge-issues", action="store_true")
    dismiss = sub.add_parser("dismiss")
    dismiss.add_argument("proposal_id")
    export = sub.add_parser("export")
    export.add_argument("--course", required=True)
    export.add_argument("--output", type=Path, required=True)
    history = sub.add_parser("history")
    history.add_argument("event_id")
    backup = sub.add_parser("backup")
    backup.add_argument("--output", type=Path, required=True)
    logs = sub.add_parser("logs")
    logs.add_argument("--keyword", default="")
    logs.add_argument("--output", type=Path, help="导出日志ZIP")
    args = parser.parse_args(argv)
    try:
        workflow = EventWorkflow(load_settings(args.config), args.database)
        if args.command == "analyze":
            transcript = json.loads(args.transcript.read_text(encoding="utf-8-sig"))
            if not isinstance(transcript, dict):
                raise ValueError("转写JSON必须为对象")
            audio = args.audio
            if audio is None and transcript.get("audio"):
                audio = Path(transcript["audio"])
                if not audio.is_absolute():
                    audio = args.transcript.resolve().parent / audio
            result = [p.to_dict() for p in workflow.ingest_transcript(
                transcript, course_id=args.course, recorded_at=datetime.fromisoformat(args.recorded_at),
                recording_id=args.recording_id, revision_id=args.revision_id, audio_path=audio)]
        elif args.command == "pending":
            result = [p.to_dict() for p in workflow.repository.list_proposals(args.course)]
        elif args.command == "events":
            result = [event.to_dict() for event in workflow.repository.list_for_course(args.course)]
        elif args.command == "confirm":
            result = workflow.confirm(args.proposal_id, title=args.title, event_date=args.date,
                                      starts_at=args.at, all_day=args.all_day, target_event_id=args.target,
                                      time_role=args.time_role, acknowledge_issues=args.acknowledge_issues).to_dict()
        elif args.command == "dismiss":
            workflow.dismiss(args.proposal_id)
            result = {"dismissed": args.proposal_id}
        elif args.command == "export":
            result = {"output": str(workflow.export(args.course, args.output))}
        elif args.command == "history":
            result = [event.to_dict() for event in workflow.repository.history(args.event_id)]
        elif args.command == "backup":
            result = {"output": str(workflow.repository.backup(args.output))}
        else:
            log = Path(workflow.settings.data_dir) / "events.log"
            result = {"output": str(export_logs(log, args.output))} if args.output else query_logs(log, args.keyword)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
