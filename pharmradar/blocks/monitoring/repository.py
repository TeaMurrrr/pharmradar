"""Запись срезов мониторинга, архив оригиналов и индекс версий."""

import hashlib
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from pharmradar.database import DEMO, connect

from .records import (
    COUNTRIES,
    KINDS,
    normalize,
    record_data,
    required,
    stream_keys,
)

SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def now():
    """Единая временная шкала для загрузок всех трёх юрисдикций."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize(path, *, demo=False):
    """Подготовить таблицы и однократно заполнить пустой каталог примером."""
    # WAL позволяет читать опубликованный каталог во время загрузки.
    # BEGIN IMMEDIATE сериализует проверку пустоты и загрузку примера.
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        if demo:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM runs LIMIT 1").fetchone():
                    import_bundle(db, DEMO.read_bytes(), DEMO.name)


def new_run(db, country, kind, adapter, scope):
    """Создать попытку сбора и вернуть её идентификатор для журнала."""
    return db.execute(
        """INSERT INTO runs(country,kind,adapter,scope,started,status)
                       VALUES(?,?,?,?,?,'running')""",
        (country, kind, adapter, scope, now()),
    ).lastrowid


def save_page(db, run_id, seq, body, request, http_status, cursor):
    """Зафиксировать оригинал страницы и следующий курсор одной транзакцией."""
    # Одинаковые байты занимают место один раз. Каждое наблюдение всё
    # равно получает собственные URL, момент получения и номер страницы.
    digest = hashlib.sha256(body).hexdigest()
    db.execute("INSERT OR IGNORE INTO blobs VALUES(?,?)", (digest, body))
    db.execute(
        "INSERT INTO pages VALUES(?,?,?,?,?,?)",
        (run_id, seq, digest, request, now(), http_status),
    )
    db.execute(
        "UPDATE runs SET last_page=?,cursor=? WHERE id=?",
        (seq, cursor, run_id),
    )


def observe(db, run, seq, raw):
    """Связать наблюдение с версией записи и обновить поисковую выдачу."""
    # Отпечаток нормализованной записи отличается от SHA исходных байтов.
    # Сортировка ключей JSON исключает новую версию из-за их перестановки.
    data = record_data(raw)
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    identity = (run["country"], run["kind"], data["source"], data["key"])
    args = (*identity, fingerprint)
    version = db.execute(
        """SELECT id FROM versions WHERE country=? AND kind=? AND source=?
                          AND source_key=? AND fingerprint=?""",
        args,
    ).fetchone()
    if version:
        version_id = version["id"]
    else:
        version_id = db.execute(
            """INSERT INTO versions(country,kind,source,source_key,fingerprint,
            molecule,study_id,display_date,payload)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                *args,
                data["molecule"],
                data["study_id"],
                data["published"] or data["event_date"],
                payload,
            ),
        ).lastrowid
        # rowid в FTS равен id версии. Для поиска актуальных событий
        # запросы соединяют найденные версии с таблицей heads.
        words = [
            data["molecule"],
            data["subtitle"],
            data["study_id"] or "",
            data["source"],
            data["key"],
            data["type_label"],
            data["summary"],
            data["action"],
            COUNTRIES[run["country"]],
            KINDS[run["kind"]],
            *data["aliases"],
        ]
        db.execute(
            "INSERT INTO terms(rowid,text) VALUES(?,?)",
            (version_id, normalize(" ".join(words))),
        )
    db.execute(
        "INSERT OR IGNORE INTO observations VALUES(?,?,?)",
        (run["id"], seq, version_id),
    )
    db.execute(
        # Старый срез может завершиться позже нового. Сравнение пары
        # (срез, страница) сохраняет наиболее позднее наблюдение в heads.
        """INSERT INTO heads VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(country,kind,source,source_key) DO UPDATE SET
        version_id=excluded.version_id,
        run_id=excluded.run_id, seq=excluded.seq
        WHERE (excluded.run_id,excluded.seq) >= (heads.run_id,heads.seq)""",
        (*identity, version_id, run["id"], seq),
    )


def import_bundle(db, body, name):
    """Импортировать все потоки пакета в транзакции вызывающего кода.

    Если последняя запись некорректна, откатываются и предыдущие строки
    пакета. Исходные байты позволяют проверить каждое ручное наблюдение.
    """
    bundle = json.loads(body)
    if (
        not isinstance(bundle, dict)
        or not isinstance(bundle.get("streams"), list)
        or not bundle["streams"]
    ):
        raise ValueError("В файле нужен непустой массив streams")
    scope = required(bundle, "scope")
    count = 0
    for stream in bundle["streams"]:
        if not isinstance(stream, dict):
            raise ValueError("Поток должен быть объектом")
        country, kind = stream_keys(stream)
        records, coverage = stream.get("records"), stream.get("coverage")
        if not isinstance(records, list) or coverage not in (
            "complete",
            "partial",
            "unavailable",
        ):
            raise ValueError(
                "Нужны records и признак покрытия complete, "
                "partial или unavailable"
            )
        if coverage == "unavailable" and records:
            raise ValueError("Недоступный поток не может содержать записи")
        note = required(stream, "note")
        rid = new_run(db, country, kind, "manual-v1", scope)
        save_page(db, rid, 1, body, name, None, None)
        run = db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        for record in records:
            observe(db, run, 1, record)
        db.execute(
            "UPDATE runs SET status=?,note=?,finished=? WHERE id=?",
            (coverage, note, now(), rid),
        )
        count += len(records)
    return count
