"""Транзакционный переход от архива документов к поисковому индексу."""

import hashlib
import json
import sqlite3

from pharmradar.blocks.identity.cards import SCHEMA as IDENTITY_SCHEMA
from pharmradar.blocks.identity.cards import (
    link_version,
    remove_unverified_aliases,
    restore_links,
)
from pharmradar.blocks.identity.events import SCHEMA as EVENT_SCHEMA
from pharmradar.blocks.identity.events import index_event

from .adapters import CRL_SOURCE, US_TRIALS
from .records import MAX_CARD_NAME, encode_metadata, index_terms, record_data
from .sources import ADAPTER_COUNTRIES

CURRENT_VERSION = 7


def create_tables(db, schema):
    """Исполнить DDL в открытой транзакции без автокоммита executescript."""
    statement = ""
    for line in schema.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""


def migrate_archive(db, schema):
    """Сохранить ключи, связи и историю, исключив тела страниц и отчёты."""
    db.execute("CREATE TEMP TABLE page_meta AS SELECT * FROM pages")
    db.execute("DROP TABLE pages")
    db.execute("DROP TABLE terms")
    db.execute("ALTER TABLE versions RENAME COLUMN payload TO metadata")
    create_tables(db, schema)
    db.execute("INSERT INTO pages SELECT * FROM page_meta")
    db.execute("DROP TABLE page_meta")

    # Версии, различавшиеся только содержимым отчёта, имеют одинаковые
    # поисковые поля. Сохраняем первый ID, перенаправляя на него связи.
    ids = db.execute("SELECT id FROM versions ORDER BY id").fetchall()
    for entry in ids:
        vid = entry["id"]
        row = db.execute(
            "SELECT * FROM versions WHERE id=?", (vid,)
        ).fetchone()
        data = record_data(json.loads(row["metadata"]))
        metadata, digest = encode_metadata(data)
        identity = (
            row["country"],
            row["kind"],
            row["source"],
            row["source_key"],
        )
        prior = db.execute(
            """SELECT id FROM versions WHERE country=? AND kind=?
               AND source=? AND source_key=? AND fingerprint=? AND id<?""",
            (*identity, digest, vid),
        ).fetchone()
        if prior:
            target = prior["id"]
            db.execute(
                """INSERT OR IGNORE INTO observations
                   SELECT run_id,seq,? FROM observations WHERE version_id=?""",
                (target, vid),
            )
            db.execute("DELETE FROM observations WHERE version_id=?", (vid,))
            db.execute(
                "UPDATE heads SET version_id=? WHERE version_id=?",
                (target, vid),
            )
            db.execute("DELETE FROM versions WHERE id=?", (vid,))
        else:
            db.execute(
                "UPDATE versions SET metadata=?,fingerprint=? WHERE id=?",
                (metadata, digest, vid),
            )
            db.execute(
                "INSERT INTO terms(rowid,text) VALUES(?,?)",
                (vid, index_terms(data, row["country"], row["kind"])),
            )
    # Старый курсор обозначал место в архиве полных страниц. Новый
    # формат возобновляет только те проходы, где сохранён компактный staged.
    db.execute(
        """UPDATE runs SET status='restart_required',cursor=NULL,note=?
           WHERE status IN ('running','interrupted')""",
        ("После смены формата повторите сбор этого окна.",),
    )


