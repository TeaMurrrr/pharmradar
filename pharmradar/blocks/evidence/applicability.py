"""Связь клинического результата со схемой и выбранным применением."""

import re


def normalized(value):
    """Привести регистр и пробелы без смыслового расширения названия."""
    return " ".join((value or "").casefold().split())


def result_context(protocol, group, population, class_title, category):
    """Сопоставить группу по единственному точному названию протокола."""
    module = protocol.get("armsInterventionsModule", {})
    title = normalized(group.get("title"))
    matches = [
        (index, arm)
        for index, arm in enumerate(module.get("armGroups", []))
        if title and normalized(arm.get("label")) == title
    ]
    text = " ".join(filter(None, (population, class_title, category)))
    if re.search(r"exploratory|post[- ]hoc|поисков|пост.?хок", text, re.I):
        scope = "exploratory"
    elif re.search(r"subgroup|подгрупп", text, re.I):
        scope = "subgroup"
    elif re.search(
        r"intent[- ]to[- ]treat|all randomized|все рандомизирован", text, re.I
    ):
        scope = "main_population"
    else:
        scope = "unknown"
    result = {
        "regimen": None,
        "analysis_scope": scope,
        "analysis_scope_basis": text,
        "unverified_criteria": ["stage", "line", "biomarker"],
        "stage": None,
        "line": None,
        "biomarker": None,
        "population_criteria": protocol.get("eligibilityModule", {}).get(
            "eligibilityCriteria"
        ),
        "regimen_link_status": "ambiguous" if len(matches) > 1 else "unknown",
    }
    if len(matches) != 1:
        return result
    index, arm = matches[0]
    interventions = [
        {
            "name": drug.get("name"),
            "type": drug.get("type"),
            "description": drug.get("description"),
            "path": (
                f"protocolSection.armsInterventionsModule.interventions[{di}]"
            ),
        }
        for di, drug in enumerate(module.get("interventions", []))
        if arm["label"] in drug.get("armGroupLabels", [])
    ]
    result["regimen"] = {
        "label": arm["label"],
        "type": arm.get("type"),
        "description": arm.get("description"),
        "interventions": interventions,
        "path": f"protocolSection.armsInterventionsModule.armGroups[{index}]",
    }
    result["regimen_link_status"] = (
        "exact_title" if interventions else "missing_interventions"
    )
    return result


def selected_application(row, card, indication):
    """Разрешить предварительное использование только однозначной связи."""
    if not indication:
        return {}
    diseases = {
        normalized(n)
        for n in [indication["name"], *indication.get("aliases", [])]
    }
    conditions = {normalized(n) for n in row.get("conditions", [])}
    names = {normalized(n) for n in [card["name"], *card.get("aliases", [])]}
    regimen = row.get("regimen") or {}
    components = regimen.get("interventions", [])
    reasons = []
    if not conditions or not conditions <= diseases:
        reasons.append("Показание группы требует сверки с выбранной формой")
    if row.get("regimen_link_status") != "exact_title":
        reasons.append("Связь результата со схемой требует проверки")
    if not any(normalized(d.get("name")) in names for d in components):
        reasons.append("Препарат не подтверждён в схеме группы")
    if row.get("analysis_scope") != "main_population":
        reasons.append("Подгруппа или вид анализа требуют проверки")
    return {
        "selected_indication": indication,
        "applicability_status": "requires_review"
        if reasons
        else "condition_linked",
        "applicability_reasons": reasons,
        "summary_eligible": not reasons,
    }
