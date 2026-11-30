"""Операции чтения опубликованных записей, их источников и срезов."""

import json
import re

from pharmradar.blocks.identity.aliases import MAX_ALIAS_LENGTH, MAX_ALIASES
from pharmradar.blocks.identity.cards import cards_by_event
from pharmradar.blocks.identity.spellings import query_equivalents, spellings

from .adapters import LOCAL_TRIAL_ID, registry_numbers
from .records import COUNTRIES, KINDS, day, normalize
from .russia import RU_REGISTRATION

DATE_TOKEN = re.compile(
    r"(?<!\w)(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4})(?!\w)"
)
WORD = re.compile(r"[^\W_]+")
NCT = re.compile(r"NCT[0-9]{8}", re.I)


def _text_matches(query, aliases):
    """Подготовить FTS и точные имена для одного объединённого поиска."""
    patterns, names = [], []
    for candidate in (query, *aliases):
        if LOCAL_TRIAL_ID.fullmatch(candidate.strip()):
            for identifier in registry_numbers(candidate):
                words = " ".join(WORD.findall(normalize(identifier)))
                patterns.append(f'"{words}"')
            continue
        tokens = WORD.findall(normalize(candidate))
        if not tokens:
            continue
        equivalents = query_equivalents(candidate)
        if not equivalents and len(tokens) == 1:
            equivalents = query_equivalents(tokens[0])
        names.extend(normalize(value) for value in spellings(candidate))
        names.extend(equivalents)
        for terms in (tokens, *(WORD.findall(name) for name in equivalents)):
            patterns.append(" AND ".join(f'"{word}"*' for word in terms))
    # Слова внутри каждого варианта обязательны. Выдача объединяет
    # варианты, а фильтры страны, периода и карточки применяются ко всем.
    fts = " OR ".join(f"({value})" for value in dict.fromkeys(patterns))
    return fts, list(dict.fromkeys(names))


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
    aliases=(),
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
    if (
        not isinstance(aliases, (tuple, list))
        or len(aliases) > MAX_ALIASES
        or any(
            not isinstance(name, str) or len(name) > MAX_ALIAS_LENGTH
            for name in aliases
        )
    ):
        raise ValueError("Некорректные варианты поискового запроса")
    # through включает конечный день. Старые клиенты используют until
    # как исключительную границу, включая смежные окна без пересечения.
    if through and until:
        raise ValueError("Укажите одну верхнюю границу периода")
    if since and through and day(since) > day(through):
        raise ValueError("Дата окончания раньше даты начала")
    if since and until and day(since) >= day(until):
        raise ValueError("Конец периода должен быть позже начала")
    clauses, args = [], []
    schema = db.execute("PRAGMA user_version").fetchone()[0]
    has_cards = schema >= 3
    if card is not None:
        if not has_cards or not isinstance(card, int) or card < 1:
            raise ValueError("Некорректная карточка")
        if schema >= 4:
            # Заболевание может быть указано в одном подтверждении, а номер
            # заявки — в другом. Устаревшие версии в группу не включаем.
            clauses.append(
                """e.event_key IN (
                    SELECT k.event_key FROM event_cards c
                    JOIN heads current ON current.version_id=c.version_id
                    JOIN event_keys k ON k.version_id=c.version_id
                    WHERE c.card_id=?)"""
            )
        else:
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
    elif NCT.fullmatch(q):
        clauses.append("v.study_id=?")
        args.append(q.upper())
    elif q:
        fts, names = _text_matches(q, aliases)
        if fts:
            match = "v.id IN (SELECT rowid FROM terms WHERE terms MATCH ?)"
            args.append(fts)
            if has_cards:
                # UNION даёт индексируемый список версий, даже если
                # совпадение редкое и каталог содержит много записей.
                match = """v.id IN (
                    SELECT rowid FROM terms WHERE terms MATCH ?
                    UNION
                    SELECT c.version_id FROM card_names n
                    JOIN event_cards c ON c.card_id=n.card_id
                    WHERE n.kind IN ('drug','disease') AND n.normalized IN
                    (SELECT value FROM json_each(?)))"""
                args.append(json.dumps(names))
            clauses.append(match)
        else:
            clauses.append("0")
    base = " FROM versions v JOIN heads h ON h.version_id=v.id"
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    if schema >= 4:
        base += " JOIN event_keys e ON e.version_id=v.id"
    key = "e.event_key" if schema >= 4 else "v.id"
    total = db.execute(
        f"SELECT count(DISTINCT {key})" + base + where, args
    ).fetchone()[0]
    if total <= offset:
        return {"items": [], "total": total, "offset": offset, "limit": limit}
    # Первое совпадение в сортировке представляет событие. Идём по
    # индексу дат до конца нужной страницы, пропуская повторы источников.
    chosen, seen = [], set()
    matches = db.execute(
        f"SELECT v.id,{key} AS event_key"
        + base
        + where
        + " ORDER BY v.display_date DESC,v.id DESC",
        args,
    )
    for row in matches:
        if row["event_key"] in seen:
            continue
        seen.add(row["event_key"])
        if len(seen) > offset:
            chosen.append(row)
            if len(chosen) == limit:
                break
    matches.close()
    # Позднее добавляем даже те подтверждения, где термин поиска отсутствует.
    rows = db.execute(
        f"""SELECT {key} AS event_key,v.*,h.run_id,p.sha,p.retrieved,
        p.request,r.scope,r.status,r.adapter"""
        + base
        + f""" JOIN runs r ON r.id=h.run_id
        JOIN pages p ON p.run_id=h.run_id AND p.seq=h.seq
        WHERE {key} IN (SELECT value FROM json_each(?)) ORDER BY v.id""",
        (json.dumps([r["event_key"] for r in chosen]),),
    ).fetchall()
    linked = (
        cards_by_event(db, [row["id"] for row in rows]) if has_cards else {}
    )
    groups = {}
    by_id = {}
    for row in rows:
        data = dict(
            json.loads(row["metadata"]),
            id=row["id"],
            country=row["country"],
            kind=row["kind"],
            date=row["display_date"],
            run=row["run_id"],
            sha=row["sha"],
            retrieved=row["retrieved"],
            scope=row["scope"],
            coverage=row["status"],
        )
        if row["adapter"] == RU_REGISTRATION:
            data["links"].append(
                {"title": "Исходная выгрузка ГРЛС", "url": row["request"]}
            )
        groups.setdefault(row["event_key"], []).append(data)
        by_id[row["id"]] = data
    items = []
    for hit in chosen:
        members = groups[hit["event_key"]]
        representative = by_id[hit["id"]]
        proofs = [
            {
                k: member[k]
                for k in (
                    "id",
                    "source",
                    "country",
                    "key",
                    "published",
                    "event_date",
                    "run",
                    "scope",
                    "sha",
                    "retrieved",
                    "links",
                )
            }
            for member in members
        ]
        cards = {
            (c["id"], c["role"]): c
            for m in members
            for c in linked.get(m["id"], [])
        }
        links = {
            link["url"]: link
            for m in [representative, *members]
            for link in m["links"]
        }
        items.append(
            dict(
                representative,
                links=list(links.values()),
                cards=list(cards.values()),
                countries=list(dict.fromkeys(m["country"] for m in members)),
                confirmations=proofs,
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
        """SELECT v.metadata, v.country, v.kind, r.adapter, p.sha,p.request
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
            request=row["request"],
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


def alias_query_subject(query):
    """Выделить название для Qwen, оставив даты и точный NCT локально."""
    if not isinstance(query, str) or len(query) > 500:
        raise ValueError("Укажите название длиной до 500 символов")
    for match in DATE_TOKEN.finditer(query):
        day(match[0])
    subject = " ".join(DATE_TOKEN.sub(" ", query).split())
    if (
        subject.casefold() in KINDS
        or NCT.fullmatch(subject)
        or not any(c.isalpha() for c in subject)
    ):
        return ""
    return subject
