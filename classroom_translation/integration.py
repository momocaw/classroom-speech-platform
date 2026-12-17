"""Translate final Whisper segments without loading a second audio recognizer."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import re

from .course_terms import apply_course_terms
from .general_translation import open_translator

MODELS = Path(__file__).resolve().parents[1] / "models"
GGUF = MODELS / "Hy-MT2-1.8B-Q4_K_M.gguf"
SERVER = MODELS / "llama-vulkan" / "llama-server.exe"
OPUS = MODELS / "opus-mt-en-zh"
ADAPTER = MODELS / "classroom_adapter.safetensors"
PRODUCT = re.compile(r"\b([a-z])\s+cross\s+([a-z])\b", re.I)
MATH_CONTEXT = re.compile(r"\b(?:sets?|subsets?|graphs?|vertices|vectors?|products?|matri(?:x|ces))\b", re.I)


def model_input(source):
    """Keep the transcript verbatim. Normalize spoken products only in math contexts."""
    if MATH_CONTEXT.search(source):
        return PRODUCT.sub(r"\1 × \2", source)
    return source


@dataclass(frozen=True)
class Line:
    segment_id: str
    start_ms: int
    end_ms: int
    english: str
    chinese: str = ""


def lines_from(transcript: dict) -> list[Line]:
    """Keep one row per original segment, including overlapping Whisper windows."""
    rows = []
    segments = transcript["segments"]
    duration = float(transcript["duration_s"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("录音总时长无效。")
    for i, segment in enumerate(segments):
        start = float(segment["start_s"])
        end = segment.get("end_s")
        if end is None:
            end = segments[i + 1]["start_s"] if i + 1 < len(segments) else duration
        end = float(end)
        source = segment["text"].strip()
        if not source or not (0 <= start < end <= duration + .001):
            raise ValueError(f"第 {i+1} 段原文或回听时间无效。")
        a, b = round(start * 1000), round(min(end, duration) * 1000)
        if a >= b or (rows and rows[-1].start_ms > a):
            raise ValueError(f"第 {i+1} 段时间顺序无效。")
        rows.append(Line(str(i+1), a, b, source))
    if not rows:
        raise ValueError("请先完成转写。")
    return rows


def review_reason(row: Line) -> str:
    """Flag possible loss of meaning, without silently rewriting facts."""
    reasons = []
    if MATH_CONTEXT.search(row.english):
        for a, b in PRODUCT.findall(row.english):
            if not re.search(fr"{a}\s*[×x*]\s*{b}", row.chinese, re.I):
                reasons.append("数学符号")
                break
    numbers = set(re.findall(r"\d+(?:\.\d+)?", row.english))
    if numbers - set(re.findall(r"\d+(?:\.\d+)?", row.chinese)):
        reasons.append("数字")
    if re.search(r"\b(no|not|never|without)\b|n't\b", row.english, re.I) and not re.search(
            r"[不未无没非否勿免禁]", row.chinese):
        reasons.append("否定")
    if re.search(r"\bonly\b", row.english, re.I) and not re.search(r"[仅只限唯才]", row.chinese):
        reasons.append("限定词")
    # A correct-looking translation can invert which quantity is larger.
    if re.search(r"\b(?:more|less|greater|fewer|smaller|higher|lower)\b"
                 r"[^.?!]{0,45}\b(?:than|relative to)\b", row.english, re.I):
        reasons.append("比较方向")
    return "、".join(reasons)


@contextmanager
def engine(mode, cancelled):
    if mode.startswith("hy-"):
        if not SERVER.is_file() or not GGUF.is_file():
            raise FileNotFoundError("缺少 models 下的 Hy-MT2 权重或 llama-vulkan/llama-server.exe，请切换到 OPUS-MT。")
        with open_translator(SERVER, GGUF, mode == "hy-gpu", cancelled) as model:
            yield model.translate
        return
    if not (OPUS / "config.json").is_file():
        raise FileNotFoundError("请先把英中翻译模型放到 models/opus-mt-en-zh。")
    import torch
    from .translation_core import LocalTranslator

    device = "cuda" if mode == "opus-gpu" else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("未检测到 CUDA，请选择 CPU 模式。")
    if device == "cpu":
        torch.set_num_threads(min(6, os.cpu_count() or 1))
    model = LocalTranslator(OPUS, device, ADAPTER if ADAPTER.is_file() else None)

    def translate(source):
        tokens = model.tokenizer(model.prefix + source)["input_ids"]
        if len(tokens) > 192:
            raise ValueError("原文超过 OPUS-MT 的输入限制，请缩短该段或使用 Hy-MT2。")
        return model.translate_many([source])[0]

    yield translate


def cache_key(mode):
    """Invalidate translations when the selected local weights change."""
    paths = [SERVER, GGUF] if mode.startswith("hy-") else [
        OPUS / "pytorch_model.bin", OPUS / "model.safetensors", ADAPTER]
    return "v3:" + mode + ":" + ",".join(str(p.stat().st_mtime_ns) if p.is_file() else "-" for p in paths)


def context_for(rows, index):
    """Only pass a short adjacent clause across a likely mid-sentence cut."""
    def joined(left, right):
        return (0 <= right.start_ms-left.start_ms and right.start_ms-left.end_ms <= 1500
                and not re.search(r'[.?!。？！]["”’)]*$', left.english))

    before = after = ""
    if index and joined(rows[index-1], rows[index]):
        before = re.split(r"[.?!。？！]\s+", rows[index-1].english)[-1][-140:]
    if index+1 < len(rows) and joined(rows[index], rows[index+1]):
        after = re.split(r"[.?!。？！]\s+", rows[index+1].english)[0][:140]
    return before, after


def translate_rows(rows, mode, previous, progress, cancelled):
    # Cache raw output. The surrounding text may have changed since the previous edit.
    sources = [r.english for r in rows]
    raw, pending, keys = {}, {}, []
    for i, source in enumerate(sources):
        before, after = context_for(rows, i) if mode.startswith("hy-") else ("", "")
        key = json.dumps([before, source, after], ensure_ascii=False)
        keys.append(key)
        if not re.search("[a-zA-Z]", source):
            raw[key] = source
        elif previous.get(key):
            raw[key] = previous[key]
        else:
            pending[key] = (source, before, after)
    if pending:
        with engine(mode, cancelled) as translate:
            for j, (key, (source, before, after)) in enumerate(pending.items(), 1):
                if cancelled():
                    raise InterruptedError
                progress(j, len(pending))
                extra = {"before": before, "after": after} if before or after else {}
                result = translate(model_input(source), **extra).strip()
                if not result:
                    raise ValueError(f"第 {sources.index(source)+1} 段译文为空。")
                raw[key] = result
    if cancelled():
        raise InterruptedError
    output = []
    for i, row in enumerate(rows):
        neighbors = " ".join(sources[max(0, i-1):i] + sources[i+1:i+2])
        target = apply_course_terms(row.english, raw[keys[i]], neighbors)
        output.append(replace(row, chinese=target))
    return output, raw, len(pending)


def audio_key(path):
    path = Path(path).resolve()
    stat = path.stat()
    return json.dumps([os.path.normcase(str(path)), stat.st_size, stat.st_mtime_ns])


class SubtitleStore:
    """Use the correction service's database and verify ownership on every call."""
    def __init__(self, auth):
        self.auth = auth

    @staticmethod
    def schema(db):
        db.execute("""CREATE TABLE IF NOT EXISTS bilingual_lessons (
            owner INTEGER REFERENCES correction_accounts(id), audio_key TEXT,
            original TEXT NOT NULL, mode TEXT NOT NULL, model_key TEXT NOT NULL,
            translations TEXT NOT NULL, PRIMARY KEY (owner, audio_key))""")

    def load(self, token, key):
        with self.auth.connect() as db:
            owner = self.auth.require(db, token).id
            self.schema(db)
            row = db.execute("SELECT * FROM bilingual_lessons WHERE owner=? AND audio_key=?",
                             (owner, key)).fetchone()
            if row:
                return (json.loads(row["original"]), row["mode"], row["model_key"],
                        json.loads(row["translations"]))

    def save(self, token, key, original, mode, model_key, translations):
        if audio_key(original["audio"]) != key:
            raise ValueError("音频已更改，请重新转写。")
        with self.auth.connect(write=True) as db:
            owner = self.auth.require(db, token).id
            self.schema(db)
            db.execute("INSERT OR REPLACE INTO bilingual_lessons VALUES (?, ?, ?, ?, ?, ?)",
                       (owner, key, json.dumps(original, ensure_ascii=False), mode, model_key,
                        json.dumps(translations, ensure_ascii=False)))
