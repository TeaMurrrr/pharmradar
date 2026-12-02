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


def intervention_roles(protocol):
    """Определить роль вмешательства по явным связям групп протокола."""
    module = protocol.get("armsInterventionsModule", {})
    arms = {a.get("label"): a.get("type") for a in module.get("armGroups", [])}
    result = []
    for index, drug in enumerate(module.get("interventions", [])):
        groups = drug.get("armGroupLabels", [])
        types = {arms.get(label) for label in groups}
        if types == {"EXPERIMENTAL"}:
            role = "Вмешательство экспериментальной группы"
        elif types == {"ACTIVE_COMPARATOR"}:
            role = "Активный контроль"
        elif types == {"PLACEBO_COMPARATOR"}:
            role = "Контрольная группа плацебо"
        elif len(types - {None}) > 1:
            role = "Компонент нескольких типов групп, нужна проверка схемы"
        else:
            role = "Роль требует проверки по схеме исследования"
        result.append(
            {
                "name": drug.get("name", ""),
                "role": role,
                "groups": groups,
                "path": (
                    "protocolSection.armsInterventionsModule."
                    f"interventions[{index}]"
                ),
                "version_date": protocol.get("statusModule", {})
                .get("lastUpdatePostDateStruct", {})
                .get("date"),
            }
        )
    return result
