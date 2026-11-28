"""Офлайн-проверки поиска, публикации и возобновления срезов."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pharmradar.blocks.monitoring.adapters import US_REGISTRATION, US_TRIALS
from pharmradar.blocks.monitoring.catalog import compare, coverage, search
from pharmradar.blocks.monitoring.collection import sync
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.database import DEMO, connect


def protocol(
    nct,
    molecule,
    country="United States",
    phases=("PHASE1", "PHASE2"),
    posted="2025-06-03",
):
    return {
        "protocolSection": {
            "identificationModule": {
                "nctId": nct,
                "briefTitle": "Example trial",
            },
            "statusModule": {
                "lastUpdatePostDateStruct": {"date": posted},
                "overallStatus": "COMPLETED",
            },
            "designModule": {"phases": list(phases)},
            "armsInterventionsModule": {
                "interventions": [{"type": "DRUG", "name": molecule}]
            },
            "contactsLocationsModule": {"locations": [{"country": country}]},
        }
    }


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite3"
        initialize(self.path, demo=True)
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def test_offline_queries_and_date_meaning(self):
        with patch(
            "socket.socket.connect", side_effect=AssertionError("network used")
        ):
            for query in (
                "nct04898634",
                "пасрита",
                "Pasritamig",
                "01.06.2025",
                "2025-06-01 пасритамиг",
            ):
                result = search(self.db, q=query)
                self.assertEqual(result["total"], 1, query)
                self.assertEqual(result["items"][0]["molecule"], "Пасритамиг")
            self.assertEqual(
                search(self.db, q="рак предстательной железы")["total"], 2
            )
            self.assertEqual(
                search(self.db, country="US", kind="trial")["total"], 1
            )
            self.assertEqual(search(self.db, q="registration")["total"], 3)
            self.assertEqual(search(self.db, q="' OR 1=1 --")["total"], 0)
            self.assertEqual(
                search(self.db, since="2025-06-01", until="2025-06-03")[
                    "total"
                ],
                1,
            )
            self.assertEqual(
                search(self.db, on="2025-06-11")["items"][0]["event_date"],
                None,
            )
            self.assertEqual(search(self.db, offset=4)["items"], [])
            self.assertEqual(len(coverage(self.db)), 8)
            with self.assertRaises(ValueError):
                search(self.db, on="2025-02-31")

    def test_atomic_manual_import_versions_and_diffs(self):
        bundle = json.loads(DEMO.read_bytes())
        stream = bundle["streams"][0]
        record = stream["records"][0]
        bundle["streams"] = [stream]
        record["aliases"].append("проверенный синоним")
        with self.db:
            import_bundle(
                self.db, json.dumps(bundle).encode(), "correction.json"
            )
        self.assertEqual(search(self.db)["total"], 4)
        self.assertEqual(len(compare(self.db, 1, 5)["changed"]), 1)
        with self.db:
            import_bundle(
                self.db, json.dumps(bundle).encode(), "correction.json"
            )
        self.assertEqual(compare(self.db, 5, 6)["changed"], [])
        self.assertEqual(
            self.db.execute(
                "SELECT count(DISTINCT sha) FROM pages"
            ).fetchone()[0],
            2,
        )
        bundle["streams"].append(
            dict(
                stream,
                records=[
                    dict(record, links=[{"title": "x", "url": "javascript:1"}])
                ],
            )
        )
        with self.assertRaises(ValueError), self.db:
            import_bundle(self.db, json.dumps(bundle).encode(), "bad.json")
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM runs").fetchone()[0], 6
        )
        with self.assertRaises(ValueError):
            compare(self.db, 1, 2)

    def test_protocol_alias_does_not_reassign_another_drug(self):
        first = protocol("NCT12345678", "Test Drug A")
        second = protocol("NCT11111111", "Test Drug B")
        for study, disease in (
            (first, "Condition A"),
            (second, "Condition B"),
        ):
            study["protocolSection"]["conditionsModule"] = {
                "conditions": [disease]
            }
        first["protocolSection"]["armsInterventionsModule"]["interventions"][
            0
        ]["otherNames"] = ["Test Drug B"]
        page = json.dumps({"studies": [first, second]}).encode()

        def download(url):
            return page, 200

        args = self.db, US_TRIALS, "2025-06-01", "2025-06-04"
        # Имитируем базу, где сетевые алиасы добавлялись в справочник.
        with patch(
            "pharmradar.blocks.monitoring.repository.ADAPTER_COUNTRIES", {}
        ):
            sync(*args, downloader=download)
        old = search(self.db, q="NCT11111111")["items"][0]
        with self.db:
            self.db.execute("PRAGMA user_version=4")
        initialize(self.path)
        sync(*args, downloader=download)
        for nct, drug, condition in (
            ("NCT12345678", "Test Drug A", "Condition A"),
            ("NCT11111111", "Test Drug B", "Condition B"),
        ):
            item = search(self.db, q=nct)["items"][0]
            self.assertEqual(
                {(c["name"], c["role"]) for c in item["cards"]},
                {(drug, "intervention"), (condition, "condition")},
            )
            for card in item["cards"]:
                result = search(self.db, card=card["id"])
                self.assertEqual(result["total"], 1)
                self.assertEqual(result["items"][0]["study_id"], nct)
        self.assertEqual(search(self.db, q="Test Drug B")["total"], 2)
        self.assertEqual(
            search(self.db, q="NCT11111111")["items"][0]["id"], old["id"]
        )

    def test_checkpoint_skip_filters_and_retry(self):
        a = protocol("NCT12345678", "Probe")
        b = protocol("NCT11111111", "Second")
        page1 = json.dumps(
            {"studies": [a], "nextPageToken": "second"}
        ).encode()
        page2 = json.dumps(
            {
                "studies": [
                    b,
                    protocol("NCT22222222", "French", country="France"),
                    protocol("NCT33333333", "Later", phases=("PHASE3",)),
                    protocol("NCT44444444", "Boundary", posted="2025-06-04"),
                ]
            }
        ).encode()
        seen = []

        def interrupted(url):
            seen.append(url)
            if "pageToken=" in url:
                raise TimeoutError("offline")
            return page1, 200

        args = self.db, US_TRIALS, "2025-06-01", "2025-06-04"
        with self.assertRaises(TimeoutError):
            sync(*args, downloader=interrupted)
        self.assertEqual(search(self.db, q="Probe")["total"], 0)
        self.assertEqual(search(self.db)["total"], 4)
        self.assertEqual(coverage(self.db)[0]["status"], "interrupted")

        with self.db:
            self.db.execute(
                "UPDATE pages SET request=replace(request,'pageSize=1000',"
                "'pageSize=50') WHERE run_id=5"
            )

        def resume(url):
            self.assertIn("pageToken=second", url)
            self.assertIn("pageSize=50", url)
            return page2, 200

        rid = sync(*args, downloader=resume)
        self.assertEqual(rid, 5)
        self.assertEqual(search(self.db)["total"], 6)
        self.assertEqual(
            search(self.db, q="NCT12345678")["items"][0]["published"],
            "2025-06-03",
        )
        rid2 = sync(
            *args,
            downloader=lambda url: (
                page2 if "pageToken=" in url else page1,
                200,
            ),
        )
        self.assertEqual(search(self.db)["total"], 6)
        self.assertFalse(compare(self.db, rid, rid2)["added"])
        self.assertEqual(
            self.db.execute(
                "SELECT count(DISTINCT sha) FROM pages"
            ).fetchone()[0],
            3,
        )

    def test_fda_application_actions_have_their_own_dates(self):
        ingredients = ["Probe", "A" * 120, "B" * 120]
        rows = [
            {
                "application_number": "NDA000001",
                "products": [
                    {"active_ingredients": [{"name": n} for n in ingredients]}
                ],
                "submissions": [
                    {
                        "submission_type": "ORIG",
                        "submission_number": "1",
                        "submission_status": "AP",
                        "submission_status_date": d,
                    }
                    for d in ("20250602", "20250601", "20250603")
                ],
            }
        ]
        page = json.dumps(
            {"meta": {"results": {"total": 1}}, "results": rows}
        ).encode()
        sync(
            self.db,
            US_REGISTRATION,
            "2025-06-02",
            "2025-06-03",
            downloader=lambda url: (page, 200),
        )
        hits = search(self.db, q="Probe", on="2025-06-02", kind="registration")
        self.assertEqual(hits["total"], 1)
        self.assertEqual(hits["items"][0]["published"], None)
        self.assertEqual(hits["items"][0]["date"], "2025-06-02")
        self.assertEqual(
            hits["items"][0]["cards"][0]["name"],
            " + ".join(sorted(ingredients)),
        )
        empty = b'{"error":{"code":"NOT_FOUND","message":"No matches found!"}}'
        rid = sync(
            self.db,
            US_REGISTRATION,
            "2025-06-02",
            "2025-06-03",
            downloader=lambda url: (empty, 404),
        )
        self.assertEqual(len(compare(self.db, 5, rid)["not_seen_again"]), 1)
        self.assertEqual(search(self.db, q="Probe")["total"], 1)


if __name__ == "__main__":
    unittest.main()
