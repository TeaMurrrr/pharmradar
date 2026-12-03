"""Показ опубликованных счётчиков безопасности без вывода о причинности."""

from .clinical_display import display


def safety_table(rows):
    """Разделить группы и знаменатели, не объявляя препарат безопасным."""
    result = []
    for row in rows:
        label = (
            f"{display(row.get('study_id'))} · {row['label']}\n"
            f"Группа: {display(row.get('group_title'))} "
            f"({display(row.get('group_id'))})"
        )
        value = (
            f"Участники: {display(row.get('count'))} / "
            f"{display(row.get('denominator'))}\n"
            f"Период: {display(row.get('time_frame'))}"
        )
        basis = (
            f"{display(row.get('source_url'))}\n"
            f"Числитель: {row['path']}\n"
            f"Знаменатель: {row['denominator_path']}\n"
            "Публикация результатов: "
            f"{display(row.get('results_published'))}; "
            f"версия: {display(row.get('version_date'))}.\n"
            "Данные группы, не доказательство связи явлений с препаратом. "
            "Историческая применимость и сопоставимость требуют сверки."
        )
        if row.get("group_description"):
            basis += "\nОписание группы: " + row["group_description"]
        if row.get("description"):
            basis += "\nУсловия регистрации: " + row["description"]
        if row["metric"] == "other":
            basis += (
                "\nПорог публикации прочих явлений (%): "
                + display(row.get("frequency_threshold"))
                + ". Список может не охватывать редкие явления."
            )
        result.append([label, value, basis])
    return result


def enrich_safety(card, cases, dossier):
    """Вывести сводные показатели в карточку и клинический раздел."""
    rows = safety_table(dossier.get("safety_results", []))
    if not rows:
        return
    cases[2]["rows"] = [
        row for row in cases[2]["rows"] if row[0] != "Безопасность"
    ]
    cases[2]["rows"].extend(rows)
    cases[2]["paragraphs"].append(
        "Безопасность: опубликованные счётчики по группам приведены ниже. "
        "Смерти учитывают все причины; показатели не складываются между "
        "собой и не доказывают преимущество или причинную связь с лечением."
    )
    card["rows"].extend(["Безопасность", *row] for row in rows)
