"""Ограниченный поиск ссылок PubMed по точному номеру исследования."""

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode


def search_publications(nct, download):
    """Вернуть журнал запроса и PMID; сбой не означает пустую выдачу."""
    if not re.fullmatch(r"NCT\d{8}", nct):
        raise ValueError("Неверный NCT")
    query = f'"{nct}"[All Fields]'
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?"
    url += urlencode(dict(db="pubmed", term=query, retmode="json", retmax=10))
    result = {
        "query": query,
        "request": url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "status": "unavailable",
        "count": None,
        "ids": [],
    }
    try:
        body, _ = download(url)
        payload = json.loads(body)["esearchresult"]
        count = int(payload["count"])
        ids = payload["idlist"]
        if (
            count < 0
            or not isinstance(ids, list)
            or any(
                not isinstance(i, str) or not re.fullmatch(r"[1-9]\d*", i)
                for i in ids
            )
            or (count and not ids)
        ):
            raise ValueError("Неверный ответ PubMed")
        result.update(
            status="available" if count else "empty",
            count=count,
            ids=list(dict.fromkeys(ids)),
            truncated=count > len(ids),
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        result["error"] = type(error).__name__
    return result


def load_abstracts(ids, download):
    """Загрузить до десяти аннотаций одним запросом, сохранив пропуски."""
    from xml.etree import ElementTree as ET

    ids = list(dict.fromkeys(ids))
    if len(ids) > 10 or any(not re.fullmatch(r"[1-9]\d*", i) for i in ids):
        raise ValueError("Неверные PMID")
    if not ids:
        return []
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
    url += urlencode(dict(db="pubmed", id=",".join(ids), retmode="xml"))
    rows = {
        i: {
            "pmid": i,
            "status": "missing",
            "request": url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        }
        for i in ids
    }
    try:
        body, _ = download(url)
        root = ET.fromstring(body)
        if root.tag != "PubmedArticleSet":
            raise ValueError("Неверный ответ PubMed")
        for article in root.findall("PubmedArticle"):
            pmid = article.findtext("MedlineCitation/PMID")
            if pmid not in rows:
                continue
            title = article.find("MedlineCitation/Article/ArticleTitle")
            parts = article.findall(
                "MedlineCitation/Article/Abstract/AbstractText"
            )
            rows[pmid].update(
                status="available" if parts else "no_abstract",
                title="" if title is None else "".join(title.itertext()),
                abstract=[
                    {
                        "label": part.get("Label", ""),
                        "text": "".join(part.itertext()),
                        "path": (
                            f"PubmedArticle[PMID={pmid}]/AbstractText[{i}]"
                        ),
                    }
                    for i, part in enumerate(parts)
                ],
            )
    except (OSError, ValueError, ET.ParseError) as error:
        for row in rows.values():
            row.update(status="unavailable", error=type(error).__name__)
    return list(rows.values())
