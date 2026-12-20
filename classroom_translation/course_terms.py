"""Context-aware corrections for known classroom terminology errors."""

import re


DATABASE_CONTEXT = re.compile(
    r"\b(?:database|dbms|neo4j|sql|acid|roll(?:back|ed back)|savepoint|"
    r"serializab\w*|abort\w*|isolation|concurrency|coordinator)\b", re.I
)
FINANCE_CONTEXT = re.compile(r"\b(?:retail|payment|purchase|credit card|buy|sell)\b", re.I)
GRAPH_CONTEXT = re.compile(
    r"\b(?:graph|graphs|vertex|vertices|node|nodes|directed|undirected|adjacency|"
    r"breadth[- ]first|depth[- ]first)\b", re.I
)
PHYSICAL_EDGE = re.compile(
    r"\bedges? of (?:an? |the )?(?:screen|paper|table|picture|page|board|knife)\b", re.I
)
ALGEBRA_CONTEXT = re.compile(
    r"\b(?:equations?|matri(?:x|ces)|coordinates?|x[- ]axis|y[- ]axis|linear algebra)\b", re.I
)


def apply_course_terms(source: str, translated: str, neighbors: str = "") -> str:
    """Replace attested mistranslations only when the English supports the term."""
    if (re.search(r"\bacid[- ]compliant\b", source, re.I)
            and re.search(r"\b(?:transactions?|dbms|databases?|neo4j|sql)\b", source, re.I)):
        translated = translated.replace("具有酸性特性", "符合 ACID 要求")
        translated = translated.replace("遵守酸性", "符合 ACID 要求")
    if ALGEBRA_CONTEXT.search(source + " " + neighbors):
        if re.search(r"\bthe origin\b(?! of\b)", source, re.I) and not re.search(
                r"\b(?:start(?:ing)?|beginning|departure)\b", source, re.I):
            translated = re.sub(r"(?<=经过)起点|(?<=通过)起点|(?<=点，)起点", "原点", translated)
        if re.search(r"\brow picture\b", source, re.I):
            translated = translated.replace("排列图", "行图")
        if re.search(r"\bcolumn picture\b", source, re.I):
            translated = translated.replace("专栏图片", "列图")
    if re.search(r"\btwo[- ]phase commit\b", source, re.I):
        translated = re.sub(r"(?:两|二|双)阶段(?:的)?承诺|两相执行", "两阶段提交", translated)
    if re.search(r"\bcommit (?:point|decision|messages?|records?)\b", source, re.I):
        translated = re.sub(r"承诺(?=点|决定|决策|消息|信息|记录)", "提交", translated)
    if re.search(r"\btransactions?\b", source, re.I):
        database = not FINANCE_CONTEXT.search(source) and DATABASE_CONTEXT.search(
            source + " " + neighbors
        )
        if database:
            translated = translated.replace("交易", "事务")
    if (re.search(r"\bedges?\b", source, re.I) and not PHYSICAL_EDGE.search(source)
            and GRAPH_CONTEXT.search(source + " " + neighbors)):
        translated = re.sub(r"边缘|边沿", "边", translated)
        if re.search(r"\bundirected[- ]edges?\b", source, re.I):
            translated = re.sub(r"(?:未定向|无方向)边", "无向边", translated)
        if re.search(r"\bdirected[- ]edges?\b", source, re.I):
            translated = re.sub(r"(?<!未)定向边|(?<!无)(?:有)?方向边|有指向的边", "有向边", translated)
    if re.search(r"\bundirected[- ]graphs?\b", source, re.I):
        translated = translated.replace("无方向图", "无向图")
    if re.search(r"\bdirected[- ]graphs?\b|\bdirected (?:and|or|versus) (?:an? )?undirected graphs?\b",
                 source, re.I):
        translated = re.sub(r"有向导图|(?<!无)(?:有)?方向图", "有向图", translated)
    return translated
