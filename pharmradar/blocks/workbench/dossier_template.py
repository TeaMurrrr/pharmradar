"""Пять кейсов досье по Word-образцу из папки examples."""

from pharmradar.blocks.cohorts.estimation import estimation_rows
from pharmradar.blocks.cohorts.russian_baseline import baseline_rows

from .clinical_display import clinical_materials, clinical_table
from .console import day_label
from .product_card import product_card

CASE_TITLES = (
    "Сколько пациентов соответствуют заданным критериям",
    "Кому может подойти препарат с выбранным механизмом",
    "Как кандидат выглядит на фоне конкурентов",
    "Сколько препаратов и средств потребуется в месяц и за год",
    "Какое решение предложить компании",
)
TEMPLATE_NAME = "Prostate_Cancer_Data_and_Cases.docx"


def dossier_template(dossier):
    """Разложить доступные сведения и пробелы по пяти кейсам Word-образца."""
    summary = dossier.get("summary", {})
    scheme = summary.get("scheme", {})
    cohort = summary.get("russian_cohort", {})
    source = cohort.get("source", "Не установлен")
    count = cohort.get("count")
    year = cohort.get("year")
    measures = {
        "eligible_patients": "Подходящие пациенты",
        "incidence": "Новые случаи за год",
        "prevalence": "Распространённость",
        "unknown": "Не установлен",
    }
    source_note = source + (
        ", оценка требует проверки" if source == "Qwen" else ""
    )
    cases = [
        {
            "title": CASE_TITLES[0],
            "paragraphs": [
                cohort.get("description")
                or scheme.get("population")
                or "Критерии целевых пациентов пока не установлены.",
                cohort.get("limitations")
                or "Российская когорта требует проверки.",
            ],
            "headers": ["Показатель", "Сведения", "Основание"],
            "rows": [
                ["Территория", "Россия", source_note],
                [
                    "Численность",
                    str(count) if count is not None else "Не установлена",
                    source_note,
                ],
                [
                    "Отчётный год",
                    str(year) if year is not None else "Не указан",
                    source_note,
                ],
                [
                    "Вид численности",
                    measures.get(cohort.get("measure"), "Не установлен"),
                    source_note,
                ],
                [
                    "Соответствие критериям",
                    {
                        "target": "Целевая группа",
                        "broader": "Более широкая популяция",
                        "unknown": "Не установлено",
                    }.get(cohort.get("population_match"), "Не установлено"),
                    cohort.get("reference_note")
                    or "Первичный документ не установлен",
                ],
                [
                    "Регионы и годовой ряд",
                    "Данные не загружены",
                    "Требуются российские источники",
                ],
                [
                    "Динамика CAGR",
                    "Не рассчитана",
                    "Нужны сопоставимые наблюдения за разные годы",
                ],
            ],
        },
        {
            "title": CASE_TITLES[1],
            "paragraphs": [
                scheme.get("text")
                or "Сводная схема лечения пока не составлена.",
                scheme.get("population")
                or "Целевые группы требуют уточнения.",
                scheme.get("limitations")
                or "Механизм и применимость требуют проверки.",
            ],
            "headers": ["Что проверить", "Сведения", "Основание"],
            "rows": [
                [
                    "Схема и целевая группа",
                    "Сводка приведена выше",
                    scheme.get("source") or "Не установлен",
                ],
                [
                    "Механизм и показания в РФ",
                    "Требуют проверки",
                    "Нужны инструкция и подтверждение связи с группой",
                ],
                [
                    "Тестирование и доступность",
                    "Данные не загружены",
                    "Нужны охват тестированием и доступность терапии в РФ",
                ],
                [
                    "Продуктовая гипотеза",
                    "Ожидает заполнения автором",
                    "Ручной ввод",
                ],
            ],
        },
        {
            "title": CASE_TITLES[2],
            "paragraphs": [
                "Сравнение требует одной стадии, линии и биомаркера. "
                "Данные каждого исследования сохраняют собственный "
                "знаменатель и дату анализа."
            ],
            "headers": ["Показатель", "Сведения", "Основание"],
            "rows": [
                [
                    "Эффективность",
                    "См. загруженные исходы ниже",
                    "Материалы исследований",
                ],
                [
                    "Безопасность",
                    "Сводное сравнение пока не подготовлено",
                    "Нужны частоты и знаменатели",
                ],
                [
                    "Стоимость курса и CER",
                    "Не рассчитаны",
                    "Экономический этап",
                ],
                [
                    "Сопоставимость",
                    "Требует экспертной проверки",
                    "Когорта, схема, контроль и исход",
                ],
            ],
        },
        {
            "title": CASE_TITLES[3],
            "paragraphs": [
                "Экономическая модель выполняется после проверки схемы "
                "и российской когорты."
            ],
            "headers": ["Показатель", "Результат", "Недостающие входы"],
            "rows": [
                [
                    "Пациенты на лечении по месяцам",
                    "Не рассчитано",
                    "Новые старты и продолжающие лечение",
                ],
                [
                    "Упаковки или флаконы",
                    "Не рассчитано",
                    "Доза, циклы, фасовка и отмены",
                ],
                [
                    "Затраты в месяц и за год",
                    "Не рассчитано",
                    "Объём, цена и расходы плательщика",
                ],
            ],
        },
        {
            "title": CASE_TITLES[4],
            "paragraphs": [
                "Заключение компании ожидает экспертного заполнения. "
                "Схема и численность от Qwen имеют статус черновика."
            ],
            "headers": ["Поле решения", "Состояние", "Что требуется"],
            "rows": [
                [
                    "Разработка, лицензия, производство или наблюдение",
                    "Решение не принято",
                    "Проверка клиники, прав, технологии и спроса",
                ],
                [
                    "Основание и правило",
                    "Не назначены",
                    "Подтверждённые входы для правила",
                ],
                [
                    "Условие пересмотра",
                    "Ожидает заполнения",
                    "Цена, доля назначений или дата запуска",
                ],
            ],
        },
    ]
    cases[0]["rows"][1][0] = "Оценка модели (не подтверждена)"
    cases[0]["rows"].insert(
        1,
        [
            "Подтверждённая численность целевой группы",
            "Не установлена",
            "Требуется первичный источник для выбранных критериев",
        ],
    )
    cases[0]["rows"].extend(baseline_rows(dossier))
    cases[0]["rows"].extend(estimation_rows(dossier.get("cohort_scenario")))
    # Исходные фрагменты относятся к конкретному подтверждению. Они
    # остаются под кейсом сравнения, чтобы не смешать их со сводкой Qwen.
    evidence = [
        item
        for section in dossier.get("sections", [])[:3]
        for item in section.get("items", [])
    ]
    if not evidence:
        cases[2]["rows"][0][1] = "Исходы не загружены"
    selection = dossier.get("selection")
    if selection is not None:
        rows = selection["rows"]
        included = [r for r in rows if r["status"] == "include"]
        cases[2]["paragraphs"].extend(
            [
                selection["note"],
                f"Кандидатов/контекстов: {len(rows)}; "
                f"допущено: {len(included)}. "
                "Остальные решения и цитаты приведены в материалах отбора.",
            ]
        )
        cases[2]["headers"] = [
            "Кандидат и группа",
            "Эффективность",
            "Ценность и основание",
        ]
        cases[2]["rows"] = [
            [
                r["regimen"] + " · " + r["population"],
                r["facts"]["result"]["quote"]
                + " · источник "
                + r["facts"]["result"]["source"],
                r["facts"]["value"]["quote"]
                + " · "
                + r["rule"]
                + ": "
                + r["reason"]
                + " · источник "
                + r["facts"]["value"]["source"],
            ]
            for r in included
        ] or [
            [
                "Нет допущенных кандидатов",
                "Ожидаются данные или проверка",
                "Воронка v1",
            ]
        ]
        if not rows:
            cases[2]["paragraphs"].append(
                "Не удалось выделить препараты из доступных вмешательств. "
                "Это не подтверждает отсутствие перспективных кандидатов."
            )
        audit = []
        for row in rows:
            lines = [
                row["regimen"],
                row["population"],
                row["label"] + " · " + row["rule"] + ": " + row["reason"],
            ]
            for key, fact in row.get("facts", {}).items():
                lines.append(
                    key
                    + ": "
                    + fact["value"]
                    + " · источник "
                    + fact["source"]
                    + " · "
                    + fact["quote"]
                )
            audit.append(
                {
                    "title": "Отбор · " + row["drug"],
                    "text": "\n".join(lines),
                    "source_id": "candidate-funnel-v1",
                }
            )
        admitted_sources = {
            f["source"]
            for r in included
            for f in r["facts"].values()
            if f["source"]
        }
        evidence = audit + [
            item
            for item in evidence + selection.get("evidence", [])
            if str(item["source_id"]) in admitted_sources
        ]
    clinical = clinical_materials(dossier.get("clinical_results", []))
    evidence.extend(clinical)
    cases[2]["paragraphs"].append(
        f"Извлечённых измерений: {len(clinical)}. "
        + (
            "Группы, знаменатели, схемы и кандидаты критериев приведены "
            "в материалах исследований. Это не подтверждённое сравнение "
            "эффективности и не решение о допуске препарата."
            if clinical
            else "В загруженных материалах нет структурированных измерений. "
            "Это не доказывает отсутствие клинического эффекта; "
            "нужна проверка публикаций и доступности источников."
        )
    )
    sources = []
    source_ids = set()
    for material in dossier.get("materials", []) + (
        selection.get("materials", []) if selection else []
    ):
        proof = material["proof"]
        if str(proof["id"]) in source_ids:
            continue
        source_ids.add(str(proof["id"]))
        sources.append(
            {
                "id": str(proof["id"]),
                "name": proof.get("source") or "Источник не указан",
                "published": proof.get("published"),
                "status": material["status"],
                "links": material.get("links", proof.get("links", [])),
            }
        )
    indication_name = (dossier.get("indication") or {}).get("name")
    if indication_name:
        cases[1]["paragraphs"].insert(
            0, "Выбранное показание: " + indication_name
        )
    return {
        "title": "Досье "
        + (dossier["card"].get("name") or str(dossier["card"].get("id", "")))
        + (" · " + indication_name if indication_name else ""),
        "indication": (dossier.get("indication") or {}).get("name", ""),
        "period": day_label(dossier["since"])
        + " – "
        + day_label(dossier["through"]),
        "note": dossier["note"],
        "template": TEMPLATE_NAME,
        "message": summary.get("message", "Черновик требует проверки."),
        "cases": cases,
        "product_card": product_card(dossier),
        "clinical_table": clinical_table(dossier.get("clinical_results", [])),
        "evidence": evidence,
        "sources": sources,
    }
