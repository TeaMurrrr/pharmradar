"""Единая схема формирует запрос российской когорты по её критериям."""

import copy
import unittest
from unittest.mock import patch

from pharmradar.blocks.cohorts.profiles import validate_russian_cohort
from pharmradar.blocks.evidence.dossier_summary import summarize_cohorts
from pharmradar.blocks.workbench.dossier import build_dossier


class DossierSummaryTests(unittest.TestCase):
    def dossier(self):
        return {
            "card": {"name": "Treatment", "kind": "drug"},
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

    def responses(self):
        return [
            {
                "text": "Схема",
                "population": "Биомаркер X, вторая линия",
                "limitations": "Черновик",
                "source_ids": ["NCT00000001"],
            },
            {
                "territory": "RU",
                "description": "Пациенты РФ",
                "count": 100,
                "year": 2024,
                "measure": "eligible_patients",
                "population_match": "target",
                "reference_note": "Нет документа",
                "limitations": "Оценка Qwen",
            },
        ]

    def test_scheme_criteria_drive_russian_query(self):
        with patch(
            "pharmradar.blocks.cohorts.profiles.request_json",
            side_effect=self.responses(),
        ) as model:
            result = summarize_cohorts(self.dossier())
            self.assertEqual(model.call_count, 2)
            query = model.call_args.args[1]
            self.assertEqual(
                query["scheme"]["population"], "Биомаркер X, вторая линия"
            )
            self.assertEqual(result["russian_cohort"]["territory"], "RU")
            self.assertEqual(result["russian_cohort"]["count"], 100)
            self.assertIsNone(result["russian_cohort"]["confirmed_count"])
            self.assertEqual(result["russian_cohort"]["status"], "unverified")

    def test_model_knowledge_allowed_for_new_card_without_events(self):
        dossier = self.dossier()
        for section in dossier["sections"]:
            section["items"] = []
        responses = self.responses()
        responses[0]["source_ids"] = []
        with patch(
            "pharmradar.blocks.cohorts.profiles.request_json",
            side_effect=responses,
        ) as model:
            result = summarize_cohorts(dossier)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(result["scheme"]["source"], "Qwen")
            self.assertEqual(result["scheme"]["source_ids"], [])

    def test_unknown_evidence_is_rejected(self):
        responses = self.responses()
        responses[0]["source_ids"] = ["invented"]
        with patch(
            "pharmradar.blocks.cohorts.profiles.request_json",
            side_effect=responses,
        ) as model:
            with self.assertRaises(ValueError):
                summarize_cohorts(self.dossier())
            self.assertEqual(model.call_count, 1)

    def test_russian_failure_keeps_scheme(self):
        for failure in (ValueError("offline"), {"territory": "US"}):
            with (
                self.subTest(failure=failure),
                patch(
                    "pharmradar.blocks.cohorts.profiles.request_json",
                    side_effect=[self.responses()[0], failure],
                ),
            ):
                result = summarize_cohorts(self.dossier())
                self.assertEqual(result["scheme"]["text"], "Схема")
                self.assertEqual(
                    result["russian_cohort"]["status"], "unavailable"
                )
                self.assertIsNone(result["russian_cohort"]["count"])

    def test_statistic_requires_year_territory_and_population(self):
        base = self.responses()[1]
        for field, value in (
            ("territory", "US"),
            ("count", -1),
            ("count", True),
            ("year", 2026),
            ("year", None),
            ("population_match", "unknown"),
            ("measure", "unknown"),
        ):
            row = copy.deepcopy(base)
            row[field] = value
            with (
                self.subTest(field=field, value=value),
                self.assertRaises(ValueError),
            ):
                validate_russian_cohort(row, "2025-01-31")
        base.update(
            count=None,
            year=None,
            measure="unknown",
            population_match="unknown",
        )
        self.assertIsNone(validate_russian_cohort(base, "2025-01-31")["count"])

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
