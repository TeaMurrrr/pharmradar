"""Регрессии границ календарного периода, покрытия и старых импортов."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from pharmradar import collect, store, web
from pharmradar.blocks.monitoring.adapters import (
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
)
from pharmradar.blocks.monitoring.repository import initialize
from pharmradar.blocks.workbench.console import coverage_text
from pharmradar.blocks.workbench.web import Handler
from pharmradar.database import connect


class PeriodTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "catalog.sqlite3"
        initialize(path, demo=True)
        self.db = connect(path)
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
            [US_REGISTRATION, US_CRL],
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

    def test_existing_python_imports_reach_new_packages(self):
        self.assertIs(store.search, search)
        self.assertIs(collect.sync, sync)
        self.assertEqual(collect.US_TRIALS, US_TRIALS)
        self.assertIs(web.Handler, Handler)
