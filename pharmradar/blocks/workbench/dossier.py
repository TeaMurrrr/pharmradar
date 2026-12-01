"""Подбор оснований и сборка черновика досье по карточке."""

from http.client import HTTPException

from pharmradar.blocks.identity.cards import get_card
from pharmradar.blocks.monitoring.catalog import report_locator, search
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


def dossier_inputs(db, card_id, since, through):
    """Зафиксировать события и реквизиты до загрузки материалов источников."""
    if not since or not through:
        raise ValueError("Для досье задайте обе границы периода")
    card = get_card(db, card_id)
    if card is None:
        raise ValueError("Карточка не найдена")
    events = []
    offset = 0
    while True:
        page = search(
            db, card=card_id, since=since, through=through, offset=offset
        )
        events.extend(page["items"])
        offset += len(page["items"])
        if offset >= page["total"]:
            break
    records = {}
    for event in events:
        for proof in event["confirmations"]:
            stamp = proof["published"] or proof["event_date"]
            if (
                stamp
                and day(since).isoformat() <= stamp <= day(through).isoformat()
            ):
                records[proof["id"]] = {
                    "proof": proof,
                    "locator": report_locator(db, proof["id"]),
                }
    return {
        "records": list(records.values()),
        "card": card,
        "since": day(since).isoformat(),
        "through": day(through).isoformat(),
        "events": events,
    }


def build_dossier(inputs, loader):
    """Собрать черновик в памяти с пробелами по источникам и разделам."""
    sections = [
        {"title": title, "items": []}
        for title in (
            "Когорта пациентов",
            "Препарат и схема лечения",
            "Клинические доказательства",
            "Годовая потребность в РФ",
            "Продуктовая гипотеза",
        )
    ]
    materials = []
    for record in inputs["records"]:
        proof = record["proof"]
        material = {"proof": proof, "status": "available"}
        try:
            if record["locator"] is None:
                raise ValueError("Версия не найдена")
            report = loader(record["locator"])
            material["links"] = report["links"]
            for field in report["sections"]:
                title = field["title"]
                index = 2
                if title in ("Показания", "Критерии участия"):
                    index = 0
                elif title in ("Исследование", "Фаза", "Статус"):
                    index = 1
                sections[index]["items"].append(
                    {**field, "source_id": proof["id"]}
                )
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            material["status"] = "unavailable"
            material["message"] = (
                "Материал недоступен. Откройте первоисточник."
            )
        materials.append(material)
    gaps = (
        "Нужно подтвердить стадию, биомаркер и линию лечения.",
        "Нужно подтвердить дозу, форму и длительность лечения.",
        "Требуется экспертная сверка результатов и безопасности.",
        "Нужны численность когорты РФ, длительность лечения и фасовка.",
        "Ожидает заполнения автором.",
    )
    for section, gap in zip(sections, gaps):
        section["gap"] = gap
    return {
        "card": inputs["card"],
        "since": inputs["since"],
        "through": inputs["through"],
        "status": "draft",
        "sections": sections,
        "materials": materials,
        "event_count": len(inputs["events"]),
        "note": "Период задаёт отбор событий каталога. Подробности источников "
        "загружены на момент создания черновика и требуют проверки "
        "для исторического среза.",
    }
