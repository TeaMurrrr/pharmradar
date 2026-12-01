"""Проверки источников и пробелов итоговой сводки когорт и схем."""

import unittest
from unittest.mock import patch

from pharmradar.blocks.evidence.dossier_summary import summarize_cohorts
from pharmradar.blocks.workbench.dossier import build_dossier


class DossierSummaryTests(unittest.TestCase):
    def dossier(self):
        return {
            "card": {"name": "Treatment"},
            "since": "2025-01-01",
            "through": "2025-01-31",
            "sections": [
                {
                    "items": [
                        {
                            "title": "Когорта",
                            "text": "Population",
                            "source_id": "NCT00000001",
                        }
                    ]
                },
                {
                    "items": [
                        {
                            "title": "Схема",
                            "text": "Dose",
                            "source_id": "NCT00000001",
                        }
                    ]
                },
            ],
        }

    def test_summary_requires_sources_and_preserves_cohort_regimen_pair(self):
        row = {
            "population": "Группа A",
            "regimen": "Исследуемая схема",
            "limitations": "Доза требует проверки",
            "source_ids": ["NCT00000001"],
        }
        with patch(
            "pharmradar.blocks.evidence.dossier_summary.request_json",
            return_value={"cohorts": [row]},
        ) as model:
            result = summarize_cohorts(self.dossier())
            self.assertEqual(result["cohorts"], [row])
            self.assertEqual(result["status"], "draft")
            evidence = model.call_args.args[1]["evidence"]
            self.assertEqual(len(evidence), 2)
            row["source_ids"] = ["invented"]
            with self.assertRaises(ValueError):
                summarize_cohorts(self.dossier())

    def test_empty_evidence_skips_model(self):
        dossier = self.dossier()
        for section in dossier["sections"]:
            section["items"] = []
        with patch(
            "pharmradar.blocks.evidence.dossier_summary.request_json"
        ) as model:
            self.assertEqual(
                summarize_cohorts(dossier)["status"], "unavailable"
            )
            model.assert_not_called()

    def test_model_failure_keeps_loaded_materials(self):
        inputs = {
            "card": {"id": 1},
            "since": "2025-01-01",
            "through": "2025-01-01",
            "events": [],
            "records": [{"proof": {"id": 1}, "locator": {}}],
        }

        def unavailable(dossier):
            raise ValueError("model unavailable")

        result = build_dossier(
            inputs,
            lambda locator: {
                "sections": [
                    {"title": "Когорта пациентов", "text": "Evidence"}
                ],
                "links": [],
            },
            summarizer=unavailable,
        )
        self.assertEqual(result["summary"]["status"], "unavailable")
        self.assertEqual(result["sections"][0]["items"][0]["text"], "Evidence")
