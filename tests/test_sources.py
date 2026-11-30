"""Метаданные источников импортируются отдельно от полных документов."""

import json
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pharmradar.blocks.monitoring.adapters import US_CRL
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.mhlw_archive import ADAPTER as MHLW_ARCHIVE
from pharmradar.blocks.monitoring.mhlw_archive import (
    request_url as mhlw_archive_url,
)
from pharmradar.blocks.monitoring.periods import load_period, missing_windows
from pharmradar.blocks.monitoring.publications import (
    MHLW_BASE,
    MHLW_INDEX,
    MHLW_NOTICES,
    NMPA_BASE,
    NMPA_NEWS,
    PMDA_BASE,
    PMDA_INDEX,
    PMDA_LIST,
    PMDA_PATH,
)
from pharmradar.blocks.monitoring.purplebook import ADAPTER as PURPLE_BOOK
from pharmradar.blocks.monitoring.purplebook import INDEX as PURPLE_BOOK_INDEX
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

    def test_japanese_notices_confirm_one_dated_approval(self):
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.append(["分野", "承認日", "No.", "名", "区分", "成分", "用途"])
        sheet.append(["", "R7.6.24", 81, "商品A", "承認", "成分A", ""])
        sheet.append(["", "R7.6.25", 82, "商品B", "承認", "成分B", ""])
        workbook = BytesIO()
        book.save(workbook)
        book.close()
        year = PMDA_PATH + "0039.html"
        notice = "/hourei/doc/tsuchi/T250624I0001.pdf"
        pages = {
            PMDA_BASE + PMDA_INDEX: f'<a href="{year}">2025年度</a>'.encode(),
            PMDA_BASE + year: b'<a href="/files/123.xlsx">XLSX</a>',
            PMDA_BASE + "/files/123.xlsx": workbook.getvalue(),
            MHLW_BASE + MHLW_INDEX: (
                f'<h1>新着の通知</h1><a href="{notice}">'
                "新医薬品として承認された医薬品について</a>"
            ).encode(),
            MHLW_BASE + notice: b"PDF",
            mhlw_archive_url(None): (
                '<title>結果一覧</title><table><tr><td class="kenmei_td">'
                '<a href="t_doc_keyword?dataId=00tc0001">'
                "・新医薬品として承認された医薬品について</a></td>"
                '<td class="date_td">◆令和07年06月25日</td></tr></table>'
                '<a onclick="next()">次の20件</a>'
            ).encode(),
            mhlw_archive_url("[1]"): (
                '<title>結果一覧</title><table><tr><td class="kenmei_td">'
                '<a href="t_doc_keyword?dataId=00tc9210">'
                "・新医薬品として承認された医薬品について</a></td>"
                '<td class="date_td">◆令和07年06月24日</td></tr></table>'
            ).encode(),
            mhlw_archive_url('["00tc9210"]'): (
                "<title>新医薬品として承認された医薬品について"
                "(◆令和07年06月24日事務連絡)</title>"
                "<table><tr><td>1</td><td>30700AMX00001000</td><td>商品A</td>"
                "<td>法人A</td><td></td><td></td><td></td><td>承認</td>"
                "</tr></table>"
            ).encode(),
        }
        visited = []

        def collect(db, adapter, start, until):
            return sync(db, adapter, start, until, downloader=download)

        def download(url):
            visited.append(url)
            return pages[url], 200

        with self.db:
            import_bundle(self.db, DEMO_INDEX.read_bytes(), "demo.json")
        extracted = (
            "令 和 7 年 6 月 24 日\n新医薬品として承認された医薬品について\n"
            "承認番号 販売名\n1 30700AMX00001000  商品A  法人A  承認  1\n"
        ).encode()
        with patch(
            "pharmradar.blocks.monitoring.publications.subprocess.run",
            return_value=SimpleNamespace(stdout=extracted),
        ):
            args = self.db, "24/06/2025", "24/06/2025", "registration"
            result = load_period(*args, country="JP", collector=collect)
            repeated = load_period(*args, country="JP", collector=collect)
        self.assertEqual(visited, list(pages))
        self.assertEqual(result["records"], 3)
        self.assertEqual(repeated["runs"], [])
        self.assertFalse(result["errors"])
        hits = search(self.db, q="商品A")
        self.assertEqual(hits["total"], 1)
        self.assertEqual(
            {r["source"] for r in hits["items"][0]["confirmations"]},
            {"MSD Japan", "MHLW", "PMDA"},
        )
        self.assertEqual(search(self.db, q="商品B")["total"], 0)
        indexed = {
            x["code"]: (x["indexed"], x["latest"]["status"])
            for x in source_overview(self.db)
            if x["code"] in ("pmda", "mhlw")
        }
        expected = {"pmda": (1, "partial"), "mhlw": (2, "partial")}
        self.assertEqual(indexed, expected)
        self.assertEqual(
            [
                r["adapter"]
                for r in self.db.execute(
                    "SELECT adapter FROM runs "
                    "WHERE adapter IN (?,?,?) ORDER BY id",
                    (PMDA_LIST, MHLW_NOTICES, MHLW_ARCHIVE),
                )
            ],
            [PMDA_LIST, MHLW_NOTICES, MHLW_ARCHIVE],
        )
        self.db.execute(
            "UPDATE runs SET started=? WHERE adapter=?",
            ("2025-07-01T00:00:00+00:00", MHLW_ARCHIVE),
        )
        self.assertEqual(
            list(
                missing_windows(
                    self.db, MHLW_ARCHIVE, "2025-06-24", "2025-06-25"
                )
            ),
            [("2025-06-24", "2025-06-25")],
        )

    def test_nmpa_filters_release_dates_across_every_list_page(self):
        def article(day, name, number):
            return (
                f'<div class="list-text"><h3 class="list-tit">'
                f'<a href="{day[:7]}/{day[8:]}/c_{number}.htm">{name}</a>'
                f'</h3><p class="list-date">{day}</p></div>'
            )

        pages = {
            NMPA_BASE + "/drugs.html": (
                article("2025-06-10", "Old Approved by China NMPA", 1)
                + article("2025-06-12", "Later Approved by China NMPA", 3)
                + '<a href="drugs_2.html">2</a>'
            ).encode(),
            NMPA_BASE + "/drugs_2.html": (
                article("2025-06-11", "Target Approved by China NMPA", 2)
                + article("2025-06-11", "A procedure for registrations", 4)
            ).encode(),
        }
        rid = sync(
            self.db,
            NMPA_NEWS,
            "2025-06-11",
            "2025-06-12",
            downloader=lambda url: (pages[url], 200),
        )
        result = search(self.db, country="CN")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["molecule"], "Target")
        self.assertIsNone(result["items"][0]["event_date"])
        self.assertEqual(result["items"][0]["run"], rid)

    def test_purple_book_uses_approval_dates_and_groups_presentations(self):
        from openpyxl import Workbook

        base = "https://www.accessdata.fda.gov/drugsatfda_docs/PurpleBook"
        june = base + "/2024/june.xlsx"
        august = base + "/2024/august.xlsx"
        index = (
            f'<p>June 2024 <a href="{june}">XLSX</a></p>'
            f'<p>August 2024 <a href="{august}">XLSX</a></p>'
        ).encode()
        book = Workbook()
        sheet = book.active
        sheet.append(["Monthly changes"])
        sheet.append(
            [
                "N/R/U",
                "BLA Number",
                "Proper Name",
                "Proprietary Name",
                "Approval Date",
                "Supplement Number",
                "Submission Type",
                "Strength",
            ]
        )
        sheet.append(
            [
                "R",
                125522,
                "testmab",
                "Brand ABC",
                "June 28, 2024",
                0,
                "Original",
                "10mg",
            ]
        )
        sheet.append(
            [
                "U",
                "125522",
                "testmab",
                "Brand ABC",
                "06/28/2024",
                None,
                "Original",
                "20mg",
            ]
        )
        sheet.append(
            [
                "U",
                "125522",
                "testmab",
                "Brand ABC",
                "06/28/2024",
                "003",
                "Supplement",
                "30mg",
            ]
        )
        sheet.append(
            [
                "R",
                125523,
                "oldmab",
                "Old",
                "6/27/2024",
                None,
                "Original",
                "10mg",
            ]
        )
        workbook = BytesIO()
        book.save(workbook)
        book.close()
        pages = {PURPLE_BOOK_INDEX: index}
        pages.update(dict.fromkeys((june, august), workbook.getvalue()))

        fda = {
            "scope": "2024-06-28/2024-06-29",
            "streams": [
                dict(
                    country="US",
                    kind="registration",
                    source_code="drugsfda",
                    coverage="partial",
                    note="Проверочная запись Drugs@FDA",
                    records=[
                        dict(
                            key="BLA125522/ORIG/2/2024-06-28",
                            molecule="testmab",
                            type_label="Одобрение FDA",
                            event_date="2024-06-28",
                            links=[
                                dict(title="FDA", url="https://www.fda.gov/")
                            ],
                        )
                    ],
                )
            ],
        }
        with self.db:
            import_bundle(self.db, json.dumps(fda).encode(), "fda.json")
        for _ in range(2):
            rid = sync(
                self.db,
                PURPLE_BOOK,
                "2024-06-28",
                "2024-06-29",
                downloader=lambda url: (pages[url], 200),
            )
            hits = search(self.db, q="Brand ABC")
            self.assertEqual(hits["total"], 2)
            self.assertEqual(search(self.db, q="oldmab")["total"], 0)
            sources = [
                {p["source"] for p in item["confirmations"]}
                for item in hits["items"]
            ]
            self.assertIn({"Drugs@FDA", "Purple Book"}, sources)
            self.assertIn({"Purple Book"}, sources)
            self.assertTrue(
                all(item["published"] is None for item in hits["items"])
            )
        self.db.execute(
            "UPDATE runs SET started=? WHERE adapter=?",
            ("2024-07-01T00:00:00+00:00", PURPLE_BOOK),
        )
        self.assertEqual(
            list(
                missing_windows(
                    self.db, PURPLE_BOOK, "2024-06-28", "2024-06-29"
                )
            ),
            [("2024-06-28", "2024-06-29")],
        )
        self.assertEqual(
            self.db.execute(
                "SELECT status FROM runs WHERE id=?", (rid,)
            ).fetchone()[0],
            "partial",
        )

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
