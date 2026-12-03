"""Проверяемое представление извлечённых результатов для экрана и Word."""


def display(value):
    """Сохранить нулевое значение, явно обозначив отсутствующее."""
    return "Не указано" if value is None or value == "" else str(value)


def clinical_materials(rows):
    """Показать измерения и кандидаты критериев без клинического допуска.

    Материалы доступны независимо от решения воронки: исключение кандидата
    из основного сравнения не должно скрывать полученное доказательство.
    """
    items = []
    for row in rows:
        regimen = row.get("regimen") or {}
        lines = [
            "Источник: "
            + display(row.get("verification"))
            + "; применимость требует экспертной проверки.",
            f"Группа: {display(row.get('group_title'))}",
            f"Популяция анализа: {display(row.get('population'))}",
            f"Класс: {display(row.get('class'))}; "
            f"категория: {display(row.get('category'))}",
            f"Схема: {display(regimen.get('label'))}; "
            f"связь: {display(row.get('regimen_link_status'))}",
        ]
        for drug in regimen.get("interventions", []):
            lines.append(
                f"Компонент: {display(drug.get('name'))}; "
                f"режим: {display(drug.get('description'))}; "
                f"координата: {display(drug.get('path'))}"
            )
        lines.extend(
            [
                f"Значение: {display(row.get('value'))} "
                f"{display(row.get('unit'))}; "
                f"параметр: {display(row.get('parameter_type'))}",
                f"Срок оценки: {display(row.get('time_frame'))}",
                f"Дата анализа: {display(row.get('analysis_date'))}; "
                f"публикация: {display(row.get('results_published'))}; "
                f"версия: {display(row.get('version_date'))}",
                "Историческая применимость требует проверки версии.",
                f"Источник: {display(row.get('source_url'))}",
                f"Координата измерения: {display(row.get('path'))}",
            ]
        )
        for key, label in (
            ("numerator", "Достигли исхода"),
            ("treated_count", "Всего получали препарат"),
            ("biomarker_count", "Носители мутации"),
        ):
            if row.get(key) is not None:
                lines.append(f"{label}: {row[key]}")
        for url in row.get("publication_urls", []):
            lines.append("Публикация того же анализа: " + url)
        denoms = row.get("denominators", [])
        if not denoms:
            lines.append("Знаменатель результата не опубликован.")
        for denom in denoms:
            lines.append(
                f"Знаменатель: {display(denom.get('value'))} "
                f"{display(denom.get('units'))}; "
                f"координата: {display(denom.get('path'))}"
            )
        for key, label in (
            ("stage", "Стадия"),
            ("line", "Линия"),
            ("biomarker", "Биомаркер"),
        ):
            if not row.get(key):
                lines.append(f"{label}: явный признак не найден.")
            for candidate in row.get(key) or []:
                lines.append(
                    f"{label}: {candidate['value']} — кандидат для проверки; "
                    f"область: {candidate.get('scope')}; "
                    f"раздел: {candidate.get('section')}; "
                    "возможное отрицание: "
                    + ("да" if candidate.get("negation_detected") else "нет")
                    + f"; цитата: {candidate['quote']}; "
                    + f"координата: {candidate.get('path')}"
                )
        lines.extend(row.get("applicability_reasons", []))
        lines.extend(row.get("limitations", []))
        items.append(
            {
                "title": "Измерение · "
                + display(row.get("study_id"))
                + " · "
                + display(row.get("outcome")),
                "text": "\n".join(lines),
                "source_id": row.get("source_id") or "ClinicalTrials.gov",
            }
        )
    return items


def clinical_table(rows):
    """Показать исходы в основной таблице без автоматического допуска."""
    result = []
    for row in rows:
        count = row.get("numerator")
        denominators = (
            "; ".join(
                f"{display(d.get('value'))} {display(d.get('units'))}"
                for d in row.get("denominators", [])
            )
            or "не указан"
        )
        result.append(
            [
                f"{display(row.get('study_id'))}: "
                f"{display(row.get('outcome'))}\n"
                f"Группа: {display(row.get('group_title'))}\n"
                f"Популяция: {display(row.get('population'))}\n"
                f"Класс: {display(row.get('class'))}; "
                f"категория: {display(row.get('category'))}",
                f"Значение: {display(row.get('value'))} "
                f"{display(row.get('unit'))}\n"
                f"Числитель: {display(count)}; знаменатель: {denominators}\n"
                f"Срок: {display(row.get('time_frame'))}\n"
                f"Дата анализа: {display(row.get('analysis_date'))}\n"
                f"Параметр: {display(row.get('parameter_type'))}; "
                f"разброс: {display(row.get('dispersion_type'))}\n"
                f"Границы: {display(row.get('lower_limit'))} — "
                f"{display(row.get('upper_limit'))}",
                f"{display(row.get('source_url'))}\n"
                f"Координата: {display(row.get('path'))}\n"
                "Знаменатели: "
                + "; ".join(
                    display(d.get("path")) for d in row.get("denominators", [])
                )
                + "\n"
                + f"Публикация: {display(row.get('results_published'))}; "
                + f"версия: {display(row.get('version_date'))}.\n"
                + "Применимость требует проверки. "
                + " ".join(row.get("limitations", [])),
            ]
        )
    return {
        "title": "Наблюдавшиеся клинические результаты",
        "headers": ["Исследование и группа", "Результат", "Основание"],
        "paragraphs": [
            "Извлечённые данные, включая не допущенные "
            "воронкой. Не являются сравнением эффективности."
        ],
        "rows": result
        or [
            [
                "Нет измерений",
                "Результаты не получены",
                "Проверьте материалы и доступность источников",
            ]
        ],
    }
