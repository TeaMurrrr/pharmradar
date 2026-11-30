"""Представление исходов одной открытой версии ClinicalTrials.gov."""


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
