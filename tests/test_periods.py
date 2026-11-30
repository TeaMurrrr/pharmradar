"""Регрессии границ календарного периода, покрытия и старых импортов."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from threading import Lock
from unittest.mock import Mock, patch

from pharmradar import collect, store, web
from pharmradar.blocks.monitoring.adapters import (
    ADAPTERS,
    CN_CT_TRIALS,
    JP_CT_TRIALS,
    US_CRL,
    US_REGISTRATION,
    US_TRIALS,
)
from pharmradar.blocks.monitoring.catalog import coverage, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.periods import (
    exclusive_end,
    load_period,
    missing_windows,
    refresh_catalog,
)
from pharmradar.blocks.monitoring.purplebook import ADAPTER as PURPLE_BOOK
from pharmradar.blocks.monitoring.repository import initialize
from pharmradar.blocks.workbench.console import coverage_text
from pharmradar.blocks.workbench.web import Handler, refresh_in_background
from pharmradar.database import connect


class PeriodTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "catalog.sqlite3"
        initialize(self.path, demo=True)
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def test_inclusive_filter_and_legacy_dates(self):
        # Первая и последняя записи попадают в выдачу, третья дата позже.
        hits = search(self.db, since="1/6/2025", through="03/06/2025")
        self.assertEqual(hits["total"], 2)
        for value in ("03/06/2025", "3/6/2025", "03.06.2025", "2025-06-03"):
            result = search(self.db, q=value + " даролутамид")
            self.assertEqual(result["total"], 1)
        self.assertEqual(
            search(self.db, since="03/06/2025", through="03/06/2025")["total"],
            1,
        )
        with self.assertRaises(ValueError):
            search(self.db, since="01/07/2025", through="30/06/2025")
        with self.assertRaises(ValueError):
            search(self.db, q="31/04/2025")
        with self.assertRaises(ValueError):
            search(self.db, until="04/06/2025", through="03/06/2025")
        self.assertEqual(exclusive_end("29/02/2024"), "2024-03-01")
        self.assertEqual(exclusive_end("31/12/2025"), "2026-01-01")
        with self.assertRaises(ValueError):
            exclusive_end("29/02/2025")

    def test_automatic_refresh_uses_all_sources_and_repeats(self):
        with (
            patch("pharmradar.blocks.monitoring.periods.datetime") as clock,
            patch(
                "pharmradar.blocks.monitoring.periods.missing_windows",
                return_value=[],
            ) as windows,
        ):
            clock.now.return_value.date.return_value = date(2026, 11, 30)
            refresh_catalog(self.db)
            self.assertEqual(
                [call.args for call in windows.call_args_list],
                [
                    (self.db, adapter, "2020-01-01", "2026-12-01")
                    for adapter in ADAPTERS
                ],
            )

        stopped = Mock()
        stopped.is_set.side_effect = [False, False, False, False, True]
        period_lock = Lock()

        def refresh(db):
            self.assertTrue(period_lock.locked())
            self.assertEqual(
                db.execute("PRAGMA foreign_keys").fetchone()[0], 1
            )
            return {"records": 0, "runs": [], "errors": []}

        with (
            patch(
                "pharmradar.blocks.workbench.web.refresh_catalog",
                side_effect=refresh,
            ) as update,
            patch("pharmradar.blocks.workbench.web.print", create=True),
        ):
            refresh_in_background(self.path, period_lock, stopped)
        self.assertEqual(update.call_count, 2)
        self.assertEqual(stopped.wait.call_count, 2)
        stopped.wait.assert_called_with(86_400)

    def test_fetch_only_missing_days_per_source(self):
        def collect_empty(db, adapter, start, until):
            # Пустой ответ также удостоверяет проверку этого окна.
            return sync(
                db,
                adapter,
                start,
                until,
                downloader=lambda url: (b'{"studies":[]}', 200),
            )

        collector = Mock(side_effect=collect_empty)
        load_period(
            self.db,
            "03/06/2025",
            "05/06/2025",
            "trial",
            country="US",
            collector=collector,
        )
        collector.reset_mock()
        loaded = load_period(
            self.db,
            "02/06/2025",
            "06/06/2025",
            "trial",
            country="US",
            collector=collector,
        )
        self.assertEqual(len(loaded["runs"]), 2)
        self.assertEqual(
            [c.args[2:] for c in collector.call_args_list],
            [("2025-06-02", "2025-06-03"), ("2025-06-06", "2025-06-07")],
        )
        collector.reset_mock()
        load_period(
            self.db,
            "2/6/2025",
            "6/6/2025",
            "trial",
            country="US",
            collector=collector,
        )
        collector.assert_not_called()
        # Завершённая проверка протоколов не покрывает действия FDA.
        failing = Mock(side_effect=TimeoutError("offline"))
        result = load_period(
            self.db,
            "03/06/2025",
            "05/06/2025",
            country="US",
            collector=failing,
        )
        self.assertEqual(result["errors"][0]["source"], US_REGISTRATION)
        self.assertEqual(
            [call.args[1] for call in failing.call_args_list],
            [US_REGISTRATION, US_CRL, PURPLE_BOOK],
        )

    def test_unfinished_calendar_days_can_be_checked_again(self):
        rid = sync(
            self.db,
            US_TRIALS,
            "2025-06-01",
            "2025-06-10",
            downloader=lambda url: (b'{"studies":[]}', 200),
        )
        with self.db:
            self.db.execute(
                "UPDATE runs SET started=?, finished=? WHERE id=?",
                (
                    "2025-06-03T22:00:00+00:00",
                    "2025-06-04T00:01:00+00:00",
                    rid,
                ),
            )
        self.assertEqual(
            list(
                missing_windows(self.db, US_TRIALS, "2025-06-01", "2025-06-10")
            ),
            [("2025-06-03", "2025-06-10")],
        )
        with self.db:
            self.db.execute(
                "UPDATE runs SET status='restart_required' WHERE id=?", (rid,)
            )
        self.assertIn(
            "требуется повторная загрузка", coverage_text(coverage(self.db))
        )

    def test_multicountry_trial_load_preserves_one_event_and_three_countries(
        self,
    ):
        nct, posted = "NCT06991556", "2025-06-03"
        protocol = {
            "identificationModule": {"nctId": nct},
            "statusModule": {"lastUpdatePostDateStruct": {"date": posted}},
            "designModule": {"phases": ["PHASE2"]},
            "conditionsModule": {"conditions": ["Prostate cancer"]},
            "armsInterventionsModule": {
                "interventions": [{"type": "DRUG", "name": "JSB462"}]
            },
            "contactsLocationsModule": {
                "locations": [
                    {"country": name}
                    for name in ("United States", "Japan", "China")
                ]
            },
        }
        response = {"studies": [{"protocolSection": protocol}]}
        body = json.dumps(response).encode()
        download = Mock(return_value=(body, 200))

        def collector(db, adapter, start, until):
            return sync(db, adapter, start, until, downloader=download)

        load_period(
            self.db, posted, posted, "trial", country="US", collector=collector
        )
        original = search(self.db, q=nct)["items"][0]["id"]
        # База v5 хранила страну в ключе даже для международного протокола.
        with self.db:
            old_key = json.dumps(
                ["US", "trial", "ClinicalTrials.gov", f"{nct}/{posted}"]
            )
            self.db.execute(
                "UPDATE event_keys SET event_key=? WHERE version_id=?",
                (old_key, original),
            )
            self.db.execute("PRAGMA user_version=5")
        initialize(self.path)
        for code, adapter, term in (
            ("JP", JP_CT_TRIALS, "Japan"),
            ("CN", CN_CT_TRIALS, "China"),
        ):
            result = load_period(
                self.db,
                posted,
                posted,
                "trial",
                country=code,
                collector=collector,
            )
            self.assertEqual(result["records"], 1)
            self.assertFalse(result["errors"])
            self.assertIn(term, download.call_args.args[0])
            self.assertFalse(
                list(missing_windows(self.db, adapter, posted, "2025-06-04"))
            )
        for query in ("ARV766", "JSB462", "luxdegalutamide"):
            hits = search(self.db, q=query)
            self.assertEqual(hits["total"], 1)
            item = hits["items"][0]
            self.assertEqual(set(item["countries"]), {"US", "JP", "CN"})
            self.assertIn(original, [r["id"] for r in item["confirmations"]])
        for code in ("US", "JP", "CN"):
            hits = search(
                self.db,
                q="рак предстательной железы",
                country=code,
                kind="trial",
                on=posted,
            )
            self.assertEqual(hits["total"], 1)

    def test_existing_python_imports_reach_new_packages(self):
        self.assertIs(store.search, search)
        self.assertIs(collect.sync, sync)
        self.assertEqual(collect.US_TRIALS, US_TRIALS)
        self.assertIs(web.Handler, Handler)

    def test_regional_phase_three_and_local_registry_numbers(self):
        stamp = "2025-06-07"
        nct = "NCT00000001"
        protocol = {
            "identificationModule": {
                "nctId": nct,
                "orgStudyIdInfo": {"id": "CTR20242999"},
                "secondaryIdInfos": [
                    {"id": "ChiCTR-IPR-15006209"},
                    {"id": "jRCT 2021220002"},
                    {"id": "C000000183 (by UMIN)"},
                    {"id": "jRCT"},
                ],
            },
            "statusModule": {"lastUpdatePostDateStruct": {"date": stamp}},
            "designModule": {"phases": ["PHASE3"]},
            "conditionsModule": {"conditions": ["Prostate cancer"]},
            "armsInterventionsModule": {
                "interventions": [{"type": "DRUG", "name": "Test Drug"}],
            },
            "contactsLocationsModule": {
                "locations": [{"country": "China"}, {"country": "Japan"}],
            },
        }
        body = json.dumps(
            {"studies": [{"protocolSection": protocol}]}
        ).encode()
        download = Mock(return_value=(body, 200))
        for adapter in (JP_CT_TRIALS, CN_CT_TRIALS, CN_CT_TRIALS):
            sync(self.db, adapter, stamp, "2025-06-08", downloader=download)
            self.assertIn("SecondaryId", download.call_args.args[0])
            self.assertIn("InterventionType", download.call_args.args[0])
        for query in (
            nct,
            "CTR20242999",
            "ChiCTR-IPR-15006209",
            "jRCT2021220002",
            "jRCT 2021220002",
            "C000000183",
            "C000000183 (by UMIN)",
            "рак предстательной железы",
        ):
            hits = search(self.db, q=query, on=stamp)
            self.assertEqual(hits["total"], 1, query)
            item = hits["items"][0]
            self.assertEqual(item["molecule"], "Test Drug")
            self.assertEqual(set(item["countries"]), {"CN", "JP"})
            self.assertEqual(item["source"], "ClinicalTrials.gov")
            self.assertEqual(item["type_label"], "КИ · PHASE3")
