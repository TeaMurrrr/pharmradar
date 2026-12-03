"""Краткий результат по целевой группе и отдельные фоновые материалы."""

from pharmradar.blocks.cohorts.estimation import estimation_rows
from pharmradar.blocks.cohorts.russian_baseline import baseline_rows


def cohort_display(dossier):
    """Показать только целевую оценку; общий фон сохранить с основаниями."""
    summary = dossier.get("summary", {})
    cohort = summary.get("russian_cohort", {})
    scheme = summary.get("scheme", {})
    population = scheme.get("population") or cohort.get("description")
    indication = (dossier.get("indication") or {}).get("name")
    rows = [
        [
            "Целевая группа в России",
            population or indication or "Критерии группы требуют уточнения",
            "Критерии досье; требуют экспертной проверки",
        ]
    ]
    background = baseline_rows(dossier)
    count = cohort.get("count")
    # Даже известная численность широкой популяции не отвечает на вопрос
    # о выбранной линии терапии. Ноль при этом является результатом.
    applicable = (
        count is not None
        and cohort.get("population_match") == "target"
        and cohort.get("year") is not None
        and cohort.get("measure")
        in {"eligible_patients", "incidence", "prevalence"}
    )
    if applicable:
        measure = {
            "eligible_patients": "подходящие пациенты",
            "incidence": "новые случаи за год",
            "prevalence": "распространённость",
        }[cohort["measure"]]
        rows.append(
            [
                "Оценка модели (не подтверждена)",
                str(count),
                f"{cohort.get('source') or 'Источник не установлен'}; "
                f"{cohort['year']}; {measure}. "
                + (
                    cohort.get("reference_note")
                    or "Первичный источник не проверен"
                ),
            ]
        )
        if cohort.get("limitations"):
            rows.append(
                [
                    "Ограничения оценки",
                    cohort["limitations"],
                    "Требуется проверка первичного источника",
                ]
            )
    elif count is not None:
        background.append(
            [
                "Неприменимая напрямую оценка модели",
                str(count),
                f"{cohort.get('source', 'Источник не установлен')}; "
                f"год: {cohort.get('year')}; "
                f"соответствие: {cohort.get('population_match')}. "
                + (
                    cohort.get("reference_note")
                    or "Нет проверенного основания"
                ),
            ]
        )
    if dossier.get("cohort_scenario"):
        rows.extend(estimation_rows(dossier["cohort_scenario"]))
    elif not applicable:
        rows.append(
            [
                "Расчёт целевой когорты",
                "Численность целевой группы в РФ не установлена",
                "Нужен российский источник по этим критериям или расчёт "
                "из национальной исходной группы "
                "и проверенных долей переходов. "
                "Общая заболеваемость и выборки исследований вынесены "
                "в материалы и не подменяют целевую численность.",
            ]
        )
    materials = (
        [
            {
                "title": "Пациенты РФ · справочные материалы "
                "(не целевая численность)",
                "text": "\n\n".join(" · ".join(row) for row in background),
                "source_id": "russian-cohort-background",
            }
        ]
        if background
        else []
    )
    return rows, materials
