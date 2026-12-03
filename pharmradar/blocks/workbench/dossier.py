"""Подбор оснований и сборка черновика досье по карточке."""

import re
from http.client import HTTPException

from pharmradar.blocks.evidence.applicability import selected_application
from pharmradar.blocks.evidence.protocol_facts import protocol_facts
from pharmradar.blocks.evidence.safety import safety_rows
from pharmradar.blocks.identity.cards import (
    cards_by_event,
    get_card,
    list_cards,
)
from pharmradar.blocks.monitoring.adapters import (
    CT_TRIAL_COUNTRIES,
    LEGACY_CT_ADAPTERS,
)
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.records import day

from .dossier_template import dossier_template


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


def dossier_inputs(
    db,
    card_id,
    since,
    through,
    *,
    disease_query="",
    progress=None,
    indication_id=None,
):
    """Зафиксировать события и реквизиты до загрузки материалов источников."""
    if not since or not through:
        raise ValueError("Для досье задайте обе границы периода")
    card = get_card(db, card_id)
    if card is None:
        raise ValueError("Карточка не найдена")
    indication = None
    if indication_id is not None:
        if isinstance(indication_id, bool) or not isinstance(
            indication_id, int
        ):
            raise ValueError("Некорректное показание")
        indication = get_card(db, indication_id)
        if (
            card["kind"] != "drug"
            or not indication
            or indication["kind"] != "disease"
        ):
            raise ValueError("Выберите показание для препарата")
        if disease_query:
            raise ValueError("Выберите отдельное показание")
    scope_cards = [card]
    if disease_query:
        if card["kind"] != "disease" or not disease_query.strip():
            raise ValueError("Общий запрос применим к заболеванию")
        scope_cards = []
        offset = 0
        while True:
            batch = list_cards(
                db, "disease", disease_query, limit=200, offset=offset
            )
            scope_cards.extend(batch)
            if len(batch) < 200:
                break
            offset += len(batch)
        if not scope_cards:
            raise ValueError("Заболевания по запросу не найдены")
        card = {**card, "name": disease_query.strip()}
    # Один протокол может относиться к нескольким формам болезни.
    # Его подтверждения загружаем один раз для общего досье.
    unique_events = {}
    for member in scope_cards:
        if progress:
            progress("Поиск событий · " + member["name"])
        offset = 0
        while True:
            page = search(
                db,
                card=member["id"],
                since=since,
                through=through,
                offset=offset,
            )
            if progress:
                progress(
                    f"Поиск событий · {member['name']} · "
                    f"{offset + len(page['items'])} из {page['total']}"
                )
            for event in page["items"]:
                key = tuple(sorted(p["id"] for p in event["confirmations"]))
                unique_events[key] = event
            offset += len(page["items"])
            if offset >= page["total"]:
                break
    events = list(unique_events.values())
    if indication:
        events = [
            e
            for e in events
            if any(c["id"] == indication_id for c in e["cards"])
        ]
    linked = cards_by_event(
        db, [p["id"] for e in events for p in e["confirmations"]]
    )
    scope_ids = {c["id"] for c in scope_cards}
    records = {}
    for event in events:
        for proof in event["confirmations"]:
            if indication and not any(
                c["id"] == indication_id for c in linked.get(proof["id"], [])
            ):
                continue
            stamp = proof["published"] or proof["event_date"]
            if (
                stamp
                and day(since).isoformat() <= stamp <= day(through).isoformat()
            ):
                records[proof["id"]] = {
                    "proof": proof,
                    "kind": event["kind"],
                    "type_label": event["type_label"],
                    "disease_ids": [
                        c["id"]
                        for c in event["cards"]
                        if c["kind"] == "disease"
                    ],
                    "diseases": sorted(
                        {
                            c["name"]
                            for c in event["cards"]
                            if c["id"] in scope_ids and c["kind"] == "disease"
                        }
                    ),
                    "locator": report_locator(db, proof["id"]),
                }
    return {
        "records": list(records.values()),
        "scope_cards": [indication] if indication else scope_cards,
        "indication": indication,
        "card": card,
        "since": day(since).isoformat(),
        "through": day(through).isoformat(),
        "events": events,
    }


