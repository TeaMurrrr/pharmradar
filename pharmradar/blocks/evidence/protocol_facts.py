"""Факты протокола о выбранном препарате без интерпретации моделью."""


def protocol_facts(study, card):
    """Извлечь сведения при точном совпадении имени или алиаса препарата.

    Спонсор относится к исследованию, а не автоматически к правам на
    препарат. Фаза и статус описывают протокол, не регистрационный статус.
    """
    protocol = study.get("protocolSection", {})
    nct = protocol.get("identificationModule", {}).get("nctId")
    if not nct:
        return []
    names = {
        n.strip().casefold()
        for n in [card.get("name", ""), *card.get("aliases", [])]
        if isinstance(n, str) and n.strip()
    }
    module = protocol.get("armsInterventionsModule", {})
    interventions = module.get("interventions", [])
    matches = [
        (index, item)
        for index, item in enumerate(interventions)
        if item.get("type") in ("DRUG", "BIOLOGICAL")
        and names.intersection(
            n.strip().casefold()
            for n in [item.get("name", ""), *item.get("otherNames", [])]
            if isinstance(n, str) and n.strip()
        )
    ]
    if not matches:
        return []
    status = protocol.get("statusModule", {})
    version = status.get("lastUpdatePostDateStruct", {}).get("date")
    facts = []

    def add(key, label, value, path, context=""):
        if isinstance(value, str) and value.strip():
            facts.append(
                {
                    "key": key,
                    "label": label,
                    "value": value.strip(),
                    "path": "protocolSection." + path,
                    "study_id": nct,
                    "version_date": version,
                    "source_url": "https://clinicaltrials.gov/study/" + nct,
                    "context": context,
                }
            )

    sponsor = protocol.get("sponsorCollaboratorsModule", {})
    add(
        "sponsor",
        "Спонсор исследования",
        sponsor.get("leadSponsor", {}).get("name"),
        "sponsorCollaboratorsModule.leadSponsor.name",
        "Спонсор исследования; не подтверждение разработчика или прав",
    )
    phases = protocol.get("designModule", {}).get("phases", [])
    add(
        "phase",
        "Фаза исследования",
        " / ".join(phases),
        "designModule.phases",
        "Фаза протокола; не стадия регистрации",
    )
    add(
        "status",
        "Статус исследования",
        status.get("overallStatus"),
        "statusModule.overallStatus",
        "Статус текущей версии протокола",
    )
    arms = module.get("armGroups", [])
    for index, item in matches:
        groups = item.get("armGroupLabels", [])
        context = (
            item["name"]
            + "; группы: "
            + (", ".join(groups) or "связь не указана")
        )
        add(
            "regimen",
            "Описание вмешательства",
            item.get("description"),
            f"armsInterventionsModule.interventions[{index}].description",
            context,
        )
        for arm_index, arm in enumerate(arms):
            if arm.get("label") in groups:
                add(
                    "arm",
                    "Схема группы",
                    arm.get("description"),
                    f"armsInterventionsModule.armGroups[{arm_index}]"
                    ".description",
                    context + "; тип: " + arm.get("type", "не указан"),
                )
    # Контроль ищем только относительно экспериментальной группы
    # выбранного препарата; сам препарат не становится своим аналогом.
    target_groups = {
        group
        for _, item in matches
        for group in item.get("armGroupLabels", [])
    }
    experimental = any(
        a.get("label") in target_groups and a.get("type") == "EXPERIMENTAL"
        for a in arms
    )
    controls = {
        a.get("label") for a in arms if a.get("type") == "ACTIVE_COMPARATOR"
    }
    matched_indices = {index for index, _ in matches}
    if experimental:
        for index, item in enumerate(interventions):
            if (
                index not in matched_indices
                and item.get("type") in ("DRUG", "BIOLOGICAL")
                and controls.intersection(item.get("armGroupLabels", []))
            ):
                add(
                    "comparator",
                    "Активный контроль",
                    item.get("name"),
                    f"armsInterventionsModule.interventions[{index}].name",
                    "Контроль в этом протоколе; не полный список конкурентов",
                )
    return facts