def restore_trial_conditions(db, run_id, seq, body):
    """Связать старые версии NCT с условиями из их проверенной страницы."""
    page = db.execute(
        """SELECT sha FROM pages JOIN runs ON runs.id=pages.run_id
           WHERE run_id=? AND seq=? AND adapter=? AND status='complete'""",
        (run_id, seq, US_TRIALS),
    ).fetchone()
    if not page or hashlib.sha256(body).hexdigest() != page["sha"]:
        raise ValueError(
            "Контрольная сумма или источник страницы КИ отличается"
        )
    # Сопоставляем только наблюдения этой страницы, включая дату версии.
    # Эти же номера NCT у более свежего среза могут иметь другие условия.
    rows = db.execute(
        """SELECT v.id,v.study_id,v.display_date FROM observations o
           JOIN versions v ON v.id=o.version_id
           WHERE o.run_id=? AND o.seq=? AND v.source='ClinicalTrials.gov'
           AND json_type(v.metadata,'$.entities') IS NULL""",
        (run_id, seq),
    )
    versions = {(r["study_id"], r["display_date"]): r["id"] for r in rows}
    if not versions:
        return
    for study in json.loads(body)["studies"]:
        protocol = study["protocolSection"]
        nct = protocol["identificationModule"]["nctId"]
        posted = (
            protocol.get("statusModule", {})
            .get("lastUpdatePostDateStruct", {})
            .get("date")
        )
        version = versions.get((nct, posted))
        if version is None:
            continue
        conditions = protocol.get("conditionsModule", {}).get("conditions", [])
        entities = [
            {
                "kind": "disease",
                "role": "condition",
                "name": name,
                "aliases": [],
            }
            for name in conditions
            if isinstance(name, str)
            and len(name) <= MAX_CARD_NAME
            and any(c.isalnum() for c in name)
        ]
        link_version(db, version, {"entities": entities})


def migrate_source_aliases(db):
    """Перестроить связи и FTS из явных сущностей опубликованных версий."""
    sql = """SELECT v.id,v.country,v.kind,v.metadata,EXISTS (
        SELECT 1 FROM observations o JOIN runs r ON r.id=o.run_id
        WHERE o.version_id=v.id AND r.adapter NOT IN (
            SELECT value FROM json_each(?))
        ) AS manual
        FROM versions v WHERE json_type(v.metadata,'$.entities')='array'
        ORDER BY v.id"""
    args = (json.dumps(list(ADAPTER_COUNTRIES)),)
    remove_unverified_aliases(db, db.execute(sql, args))
    for row in db.execute(sql, args):
        version_id = row["id"]
        data = json.loads(row["metadata"])
        db.execute("DELETE FROM event_cards WHERE version_id=?", (version_id,))
        link_version(db, version_id, data, accept_aliases=bool(row["manual"]))
        db.execute("DELETE FROM terms WHERE rowid=?", (version_id,))
        db.execute(
            "INSERT INTO terms(rowid,text) VALUES(?,?)",
            (version_id, index_terms(data, row["country"], row["kind"])),
        )


def prepare_schema(db, schema):
    """Обновить схему под блокировкой; при ошибке откатить весь переход."""
    # Переопределяем pages без ссылки на blobs. В конце транзакции
    # проверяем все внешние ключи, включая старые связи heads и срезов.
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA secure_delete=ON")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > CURRENT_VERSION:
                raise ValueError("База создана более новой версией приложения")
            if version == CURRENT_VERSION:
                return
            legacy = db.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE name='blobs' AND type='table'"
            ).fetchone()
            if legacy:
                migrate_archive(db, schema)
            else:
                create_tables(db, schema)
            if version < 3:
                create_tables(db, IDENTITY_SCHEMA)
                restore_links(db)
            if legacy:
                for page in db.execute(
                    """SELECT p.run_id,p.seq,b.body FROM pages p
                       JOIN runs r ON r.id=p.run_id JOIN blobs b USING(sha)
                       WHERE r.adapter=? AND r.status='complete'""",
                    (US_TRIALS,),
                ):
                    restore_trial_conditions(
                        db, page["run_id"], page["seq"], page["body"]
                    )
                db.execute("DROP TABLE blobs")
            create_tables(db, EVENT_SCHEMA)
            for row in db.execute(
                """SELECT id,country,kind,metadata FROM versions
                   WHERE ? < 4 OR (? < 5 AND source=?)
                   OR (? < 6 AND kind='trial')
                   OR (source='MSD Japan' AND source_key='belzutifan-20250624')
                """,
                (version, version, CRL_SOURCE, version),
            ):
                index_event(
                    db,
                    row["id"],
                    row["country"],
                    row["kind"],
                    json.loads(row["metadata"]),
                )
            if version < 5:
                migrate_source_aliases(db)

            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Нарушены связи при обновлении базы")
            db.execute(f"PRAGMA user_version={CURRENT_VERSION}")
    finally:
        db.execute("PRAGMA foreign_keys=ON")
    if legacy:
        # Удаляем освобождённые страницы и старые кадры журнала.
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
