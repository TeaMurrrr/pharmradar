"""Метаданные источников импортируются отдельно от полных документов."""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from pharmradar.blocks.monitoring.adapters import US_CRL
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.blocks.monitoring.sources import SOURCES, source_overview
from pharmradar.blocks.workbench.reports import load_report
from pharmradar.database import DEMO_INDEX, connect


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "index.sqlite"
        initialize(path)
        self.db = connect(path)
        self.addCleanup(self.db.close)

    def test_independent_import_for_each_source(self):
        streams = []
        for code, (country, kind, _, url, _) in SOURCES.items():
            streams.append(
                dict(
                    country=country,
                    kind=kind,
                    source_code=code,
                    coverage="partial",
                    note="Проверочная выборка",
                    records=[
                        dict(
                            key=code,
                            molecule="Пример",
                            type_label="Событие",
                            links=[dict(title="Источник", url=url)],
                        )
                    ],
                )
            )
        packet = json.dumps(dict(scope="Пример", streams=streams)).encode()
        with self.db:
            self.assertEqual(
                import_bundle(self.db, packet, "sample"), len(SOURCES)
            )
        self.assertEqual(search(self.db)["total"], len(SOURCES))
        self.assertTrue(
            all(
                item["latest"]["status"] == "partial"
                for item in source_overview(self.db)
            )
        )

    def test_legacy_records_show_partial_coverage_only_for_named_source(self):
        with self.db:
            import_bundle(self.db, DEMO_INDEX.read_bytes(), "demo.json")
        latest = {
            row["code"]: row["latest"] for row in source_overview(self.db)
        }
        self.assertEqual(latest["nmpa"]["status"], "partial")
        self.assertIsNone(latest["cde-registration"])
        self.assertIsNone(latest["pmda"])

    def test_crl_numeric_application_and_deferred_document(self):
        letter = dict(
            file_name="CRL_NDA123_20250117.pdf",
            application_number=123,
            letter_date="01/17/2025",
            text="LETTER_TEXT_SENTINEL",
        )
        response = json.dumps(
            dict(
                results=[letter],
                meta={"results": {"total": 1}},
            )
        ).encode()

        def download(url):
            self.assertTrue(
                url.startswith("https://api.fda.gov/transparency/crl.json?")
            )
            return response, 200

        sync(self.db, US_CRL, "2025-01-17", "2025-01-18", downloader=download)
        item = search(self.db, q="123")["items"][0]
        self.assertEqual(item["event_date"], "2025-01-17")
        self.assertIsNone(item["published"])
        with closing(self.db.cursor()) as cursor:
            cursor.execute("SELECT count(*) FROM terms")
            self.assertEqual(cursor.fetchone()[0], 1)
        self.assertNotIn(letter["text"], "\n".join(self.db.iterdump()))
        report = load_report(report_locator(self.db, item["id"]), download)
        self.assertIn(letter["text"], str(report["sections"]))

    def test_crl_file_can_contain_distinct_letters_on_the_same_date(self):
        letter = dict(
            file_name="123,456Orig1s000OtherActionLtrs.pdf",
            application_number=["NDA 123"],
            letter_date="01/17/2025",
            text="First letter",
        )
        rows = [
            letter,
            dict(letter, application_number=["NDA 456"], text="Other NDA"),
            dict(letter, letter_date="01/15/2025", text="Earlier letter"),
            letter,
        ]
        response = json.dumps(
            dict(results=rows, meta={"results": {"total": len(rows)}})
        ).encode()

        def download(url):
            self.assertIn("limit=500", url)
            return response, 200

        for _ in range(2):
            sync(
                self.db,
                US_CRL,
                "2025-01-15",
                "2025-01-18",
                downloader=download,
            )
        self.assertEqual(search(self.db)["total"], 3)
        result = search(self.db, on="17/01/2025")
        self.assertEqual(result["total"], 2)
        first = next(
            item for item in result["items"] if item["subtitle"] == "NDA 123"
        )
        report = load_report(report_locator(self.db, first["id"]), download)
        self.assertIn("First letter", str(report["sections"]))
        self.assertNotIn("Other NDA", str(report["sections"]))
        self.assertNotIn("Earlier letter", str(report["sections"]))
