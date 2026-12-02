"""Связь клинического результата со схемой и выбранным применением."""

import re

from .criteria import extract_criteria


def normalized(value):
    """Привести регистр и пробелы без смыслового расширения названия."""
    return " ".join((value or "").casefold().split())


def component_matches(module, group):
    """Предложить группу по составу для проверки экспертом."""
    text = normalized(
        " ".join(filter(None, (group.get("title"), group.get("description"))))
    )
    found = set()
    evidence = []
    for index, drug in enumerate(module.get("interventions", [])):
        name = drug.get("name", "")
        aliases = [name, *drug.get("otherNames", [])]
        # Коды и расшифровки берутся только из опубликованного имени.
        # Это признаки кандидата связи, а не новые глобальные алиасы.
        aliases.extend(re.findall(r"\b[A-Z]{2,}[-]?\d+[A-Z0-9-]*\b", name))
        aliases.extend(
            part
            for part in re.findall(r"\(([^()]+)\)", name)
            if len(part.split()) >= 3
        )
        hits = [
            alias
            for alias in aliases
            if len(alias.strip()) >= 4
            and re.search(
                r"(?<!\w)" + re.escape(normalized(alias)) + r"(?!\w)", text
            )
        ]
        if hits:
            found.add(index)
            evidence.append(
                {
                    "path": (
                        "protocolSection.armsInterventionsModule."
                        f"interventions[{index}]"
                    ),
                    "matched_terms": hits,
                }
            )
    matches = []
    if not found:
        return matches, evidence
    for index, arm in enumerate(module.get("armGroups", [])):
        expected = {
            di
            for di, drug in enumerate(module.get("interventions", []))
            if arm.get("label") in drug.get("armGroupLabels", [])
        }
        if expected and found == expected:
            matches.append((index, arm))
    return matches, evidence


def result_context(
    protocol, group, population, class_title, category, *, source_paths=None
):
    """Сопоставить группу по единственному точному названию протокола."""
    module = protocol.get("armsInterventionsModule", {})
    title = normalized(group.get("title"))
    matches = [
        (index, arm)
        for index, arm in enumerate(module.get("armGroups", []))
        if title and normalized(arm.get("label")) == title
    ]
    method = "exact_title"
    component_evidence = []
    if not matches:
        matches, component_evidence = component_matches(module, group)
        method = "component_candidate"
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
    paths = source_paths or {}
    criteria = extract_criteria(
        [
            {
                "text": protocol.get("eligibilityModule", {}).get(
                    "eligibilityCriteria"
                ),
                "scope": "protocol",
                "path": (
                    "protocolSection.eligibilityModule.eligibilityCriteria"
                ),
            },
            {
                "text": group.get("description"),
                "scope": "result_group",
                "path": paths.get("group"),
            },
            {
                "text": population,
                "scope": "analysis_population",
                "path": paths.get("population"),
            },
            {
                "text": class_title,
                "scope": "result_class",
                "path": paths.get("class"),
            },
            {
                "text": category,
                "scope": "result_category",
                "path": paths.get("category"),
            },
        ]
    )
    result = {
        "regimen": None,
        "regimen_link_evidence": component_evidence,
        "analysis_scope": scope,
        "analysis_scope_basis": text,
        "unverified_criteria": ["stage", "line", "biomarker"],
        **criteria,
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
        method if interventions else "missing_interventions"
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
