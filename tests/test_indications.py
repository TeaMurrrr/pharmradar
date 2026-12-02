"""Показания читаются локально и ограничивают версии конкретного препарата."""

import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from pharmradar.blocks.identity.cards import ensure_card
from pharmradar.blocks.identity.indications import drug_indications
from pharmradar.blocks.monitoring.repository import initialize
from pharmradar.blocks.workbench.dossier import dossier_inputs
from pharmradar.database import connect


class IndicationTests(unittest.TestCase):
    def test_multiple_single_and_missing_indications_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            initialize(path, demo=True)
            with closing(connect(path)) as db:
                versions = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM versions ORDER BY id LIMIT 2"
                    )
                ]
                drug = ensure_card(db, "drug", "Indication test")
                first = ensure_card(db, "disease", "Form A")
                second = ensure_card(db, "disease", "Form B")
                db.execute(
                    "DELETE FROM event_cards WHERE version_id IN (?,?)",
                    versions,
                )
                for version, disease in zip(versions, (first, second)):
                    db.execute(
                        "INSERT INTO event_cards VALUES(?,?,?)",
                        (version, drug, "intervention"),
                    )
                    db.execute(
                        "INSERT INTO event_cards VALUES(?,?,?)",
                        (version, disease, "condition"),
                    )
                db.commit()
                before = "\n".join(db.iterdump())
                options = drug_indications(db, drug)
                self.assertEqual(len(options), 2)
                self.assertTrue(all(o["evidence"] for o in options))
                self.assertIn(
                    "требуют проверки", options[0]["evidence"][0]["basis"]
                )
                selected = dossier_inputs(
                    db, drug, "2020-01-01", "2030-01-01", indication_id=first
                )
                self.assertEqual(selected["indication"]["id"], first)
                self.assertEqual(
                    [r["proof"]["id"] for r in selected["records"]],
                    versions[:1],
                )
                self.assertEqual(selected["scope_cards"][0]["id"], first)
                self.assertEqual(before, "\n".join(db.iterdump()))
                db.execute(
                    "DELETE FROM event_cards WHERE card_id=?", (second,)
                )
                self.assertEqual(len(drug_indications(db, drug)), 1)
                empty = ensure_card(db, "drug", "No related disease")
                self.assertEqual(drug_indications(db, empty), [])
                with self.assertRaises(ValueError):
                    drug_indications(db, first)
                with self.assertRaises(ValueError):
                    dossier_inputs(
                        db,
                        drug,
                        "2020-01-01",
                        "2030-01-01",
                        indication_id=drug,
                    )
