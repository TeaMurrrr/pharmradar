"""Широкая статистика не заменяет целевую группу и исторический срез."""

import unittest

from pharmradar.blocks.cohorts.russian_baseline import baseline_rows


class RussianBaselineTests(unittest.TestCase):
    def dossier(self, through="2026-01-01"):
        return {
            "card": {"kind": "drug", "name": "ARV-766"},
            "indication": {"name": "Metastatic Prostate Cancer"},
            "through": through,
        }

    def test_selected_indication_and_source(self):
        rows = baseline_rows(self.dossier())
        self.assertIn("57 373", str(rows))
        self.assertIn("не численность целевой группы", str(rows))
        self.assertIn("page=140", str(rows))
        dossier = self.dossier()
        dossier.pop("indication")
        self.assertEqual(baseline_rows(dossier), [])
        dossier["indication"] = {"name": "Breast Cancer"}
        self.assertEqual(baseline_rows(dossier), [])

    def test_publication_date_not_statistical_year(self):
        rows = baseline_rows(self.dossier("2024-05-30"))
        self.assertEqual(len(rows), 5)
        self.assertNotIn("57 373", str(rows))
        self.assertIn("позже среза", str(rows))
        self.assertIn("57 373", str(baseline_rows(self.dossier("2024-06-11"))))

    def test_registry_available_before_later_statistics(self):
        rows = baseline_rows(self.dossier("2024-05-30"))
        self.assertIn("131 из 163", str(rows))
        self.assertIn("не национальная численность", str(rows))
        self.assertNotIn(
            "341 пациент", str(baseline_rows(self.dossier("2019-09-29")))
        )
