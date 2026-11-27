"""Операции чтения опубликованных записей, их источников и срезов."""

import json
import re

from pharmradar.blocks.identity.cards import cards_by_event

from .records import COUNTRIES, KINDS, day, normalize

DATE_TOKEN = re.compile(
    r"(?<!\w)(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4})(?!\w)"
)


def coverage(db):
    """Показать последнюю попытку и последнюю доступную загрузку потока."""
    # После сбоя оператор видит и текущую ошибку, и дату пригодных данных.
    # Отсутствующий поток включается в результат со статусом unobserved.
    rows = db.execute("""SELECT r.*,
       (SELECT count(DISTINCT o.version_id)
        FROM observations o WHERE o.run_id=r.id) AS records,
       (SELECT max(finished) FROM runs p
        WHERE p.country=r.country AND p.kind=r.kind
        AND p.status IN ('complete','partial')) AS last_available
       FROM runs r
       JOIN (SELECT max(id) id FROM runs GROUP BY country,kind) USING(id)
    """)
    latest = {(r["country"], r["kind"]): dict(r) for r in rows}
    return [
        latest.get(
            (c, k),
            dict(
                country=c,
                kind=k,
                status="unobserved",
                scope="",
                note="Поток ещё не загружался",
            ),
        )
        for c in COUNTRIES
        for k in KINDS
    ]


def search(
    db,
    *,
    q="",
    country="",
    kind="",
    on="",
    since="",
    until="",
    through="",
    limit=50,
    offset=0,
    card=None,
):
    """Найти текущие версии и вернуть страницу вместе с первоисточниками.

    Границы периода применяются к дате показа: это дата публикации
    либо дата события, если публикация неизвестна. В ответе остаются
    оба исходных поля. Вызывающий код открывает транзакцию чтения,
    чтобы количество совпадений и их карточки относились к одному срезу.
    """
    if (country and country not in COUNTRIES) or (kind and kind not in KINDS):
        raise ValueError("Неизвестный фильтр")
    if not (1 <= limit <= 200 and 0 <= offset) or len(q) > 500:
        raise ValueError(
            "Некорректный размер страницы, смещение или длина запроса"
        )
    # through включает конечный день. Старые клиенты используют until
    # как исключительную границу, включая смежные окна без пересечения.
    if through and until:
        raise ValueError("Укажите одну верхнюю границу периода")
    if since and through and day(since) > day(through):
        raise ValueError("Дата окончания раньше даты начала")
    if since and until and day(since) >= day(until):
        raise ValueError("Конец периода должен быть позже начала")
    clauses, args = [], []
    has_cards = db.execute("PRAGMA user_version").fetchone()[0] >= 3
    if card is not None:
        if not has_cards or not isinstance(card, int) or card < 1:
            raise ValueError("Некорректная карточка")
        clauses.append(
            "v.id IN (SELECT version_id FROM event_cards WHERE card_id=?)"
        )
        args.append(card)
    q = q.strip()
    # Отделяем дату от слов запроса. Так «03/06/2025 пасритамиг»
    # сочетает точный фильтр по дате и поиск по наименованию.
    for match in DATE_TOKEN.finditer(q):
        clauses.append("v.display_date = ?")
        args.append(day(match[0]).isoformat())
    q = DATE_TOKEN.sub(" ", q).strip()
    for field, operator, value in (
        ("country", "=", country),
        ("kind", "=", kind),
        ("display_date", "=", on),
        ("display_date", ">=", since),
        ("display_date", "<", until),
        ("display_date", "<=", through),
    ):
        if value:
            clauses.append(f"v.{field} {operator} ?")
            args.append(
                day(value).isoformat() if field == "display_date" else value
            )
    # Полный NCT ищется по точному индексу. Для названия вещества
    # разрешён префикс каждого слова, все слова должны присутствовать.
    if q.casefold() in KINDS:
        clauses.append("v.kind=?")
        args.append(q.casefold())
    elif re.fullmatch(r"NCT\d{8}", q, re.I):
        clauses.append("v.study_id=?")
        args.append(q.upper())
    elif q:
        tokens = re.findall(r"[^\W_]+", normalize(q))
        if tokens:
            match = "v.id IN (SELECT rowid FROM terms WHERE terms MATCH ?)"
            args.append(" AND ".join(f'"{word}"*' for word in tokens))
            if has_cards:
                match = (
                    "(" + match + " OR v.id IN (SELECT e.version_id "
                    "FROM event_cards e JOIN card_names n "
                    "ON n.card_id=e.card_id WHERE n.normalized=?))"
                )
                args.append(normalize(" ".join(q.split())))
            clauses.append(match)
        else:
            clauses.append("0")
    base = " FROM versions v JOIN heads h ON h.version_id=v.id"
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = db.execute("SELECT count(*)" + base + where, args).fetchone()[0]
    rows = db.execute(
        """SELECT v.*,h.run_id,p.sha,p.retrieved,r.scope,r.note,r.status,
        p.request FROM versions v
        JOIN heads h ON h.version_id=v.id JOIN runs r ON r.id=h.run_id
        JOIN pages p ON p.run_id=h.run_id AND p.seq=h.seq"""
        + where
        + " ORDER BY v.display_date DESC,v.id DESC LIMIT ? OFFSET ?",
        (*args, limit, offset),
    ).fetchall()
    linked = (
        cards_by_event(db, [row["id"] for row in rows]) if has_cards else {}
    )
    items = []
    for row in rows:
        data = json.loads(row["metadata"])
        items.append(
            dict(
                data,
                id=row["id"],
                country=row["country"],
                kind=row["kind"],
                date=row["display_date"],
                run=row["run_id"],
                sha=row["sha"],
                retrieved=row["retrieved"],
                scope=row["scope"],
                coverage=row["status"],
                cards=linked.get(row["id"], []),
            )
        )
    return {"items": items, "total": total, "offset": offset, "limit": limit}