def build_dossier(
    inputs,
    loader,
    *,
    trial_loader=None,
    summarizer=None,
    selector=None,
    progress=None,
):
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
    reports = []
    clinical_results = {}
    facts = {}
    safety = {}
    loaded = 0
    for record, material_loader in dossier_materials(
        inputs, loader, trial_loader
    ):
        proof = record["proof"]
        loaded += 1
        if progress:
            progress(
                f"Загрузка материала {loaded} · "
                f"{record['locator'].get('study_id') or proof['id']}"
                if record["locator"]
                else f"Проверка материала {loaded}"
            )
        material = {
            "proof": proof,
            "status": "available",
            "diseases": record.get("diseases", []),
        }
        try:
            if record["locator"] is None:
                raise ValueError("Версия не найдена")
            report = material_loader(record["locator"])
            reports.append({"record": record, "report": report})
            for study in report.get("studies", []):
                for row in safety_rows(study):
                    key = (row["study_id"], row["path"], row["version_date"])
                    safety.setdefault(key, row)
                for fact in protocol_facts(study, inputs["card"]):
                    key = (
                        fact["study_id"],
                        fact["path"],
                        fact["version_date"],
                    )
                    facts.setdefault(key, fact)
            for row in report.get("clinical_results", []):
                # Один актуальный протокол может иметь несколько региональных
                # подтверждений. Число результатов от этого не увеличивается.
                key = (
                    row.get("study_id") or str(proof["id"]),
                    row["path"],
                    row.get("version_date") or str(proof["id"]),
                )
                result = clinical_results.setdefault(
                    key,
                    {
                        **row,
                        **selected_application(
                            row, inputs["card"], inputs.get("indication")
                        ),
                        "source_id": proof["id"],
                        "source_ids": [],
                    },
                )
                if proof["id"] not in result["source_ids"]:
                    result["source_ids"].append(proof["id"])
            material["links"] = report["links"]
            for field in report["sections"]:
                title = field["title"]
                index = 2
                if title in (
                    "Показания",
                    "Критерии участия",
                    "Когорта пациентов",
                ):
                    index = 0
                elif title in (
                    "Исследование",
                    "Фаза",
                    "Статус",
                    "Препарат и схема лечения",
                ):
                    index = 1
                sections[index]["items"].append(
                    {
                        **field,
                        "source_id": proof["id"],
                        "diseases": material["diseases"],
                    }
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
    dossier = {
        "card": inputs["card"],
        "indication": inputs.get("indication"),
        "scope_cards": inputs.get("scope_cards", [inputs["card"]]),
        "since": inputs["since"],
        "through": inputs["through"],
        "status": "draft",
        "sections": sections,
        "materials": materials,
        "event_count": len(inputs["events"]),
        "clinical_results": list(clinical_results.values()),
        "protocol_facts": list(facts.values()),
        "safety_results": list(safety.values()),
        "note": "Период задаёт отбор событий каталога. Подробности источников "
        "загружены на момент создания черновика и требуют проверки "
        "для исторического среза.",
    }

    if selector is not None:
        dossier["selection"] = selector(inputs, reports)

    if summarizer is not None:
        try:
            dossier["summary"] = summarizer(dossier)
        except (
            OSError,
            HTTPException,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            dossier["summary"] = {
                "status": "unavailable",
                "message": (
                    "Достигнут лимит запросов Qwen. Повторите сборку позже."
                    if "HTTP 429" in str(error)
                    else "Сводная схема и российская когорта сейчас "
                    "недоступны. Загруженные материалы показаны ниже."
                ),
            }
    if progress:
        progress("Подготовка итогового отчёта")
    dossier["report"] = dossier_template(dossier)
    return dossier


def dossier_materials(inputs, loader, trial_loader):
    """Выдать исходные материалы и по одному протоколу на связанный NCT."""
    records = inputs["records"]
    yield from ((record, loader) for record in records)
    if trial_loader is None:
        return
    covered = {
        record["locator"].get("study_id")
        for record in records
        if record["locator"]
        and (
            record["locator"]["adapter"] in CT_TRIAL_COUNTRIES
            or record["locator"]["adapter"] in LEGACY_CT_ADAPTERS.values()
        )
    }
    protocols = {}
    for record in records:
        locator = record["locator"]
        nct = locator.get("study_id") if locator else None
        if not nct or not re.fullmatch(r"NCT[0-9]{8}", nct) or nct in covered:
            continue
        if nct not in protocols:
            url = f"https://clinicaltrials.gov/study/{nct}"
            links = [{"title": "Протокол исследования", "url": url}]
            protocols[nct] = {
                "proof": {
                    "id": nct,
                    "source": "ClinicalTrials.gov",
                    "published": None,
                    "links": links,
                    "linked_versions": [],
                },
                "diseases": [],
                "locator": {**locator, "links": links},
            }
        protocol = protocols[nct]
        protocol["proof"]["linked_versions"].append(record["proof"]["id"])
        protocol["diseases"] = sorted(
            set(protocol["diseases"] + record.get("diseases", []))
        )
    yield from ((record, trial_loader) for record in protocols.values())
