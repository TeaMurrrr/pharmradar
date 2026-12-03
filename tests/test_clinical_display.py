"""Проверки доступности извлечённых данных в общем отчёте HTML и Word."""

import unittest

from pharmradar.blocks.workbench.dossier_template import dossier_template
from pharmradar.blocks.workbench.word_dossier import validate_report


class ClinicalDisplayTests(unittest.TestCase):
    def dossier(self):
        return {
            "card": {"name": "Drug"},
            "since": "2024-01-01",
            "through": "2024-01-31",
            "note": "Проверить историческую применимость",
            "selection": {"rows": [], "note": "Нет допущенных кандидатов"},
        }

    def test_excluded_candidate_keeps_measurement_and_unverified_criteria(
        self,
    ):
        dossier = self.dossier()
        dossier["clinical_results"] = [
            {
                "study_id": "NCT00000001",
                "source_id": 7,
                "outcome": "Response",
                "value": 0,
                "unit": "%",
                "path": "measurements[0]",
                "denominators": [
                    {"value": 28, "units": "Participants", "path": "denoms[0]"}
                ],
                "stage": [
                    {
                        "value": "metastatic",
                        "quote": "No metastatic disease",
                        "path": "eligibilityCriteria",
                        "scope": "protocol",
                        "section": "exclusion",
                        "negation_detected": True,
                    }
                ],
            }
        ]
        report = dossier_template(dossier)
        validate_report(report)
        text = report["evidence"][0]["text"]
        for expected in (
            "Значение: 0 %",
            "28 Participants",
            "denoms[0]",
            "measurements[0]",
            "кандидат для проверки",
            "exclusion",
            "возможное отрицание: да",
            "No metastatic disease",
            "Линия: явный признак не найден",
            "Дата анализа: Не указано",
        ):
            self.assertIn(expected, text)
        self.assertIn("Нет допущенных", report["cases"][2]["rows"][0][0])
        self.assertEqual(report["evidence"][0]["source_id"], 7)

    def test_absence_does_not_claim_ineffectiveness_or_invent_results(self):
        report = dossier_template(self.dossier())
        validate_report(report)
        self.assertEqual(report["evidence"], [])
        self.assertIn(
            "не доказывает отсутствие клинического эффекта",
            report["cases"][2]["paragraphs"][-1],
        )

    def test_primary_table_preserves_publication_denominator(self):
        from pharmradar.blocks.evidence.publications import (
            reviewed_outcome_rows,
        )

        dossier = self.dossier()
        dossier["clinical_results"] = reviewed_outcome_rows(
            "NCT05067140", "2024-05-30"
        )
        report = dossier_template(dossier)
        table = report["clinical_table"]
        self.assertIn("14", table["rows"][0][1])
        self.assertIn("28 Participants", table["rows"][0][1])
        self.assertNotIn("103 Participants", table["rows"][0][1])
        self.assertIn("требует проверки", table["rows"][0][2])
