"""Представление исходов одной открытой версии ClinicalTrials.gov."""

from datetime import date

from .applicability import result_context
from .publications import reviewed_outcome_rows


def outcome_sections(study):
    """Вернуть опубликованные измерения с группой и координатой в JSON."""
    measures = (
        study.get("resultsSection", {})
        .get("outcomeMeasuresModule", {})
        .get("outcomeMeasures", [])
    )
    if not measures:
        return [
            (
                "Клинические исходы",
                "В этой версии реестра нет таблицы результатов по исходам.",
            )
        ]
    sections = []
    for i, measure in enumerate(measures):
        path = f"resultsSection.outcomeMeasuresModule.outcomeMeasures[{i}]"
        groups = {g["id"]: g for g in measure.get("groups", [])}
        lines = [path]
        for key in ("type", "timeFrame", "populationDescription"):
            if measure.get(key):
                lines.append(f"{key}: {measure[key]}")
        # Численность относится к анализу данного исхода. Единицей учёта
        # могут быть глаза или образцы, поэтому сохраняем units реестра.
        for denom in measure.get("denoms", []):
            for count in denom.get("counts", []):
                group = count["groupId"]
                name = groups.get(group, {}).get("title", group)
                lines.append(
                    f"{name} ({group}): {count.get('value', 'нет данных')} "
                    f"{denom.get('units', '')}".rstrip()
                )
        if not measure.get("denoms"):
            lines.append("Численность для исхода не указана.")
        measured = False
        for cls in measure.get("classes", []):
            for category in cls.get("categories", []):
                for reading in category.get("measurements", []):
                    measured = True
                    group = reading["groupId"]
                    context = [
                        cls.get("title"),
                        category.get("title"),
                        groups.get(group, {}).get("title"),
                        group,
                        measure.get("paramType"),
                    ]
                    label = " · ".join(filter(None, context))
                    value = reading.get("value", "нет данных")
                    unit = measure.get("unitOfMeasure", "")
                    line = f"{label}: {value} {unit}".rstrip()
                    details = [
                        f"{key}={reading[key]}"
                        for key in ("spread", "lowerLimit", "upperLimit")
                        if key in reading
                    ]
                    if details:
                        dispersion = measure.get("dispersionType", "")
                        line += f" ({dispersion} {' '.join(details)})"
                    lines.append(line)
        if not measured:
            lines.append("Значения измерений в таблице отсутствуют.")
        title = measure.get("title") or "Исход без названия"
        sections.append((f"Клинический исход · {title}", "\n".join(lines)))
    return sections


def outcome_rows(study):
    """Извлечь измерения исходов с собственными группами и знаменателями.

    Значения сохраняются в представлении реестра. Долю нельзя превращать
    в числитель без опубликованного счётчика, а границы измерения нельзя
    автоматически считать доверительным интервалом.
    """
    protocol = study.get("protocolSection", {})
    nct = protocol.get("identificationModule", {}).get("nctId")
    status = protocol.get("statusModule", {})
    module = study.get("resultsSection", {}).get("outcomeMeasuresModule", {})
    rows = []
    for mi, measure in enumerate(module.get("outcomeMeasures", [])):
        base = f"resultsSection.outcomeMeasuresModule.outcomeMeasures[{mi}]"
        groups = {g["id"]: g for g in measure.get("groups", [])}
        for ci, cls, ki, category, ri, reading in _measurements(measure):
            group_id = reading.get("groupId")
            group = groups.get(group_id, {})
            path = f"{base}.classes[{ci}].categories[{ki}].measurements[{ri}]"
            denominators = []
            # У класса может быть собственная численность подгруппы.
            # При её наличии общую численность исхода не подставляем.
            level = cls if "denoms" in cls else measure
            denom_path = f"{base}.classes[{ci}]" if level is cls else base
            for di, denom in enumerate(level.get("denoms", [])):
                for ni, count in enumerate(denom.get("counts", [])):
                    if (
                        group_id is not None
                        and count.get("groupId") == group_id
                    ):
                        denominators.append(
                            {
                                "value": count.get("value"),
                                "units": denom.get("units"),
                                "path": (
                                    f"{denom_path}.denoms[{di}].counts[{ni}]"
                                ),
                            }
                        )
            value = reading.get("value")
            normalized = str(value).strip().casefold().replace(" ", "")
            state = (
                "missing"
                if value is None or value == ""
                else "not_reached"
                if normalized == "notreached"
                else "reported"
            )
            rows.append(
                {
                    "study_id": nct,
                    "source_url": (
                        f"https://clinicaltrials.gov/study/{nct}"
                        if nct
                        else None
                    ),
                    "path": path,
                    "group_id": group_id,
                    "group_title": group.get("title"),
                    "group_description": group.get("description"),
                    "group_link_status": "results_group"
                    if group
                    else "unknown",
                    **result_context(
                        protocol,
                        group,
                        measure.get("populationDescription"),
                        cls.get("title"),
                        category.get("title"),
                        source_paths={
                            "group": next(
                                (
                                    f"{base}.groups[{gi}].description"
                                    for gi, g in enumerate(
                                        measure.get("groups", [])
                                    )
                                    if g.get("id") == group_id
                                ),
                                None,
                            ),
                            "population": f"{base}.populationDescription",
                            "class": f"{base}.classes[{ci}].title",
                            "category": (
                                f"{base}.classes[{ci}].categories[{ki}].title"
                            ),
                        },
                    ),
                    "population": measure.get("populationDescription"),
                    "class": cls.get("title"),
                    "category": category.get("title"),
                    "outcome": measure.get("title"),
                    "outcome_type": measure.get("type"),
                    "time_frame": measure.get("timeFrame"),
                    "value": value,
                    "value_state": state,
                    "unit": measure.get("unitOfMeasure"),
                    "parameter_type": measure.get("paramType"),
                    "dispersion_type": measure.get("dispersionType"),
                    "spread": reading.get("spread"),
                    "lower_limit": reading.get("lowerLimit"),
                    "upper_limit": reading.get("upperLimit"),
                    "numerator": None,
                    "denominators": denominators,
                    "analysis_date": None,
                    "results_published": status.get(
                        "resultsFirstPostDateStruct", {}
                    ).get("date"),
                    "version_date": status.get(
                        "lastUpdatePostDateStruct", {}
                    ).get("date"),
                    "phases": protocol.get("designModule", {}).get(
                        "phases", []
                    ),
                    "design": protocol.get("designModule", {}).get(
                        "designInfo", {}
                    ),
                    "conditions": protocol.get("conditionsModule", {}).get(
                        "conditions", []
                    ),
                    "verification": "registry_extracted",
                    "limitations": [
                        note
                        for missing, note in (
                            (
                                not group,
                                "Связь с группой результата не найдена",
                            ),
                            (
                                not denominators,
                                "Знаменатель не опубликован для группы",
                            ),
                            (
                                not measure.get("timeFrame"),
                                "Срок оценки не указан",
                            ),
                            (
                                state == "missing",
                                "Значение измерения отсутствует",
                            ),
                        )
                        if missing
                    ],
                }
            )
    rows.extend(reviewed_outcome_rows(nct, date.today().isoformat()))
    return rows


def _measurements(measure):
    """Перебрать измерения с индексами классов и категорий источника."""
    for ci, cls in enumerate(measure.get("classes", [])):
        for ki, category in enumerate(cls.get("categories", [])):
            for ri, reading in enumerate(category.get("measurements", [])):
                yield ci, cls, ki, category, ri, reading
