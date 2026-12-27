"""Constrained edits for timestamped classroom transcripts."""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


FAITHFUL = "faithful"
CLEAN = "clean"
MODES = (FAITHFUL, CLEAN)
MODEL_PATH = Path(__file__).resolve().parent / "experiments" / "correction" / "model.json"
THRESHOLD = 0.75

TERMS = {
    "sensor note": ("sensor node", r"\b(?:wireless|gateway|battery|telemetry|iot)\b", "sensor_node", 1),
    "cash miss": ("cache miss", r"\b(?:memory|processor|latency|cpu|cache)\b", "cache_miss", 1),
    "gradient decent": ("gradient descent", r"\b(?:learning|optimizer|loss|weights|training)\b", "gradient_descent", 1),
    "low past filter": ("low pass filter", r"\b(?:signal|frequency|frequencies|cutoff)\b", "low_pass_filter", 1),
    "bit era rate": ("bit error rate", r"\b(?:channel|receiver|noise|transmission)\b", "bit_error_rate", 1),
    "递规": ("递归", r"函数|调用|基例|基准|终止|栈|算法|斐波那契", "recursion", 1),
    "字点": ("字典", r"键|值|映射|容器|哈希|存储", "dictionary", 1),
    "元祖": ("元组", r"元素|不可变|容器|列表|解包|括号", "tuple", 1),
    "迭带": ("迭代", r"循环|遍历|生成器|对象|次数|算法", "iteration", 1),
    "冒泡排续": ("冒泡排序", r"交换|相邻|比较|数组|算法", "bubble_sort", 1),
    "pie thon": (
        "Python", r"\b(?:code|language|programming|script|interpreter|install)\b|代码|语言|解释器",
        "python", 1,
    ),
    "num pie": (
        "NumPy", r"\b(?:array|arrays|matrix|library|vector|vectors|import)\b|数组|矩阵",
        "numpy", 1,
    ),
    "panda s": (
        "pandas", r"\b(?:dataframe|data frame|library|import|csv|data analysis)\b|数据框|读表",
        "pandas", 1,
    ),
    "metacash": (
        "Memcached", r"cache|cluster|node|key|缓存|集群|节点|键", "memcached", 2,
    ),
    "mcash": (
        "Memcached", r"cache|cluster|node|key|缓存|集群|节点|键", "memcached", 2,
    ),
    "asset properties": (
        "ACID properties",
        r"neo4j|graph database|database|transaction|consisten|acid|property model",
        "acid_properties", 2,
    ),
}
TERM_PATTERN = re.compile(
    "|".join(
        re.escape(term) if not term.isascii()
        else rf"(?<![a-zA-Z0-9_]){re.escape(term)}(?![a-zA-Z0-9_])"
        for term in sorted(TERMS, key=len, reverse=True)
    ),
    re.IGNORECASE | re.ASCII,
)
TERM_CUES = {term: re.compile(cue, re.IGNORECASE) for term, (_, cue, _, _) in TERMS.items()}
FILLER = re.compile(
    r"(?=(?:\A|(?<=[。！？!?；;，,]))[ \t]*"
    r"(?P<edit>(?P<word>嗯+|呃+|唔+|那个|就是|uh+|um+|well|so)[，,][ \t]*)"
    r"[^\s。！？!?；;，,])",
    re.IGNORECASE,
)
STRONG_FILLER = re.compile(r"^(?:嗯+|呃+|唔+|uh+|um+)$", re.IGNORECASE)
CLAUSE_BREAK = re.compile(r"[。！？!?；;\r\n]|(?<!\d)\.(?=\s|$)")
LITERAL = re.compile(
    r'“[^”]*”|「[^」]*」|『[^』]*』|《[^》]*》|「[^」]*$|“[^”]*$|'
    r'`[^`\r\n]*(?:`|$)|"[^"\r\n]*(?:"|$)|(?<!\w)\x27[^\x27\r\n]*\x27(?!\w)'
)
LITERAL_CUE = re.compile(
    r"文件名|用户名|人名|姓名|名为|叫做|角色叫|原话|引号|逐字|口令|拼写|代号|命令|变量名|字段名|加引号|"
    r"\b(?:file\s*name|named|name\s+is|call\s+it|verbatim|quote|quoted|spell|spelling|"
    r"literal|identifier|command|variable\s+name)\b",
    re.IGNORECASE,
)
FACT = re.compile(
    r"\d+(?:[.,:/\-–~]\d+)*(?:\s?(?:%|％|°[CF]|ms\b|kg\b|GB\b|MB\b|am\b|pm\b))?"
    r"|[〇零一二两三四五六七八九十百千万亿]+(?:年|月|日|号|点|分|秒|周|次|米|元|页|章|节|行|倍|位|个)?"
    r"|周[一二三四五六日天]|星期[一二三四五六日天]|今天|明天|后天|昨天|下周|本周|"
    r"上午|下午|晚上|中午|截止|提交|考试|测验|取消|改期|延期|推迟|提前|必须|禁止|"
    r"不能|不得|不要|不必|没有|未曾|尚未|无需|不|没|未|别|勿"
    r"|\b(?:no|not|never|without|cannot|must|required|due|deadline|submit|exam|"
    r"cancel(?:led|ed)?|rescheduled?|postponed?|today|tomorrow|yesterday|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\b[a-z]+n['’]t\b"
    r"|\b(?:[a-z]+_[a-z0-9_]+|[a-z]+\.[a-z]{1,8})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    replacement: str
    kind: str
    context: str
    protected: bool
    key: str

    @property
    def feature(self) -> str:
        return f"{self.kind}:{self.key}/{self.context}"


def protected_facts(text: str) -> tuple[str, ...]:
    spans = [*FACT.finditer(text), *LITERAL.finditer(text)]
    return tuple(match.group() for match in sorted(spans, key=lambda item: item.span()))


def candidates(text: str, mode: str) -> list[Edit]:
    if mode not in MODES:
        raise ValueError("未知纠错模式。")

    edits = []
    literal_spans = [match.span() for match in LITERAL.finditer(text)]
    boundaries = [0, *(match.end() for match in CLAUSE_BREAK.finditer(text)), len(text)]
    for start, end in zip(boundaries, boundaries[1:]):
        clause = text[start:end]
        literal_context = bool(LITERAL_CUE.search(clause))

        def is_protected(local_start: int, local_end: int) -> bool:
            return literal_context or any(
                start + local_start < right and start + local_end > left
                for left, right in literal_spans
            )

        for match in TERM_PATTERN.finditer(clause):
            term = match.group().lower()
            replacement, _, key, minimum_context_hits = TERMS[term]
            cue_hits = len(TERM_CUES[term].findall(text))
            context = "supported" if cue_hits >= minimum_context_hits else "unclear"
            edits.append(Edit(start + match.start(), start + match.end(), replacement,
                              "term", context, is_protected(*match.span()), key))
        if mode == CLEAN:
            for match in FILLER.finditer(clause):
                left, right = match.span("edit")
                context = "strong" if STRONG_FILLER.fullmatch(match["word"]) else "ambiguous"
                edits.append(Edit(start + left, start + right, "", "filler", context,
                                  is_protected(left, right), ""))
    return sorted(edits, key=lambda item: item.start)


@lru_cache(maxsize=1)
def load_model() -> dict:
    with MODEL_PATH.open(encoding="utf-8") as file:
        model = json.load(file)
    if model["version"] != 2:
        raise ValueError("纠错模型格式不兼容，请重新训练。")
    return model


def correct_text(
    text: str, mode: str, *, model: dict | None = None, rules_only: bool = False
) -> str:
    edits = candidates(text, mode)
    if not edits:
        return text
    scores = {} if rules_only else (model if model is not None else load_model())["scores"]
    facts = protected_facts(text)
    result = text
    for edit in reversed(edits):
        if edit.protected or (not rules_only and scores.get(edit.feature, 0) < THRESHOLD):
            continue
        proposed = result[:edit.start] + edit.replacement + result[edit.end:]
        if protected_facts(proposed) == facts:
            result = proposed
    return result


def with_segment_texts(transcript: dict, texts: list[str]) -> dict:
    segments = transcript["segments"]
    if len(segments) != len(texts):
        raise ValueError("修订段数与原文不一致。")
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ValueError("每个修订段都需要保留正文。")
    return {
        **transcript,
        "segments": [{**segment, "text": text} for segment, text in zip(segments, texts)],
        "text": " ".join(texts),
    }
