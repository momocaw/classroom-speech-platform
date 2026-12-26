"""Translate final Whisper segments without loading a second audio recognizer."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import re

from .course_terms import apply_course_terms, engineering_terms
from .general_translation import comparison_hint, open_translator

MODELS = Path(__file__).resolve().parents[1] / "models"
GGUF = MODELS / "Hy-MT2-1.8B-Q4_K_M.gguf"
SERVER = MODELS / "llama-vulkan" / "llama-server.exe"
OPUS = MODELS / "opus-mt-en-zh"
ADAPTER = MODELS / "classroom_adapter.safetensors"
STEM_ADAPTER = MODELS / "academic-opus" / "classroom_adapter.safetensors"
PRODUCT = re.compile(r"\b([a-z])\s+cross\s+([a-z])\b", re.I)
MATH_CONTEXT = re.compile(r"\b(?:sets?|subsets?|graphs?|vertices|vectors?|products?|matri(?:x|ces))\b", re.I)
QUANTITY_COMPARISON = re.compile(
    r"\b((?P<measure>supply|demand|price|cost|volume|quantity|amount) of [\w -]{1,45}? is )"
    r"(even )?more relative to (?=the (?P=measure) of\b)", re.I
)


def hy_input(source: str) -> str:
    """Clarify oral constructions for Hy-MT2 only, keeping both operands intact."""
    source = QUANTITY_COMPARISON.sub(r"\1\3greater than ", source)
    return re.sub(r"(^|[,.!?]\s+)chances are (?=(?:at least|at most|about|\d))",
                  r"\1it is likely that ", source, flags=re.I)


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


class TranslationIssue(RuntimeError):
    """An actionable message written for the subtitle panel, free of local paths."""


def _present(path):
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def whisper_missing():
    folder = MODELS / "whisper-small"
    required = ("config.json", "preprocessor_config.json", "model.safetensors")
    return (not all(_present(folder / name) for name in required)
            or not (_present(folder / "tokenizer.json")
                    or (_present(folder / "vocab.json") and _present(folder / "merges.txt"))))


def hy_ready():
    return _present(SERVER) and _present(GGUF)


def opus_ready():
    files = ("config.json", "source.spm", "target.spm", "vocab.json")
    return (all(_present(OPUS / name) for name in files)
            and any(_present(OPUS / name) for name in ("pytorch_model.bin", "model.safetensors")))


def translation_failure(exc, mode):
    """Raw backend errors can contain machine paths or server command lines."""
    if isinstance(exc, TranslationIssue):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "缺少权重或运行文件，请检查 models 目录后重试。"
    if "out of memory" in str(exc).lower() or isinstance(exc, MemoryError):
        return "内存或显存不足，请关闭占用资源的程序后重试。"
    if isinstance(exc, TimeoutError):
        return "本地模型响应超时，请稍后重试。"
    name = "Hy-MT2" if mode.startswith("hy-") else "OPUS-MT"
    hint = "可尝试同一模型的 CPU 模式。" if mode.endswith("-gpu") else "请检查模型文件与依赖后重试。"
    return f"{name} 未能完成翻译。{hint}"


def review_reason(row: Line) -> str:
    """Flag possible loss of meaning, without silently rewriting facts."""
    reasons = []
    # Flag repeated phrases for listening, never discard speech as a presumed ASR error.
    tokens = re.findall(r"[a-z]+", row.english.lower())
    if any(tokens[i:i+n] == tokens[i+n:i+2*n] == tokens[i+2*n:i+3*n]
           for n in range(2, 7) for i in range(len(tokens) - 3*n + 1)):
        reasons.append("原文重复")
    if re.search(r"\bslaves?\b", row.english, re.I) and "奴隶" in row.chinese and re.search(
            r"\b(?:replic\w*|master|catch up|server|writes?|rights? to a slave)\b", row.english, re.I):
        reasons.append("主从术语")
    if re.search(r"\bacid[- ]compliant\b", row.english, re.I) and "ACID" not in row.chinese.upper():
        reasons.append("ACID 术语")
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
    if re.search(r"\b(?:if|unless|provided that)\b", row.english, re.I) and not re.search(
            r"如果|若|假如|假设|要是|除非|只要|是否|的话|当.+时|一旦|前提", row.chinese):
        reasons.append("条件")
    if re.search(r"\b(?:chances are|probably|likely)\b", row.english, re.I) and not re.search(
            r"可能|或许|大概|很有机会|多半|大概率|很有希望|很有把握|也许", row.chinese):
        reasons.append("可能性")
    for bound, expected in (("least", "至少|最少|不低于|不少于|以上"),
                            ("most", "至多|最多|不多于|不超过|以下")):
        if re.search(rf"\bat {bound}\b", row.english, re.I) and not re.search(expected, row.chinese):
            reasons.append("数量界限")
            break
    if re.search(r"\d\s*%|\bper ?cent\b", row.english, re.I) and not re.search(r"[%％]|百分之", row.chinese):
        reasons.append("百分比")
    # A correct-looking translation can invert which quantity is larger.
    if re.search(r"\b(?:more|less|greater|larger|fewer|smaller|higher|lower)\b"
                 r"[^.?!]{0,45}\b(?:than|relative to)\b", row.english, re.I):
        reasons.append("比较方向")
    return "、".join(reasons)


@contextmanager
def engine(mode, cancelled):
    if mode.startswith("hy-"):
        if not hy_ready():
            alternative = "也可选择 OPUS-MT · CPU。" if opus_ready() else ""
            raise TranslationIssue("请补齐 models 下的 Hy-MT2 权重和 llama-vulkan/llama-server.exe "
                                   "后再次点击“生成双语字幕”。" + alternative)
        with open_translator(SERVER, GGUF, mode == "hy-gpu", cancelled) as model:
            yield model.translate
        return
    if not opus_ready():
        alternative = "也可选择 Hy-MT2 · CPU。" if hy_ready() else ""
        raise TranslationIssue("请补齐 models/opus-mt-en-zh 下的配置、词表和权重后再次点击“生成双语字幕”。"
                               + alternative)
    import torch
    from .translation_core import LocalTranslator

    device = "cuda" if mode.endswith("-gpu") else "cpu"
    adapter = STEM_ADAPTER if mode.startswith("stem-") else ADAPTER
    if mode.startswith("stem-") and not adapter.is_file():
        raise TranslationIssue("未找到工科适配权重，请切换到 OPUS-MT 课程版或重新训练。")
    if device == "cuda" and not torch.cuda.is_available():
        raise TranslationIssue("未检测到 CUDA，请选择 OPUS-MT 的 CPU 模式。")
    if device == "cpu":
        torch.set_num_threads(min(6, os.cpu_count() or 1))
    model = LocalTranslator(OPUS, device, adapter if adapter.is_file() else None)

    def translate(source):
        tokens = model.tokenizer(model.prefix + source)["input_ids"]
        if len(tokens) > 192:
            raise TranslationIssue("原文超过 OPUS-MT 的输入限制，请缩短该段。" +
                                   ("也可选择 Hy-MT2。" if hy_ready() else ""))
        return model.translate_many([source])[0]

    yield translate


def cache_key(mode):
    """Invalidate translations when the selected local weights change."""
    paths = [SERVER, GGUF] if mode.startswith("hy-") else [
        OPUS / "pytorch_model.bin", OPUS / "model.safetensors",
        STEM_ADAPTER if mode.startswith("stem-") else ADAPTER]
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


def translate_rows(rows, mode, previous, progress, cancelled, *, use_context=True):
    # Cache raw output. The surrounding text may have changed since the previous edit.
    sources = [r.english for r in rows]
    raw, pending, keys = {}, {}, []
    for i, source in enumerate(sources):
        before, after = context_for(rows, i) if use_context and mode.startswith("hy-") else ("", "")
        parts = [before, source, after]
        prepared = model_input(source)
        if mode.startswith("hy-"):
            revised = hy_input(prepared)
            hint = comparison_hint(revised)
            if revised != prepared or hint:
                # Refresh only entries affected by a changed prompt.
                parts.extend([revised, hint])
            prepared = revised
        key = json.dumps(parts, ensure_ascii=False)
        keys.append(key)
        if not re.search("[a-zA-Z]", source):
            raw[key] = source
        elif previous.get(key):
            raw[key] = previous[key]
        else:
            pending[key] = (i, prepared, before, after)
    if pending:
        with engine(mode, cancelled) as translate:
            for j, (key, (index, prepared, before, after)) in enumerate(pending.items(), 1):
                if cancelled():
                    raise InterruptedError
                progress(j, len(pending))
                extra = {"before": before, "after": after} if before or after else {}
                result = translate(prepared, **extra).strip()
                if not result:
                    raise TranslationIssue(f"第 {index+1} 段译文为空，请核对原文后重试。")
                raw[key] = result
    if cancelled():
        raise InterruptedError
    output = []
    for i, row in enumerate(rows):
        neighbors = " ".join(sources[max(0, i-1):i] + sources[i+1:i+2])
        target = apply_course_terms(row.english, raw[keys[i]], neighbors)
        if mode.startswith("stem-"):
            target = engineering_terms(row.english, target)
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
