"""Отбор препаратов среза и чтение их истории по запросу досье."""

import json
from contextlib import closing
from datetime import date
from http.client import HTTPException

from pharmradar.blocks.evidence.publications import REVIEWED_RESULTS
from pharmradar.blocks.evidence.selection import (
    assess,
    decide,
    registry_gate,
    registry_signals,
)
from pharmradar.blocks.identity.cards import card_id_for, get_card
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.records import normalize
from pharmradar.database import connect

from .dossier import dossier_materials


def history_inputs(db, names, evaluated_on):
    """Найти все локальные даты препарата; вернуть только реквизиты версий."""
    records, cards = {}, {}
    for name in names:
        card_id = card_id_for(db, "drug", name)
        if card_id:
            cards[card_id] = get_card(db, card_id)
    queries = [{"card": key} for key in cards] or [
        {"q": name} for name in names if len(name) <= 240
    ]
    for query in queries:
        offset = 0
        while True:
            page = search(db, **query, through=evaluated_on, offset=offset)
            for event in page["items"]:
                for proof in event["confirmations"]:
                    stamp = proof["published"] or proof["event_date"]
                    if stamp and stamp <= evaluated_on:
                        records[proof["id"]] = {
                            "proof": proof,
                            "locator": report_locator(db, proof["id"]),
                        }
            offset += len(page["items"])
            if offset >= page["total"]:
                break
    return {"records": list(records.values())}, list(cards.values())


def seed_candidates(reports, card):
    """Извлечь лекарства из вмешательств исходного среза, сохраняя роли."""
    candidates = {}
    for entry in reports:
        for study in entry["report"].get("studies", []):
            protocol = study["protocolSection"]
            nct = protocol["identificationModule"]["nctId"]
            module = protocol.get("armsInterventionsModule", {})
            for index, intervention in enumerate(
                module.get("interventions", [])
            ):
                name = intervention.get("name", "").strip()
                if intervention.get("type") not in {"DRUG", "BIOLOGICAL"}:
                    continue
                if not name or normalize(name) in {"placebo", "плацебо"}:
                    continue
                candidate = candidates.setdefault(
                    normalize(name), {"name": name, "origins": []}
                )
                candidate["origins"].append(
                    {
                        "study": nct,
                        "intervention": intervention,
                        "arms": module.get("armGroups", []),
                        "path": "protocolSection.armsInterventionsModule."
                        f"interventions[{index}]",
                    }
                )
    if card["kind"] == "drug":
        # Досье препарата не должно превращаться в отбор всех его компараторов.
        names = {
            normalize(n) for n in [card["name"], *card.get("aliases", [])]
        }
        candidates = {k: v for k, v in candidates.items() if k in names}
        if not candidates:
            candidates[normalize(card["name"])] = {
                "name": card["name"],
                "origins": [],
            }
    return list(candidates.values())


