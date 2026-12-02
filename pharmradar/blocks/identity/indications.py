"""Локальные показания препарата и основания связи."""

from pharmradar.blocks.monitoring.catalog import report_locator, search

from .cards import cards_by_event, get_card


def drug_indications(db, card_id):
    """Вернуть заболевания и подтверждения совместной записи с препаратом."""
    card = get_card(db, card_id)
    if not card or card["kind"] != "drug":
        raise ValueError("Выберите карточку препарата")
    results = {}
    offset = 0
    while True:
        page = search(db, card=card_id, offset=offset)
        proofs = {
            p["id"]: p for e in page["items"] for p in e["confirmations"]
        }
        linked = cards_by_event(db, list(proofs))
        for version, cards in linked.items():
            if not any(c["id"] == card_id for c in cards):
                continue
            for disease in cards:
                if disease["kind"] != "disease":
                    continue
                item = results.setdefault(
                    disease["id"],
                    {
                        "card": get_card(db, disease["id"]),
                        "evidence": {},
                    },
                )
                proof = proofs[version]
                locator = report_locator(db, version) or {}
                kind = locator.get("kind")
                if kind == "trial":
                    label = "Исследование"
                    basis = (
                        "Препарат и заболевание связаны с исследованием. "
                        "Показание и роль требуют проверки по группам."
                    )
                elif kind == "registration":
                    label = "Регистрационное событие"
                    basis = (
                        "Есть регистрационное событие по препарату. "
                        "Показание и территория требуют проверки по документу."
                    )
                else:
                    label = "Совместное упоминание"
                    basis = "Показание и роль препарата требуют проверки."
                item["evidence"][version] = {
                    **proof,
                    "basis": basis,
                    "kind_label": label,
                    "event_label": locator.get("type_label", ""),
                    "country": locator.get("country"),
                }
        offset += len(page["items"])
        if offset >= page["total"]:
            break
    return [
        {"card": r["card"], "evidence": list(r["evidence"].values())}
        for r in sorted(results.values(), key=lambda r: r["card"]["name"])
    ]
