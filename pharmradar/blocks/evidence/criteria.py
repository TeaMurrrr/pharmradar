"""Явные клинические критерии с координатами и областью применения."""

import re

PATTERNS = {
    "stage": re.compile(
        r"\b(?:non[- ]metastatic|metastatic|locally advanced|localized)\b"
        r"|\bstage\s+(?:IV|III|II|I|[1-4])(?:[ABC])?\b"
        r"|\b(?:неметастатическ|метастатическ|местнораспростран[её]нн)"
        r"[а-яё]*|\b(?:IV|III|II|I|[1-4])\s+стади[а-яё]*",
        re.I,
    ),
    "line": re.compile(
        r"\b(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]line\b"
        r"|\b(?:перв[а-яё]*|втор[а-яё]*|треть[а-яё]*|четв[её]рт[а-яё]*)"
        r"\s+лини[а-яё]*",
        re.I,
    ),
    "biomarker": re.compile(
        r"\b(?:AR\s+LBD|BRCA1(?:/2)?|BRCA2|HER[- ]?2|EGFR|ALK|ROS1"
        r"|KRAS|NRAS|BRAF|PD[- ]?L1|MSI|dMMR|HRD)\b"
        r"(?:[- ](?:positive|negative|mutant|mutated|high|low|"
        r"wild[- ]type)|[+-])?"
        r"|\b(?:AR\s+LBD|BRCA1(?:/2)?|BRCA2|HER[- ]?2|EGFR|ALK|ROS1"
        r"|KRAS|NRAS|BRAF|PD[- ]?L1)[+-](?!\w)",
        re.I,
    ),
}
HEADING = re.compile(
    r"(?P<exclude>exclusion\s+criteria|критерии\s+исключения)"
    r"|(?P<include>inclusion\s+criteria|критерии\s+включения)",
    re.I,
)
NEGATION = re.compile(
    r"\b(?:no|not|without|exclude[ds]?|excluding|absence|отсутств[а-яё]*"
    r"|без|не|исключ[а-яё]*)\b",
    re.I,
)


def extract_criteria(sources):
    """Найти упоминания, сохраняя заголовок включения/исключения и отрицание.

    Результат является набором кандидатов для сверки. Один критерий протокола
    не переносится автоматически на отдельную когорту или строку исхода.
    """
    evidence = []
    for source in sources:
        text = source["text"] or ""
        headings = (
            list(HEADING.finditer(text))
            if source["scope"] == "protocol"
            else []
        )
        for field, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                before = [h for h in headings if h.end() <= match.start()]
                section = (
                    (
                        "exclusion"
                        if before[-1].lastgroup == "exclude"
                        else "inclusion"
                    )
                    if before
                    else "unspecified"
                )
                line_start = text.rfind("\n", 0, match.start()) + 1
                line_end = text.find("\n", match.end())
                if line_end < 0:
                    line_end = len(text)
                start = max(line_start, match.start() - 160)
                end = min(line_end, match.end() + 160)
                prefix = text[
                    max(line_start, match.start() - 80) : match.start()
                ]
                evidence.append(
                    {
                        "field": field,
                        "value": match.group(),
                        "quote": text[start:end],
                        "quote_start": start,
                        "start": match.start(),
                        "end": match.end(),
                        "path": source["path"],
                        "scope": source["scope"],
                        "section": section,
                        "negation_detected": bool(NEGATION.search(prefix)),
                        "status": "requires_review",
                    }
                )
    return {
        field: [e for e in evidence if e["field"] == field] or None
        for field in PATTERNS
    }
