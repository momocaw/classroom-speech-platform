"""Explicit, opt-in English checkpoints. No speaker identification."""
import json
from . import ROOT

PROFILES = {
    "base": ("通用多语种", "whisper-small"),
    "india": ("印度英语", "whisper-small-nptel-v2"),
    "stem": ("印度英语 + 工科", "whisper-small-india-stem"),
}
PREFERENCES = ROOT / "data" / "classroom-settings.json"


def folder(key):
    return ROOT / "models" / PROFILES[key][1]


def installed(key):
    location = folder(key)
    try:
        return all((location / f).is_file() and (location / f).stat().st_size > 0
                   for f in ("config.json", "preprocessor_config.json", "model.safetensors"))
    except OSError:
        return False


def recognizer(key):
    from whisper_asr import WhisperASR
    if key == "base":
        return WhisperASR()
    if not installed(key):
        raise FileNotFoundError("请先训练所选英语模型，或改用通用模型。")
    return WhisperASR(model_dir=folder(key))


def options(path=PREFERENCES):
    if not path.exists():
        return {}
    values = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(values, dict) or values.get("profile") not in PROFILES
            or values.get("language") not in ("en", "mixed", "zh")
            or not isinstance(values.get("translation"), str)):
        raise ValueError("本地设置无法识别")
    return values


def save_options(profile, language, translation, path=PREFERENCES):
    values = dict(profile=profile, language=language, translation=translation)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def clear_options(path=PREFERENCES):
    path.unlink(missing_ok=True)


def srt(rows):
    def clock(ms):
        h, rest = divmod(ms, 3600000)
        m, rest = divmod(rest, 60000)
        s, millis = divmod(rest, 1000)
        return f"{h:02}:{m:02}:{s:02},{millis:03}"

    blocks = []
    for i, row in enumerate(rows):
        end = min(row.end_ms, rows[i+1].start_ms) if i+1 < len(rows) else row.end_ms
        text = " ".join(row.english.split())
        if row.chinese and row.chinese != row.english:
            text += "\n" + " ".join(row.chinese.split())
        blocks.append(f"{i+1}\n{clock(row.start_ms)} --> {clock(end if end>row.start_ms else row.end_ms)}\n{text}\n")
    return "\n".join(blocks)

