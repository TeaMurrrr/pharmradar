"""Выбор непокрытых интервалов для догрузки пользовательского периода."""

from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException

from . import mhlw_archive, purplebook
from .adapters import ADAPTERS
from .catalog import observation_count
from .collection import sync
from .records import COUNTRIES, day
from .sources import ADAPTER_COUNTRIES

CATALOG_START = date(2020, 1, 1)
# Ежемесячные выпуски могут содержать документы предыдущих месяцев.
LOOKBACK_DAYS = {purplebook.ADAPTER: 62, mhlw_archive.ADAPTER: 90}


def refresh_catalog(db):
    """Проверить все подключённые потоки от начала каталога до сегодня."""
    today = datetime.now(timezone.utc).date().isoformat()
    return load_period(db, CATALOG_START.isoformat(), today)


def exclusive_end(last_day):
    """Перевести последний календарный день в правую границу адаптера."""
    last = day(last_day)
    if last == date.max:
        raise ValueError("Конец периода выходит за диапазон дат реестра")
    return (last + timedelta(days=1)).isoformat()


def missing_windows(db, adapter, start, until):
    """Вычесть завершённые окна того же адаптера из интервала ISO.

    Срез с нулём записей покрывает проверенные дни. Для выборочного
    адаптера учитывается его собственная лента, а ручные импорты
    используют отдельный код и не закрывают окно адаптера.
    """
    rows = db.execute(
        """SELECT scope, max(date(started)) AS checked_day FROM runs
           WHERE adapter=? AND status IN ('complete','partial')
           GROUP BY scope ORDER BY scope""",
        (adapter,),
    )
    cursor = start
    for row in rows:
        left, right = row["scope"].split("/")
        # В день начала среза ещё могут появиться записи. Даже если при
        # сборе указали будущий конец, окончательно покрыты прошедшие дни.
        checked = row["checked_day"]
        if checked and adapter in LOOKBACK_DAYS:
            checked = (
                day(checked) - timedelta(days=LOOKBACK_DAYS[adapter])
            ).isoformat()
        right = min(right, checked) if checked else left
        if left >= right or right <= cursor:
            continue
        if left >= until:
            break
        if cursor < left:
            yield cursor, left
        cursor = max(cursor, right)
        if cursor >= until:
            return
    if cursor < until:
        yield cursor, until


def load_period(db, first, last, kind="", *, country="", collector=sync):
    """Заполнить пробелы реестров выбранной страны и типа.

    Один источник может завершиться неудачно. Сохраняем его ошибку
    отдельно и продолжаем независимые источники. Следующий запуск
    увидит завершённые окна и контрольные точки в том же журнале.
    """
    start, until = day(first).isoformat(), exclusive_end(last)
    if start >= until:
        raise ValueError("Дата окончания раньше даты начала")
    if kind and kind not in ADAPTERS.values():
        raise ValueError("Неизвестный тип события")

    if country and country not in COUNTRIES:
        raise ValueError("Неизвестная страна")
    adapters = [
        adapter
        for adapter, stream_kind in ADAPTERS.items()
        if (not country or ADAPTER_COUNTRIES[adapter] == country)
        and (not kind or kind == stream_kind)
    ]
    if not adapters:
        raise ValueError("Для выбранной страны и типа доступен импорт")
    loaded, errors = [], []
    for adapter in adapters:
        # Закрываем курсор SELECT до начала сетевых запросов и записи.
        windows = list(missing_windows(db, adapter, start, until))
        for left, right in windows:
            try:
                loaded.append(collector(db, adapter, left, right))
            except (
                OSError,
                HTTPException,
                ValueError,
                RuntimeError,
                KeyError,
                TypeError,
            ) as error:
                errors.append(
                    {
                        "source": adapter,
                        "scope": f"{left}/{right}",
                        "error": str(error),
                    }
                )
                break
    return {
        "runs": loaded,
        "records": sum(observation_count(db, rid) for rid in loaded),
        "errors": errors,
    }
