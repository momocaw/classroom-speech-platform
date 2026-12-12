"""消费队友现有最终转写dict；不导入Whisper、Qt或成员4模型。"""
import hashlib
import json
import math
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from .models import SourceEvidence, TextSegment


def recording_fingerprint(audio_path: str | Path) -> str:
    """按音频内容生成跨会话ID；不使用文件名或修改时间推测课堂日期。"""
    digest = hashlib.sha256()
    with Path(audio_path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return "audio-" + digest.hexdigest()


class WhisperTranscriptSource:
    def __init__(self, transcript: dict, *, course_id: str, recorded_at: datetime,
                 recording_id: str | None = None, revision_id: str | None = None,
                 audio_path: str | Path | None = None):
        if not course_id.strip():
            raise ValueError("请提供课程ID")
        if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
            raise ValueError("recorded_at必须包含时区，例如2026-12-07T09:00:00+08:00")
        if not isinstance(transcript, dict) or not isinstance(transcript.get("segments"), list):
            raise ValueError("需要最终转写dict，且segments必须是列表")
        raw_audio = audio_path or transcript.get("audio")
        if not raw_audio:
            raise ValueError("缺少原音路径；请使用最终转写，不要传入实时预览")
        self.audio_path = str(Path(raw_audio).resolve())
        self.recording_id = recording_id or recording_fingerprint(self.audio_path)
        if not self.recording_id.strip():
            raise ValueError("recording_id不能为空")
        duration = transcript.get("duration_s")
        if duration is not None and (not isinstance(duration, (float, int)) or not math.isfinite(duration) or duration < 0):
            raise ValueError("duration_s无效")
        normalized = []
        for index, item in enumerate(transcript["segments"], 1):
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise ValueError(f"第{index}段缺少有效文本")
            try:
                start, end = float(item["start_s"]), float(item["end_s"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"第{index}段时间范围无效") from exc
            if not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end:
                raise ValueError(f"第{index}段时间范围无效")
            if duration is not None and end > duration + 0.1:
                raise ValueError(f"第{index}段超出录音时长")
            normalized.append({"start_s": start, "end_s": end, "text": item["text"]})
        canonical = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.revision_id = revision_id or "text-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if not self.revision_id.strip():
            raise ValueError("revision_id不能为空")
        self._segments = []
        for index, item in enumerate(normalized, 1):
            if not item["text"].strip():
                continue
            segment_id = f"{self.recording_id}:{self.revision_id}:{index}"
            evidence = SourceEvidence(self.recording_id, self.revision_id, segment_id,
                                      self.audio_path, item["start_s"], item["end_s"], item["text"], recorded_at.isoformat())
            self._segments.append(TextSegment(course_id, segment_id, item["text"],
                                              recorded_at + timedelta(seconds=item["start_s"]), evidence))

    def segments(self):
        return iter(self._segments)


def split_sentences(segment: TextSegment) -> list[TextSegment]:
    """只切明确句末边界，保留父音频块；不猜测跨块的指代关系。"""
    import re
    parts = [part.strip() for part in re.split(r"(?<=[。！？；;!?])\s*|\n+|(?<=[a-zA-Z])\.\s+(?=[A-Z])", segment.text) if part.strip()]
    if len(parts) <= 1:
        return [segment]
    return [replace(segment, segment_id=f"{segment.segment_id}#sentence:{index}", text=part)
            for index, part in enumerate(parts, 1)]
