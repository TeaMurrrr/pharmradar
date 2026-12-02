"""Консервативные кандидаты исходов из явных дробей в аннотации."""

import re

ENDPOINT = re.compile(r"\b(?:PSA50|ORR|objective response)\b", re.I)
COUNT = re.compile(
    r"(?<![\w./])(?P<n>\d+)\s+(?:of|out of)\s+(?P<d>\d+)"
    r"\s+(?:evaluable\s+)?patients\b",
    re.I,
)


def abstract_outcomes(article):
    """Выделить одну явную дробь и один исход в предложении Results.

    Это кандидаты для проверки, не доказанная связь числа с исходом.
    Проценты не пересчитываются, enrollment и соседние фразы не используются.
    """
    rows = []
    for part in article.get("abstract", []):
        if part.get("label", "").strip().upper() != "RESULTS":
            continue
        text = part["text"]
        for sentence in re.finditer(r"[^.!?\n]+[.!?]?", text):
            quote = sentence.group()
            endpoints = list(ENDPOINT.finditer(quote))
            counts = list(COUNT.finditer(quote))
            if len(endpoints) != 1 or len(counts) != 1:
                continue
            count = counts[0]
            numerator, denominator = int(count["n"]), int(count["d"])
            if denominator <= 0 or numerator > denominator:
                continue
            rows.append(
                {
                    "pmid": article["pmid"],
                    "outcome": endpoints[0].group(),
                    "numerator": numerator,
                    "denominator": denominator,
                    "denominator_unit": "patients",
                    "quote": quote,
                    "path": part["path"],
                    "start": sentence.start(),
                    "end": sentence.end(),
                    "status": "requires_review",
                    "summary_eligible": False,
                    "note": "Проверить связь числа с исходом, отрицание, "
                    "препарат, группу пациентов и срок оценки.",
                }
            )
    return rows
