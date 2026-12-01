"""Группы и опубликованные вмешательства одного протокола исследования."""


def regimen_sections(protocol):
    """Показать схемы по группам, сохраняя исходные описания и связи."""
    module = protocol.get("armsInterventionsModule", {})
    arms = module.get("armGroups", [])
    interventions = module.get("interventions", [])
    sections = []
    labels = {arm.get("label") for arm in arms if arm.get("label")}
    for i, arm in enumerate(arms):
        label = arm.get("label")
        lines = [
            label or "Группа без названия",
            f"protocolSection.armsInterventionsModule.armGroups[{i}]",
        ]
        if arm.get("type"):
            lines.append(f"Тип группы: {arm['type']}")
        if arm.get("description"):
            lines.append(arm["description"])
        if arm.get("interventionNames"):
            lines.append(
                "Вмешательства группы: " + ", ".join(arm["interventionNames"])
            )
        matched = False
        for j, intervention in enumerate(interventions):
            # Связь задаёт реестр через armGroupLabels. По похожести
            # названий нельзя переносить дозу на контрольную группу.
            if label and label in intervention.get("armGroupLabels", []):
                matched = True
                lines.extend(intervention_lines(intervention, j))
        if not matched:
            lines.append("Описание схемы по связи armGroupLabels отсутствует.")
        sections.append(("Препарат и схема лечения", "\n".join(lines)))
    for j, intervention in enumerate(interventions):
        groups = intervention.get("armGroupLabels", [])
        if not groups or any(label not in labels for label in groups):
            lines = intervention_lines(intervention, j)
            lines.append(
                "Связь с группой требует проверки: "
                + (", ".join(groups) or "группа не указана")
            )
            sections.append(("Препарат и схема лечения", "\n".join(lines)))
    if not sections:
        sections.append(
            (
                "Препарат и схема лечения",
                "В протоколе нет описаний групп и вмешательств.",
            )
        )
    return sections


def intervention_lines(intervention, index):
    """Вернуть опубликованные поля вмешательства с координатой источника."""
    lines = [
        f"protocolSection.armsInterventionsModule.interventions[{index}]",
        intervention.get("name") or "Название вмешательства не указано",
    ]
    if intervention.get("type"):
        lines.append(f"Тип вмешательства: {intervention['type']}")
    if intervention.get("description"):
        lines.append(intervention["description"])
    else:
        lines.append("Описание дозы и режима в поле description отсутствует.")
    return lines
