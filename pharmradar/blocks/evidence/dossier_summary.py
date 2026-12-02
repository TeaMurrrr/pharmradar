"""Передача материалов досье для общей схемы и российской когорты."""

from pharmradar.blocks.cohorts.profiles import draft_profile


def summarize_cohorts(dossier, *, progress=None):
    """Составить единый профиль карточки с российской когортой."""
    evidence = []
    total = sum(len(s["items"]) for s in dossier["sections"][:2])
    for section in dossier["sections"][:2]:
        remaining = 12000
        for item in section["items"]:
            text = item["text"][: min(3000, remaining)]
            if not text:
                continue
            remaining -= len(text)
            evidence.append(
                {
                    "source_id": str(item["source_id"]),
                    "title": item["title"],
                    "diseases": item.get("diseases", []),
                    "text": text,
                    "truncated": len(text) < len(item["text"]),
                }
            )
    result = draft_profile(
        {
            "card": dossier["card"]["name"]
            + (
                " при " + dossier["indication"]["name"]
                if dossier.get("indication")
                else ""
            ),
            "kind": dossier["card"].get("kind", ""),
            "since": dossier["since"],
            "through": dossier["through"],
            "evidence": evidence,
        },
        progress=progress,
    )
    partial = len(evidence) < total or any(e["truncated"] for e in evidence)
    if partial:
        result["message"] += (
            " Использована часть материалов из-за размера запроса."
        )
    return result