def compare(db, older, newer):
    """Сопоставить версии одного источника внутри одинаковой области поиска.

    Сравниваем наблюдения двух выбранных срезов. Текущие записи heads
    могли измениться позже. Отсутствие записи во втором срезе означает
    только то, что в этой выборке источник её повторно не показал.
    """
    runs = [
        db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        for rid in (older, newer)
    ]
    if not all(runs) or newer <= older:
        raise ValueError("Укажите два существующих среза в порядке загрузки")
    if any(r["status"] not in ("complete", "partial") for r in runs):
        raise ValueError("Сравнивать можно только опубликованные срезы")
    if any(
        runs[0][k] != runs[1][k]
        for k in ("country", "kind", "adapter", "scope")
    ):
        raise ValueError(
            "Для сравнения нужны одинаковые поток, "
            "способ сбора и область поиска"
        )

    def contents(rid):
        rows = db.execute(
            """SELECT v.source,v.source_key,v.id,v.fingerprint,v.molecule
            FROM observations o JOIN versions v ON o.version_id=v.id
            WHERE o.run_id=? ORDER BY o.seq,v.id""",
            (rid,),
        )
        return {(r["source"], r["source_key"]): dict(r) for r in rows}

    before, after = (contents(rid) for rid in (older, newer))
    added = [v for k, v in after.items() if k not in before]
    changed = [
        {"before": before[k], "after": v}
        for k, v in after.items()
        if k in before and before[k]["fingerprint"] != v["fingerprint"]
    ]
    missing = [v for k, v in before.items() if k not in after]
    return {
        "from_run": older,
        "to_run": newer,
        "added": added,
        "changed": changed,
        "not_seen_again": missing,
    }


def report_locator(db, version_id):
    """Найти источник конкретной опубликованной версии по её локальному ID."""
    row = db.execute(
        """SELECT v.metadata, v.country, v.kind, r.adapter, p.sha
           FROM versions v JOIN observations o ON v.id=o.version_id
           JOIN runs r ON r.id=o.run_id
           JOIN pages p ON p.run_id=o.run_id AND p.seq=o.seq
           WHERE v.id=? AND r.status IN ('complete','partial')
           ORDER BY r.id DESC,o.seq DESC LIMIT 1""",
        (version_id,),
    ).fetchone()
    if row:
        return dict(
            json.loads(row["metadata"]),
            country=row["country"],
            kind=row["kind"],
            adapter=row["adapter"],
            sha=row["sha"],
        )
    return None


def observation_count(db, run_id):
    """Посчитать версии среза с учётом повторов между страницами."""
    row = db.execute(
        "SELECT count(DISTINCT version_id) FROM observations WHERE run_id=?",
        (run_id,),
    ).fetchone()
    return row[0]
