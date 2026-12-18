# Classroom Salience Recognition Module
# Bilingual Rule-based Recognition + Machine Learning

from csv import DictReader
from functools import lru_cache
from pathlib import Path
import re


# English important knowledge indicators
IMPORTANT_KEYWORDS = [
    "very important",
    "especially important",
    "key concept",
    "key topic",
    "essential knowledge",
    "essential for",
    "must understand",
    "must be able to",
    "must memorize",
    "pay special attention",
    "pay attention to",
    "remember that",
    "common examination topic",
    "important examination topic",
    "key examination topic",
    "examination topic",
    "core concept",
    "core topic",
    "important for the examination",
    "important topic"
]

# Chinese important knowledge indicators
IMPORTANT_KEYWORDS_ZH = [
    "非常重要",
    "特别重要",
    "核心概念",
    "核心知识",
    "核心公式",
    "重点内容",
    "考试重点",
    "考试中经常会考到",
    "特别注意",
    "请注意",
    "必须掌握",
    "需要掌握",
    "不能忽略",
    "关键知识点"
]

# English course event indicators
EVENT_KEYWORDS = [
    "submit",
    "submission",
    "due",
    "deadline",
    "assignment",
    "laboratory report",
    "experiment report",
    "project proposal",
    "project presentation",
    "project demonstration",
    "upload",
    "scheduled for",
    "will be held",
    "will take place",
    "starts next",
    "quiz is scheduled",
    "examination is scheduled",
    "exam is scheduled",
    "report is due",
    "assignment is due"
]

# Chinese course event indicators
EVENT_KEYWORDS_ZH = [
    "提交",
    "截止日期",
    "截止时间",
    "实验报告",
    "作业",
    "项目展示",
    "项目演示",
    "考试安排",
    "测验安排"
]

# English normal lecture indicators
NORMAL_KEYWORDS = [
    "for example",
    "for instance",
    "to help you understand",
    "let us look at",
    "let's look at",
    "consider this example",
    "as an example",
    "one example is",
    "in this example"
]

# Chinese normal lecture indicators
NORMAL_KEYWORDS_ZH = [
    "整体安排",
    "课程安排",
    "帮助大家理解",
    "这个例子",
    "举个例子",
    "例如",
    "下面来看"
]


def build_model(english, classifier=None):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    return make_pipeline(
        (TfidfVectorizer(ngram_range=(1, 2), stop_words="english") if english
         else TfidfVectorizer(analyzer="char", ngram_range=(1, 2))),
        classifier if classifier is not None else LogisticRegression(max_iter=1000, class_weight="balanced"),
    )


def load_labels(english):
    labels = "labeled_data.csv" if english else "../salience_labels.csv"
    with (Path(__file__).parent / labels).open(encoding="utf-8-sig", newline="") as file:
        rows = list(DictReader(file))
    if not rows or any(not (row.get("text") or "").strip() or not row.get("label") for row in rows):
        raise ValueError(f"重点标注缺少文本或标签：{labels}")
    return [row["text"].strip() for row in rows], [row["label"].strip() for row in rows]


@lru_cache(maxsize=2)
def train_salience_model(english=False):
    """Train locally from labels without loading executable pickle data from the archive."""
    return build_model(english).fit(*load_labels(english))



def identify_salience(text):
    """按课堂提示词分流，其余片段用当前语言的标注数据分类。"""
    if not isinstance(text, str) or not text.strip():
        return dict(label="normal", reason="片段为空", method="fallback")
    for label, zh, en in (
        ("important", IMPORTANT_KEYWORDS_ZH, IMPORTANT_KEYWORDS),
        ("event", EVENT_KEYWORDS_ZH, EVENT_KEYWORDS),
        ("normal", NORMAL_KEYWORDS_ZH, NORMAL_KEYWORDS),
    ):
        cue = next((word for word in zh if word in text), None)
        if not cue:
            cue = next((word for word in en if re.search(
                r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text, re.I)), None)
        if cue:
            return dict(label=label, reason=f"课堂提示词「{cue}」", method="rule")
    english = not re.search(r"[\u3400-\u9fff]", text)
    model = train_salience_model(english=english)
    scores = dict(zip(model.classes_, model.predict_proba([text])[0]))
    label = str(max(scores, key=scores.get))
    if english and label == "important" and scores[label] < 0.60:
        label = "normal"
    language = "英文" if english else "中文"
    return dict(label=label, reason=f"{language}重点分类模型判定，待核对", method="machine_learning")
