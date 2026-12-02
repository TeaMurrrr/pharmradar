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
