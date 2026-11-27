"""Транзакционный переход от архива документов к поисковому индексу."""

import json
import sqlite3

from pharmradar.blocks.identity.cards import SCHEMA as IDENTITY_SCHEMA
from pharmradar.blocks.identity.cards import restore_links
from pharmradar.blocks.identity.events import SCHEMA as EVENT_SCHEMA
from pharmradar.blocks.identity.events import index_event

from .records import encode_metadata, index_terms, record_data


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
    db.execute("DROP TABLE blobs")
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
            if version > 4:
                raise ValueError("База создана более новой версией приложения")
            if version == 4:
                return
            legacy = db.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE name='blobs' AND type='table'"
            ).fetchone()
            if legacy:
                migrate_archive(db, schema)
            elif version < 2:
                create_tables(db, schema)
            if version < 3:
                create_tables(db, IDENTITY_SCHEMA)
                restore_links(db)
            create_tables(db, EVENT_SCHEMA)
            for row in db.execute(
                "SELECT id,country,kind,metadata FROM versions"
            ):
                index_event(
                    db,
                    row["id"],
                    row["country"],
                    row["kind"],
                    json.loads(row["metadata"]),
                )

            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Нарушены связи при обновлении базы")
            db.execute("PRAGMA user_version=4")
    finally:
        db.execute("PRAGMA foreign_keys=ON")
    if legacy:
        # Удаляем освобождённые страницы и старые кадры журнала.
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
