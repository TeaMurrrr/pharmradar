"""Краткая сводка измерений препарата на первой странице досье."""

from pharmradar.blocks.evidence.observations import selected_observations

from .clinical_display import clinical_table

MAX_CARD_OBSERVATIONS = 6


def enrich_observations(card, cases, dossier):
    """Показать первые измерения с ограничениями и ссылкой на полный набор."""
    selected = selected_observations(
        dossier.get("clinical_results", []), dossier["card"]
    )
    if not selected:
        return
    shown = selected[:MAX_CARD_OBSERVATIONS]
    rendered = clinical_table(shown)["rows"]
    # Старые строки ручной сверки уже входят в ту же выборку. Повторять
    # их при новом выводе было бы ошибочно как визуально, так и по числу.
    card["rows"] = [
        row
        for row in card["rows"]
        if not row[1].startswith("Наблюдавшийся результат:")
    ]
    for row in card["rows"]:
        if row[1] == "2. Преимущество эффективности":
            row[2] = "\n\n".join(
                label + "\n" + value for label, value, _ in rendered[:2]
            )
            row[3] = (
                "Наблюдавшиеся исходы; преимущество не установлено. "
                f"Связанных измерений: {len(selected)}; "
                f"ниже показано {len(shown)}. "
                "Полный набор — лист «Клинические результаты» и материалы. "
                "Порядок: первичные, вторичные, остальные; не по эффекту.\n"
                + "\n\n".join(
                    basis
                    + "\n"
                    + source["observation_basis"]
                    + "; связь группы: "
                    + (source.get("regimen_link_status") or "не указана")
                    for (_, _, basis), source in zip(rendered[:2], shown[:2])
                )
            )
    for result, source in zip(rendered, shown):
        label, value, basis = result
        basis += (
            "\n"
            + source["observation_basis"]
            + "; связь группы со схемой: "
            + (source.get("regimen_link_status") or "не указана")
            + ". Результат относится ко всей схеме группы, "
            "не к отдельному компоненту."
        )
        reasons = source.get("applicability_reasons", [])
        if reasons:
            basis += "\n" + "; ".join(reasons)
        card["rows"].append(
            [
                "1–3. Механизм, эффективность, конкуренты",
                "Наблюдавшийся результат: " + label,
                value,
                basis,
            ]
        )
        cases[2]["rows"].append([label, value, basis])
    cases[2]["paragraphs"].append(
        f"Измерений со связью с выбранным препаратом: {len(selected)}; "
        f"в краткой сводке {len(shown)}. Это наблюдавшиеся данные, "
        "включая предварительные связи и подгруппы, "
        "без автоматического допуска воронкой."
    )
