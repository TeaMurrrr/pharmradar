"""Миграция срезов, версии которых различались только текстом отчёта."""

import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from pharmradar.blocks.monitoring.catalog import compare, search
from pharmradar.blocks.monitoring.repository import SCHEMA, initialize, new_run
from pharmradar.database import DEMO, connect


class MigrationTests(unittest.TestCase):
    def test_remove_raw_text_and_preserve_source_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.sqlite3"
            # Старые pages ссылались на blobs, а versions содержала payload.
            old = SCHEMA.split("CREATE TABLE IF NOT EXISTS staged")[0]
            old = old.replace(
                "metadata TEXT NOT NULL", "payload TEXT NOT NULL"
            )
            old = old.replace(
                "seq INTEGER NOT NULL, sha TEXT NOT NULL,",
                "seq INTEGER NOT NULL, sha TEXT NOT NULL REFERENCES blobs,",
            )
            with closing(connect(path)) as db, db:
                db.execute(
                    "CREATE TABLE blobs(sha TEXT PRIMARY KEY,body BLOB)"
                )
                db.executescript(old)
                record = json.loads(DEMO.read_bytes())["streams"][0][
                    "records"
                ][0]
                for number in (1, 2):
                    rid = new_run(
                        db, "JP", "registration", "manual-v1", "test"
                    )
                    record["summary"] = f"PRIVATE_REPORT_CONTENT_{number}"
                    text = json.dumps(record, ensure_ascii=False)
                    sha = hashlib.sha256(text.encode()).hexdigest()
                    db.execute(
                        "INSERT INTO blobs VALUES(?,?)", (sha, text.encode())
                    )
                    db.execute(
                        "INSERT INTO pages VALUES(?,1,?,'x','t',NULL)",
                        (rid, sha),
                    )
                    db.execute(
                        """INSERT INTO versions VALUES(?, 'JP',
                        'registration',?,?,?,?,NULL,'2025-06-24',?)""",
                        (
                            number,
                            record["source"],
                            record["key"],
                            sha,
                            record["molecule"],
                            text,
                        ),
                    )
                    db.execute(
                        "INSERT INTO terms(rowid,text) VALUES(?,?)",
                        (number, record["summary"]),
                    )
                    db.execute(
                        "INSERT INTO observations VALUES(?,1,?)", (rid, number)
                    )
                    db.execute(
                        "UPDATE runs SET status='partial' WHERE id=?", (rid,)
                    )
                db.execute(
                    """INSERT INTO heads VALUES
                    ('JP','registration',?,?,2,2,1)""",
                    (record["source"], record["key"]),
                )
            initialize(path)
            initialize(path)  # Повторный запуск не меняет версию или связи.
            with closing(connect(path, reader=True)) as db:
                self.assertEqual(search(db)["total"], 1)
                self.assertEqual(
                    db.execute("SELECT count(*) FROM versions").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM observations").fetchone()[
                        0
                    ],
                    2,
                )
                self.assertFalse(compare(db, 1, 2)["changed"])
                self.assertFalse(
                    db.execute("PRAGMA foreign_key_check").fetchall()
                )
                self.assertNotIn(
                    "PRIVATE_REPORT_CONTENT", "\n".join(db.iterdump())
                )
            self.assertNotIn(b"PRIVATE_REPORT_CONTENT", path.read_bytes())
