"""Проверка оснований досье по версиям источников на границах периода."""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from pharmradar.blocks.identity.cards import list_cards
from pharmradar.blocks.monitoring.repository import import_bundle, initialize
from pharmradar.blocks.workbench.dossier import dossier_sources
from pharmradar.database import DEMO_INDEX, connect


class DossierTests(unittest.TestCase):
    def test_only_dated_proofs_of_selected_drug(self):
        bundle = json.loads(DEMO_INDEX.read_bytes())
        row = bundle["streams"][0]["records"][0]
        later = dict(row, key="later", published="2025-06-25")
        later["event_ref"] = {"source": row["source"], "key": row["key"]}
        for record in (row, later):
            record["event_ref"] = later["event_ref"]
        bundle["streams"][0]["records"].append(later)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.sqlite3"
            initialize(path)
            with closing(connect(path)) as db:
                import_bundle(db, json.dumps(bundle).encode(), "test.json")
                card = list_cards(db, "drug", row["molecule"])[0]["id"]
                full = dossier_sources(db, card)
                self.assertEqual(full["total"], 1)
                self.assertEqual(len(full["events"][0]["proofs"]), 2)
                result = dossier_sources(db, card, "24/06/2025", "24/06/2025")
                (proof,) = result["events"][0]["proofs"]
                self.assertEqual(proof["key"], row["key"])
                self.assertTrue(proof["id"] and proof["run"] and proof["sha"])
                self.assertEqual(proof["links"], row["links"])
                with self.assertRaises(ValueError):
                    dossier_sources(db, list_cards(db, "disease")[0]["id"])

    def test_draft_survives_source_failure_without_writing_content(self):
        from pharmradar.blocks.workbench.dossier import (
            build_dossier,
            dossier_inputs,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.sqlite3"
            initialize(path, demo=True)
            with closing(connect(path)) as db:
                card = list_cards(db, "drug", "Пасритамиг")[0]["id"]
                inputs = dossier_inputs(db, card, "01/06/2025", "30/06/2025")
                draft = build_dossier(
                    inputs,
                    lambda locator: {
                        "sections": [
                            {"title": "Показания", "text": "ONLY_RAM"}
                        ],
                        "links": [],
                    },
                )
                self.assertEqual(len(draft["sections"]), 5)
                self.assertIn("ONLY_RAM", str(draft["sections"][0]))
                self.assertNotIn("ONLY_RAM", "\n".join(db.iterdump()))

                def failed(locator):
                    raise OSError("down")

                draft = build_dossier(inputs, failed)
                self.assertEqual(
                    draft["materials"][0]["status"], "unavailable"
                )
                with self.assertRaises(ValueError):
                    dossier_inputs(db, card, "", "")
