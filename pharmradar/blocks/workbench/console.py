"""Человекочитаемое представление дат и результатов командной строки."""

from datetime import date, datetime, timedelta, timezone

from pharmradar.blocks.monitoring.records import COUNTRIES
from pharmradar.blocks.monitoring.sources import ADAPTER_COUNTRIES


def day_label(value):
    """Показать календарный день в привычном для оператора порядке."""
    if not value:
        return "не указана"
    year, month, day = value.split("-")
    return f"{day}/{month}/{year}"


def coverage_text(rows):
    """Подписать область последней попытки и время доступной загрузки."""
    states = {
        "unobserved": "нет загрузок",
        "complete": "выборка обработана",
        "partial": "частично",
        "unavailable": "недоступно",
        "interrupted": "сбор прерван",
        "running": "идёт загрузка",
        "restart_required": "требуется повторная загрузка",
    }
    lines = []
    for row in rows:
        country = COUNTRIES[row["country"]]
        kind = "КИ" if row["kind"] == "trial" else "регистрация"
        lines.append(f"{country} · {kind} · {states[row['status']]}")
        scope = row["scope"]
        if scope and row.get("adapter") in ADAPTER_COUNTRIES:
            start, until = scope.split("/")
            last = date.fromisoformat(until) - timedelta(days=1)
            scope = f"{day_label(start)} – {day_label(last.isoformat())}"
        if scope:
            lines.append(f"  Выборка: {scope}")
        if row.get("last_available"):
            instant = datetime.fromisoformat(row["last_available"])
            stamp = instant.astimezone(timezone.utc)
            lines.append(f"  Доступная загрузка: {stamp:%d/%m/%Y %H:%M} UTC")
        if row["note"]:
            lines.append("  " + row["note"])
    return "\n".join(lines)


def search_text(result):
    """Показать страницу карточек; полные метаданные доступны как JSON."""
    lines = [f"Показано {len(result['items'])} из {result['total']}"]
    for item in result["items"]:
        label = "публикация" if item["published"] else "событие"
        places = ", ".join(
            COUNTRIES[code]
            for code in item.get("countries", [item["country"]])
        )
        lines.append(
            f"{day_label(item['date'])} ({label}) · {item['molecule']}"
            f" · {places} · {item['type_label']}"
        )
        identifier = item["study_id"] or item["key"]
        lines.append(f"  {identifier} · {item['links'][0]['url']}")
        if len(item.get("confirmations", [])) > 1:
            for proof in item["confirmations"]:
                place = COUNTRIES.get(proof.get("country"))
                source = " · ".join(filter(None, (proof["source"], place)))
                lines.append(
                    f"  {source} · {proof['key']} · {proof['links'][0]['url']}"
                )
    return "\n".join(lines)
