"""Сводные показатели безопасности по группам ClinicalTrials.gov."""

METRICS = (
    ("serious", "Участники с серьёзными нежелательными явлениями"),
    ("other", "Участники с прочими нежелательными явлениями"),
    ("deaths", "Умершие участники (все причины)"),
)


def safety_rows(study):
    """Сохранить собственные счётчики группы, период и координаты.

    Число участников берётся из eventGroups. Сумма частот отдельных
    событий могла бы повторно учитывать одного человека. Отсутствие
    счётчика не заменяется нулём или enrollment из протокола.
    """
    protocol = study.get("protocolSection", {})
    nct = protocol.get("identificationModule", {}).get("nctId")
    status = protocol.get("statusModule", {})
    module = study.get("resultsSection", {}).get("adverseEventsModule", {})
    rows = []
    for index, group in enumerate(module.get("eventGroups", [])):
        base = f"resultsSection.adverseEventsModule.eventGroups[{index}]"
        for key, label in METRICS:
            count = group.get(key + "NumAffected")
            denominator = group.get(key + "NumAtRisk")
            if count is None and denominator is None:
                continue
            rows.append(
                {
                    "study_id": nct,
                    "group_id": group.get("id"),
                    "group_title": group.get("title"),
                    "group_description": group.get("description"),
                    "metric": key,
                    "label": label,
                    "count": count,
                    "denominator": denominator,
                    "path": base + "." + key + "NumAffected",
                    "denominator_path": base + "." + key + "NumAtRisk",
                    "time_frame": module.get("timeFrame"),
                    "description": module.get("description"),
                    "frequency_threshold": module.get("frequencyThreshold"),
                    "version_date": status.get(
                        "lastUpdatePostDateStruct", {}
                    ).get("date"),
                    "results_published": status.get(
                        "resultsFirstPostDateStruct", {}
                    ).get("date"),
                    "source_url": (
                        "https://clinicaltrials.gov/study/" + nct
                        if nct
                        else None
                    ),
                }
            )
    return rows
