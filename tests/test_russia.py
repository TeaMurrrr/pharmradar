"""Российские реестры, подтверждения событий и границы публикации."""

import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook

from pharmradar.blocks.monitoring import russia
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.blocks.workbench.reports import load_report
from pharmradar.database import connect


class RussiaTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "index.db"
        initialize(path)
        self.db = connect(path)
        self.addCleanup(self.db.close)

    def test_grls_archive_and_reports(self):
        book = Workbook()
        book.active.append(
            [
                None,
                None,
                "Номер регистрационного удостоверения",
                "Дата регистрации",
                None,
                "Дата аннулирования РУ",
                None,
                None,
                "Торговое наименование",
                "Международное непатентованное наименование",
                "Формы выпуска",
            ]
        )
        for number in ("РУ-1", "РУ-1", "РУ-2"):
            book.active.append(
                [
                    None,
                    None,
                    number,
                    "02.06.2025",
                    None,
                    "06.06.2025",
                    "Производитель",
                    None,
                    "Название",
                    "Вещество",
                    "REPORT_ONLY_FORM",
                ]
            )
        xlsx, archive = BytesIO(), BytesIO()
        book.save(xlsx)
        with ZipFile(archive, "w") as out:
            out.writestr("grls2025-06-10-1-Действующий.xlsx", xlsx.getvalue())
        path = (
            "GetGRLS.ashx?FileGUID=00000000-0000-0000-0000-000000000001"
            "&UserReq=9"
        )

        def download(url):
            if url == russia.GRLS_URL:
                button = f"""<button onclick="go('{path}')">X</button>"""
                return button.encode(), 200
            self.assertEqual(url, russia.BASE + path)
            return archive.getvalue(), 200

        for _ in range(2):
            sync(
                self.db,
                russia.RU_REGISTRATION,
                "02/06/2025",
                "07/06/2025",
                downloader=download,
            )
        hits = search(self.db, country="RU", q="Название")
        self.assertEqual(hits["total"], 4)
        self.assertEqual(search(self.db, through="05/06/2025")["total"], 2)
        item = hits["items"][0]
        locator = report_locator(self.db, item["id"])
        self.assertIn("REPORT_ONLY_FORM", str(load_report(locator, download)))
        self.assertNotIn("REPORT_ONLY_FORM", "\n".join(self.db.iterdump()))

    def test_rki_empty_failure_and_pagination(self):
        empty = '<span id="ctl00_plate_lerr">Данные не найдены</span>'
        self.assertEqual(russia.decode_rki(empty.encode(), None), ([], None))
        for bad in (
            "<form></form>",
            '<span id="ctl00_plate_lrecn">Найдено: 2 запис.</span>',
        ):
            with self.assertRaises(ValueError):
                sync(
                    self.db,
                    russia.RU_TRIALS,
                    "2025-06-02",
                    "2025-06-07",
                    downloader=lambda url: (bad.encode(), 200),
                )
        self.assertEqual(
            self.db.execute("SELECT status FROM runs").fetchone()[0],
            "unavailable",
        )
        self.assertEqual(search(self.db)["total"], 0)

    def test_rki_permits_link_drugs_and_fetch_details_on_open(self):
        guid = "11111111-1111-1111-1111-111111111111"
        link = (
            f"CIPermissionMini.aspx?CIStatementGUID={guid}&CIPermGUID={guid}"
        )
        fields = (
            "№ п/п",
            "Номер РКИ",
            "Дата создания РКИ",
            "Наименование ЛП",
            "№ протокола",
            "Фаза КИ",
        )
        header = "".join(f"<th>{field}</th>" for field in fields)
        cells = "".join(
            f"<td>{v}</td>"
            for v in (1, 247, "06.06.2025", "BCD-261", "COMANDOR", "II")
        )
        content = (
            f'<span id="ctl00_plate_lrecn">Найдено: 1 запис.</span>'
            f'<table id="ctl00_plate_gr"><tr>{header}</tr>'
            f"""<tr onclick="go('{link}');">{cells}</tr></table>"""
        )
        detail = (
            '<div id="ctl00_plate_dvPKI">РКИ №247 (06.06.2025)</div>'
            '<textarea id="ctl00_plate_txtTarget">REPORT_ONLY</textarea>'
        )

        def download(url):
            self.assertIn("PermissionCreatingDateEnd=06.06.2025", url)
            return content.encode(), 200

        sync(
            self.db,
            russia.RU_TRIALS,
            "2025-06-06",
            "2025-06-07",
            downloader=download,
        )
        record = search(self.db, country="RU", q="COMANDOR")["items"][0]
        self.assertEqual(record["cards"][0]["name"], "BCD-261")
        report = load_report(
            report_locator(self.db, record["id"]),
            lambda url: (detail.encode(), 200),
        )
        self.assertIn("REPORT_ONLY", str(report["sections"]))
        self.assertNotIn("REPORT_ONLY", "\n".join(self.db.iterdump()))
        with self.assertRaises(ValueError):
            russia.decode_rki(content.encode(), "2")

    def test_identity_matches_before_pagination_and_keeps_evidence(self):
        def record(key, source, **fields):
            return dict(
                key=key,
                source=source,
                molecule="BCD-261",
                type_label="Разрешение на КИ",
                event_date="2025-06-06",
                links=[
                    dict(title=source, url="https://example.org/" + source)
                ],
                **fields,
            )

        one = record("rki/49d45605-4921-4581-9b16-54e2256afb39", russia.RKI)
        two = record("rki/acc27070-c3f3-4324-a2b8-e29dac77debb", russia.RKI)
        mirror = record(
            "article",
            "Выпуск",
            aliases=["поисковый термин"],
            entities=[dict(kind="disease", role="condition", name="Диагноз")],
            event_ref=dict(source=russia.RKI, key=one["key"]),
        )
        packet = json.dumps(
            dict(
                scope="июнь",
                streams=[
                    dict(
                        country="RU",
                        kind="trial",
                        coverage="partial",
                        note="ручной импорт",
                        records=[one, two, mirror],
                    )
                ],
            )
        ).encode()
        for _ in range(2):
            with self.db:
                import_bundle(self.db, packet, "issue.json")
        found = search(self.db, q="термин")
        self.assertEqual(found["total"], 1)
        proofs = found["items"][0]["confirmations"]
        self.assertEqual({r["key"] for r in proofs}, {one["key"], "article"})
        self.assertEqual(len(found["items"][0]["links"]), 2)
        disease = found["items"][0]["cards"]
        disease_id = next(c["id"] for c in disease if c["kind"] == "disease")
        hits = search(self.db, q=one["key"], card=disease_id)
        self.assertEqual(hits["total"], 1)
        self.assertEqual(len(hits["items"][0]["confirmations"]), 2)
        self.assertEqual(
            search(self.db, q=two["key"], card=disease_id)["total"], 0
        )
        first, second = (search(self.db, limit=1, offset=i) for i in (0, 1))
        self.assertEqual(first["total"], 2)
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])

        # Последняя версия сообщения больше не подтверждает это заболевание.
        changed = json.loads(packet)
        changed["streams"][0]["records"][-1]["entities"] = []
        with self.db:
            import_bundle(
                self.db, json.dumps(changed).encode(), "correction.json"
            )
        self.assertEqual(
            search(self.db, q=one["key"], card=disease_id)["total"], 0
        )
