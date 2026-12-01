"""Опубликованные критерии и численность популяции протокола."""


def population_sections(protocol):
    """Вернуть описание исследуемой популяции с исходными полями реестра."""
    eligibility = protocol.get("eligibilityModule", {})
    lines = ["protocolSection.eligibilityModule"]
    fields = (
        ("sex", "Пол"),
        ("minimumAge", "Минимальный возраст"),
        ("maximumAge", "Максимальный возраст"),
        ("studyPopulation", "Описание популяции"),
        ("eligibilityCriteria", "Критерии включения и исключения"),
    )
    for key, label in fields:
        lines.append(
            f"{label} ({key}): {eligibility.get(key) or 'не указано'}"
        )
    healthy = eligibility.get("healthyVolunteers")
    labels = {True: "да", False: "нет"}
    lines.append(
        "Здоровые добровольцы (healthyVolunteers): "
        + labels.get(healthy, "не указано")
    )
    enrollment = protocol.get("designModule", {}).get("enrollmentInfo", {})
    # Enrollment относится к протоколу. Знаменатели анализа каждого
    # исхода берутся отдельно из таблицы результатов.
    lines.append("protocolSection.designModule.enrollmentInfo")
    lines.append(
        "Численность протокола (count): "
        + str(
            enrollment["count"]
            if enrollment.get("count") is not None
            else "не указана"
        )
    )
    lines.append(
        "Тип численности (type): " + (enrollment.get("type") or "не указан")
    )
    lines.append(
        "Стадия, биомаркер и предшествующая терапия проверяются "
        "по критериям участия. Численность протокола требует "
        "отдельной сверки со знаменателем каждого исхода."
    )
    return [("Когорта пациентов", "\n".join(lines))]
