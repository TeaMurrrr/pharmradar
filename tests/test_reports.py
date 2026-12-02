"""Поисковый индекс не сохраняет содержание при сборе или чтении отчёта."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pharmradar.blocks.monitoring.adapters import US_TRIALS
from pharmradar.blocks.monitoring.catalog import report_locator, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.blocks.workbench.reports import load_report, summarize_report
from pharmradar.database import DEMO, connect


class ReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "index.sqlite3"
        initialize(path, demo=True)
        self.db = connect(path)
        self.addCleanup(self.db.close)

    def test_model_receives_one_bounded_source_only_on_request(self):
        with patch(
            "pharmradar.blocks.workbench.reports.request_json",
            return_value={"summary": "MODEL_ONLY"},
        ) as model:
            hit = search(self.db, q="Белзутифан")["items"][0]
            record = report_locator(self.db, hit["id"])
            report = load_report(record)
            model.assert_not_called()
            with self.assertRaises(ValueError):
                summarize_report(record, {"sections": []})
            model.assert_not_called()
            report["sections"][0]["text"] = "а" * 10000
            result = summarize_report(record, report)
            subject = model.call_args.args[1]
            self.assertEqual(subject["key"], record["key"])
            self.assertEqual(len(subject["sections"][0]["text"]), 6000)
            self.assertEqual(result["summary"], "MODEL_ONLY")
            self.assertNotIn("MODEL_ONLY", "\n".join(self.db.iterdump()))

    def test_manual_content_never_reaches_metadata_or_text_index(self):
        bundle = json.loads(DEMO.read_bytes())
        row = bundle["streams"][0]["records"][0]
        row.update(summary="SUMMARY_SENTINEL", action="ACTION_SENTINEL")
        with self.db:
            import_bundle(self.db, json.dumps(bundle).encode(), "user.json")
        self.assertEqual(search(self.db, q="SENTINEL")["total"], 0)
        raw = "\n".join(self.db.iterdump())
        self.assertNotIn("SENTINEL", raw)
        self.assertNotIn("CREATE TABLE blobs", raw)
        self.assertNotIn('"summary":', raw)
        first = search(self.db, q="Белзутифан")["items"][0]
        self.assertNotIn("action", first)
        # Операторский файл с другим отпечатком не наследует учебное досье.
        report = load_report(report_locator(self.db, first["id"]))
        self.assertFalse(report["sections"])
        self.assertTrue(report["links"])

    def test_details_requested_separately_and_not_persisted(self):
        nct = "NCT12345678"
        protocol = {
            "identificationModule": {
                "nctId": nct,
                "briefTitle": "TITLE_ONLY",
                "secondaryIdInfos": [{"id": "jRCT 2021220002"}],
            },
            "statusModule": {
                "lastUpdatePostDateStruct": {"date": "2025-06-02"}
            },
            "descriptionModule": {"briefSummary": "DETAIL_ONLY"},
            "designModule": {"phases": ["PHASE2"]},
            "armsInterventionsModule": {
                "interventions": [
                    {
                        "type": "DRUG",
                        "name": "Index molecule",
                        "description": "REGIMEN_ONLY",
                    }
                ]
            },
            "contactsLocationsModule": {
                "locations": [{"country": "United States"}]
            },
        }
        response = {"protocolSection": protocol}
        data = json.dumps({"studies": [response]}).encode()
        sync(
            self.db,
            US_TRIALS,
            "2025-06-01",
            "2025-06-03",
            downloader=lambda url: (data, 200),
        )
        with patch("socket.socket.connect", side_effect=AssertionError):
            item = search(self.db, q=nct)["items"][0]
            locator = report_locator(self.db, item["id"])
        download = Mock(return_value=(json.dumps(response).encode(), 200))
        changes = self.db.total_changes
        report = load_report(locator, download)
        self.assertEqual(
            sum(
                "clinicaltrials.gov" in call.args[0]
                for call in download.call_args_list
            ),
            1,
        )
        self.assertIn(nct, download.call_args.args[0])
        self.assertIn("DETAIL_ONLY", str(report["sections"]))
        self.assertIn("REGIMEN_ONLY", str(report["sections"]))
        self.assertIn("нет таблицы результатов", str(report["sections"]))
        self.assertIn(
            {"title": "Номера других реестров", "text": "jRCT2021220002"},
            report["sections"],
        )
        self.assertEqual(self.db.total_changes, changes)
        dump = "\n".join(self.db.iterdump())
        self.assertNotIn("DETAIL_ONLY", dump)
        self.assertNotIn("REGIMEN_ONLY", dump)
        self.assertNotIn("TITLE_ONLY", dump)
        self.assertNotIn("descriptionModule", dump)

    def test_example_report_available_offline_on_request(self):
        item = search(self.db, q="Пасритамиг")["items"][0]
        download = Mock(side_effect=AssertionError)
        report = load_report(report_locator(self.db, item["id"]), download)
        download.assert_not_called()
        self.assertEqual(len(report["sections"]), 2)