def select_candidates(
    inputs,
    reports,
    db_path,
    loader,
    trial_loader,
    *,
    assessor=assess,
    evaluated_on=None,
    progress=None,
):
    """Расширить историю каждого кандидата и применить воронку в памяти."""
    evaluated_on = evaluated_on or date.today().isoformat()
    seeds = seed_candidates(reports, inputs["card"])
    merged = {}
    for seed in seeds:
        with closing(connect(db_path, reader=True)) as db:
            db.execute("BEGIN")
            owner = card_id_for(db, "drug", seed["name"])
            card = get_card(db, owner) if owner else None
        key = str(owner) if owner else normalize(seed["name"])
        candidate = merged.setdefault(
            key,
            {
                "name": card["name"] if card else seed["name"],
                "aliases": card["aliases"] if card else [],
                "origins": [],
            },
        )
        candidate["origins"].extend(seed["origins"])
    rows, sources, evidence = [], {}, {}
    model_calls = 0
    cache = {str(e["record"]["proof"]["id"]): e["report"] for e in reports}
    trials = {
        study["protocolSection"]["identificationModule"]["nctId"]: e["report"]
        for e in reports
        for study in e["report"].get("studies", [])
    }
    for number, candidate in enumerate(merged.values(), 1):
        if progress:
            progress(
                f"Проверка истории препарата {number} из {len(merged)} · "
                + candidate["name"]
            )
        names = [candidate["name"], *candidate["aliases"]]
        with closing(connect(db_path, reader=True)) as db:
            db.execute("BEGIN")
            history, _ = history_inputs(db, names, evaluated_on)
        bundle, seen, seen_trials, incomplete = [], set(), set(), False
        # Исходные материалы нужны даже при отсутствии карточки/точного
        # совпадения в индексе. Остальная история расширяет, а не заменяет их.
        entries = [(e["record"], lambda _, e=e: e["report"]) for e in reports]
        entries.extend(dossier_materials(history, loader, trial_loader))
        remaining = 60000
        for position, (record, read) in enumerate(entries, 1):
            if progress:
                progress(
                    f"Загрузка истории · {candidate['name']} · "
                    f"запись {position} из {len(entries)}"
                )
            proof = record["proof"]
            key = str(proof["id"])
            locator = record["locator"]
            if key in seen:
                continue
            seen.add(key)
            try:
                if locator is None:
                    raise ValueError("Нет реквизитов источника")
                report = cache.get(key)
                if report is None:
                    nct = locator.get("study_id")
                    report = (
                        trials.get(nct)
                        if proof.get("source") == "ClinicalTrials.gov"
                        else None
                    )
                    if report is None:
                        report = read(locator)
                    cache[key] = report
                studies = report.get("studies", [])
                if studies:
                    matched = []
                    for study in studies:
                        protocol = study["protocolSection"]
                        drugs = protocol.get(
                            "armsInterventionsModule", {}
                        ).get("interventions", [])
                        if any(
                            normalize(d.get("name", ""))
                            in {normalize(n) for n in names}
                            for d in drugs
                        ):
                            if (
                                protocol["identificationModule"]["nctId"]
                                not in seen_trials
                            ):
                                matched.append(study)
                                seen_trials.add(
                                    protocol["identificationModule"]["nctId"]
                                )
                        trials[protocol["identificationModule"]["nctId"]] = (
                            report
                        )
                    if not matched:
                        continue
                    protocol = matched[0]["protocolSection"]
                    registry = registry_signals(
                        matched[0], {n.casefold() for n in names}
                    )
                    registry["reviews"] = [
                        review
                        for review in REVIEWED_RESULTS.get(
                            protocol["identificationModule"]["nctId"], ()
                        )
                        if review["available"] <= evaluated_on
                        and normalize(review["drug"])
                        in {normalize(n) for n in names}
                    ]
                    # Адреса центров и контакты не нужны для оценки.
                    clinical = {
                        k: protocol[k]
                        for k in (
                            "identificationModule",
                            "armsInterventionsModule",
                            "designModule",
                            "conditionsModule",
                            "statusModule",
                            "eligibilityModule",
                            "referencesModule",
                        )
                        if k in protocol
                    }
                    text = json.dumps(
                        {
                            "reviewed_publications": registry["reviews"],
                            "resultsSection": matched[0].get(
                                "resultsSection", {}
                            ),
                            "protocolSection": clinical,
                        },
                        ensure_ascii=False,
                    )
                else:
                    registry = None
                    text = "\n".join(s["text"] for s in report["sections"])
                if not text:
                    incomplete = True
                    continue
                clipped = text[: min(18000, remaining)]
                remaining -= len(clipped)
                incomplete |= len(clipped) < len(text)
                if not clipped:
                    continue
                bundle.append(
                    {
                        "id": key,
                        "text": clipped,
                        "registry": registry,
                        "phases": sorted(
                            {
                                p
                                for study in studies
                                for p in study["protocolSection"]
                                .get("designModule", {})
                                .get("phases", [])
                            }
                        ),
                    }
                )
                sources[key] = {
                    "proof": proof,
                    "status": "available",
                    "links": report.get("links", []),
                }
                evidence[key] = {
                    "title": "История · " + candidate["name"],
                    "text": clipped,
                    "source_id": key,
                }
            except (OSError, HTTPException, ValueError, KeyError, TypeError):
                incomplete = True
                sources[key] = {"proof": proof, "status": "unavailable"}
        if progress:
            progress("Применение правил отбора · " + candidate["name"])
        local = registry_gate(candidate, bundle, incomplete)
        if local:
            rows.append(local)
            continue
        try:
            # Группы уже есть в материалах, повторять их не нужно.
            subject = {
                **candidate,
                "origins": sorted({o["study"] for o in candidate["origins"]}),
            }
            if progress:
                progress(
                    "Клиническая интерпретация Qwen · " + candidate["name"]
                )
            model_calls += 1
            contexts = assessor(subject, inputs["card"], bundle)
            if not contexts:
                raise ValueError("Нет оценки")
            for context in contexts:
                rows.append(
                    {
                        "drug": candidate["name"],
                        **decide(
                            context,
                            incomplete=incomplete
                            or not context.get("assessment_complete", False),
                        ),
                    }
                )
        except (
            OSError,
            HTTPException,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            rows.append(
                {
                    "drug": candidate["name"],
                    **decide({}, incomplete=True),
                    "regimen": candidate["name"],
                    "population": "Не установлена",
                    "reason": "Оценка недоступна: "
                    + (
                        "лимит Qwen (HTTP 429)"
                        if "HTTP 429" in str(error)
                        else "недостаточно проверенных материалов"
                    ),
                }
            )
    return {
        "version": "candidate-funnel-v1",
        "evaluated_on": evaluated_on,
        "model_calls": model_calls,
        "rows": rows,
        "materials": list(sources.values()),
        "evidence": list(evidence.values()),
        "note": "Поиск по всей истории локального каталога до "
        + evaluated_on
        + f". Обращений к Qwen для отбора: {model_calls}. "
        "Полнота зависит от покрытия источников. "
        "Признаки Qwen — черновик; "
        "цитаты проверены на наличие в материале, смысл требует сверки. "
        "Допуск означает основание для дальнейшей проверки продукта.",
    }
