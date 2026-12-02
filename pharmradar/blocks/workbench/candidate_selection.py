"""Отбор препаратов среза и чтение их истории по запросу досье."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from http.client import HTTPException
from time import monotonic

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
                            "disease_ids": [
                                c["id"]
                                for c in event["cards"]
                                if c["kind"] == "disease"
                            ],
                            "kind": event["kind"],
                            "type_label": event["type_label"],
                        }
            offset += len(page["items"])
            if offset >= page["total"]:
                break
    return {"records": list(records.values())}, list(cards.values())


def prepared_entries(entries):
    """Объединить копии протокола до сети, сохранив подтверждения."""
    unique = {}
    entries = sorted(
        entries,
        key=lambda e: (
            event_rank(e[0]),
            e[0]["proof"].get("published")
            or e[0]["proof"].get("event_date")
            or "",
        ),
        reverse=True,
    )
    for record, loader in entries:
        locator = record["locator"] or {}
        nct = locator.get("study_id")
        key = (
            ("trial", nct)
            if nct and record["proof"].get("source") == "ClinicalTrials.gov"
            else ("proof", str(record["proof"]["id"]))
        )
        if key in unique:
            previous, _ = unique[key]
            previous["related_proofs"].append(record["proof"])
        else:
            unique[key] = (
                {**record, "related_proofs": [record["proof"]]},
                loader,
            )
    return list(unique.values())


def loaded_entries(entries, cache, trials, progress, name, metrics):
    """Читать до четырёх источников одновременно, без SQLite в потоках."""

    def read(entry):
        record, loader = entry
        locator = record["locator"]
        if locator is None:
            return record, None, ValueError("Нет реквизитов источника")
        try:
            return record, loader(locator), None
        except (
            OSError,
            HTTPException,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            return record, None, error

    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(entries), 4):
            batch = entries[start : start + 4]
            pending = []
            for record, loader in batch:
                key = str(record["proof"]["id"])
                nct = (record["locator"] or {}).get("study_id")
                report = cache.get(key)
                if (
                    report is None
                    and record["proof"].get("source") == "ClinicalTrials.gov"
                ):
                    report = trials.get(nct)
                if report is not None:
                    metrics["cache_hits"] += 1
                    pending.append((record, report, None))
                else:
                    metrics["requests"] += 1
                    pending.append(pool.submit(read, (record, loader)))
            if progress:
                progress(
                    f"Загрузка истории · {name} · "
                    f"записи {start + 1}–{start + len(batch)} "
                    f"из {len(entries)}"
                )
            for position, item in enumerate(pending, start + 1):
                result = item if isinstance(item, tuple) else item.result()
                if progress:
                    progress(
                        f"Получение материалов · {name} · "
                        f"{position} из {len(entries)}"
                    )
                yield result


def event_rank(record):
    """Ранжировать регистрацию и опубликованную фазу по метаданным каталога."""
    if record.get("kind") == "registration":
        return 5
    phases = re.findall(
        r"PHASE\s*([1-4])", record.get("type_label", "").upper()
    )
    return max(map(int, phases), default=0)


def focused_history(records, disease_ids, evaluated_on):
    """Отобрать показание и предпочесть поздние фазы."""
    relevant = [
        r
        for r in records
        if r.get("kind") != "trial"
        or bool(set(r.get("disease_ids", [])) & disease_ids)
    ]
    # Чужое показание не подтверждает зрелость выбранного применения.
    mature = any(
        (r.get("kind") == "trial" and event_rank(r) >= 3)
        or (
            r.get("kind") == "registration"
            and set(r.get("disease_ids", [])) & disease_ids
            and r.get("type_label") == "Одобрение FDA"
        )
        for r in relevant
    )
    retained = [
        r
        for r in relevant
        if not (mature and r.get("kind") == "trial" and 0 < event_rank(r) < 3)
    ]
    return retained, len(records) - len(retained)


def sufficiently_described(study, names=None):
    """Проверить полноту первичного исхода поздней сравнительной фазы."""
    protocol = study["protocolSection"]
    if names is not None:
        arms = protocol.get("armsInterventionsModule", {})
        roles = {
            a.get("label"): a.get("type") for a in arms.get("armGroups", [])
        }
        assigned = {
            roles.get(label)
            for drug in arms.get("interventions", [])
            if drug.get("name", "").casefold() in names
            for label in (drug.get("armGroupLabels") or [None])
        }
        if assigned != {"EXPERIMENTAL"}:
            return False
    design = protocol.get("designModule", {})
    results = study.get("resultsSection", {})
    if not (
        set(design.get("phases", [])) & {"PHASE3", "PHASE4"}
        and design.get("designInfo", {}).get("allocation") == "RANDOMIZED"
        and results.get("adverseEventsModule")
    ):
        return False
    for measure in results.get("outcomeMeasuresModule", {}).get(
        "outcomeMeasures", []
    ):
        counts = [
            c.get("value")
            for d in measure.get("denoms", [])
            if d.get("units", "").casefold() == "participants"
            for c in d.get("counts", [])
        ]
        readings = [
            r
            for cls in measure.get("classes", [])
            for cat in cls.get("categories", [])
            for r in cat.get("measurements", [])
            if r.get("value") not in (None, "")
        ]
        if (
            measure.get("type") == "PRIMARY"
            and measure.get("timeFrame")
            and len(measure.get("groups", [])) >= 2
            and counts
            and all(str(c).isdigit() and int(c) > 0 for c in counts)
            and len({r.get("groupId") for r in readings}) >= 2
        ):
            return True
    return False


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
    started = monotonic()
    metrics = {
        "records": 0,
        "grouped": 0,
        "requests": 0,
        "cache_hits": 0,
        "filtered": 0,
        "unread": 0,
    }
    scope_notes = []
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
            # Для досье препарата берём показания исходных протоколов.
            inferred_ids = set()
            for report in reports:
                for study in report["report"].get("studies", []):
                    conditions = (
                        study["protocolSection"]
                        .get("conditionsModule", {})
                        .get("conditions", [])
                    )
                    for condition in conditions:
                        owner = card_id_for(db, "disease", condition)
                        if owner:
                            inferred_ids.add(owner)
        disease_ids = {
            c["id"]
            for c in inputs.get("scope_cards", [])
            if c["kind"] == "disease"
        }
        disease_ids = disease_ids or inferred_ids
        records, filtered = focused_history(
            history["records"], disease_ids, evaluated_on
        )
        rejected_trials = {
            r["locator"].get("study_id")
            for r in history["records"]
            if r not in records and r.get("locator")
        } - {r["locator"].get("study_id") for r in records if r.get("locator")}
        history["records"] = records
        metrics["filtered"] += filtered
        if filtered:
            scope_notes.append(
                candidate["name"] + ": исключены исследования других "
                f"показаний, без привязки и ранних фаз ({filtered})."
            )
        bundle, seen, seen_trials, incomplete = [], set(), set(), False
        # Исходные материалы нужны даже при отсутствии карточки/точного
        # совпадения в индексе. Остальная история расширяет, а не заменяет их.
        entries = [
            (e["record"], lambda _, e=e: e["report"])
            for e in reports
            if (e["record"]["locator"] or {}).get("study_id")
            not in rejected_trials
            or e["record"]["proof"].get("source") != "ClinicalTrials.gov"
        ]
        entries.extend(
            (record, read)
            for record, read in dossier_materials(
                history, loader, trial_loader
            )
            if (record["locator"] or {}).get("study_id") not in rejected_trials
            or record["proof"].get("source") != "ClinicalTrials.gov"
        )
        metrics["records"] += len(entries)
        entries = prepared_entries(entries)
        metrics["grouped"] += len(entries)
        remaining = 60000
        sufficient = False
        processed = 0
        stream = loaded_entries(
            entries, cache, trials, progress, candidate["name"], metrics
        )
        for record, fetched, error in stream:
            processed += 1
            proof = record["proof"]
            for related in record.get("related_proofs", []):
                sources[str(related["id"])] = {
                    "proof": related,
                    "status": "unavailable" if error else "available",
                    "links": (fetched or {}).get(
                        "links", related.get("links", [])
                    ),
                }
            key = str(proof["id"])
            locator = record["locator"]
            if key in seen:
                continue
            seen.add(key)
            try:
                if locator is None:
                    raise ValueError("Нет реквизитов источника")
                if error:
                    raise error
                report = fetched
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
                    sufficient |= sufficiently_described(
                        matched[0], {n.casefold() for n in names}
                    )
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
            if progress and processed % 4 == 0:
                phases = sorted({p for m in bundle for p in m["phases"]})
                outcomes = sum(
                    bool(m.get("registry", {}).get("outcomes"))
                    for m in bundle
                    if m.get("registry")
                )
                progress(
                    f"Проверка изученности · {candidate['name']} · "
                    f"источников {processed}, с результатами {outcomes} · "
                    + "/".join(phases)
                )
            if sufficient and not incomplete:
                metrics["unread"] += len(entries) - processed
                scope_notes.append(
                    candidate["name"] + ": достигнут порог полноты описания "
                    f"результатов, не разобрано "
                    f"{len(entries) - processed} записей."
                )
                break
        stream.close()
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
            contexts = assessor(
                subject, inputs.get("indication") or inputs["card"], bundle
            )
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
        "loading": {**metrics, "seconds": round(monotonic() - started, 2)},
        "rows": rows,
        "materials": list(sources.values()),
        "evidence": list(evidence.values()),
        "note": "Поиск по всей истории локального каталога до "
        + evaluated_on
        + f". Обращений к Qwen для отбора: {model_calls}. "
        f"Записей {metrics['records']}, после объединения "
        f"{metrics['grouped']}, загрузок {metrics['requests']}, "
        f"из памяти {metrics['cache_hits']}. "
        "Полнота зависит от покрытия источников. "
        + " ".join(scope_notes)
        + " Признаки Qwen — черновик; "
        "цитаты проверены на наличие в материале, смысл требует сверки. "
        "Допуск означает основание для дальнейшей проверки продукта.",
    }
