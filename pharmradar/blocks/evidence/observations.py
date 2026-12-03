"""Предварительный отбор наблюдавшихся исходов выбранного препарата."""

import re

from .applicability import normalized


def selected_observations(rows, card):
    """Найти связанные измерения, не назначая клинический допуск.

    Совпадение названия компонента не доказывает эффективность монотерапии
    и применимость к показанию. По описанию группы препарат не угадываем:
    там может быть упоминание терапии, которой соответствует плацебо.
    """
    names = {
        normalized(n)
        for n in [card.get("name"), *card.get("aliases", [])]
        if n
    }
    selected = []
    for row in rows:
        note = None
        if normalized(row.get("drug")) in names:
            note = "Препарат указан в структурированном результате"
        elif row.get("regimen_link_status") in (
            "exact_title",
            "component_candidate",
        ):
            for drug in (row.get("regimen") or {}).get("interventions", []):
                title = normalized(drug.get("name"))
                if re.search(r"placebo|плацебо", title):
                    continue
                if title in names:
                    note = "Название препарата совпало с компонентом схемы"
                    break
                if any(
                    len(name) >= 4
                    and re.search(
                        r"(?<!\w)" + re.escape(name) + r"(?!\w)", title
                    )
                    for name in names
                ):
                    note = (
                        "Предварительная связь по названию компонента: "
                        + drug.get("name", "")
                    )
                    break
        if note:
            selected.append({**row, "observation_basis": note})
    # Порядок задаётся типом исхода, а не величиной эффекта. Отрицательные
    # результаты и неопределённые значения не исключаются.
    priority = {"PRIMARY": 0, "SECONDARY": 1}
    return sorted(
        selected, key=lambda row: priority.get(row.get("outcome_type"), 2)
    )
