"""给GUI或CLI调用的持久化事务工作流。"""
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .bootstrap import build_service
from .config import Settings
from .sqlite_repository import SQLiteEventRepository
from .transcript_adapter import WhisperTranscriptSource, split_sentences


class EventWorkflow:
    def __init__(self, settings: Settings | None = None, database: str | Path | None = None):
        self.settings = settings or Settings()
        self.repository = SQLiteEventRepository(database or Path(self.settings.data_dir) / "events.sqlite3")
        self.service = build_service(self.settings, repository=self.repository)

    def ingest_transcript(self, transcript: dict, *, course_id: str, recorded_at: datetime,
                          recording_id: str | None = None, revision_id: str | None = None,
                          audio_path: str | Path | None = None):
        source = WhisperTranscriptSource(transcript, course_id=course_id, recorded_at=recorded_at,
                                         recording_id=recording_id, revision_id=revision_id, audio_path=audio_path)
        proposals = []
        parents = list(source.segments())
        for parent in parents:
            for segment in split_sentences(parent):
                for proposal in self.service.analyze(segment):
                    from .classifier import classify
                    try:
                        category = classify(segment.text)
                        advice = ("分类器与规则一致，仍需核对日期和操作" if category == proposal.kind
                                  else "分类器与规则不一致，请检查是否确有此项安排及类别是否正确")
                    except (ImportError, OSError, ValueError):
                        advice = "分类器不可用，仅供规则初筛"
                    proposal = replace(proposal, issues=proposal.issues + (advice,))
                    # 源自音频块时不声称理解了上下文或完整语义。
                    proposal = replace(proposal, issues=proposal.issues + ("来自音频分块；请核对原文及相邻片段，避免跨块漏识别或重复",))
                    proposals.append(proposal)
        if parents:
            self.repository.stage(proposals, replace_source=parents[0].source, course_id=course_id)
        return proposals

    def confirm(self, proposal_id: str, **overrides):
        if self.repository.proposal_status(proposal_id) == "dismissed":
            raise ValueError("该提案已忽略，请重新分析新版本或选用其他提案")
        return self.service.confirm(self.repository.get_proposal(proposal_id), **overrides)

    def dismiss(self, proposal_id: str):
        self.repository.dismiss(proposal_id)

    def export(self, course_id: str, output: str | Path):
        return self.service.export(course_id, Path(output))
