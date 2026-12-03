"""Вывод фактов выбранного протокола в карточку и подробное досье."""


def enrich_protocol(card, cases, dossier):
    """Добавить исходные сведения независимо от доступности Qwen."""
    for fact in dossier.get("protocol_facts", []):
        key = fact["key"]
        clinical = key == "comparator"
        index = 2 if clinical else 1
        group = (
            "1–3. Механизм, эффективность, конкуренты"
            if clinical or key == "sponsor"
            else "Сведения протокола"
        )
        label = fact["label"] + " · " + fact["study_id"]
        context = fact.get("context", "")
        value = fact["value"]
        basis = (
            "Извлечено из ClinicalTrials.gov без модели · "
            + fact["source_url"]
            + " · "
            + fact["path"]
            + " · Версия: "
            + (fact.get("version_date") or "дата неизвестна")
            + " · "
            + context
            + " · Историческая применимость требует сверки версии."
        )
        card["rows"].append([group, label, value, basis])
        cases[index]["rows"].append([label, value, basis])
    return card


def fill_protocol_fields(card, dossier):
    """Поставить извлечённые сведения перед модельной интерпретацией."""
    mapping = {
        "Исследуемое применение": ({"regimen", "arm"}, "scheme"),
        "5. Особенности формуляции": ({"regimen"}, "formulation"),
        "16. Жизненный цикл": ({"phase", "status"}, "lifecycle"),
        "3. Конкуренты / разработчики": ({"comparator"}, "competitors"),
    }
    fields = dossier.get("summary", {}).get("card_fields", {})
    for row in list(card["rows"]):
        if row[1] not in mapping:
            continue
        keys, draft_key = mapping[row[1]]
        selected = [
            fact
            for fact in dossier.get("protocol_facts", [])
            if fact["key"] in keys
        ]
        if not selected:
            continue
        if draft_key in fields:
            card["rows"].append(
                [
                    row[0],
                    row[1] + " · предварительная интерпретация",
                    row[2],
                    row[3],
                ]
            )
        row[2] = "\n\n".join(
            f"{f['study_id']} · {f['label']}: {f['value']}" for f in selected
        )
        row[3] = "\n\n".join(
            f"{f['source_url']} · {f['path']} · "
            f"Версия: {f.get('version_date') or 'неизвестна'} · "
            f"{f.get('context', '')}"
            for f in selected
        ) + (
            "\nИзвлечено без модели. Это сведения протокола, "
            "не утверждённая инструкция, состав формуляции, полный "
            "список конкурентов или прогноз продаж. "
            "Историческая применимость требует сверки версии."
        )
    return card
