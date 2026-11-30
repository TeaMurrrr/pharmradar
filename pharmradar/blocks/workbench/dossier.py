"""Подбор локальных подтверждений для черновика досье препарата."""

from pharmradar.blocks.identity.cards import get_card
from pharmradar.blocks.monitoring.catalog import search
from pharmradar.blocks.monitoring.records import day


def dossier_sources(db, card_id, since="", through="", offset=0):
    """Вернуть страницу событий препарата и версии источников за период."""
    card = get_card(db, card_id)
    if not card or card["kind"] != "drug":
        raise ValueError("Для досье выберите карточку препарата")
    start = day(since).isoformat() if since else ""
    end = day(through).isoformat() if through else ""
    page = search(db, card=card_id, since=start, through=end, offset=offset)
    events = []
    for item in page["items"]:
        proofs = []
        for proof in item["confirmations"]:
            # Поиск раскрывает все подтверждения события. В основания
            # за период включаем только версии с датой внутри границ.
            stamp = proof["published"] or proof["event_date"]
            if start and (not stamp or stamp < start):
                continue
            if end and (not stamp or stamp > end):
                continue
            proofs.append(proof)
        events.append({"title": item["type_label"], "proofs": proofs})
    return {
        "card": card,
        "since": start,
        "through": end,
        "events": events,
        "total": page["total"],
        "offset": offset,
    }
