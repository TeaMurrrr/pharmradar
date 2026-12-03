"""Соседние результаты групп с отдельными знаменателями и основаниями."""

from pharmradar.blocks.evidence.comparisons import within_study_comparisons

from .clinical_display import clinical_table, display


def enrich_comparisons(card, cases, dossier):
    """Добавить сравнение таблиц источника, не формируя рейтинг препаратов."""
    comparisons = within_study_comparisons(
        dossier.get("clinical_results", []), dossier["card"]
    )
    if not comparisons:
        return
    for index, comparison in enumerate(comparisons):
        target = comparison["target"]
        rows = [target, *comparison["others"]]
        label = (
            f"Группы одного измерения · {target['study_id']}\n"
            f"{display(target.get('outcome'))}\n"
            f"Популяция: {display(target.get('population'))}\n"
            f"Класс: {display(target.get('class'))}; "
            f"категория: {display(target.get('category'))}"
        )
        values, sources = [], []
        for row, (_, value, basis) in zip(rows, clinical_table(rows)["rows"]):
            group = display(row.get("group_title"))
            values.append(group + "\n" + value)
            role = (row.get("regimen") or {}).get("type")
            sources.append(
                group
                + "\n"
                + basis
                + "\nТип группы схемы: "
                + display(role)
                + "; связь со схемой: "
                + display(row.get("regimen_link_status"))
            )
        value = "\n\n".join(values)
        basis = (
            target["observation_basis"]
            + ".\n"
            + "\n\n".join(sources)
            + "\nЭто соседние группы одной опубликованной таблицы. "
            "Другие группы не обязательно являются контролем. "
            "Разность, относительный эффект и статистическая значимость "
            "не вычислялись; преимущество не установлено. "
            "Схемы, популяции и применимость требуют сверки."
        )
        cases[2]["rows"].append([label, value, basis])
        if index < 3:
            card["rows"].append(
                [
                    "1–3. Механизм, эффективность, конкуренты",
                    label,
                    value,
                    basis,
                ]
            )
    cases[2]["paragraphs"].append(
        f"Таблиц с соседними группами: {len(comparisons)}. "
        "Они сгруппированы по одному исследованию, версии, исходу, "
        "периоду и категории анализа. Разные исследования не объединены. "
        "На первой странице показаны первые три таблицы; полный набор здесь."
    )
