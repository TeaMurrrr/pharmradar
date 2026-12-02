"""Предварительные признаки связи аннотации с протоколом, без допуска."""

import re

from .criteria import extract_criteria


def abstract_context(article, protocol):
    """Найти явные названия и критерии с цитатами для экспертной сверки.

    Совместное упоминание не устанавливает роль вмешательства или когорту
    результата. Отсутствие названия не является отрицательным доказательством.
    """
    sources = [
        {
            "text": article.get("title", ""),
            "path": f"PubmedArticle[PMID={article['pmid']}]/ArticleTitle",
            "scope": "publication_title",
        },
        *[
            {**part, "scope": "publication_abstract"}
            for part in article.get("abstract", [])
        ],
    ]
    terms = []
    for drug in protocol.get("armsInterventionsModule", {}).get(
        "interventions", []
    ):
        if drug.get("type") not in ("DRUG", "BIOLOGICAL"):
            continue
        for name in [drug.get("name"), *drug.get("otherNames", [])]:
            if name and len(name.strip()) >= 3:
                terms.append(("drug", drug["name"], name))
    for name in protocol.get("conditionsModule", {}).get("conditions", []):
        terms.append(("condition", name, name))
    matches = []
    seen = set()
    for source in sources:
        text = source["text"]
        for kind, canonical, term in terms:
            pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
            for match in re.finditer(pattern, text, re.I):
                key = (kind, canonical, source["path"], match.span())
                if key in seen:
                    continue
                seen.add(key)
                matches.append(
                    {
                        "kind": kind,
                        "name": canonical,
                        "quote": text[
                            max(0, match.start() - 80) : match.end() + 80
                        ],
                        "path": source["path"],
                        "start": match.start(),
                        "end": match.end(),
                        "status": "requires_review",
                    }
                )
    return {
        "mentions": matches,
        "criteria": extract_criteria(sources),
        "status": "requires_review",
        "note": "Совпадения названий не подтверждают роль препарата, "
        "когорту результата или соответствие выбранному показанию. "
        "Отрицания и критерии исключения требуют смысловой проверки.",
    }
