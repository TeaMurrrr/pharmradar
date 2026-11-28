"""Запись срезов мониторинга, журнал источников и индекс версий."""

import hashlib
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from pharmradar.blocks.identity.cards import link_version
from pharmradar.blocks.identity.events import index_event
from pharmradar.database import DEMO_INDEX, connect

from .migration import prepare_schema
from .records import (
    encode_metadata,
    index_terms,
    record_data,
    required,
    stream_keys,
)
from .sources import ADAPTER_COUNTRIES, SOURCES

SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def now():
    """Единая временная шкала для загрузок всех юрисдикций."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize(path, *, demo=False):
    """Подготовить таблицы и однократно заполнить пустой каталог примером."""
    # WAL позволяет читать опубликованный каталог во время загрузки.
    # BEGIN IMMEDIATE сериализует проверку пустоты и загрузку примера.
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        prepare_schema(db, SCHEMA)
        if demo:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM runs LIMIT 1").fetchone():
                    import_bundle(db, DEMO_INDEX.read_bytes(), DEMO_INDEX.name)


def new_run(db, country, kind, adapter, scope):
    """Создать попытку сбора и вернуть её идентификатор для журнала."""
    return db.execute(
        """INSERT INTO runs(country,kind,adapter,scope,started,status)
                       VALUES(?,?,?,?,?,'running')""",
        (country, kind, adapter, scope, now()),
    ).lastrowid


def save_page(db, run_id, seq, body, request, http_status, cursor):
    """Зафиксировать отпечаток полученных байтов и следующий курсор."""
    digest = hashlib.sha256(body).hexdigest()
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
    metadata, fingerprint = encode_metadata(data)
    identity = (run["country"], run["kind"], data["source"], data["key"])
    args = (*identity, fingerprint)
    version = db.execute(
        """SELECT id FROM versions WHERE country=? AND kind=? AND source=?
                          AND source_key=? AND fingerprint=?""",
        args,
    ).fetchone()
    accept_aliases = run["adapter"] not in ADAPTER_COUNTRIES
    if version:
        version_id = version["id"]
        if accept_aliases and any(
            item["aliases"] for item in data.get("entities", [])
        ):
            link_version(db, version_id, data)
    else:
        version_id = db.execute(
            """INSERT INTO versions(country,kind,source,source_key,fingerprint,
            molecule,study_id,display_date,metadata)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                *args,
                data["molecule"],
                data["study_id"],
                data["published"] or data["event_date"],
                metadata,
            ),
        ).lastrowid
        # rowid в FTS равен id версии. Для поиска актуальных событий
        # запросы соединяют найденные версии с таблицей heads.
        db.execute(
            "INSERT INTO terms(rowid,text) VALUES(?,?)",
            (version_id, index_terms(data, run["country"], run["kind"])),
        )
        link_version(
            db,
            version_id,
            data,
            accept_aliases=accept_aliases,
        )
        index_event(db, version_id, *identity[:2], data)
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
    пакета. В манифест попадают имя файла и отпечаток исходных байтов.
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
        code = stream.get("source_code")
        adapter = "manual-v1"
        if code is not None:
            if not isinstance(code, str) or code not in SOURCES:
                raise ValueError("Неизвестный код источника")
            if SOURCES[code][:2] != (country, kind):
                raise ValueError("Страна и тип не соответствуют источнику")
            adapter = "import:" + code
        rid = new_run(db, country, kind, adapter, scope)
        save_page(db, rid, 1, body, name, None, None)
        run = db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        for record in records:
            if code is not None:
                if not isinstance(record, dict):
                    raise ValueError("Запись должна быть объектом")
                record = {**record, "source": SOURCES[code][2]}
            observe(db, run, 1, record)
        db.execute(
            "UPDATE runs SET status=?,note=?,finished=? WHERE id=?",
            (coverage, note, now(), rid),
        )
        count += len(records)
    return count
