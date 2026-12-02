"""Критерии сохраняют отрицания и область источника."""

import unittest

from pharmradar.blocks.evidence.criteria import extract_criteria
from pharmradar.blocks.evidence.outcomes import outcome_rows


class CriteriaTests(unittest.TestCase):
    def source(self, text):
        return {
            "text": text,
            "path": "eligibilityCriteria",
            "scope": "protocol",
        }

    def test_inclusion_and_exclusion_do_not_merge(self):
        text = (
            "Inclusion Criteria:\nStage IV disease, second-line therapy.\n"
            "Exclusion Criteria:\nNo EGFR-positive disease.\n"
            "Patients without metastatic disease."
        )
        result = extract_criteria([self.source(text)])
        self.assertEqual(result["line"][0]["value"], "second-line")
        self.assertEqual(result["stage"][0]["section"], "inclusion")
        self.assertEqual(result["biomarker"][0]["section"], "exclusion")
        self.assertTrue(result["biomarker"][0]["negation_detected"])
        for items in result.values():
            for item in items or []:
                self.assertEqual(
                    text[item["start"] : item["end"]], item["value"]
                )
                self.assertIn(item["value"], item["quote"])
                self.assertEqual(item["status"], "requires_review")

    def test_nonmetastatic_and_marker_polarity_are_preserved(self):
        result = extract_criteria(
            [self.source("Non-metastatic HER2-negative disease, first-line.")]
        )
        self.assertEqual(result["stage"][0]["value"], "Non-metastatic")
        self.assertEqual(result["biomarker"][0]["value"], "HER2-negative")
        signs = extract_criteria([self.source("HER2+ and EGFR-")])
        self.assertEqual(
            [x["value"] for x in signs["biomarker"]], ["HER2+", "EGFR-"]
        )
        self.assertEqual(
            extract_criteria([self.source("Adults only")]),
            {"stage": None, "line": None, "biomarker": None},
        )

    def test_group_and_protocol_criteria_have_different_coordinates(self):
        study = {
            "protocolSection": {
                "eligibilityModule": {
                    "eligibilityCriteria": (
                        "Inclusion Criteria:\nStage IV disease"
                    )
                }
            },
            "resultsSection": {
                "outcomeMeasuresModule": {
                    "outcomeMeasures": [
                        {
                            "groups": [
                                {
                                    "id": "G",
                                    "description": "HER2-positive cohort",
                                }
                            ],
                            "populationDescription": "Second-line subgroup",
                            "classes": [
                                {
                                    "categories": [
                                        {
                                            "measurements": [
                                                {"groupId": "G", "value": "50"}
                                            ]
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                }
            },
        }
        row = outcome_rows(study)[0]
        self.assertEqual(row["stage"][0]["scope"], "protocol")
        self.assertEqual(row["line"][0]["scope"], "analysis_population")
        self.assertEqual(row["biomarker"][0]["scope"], "result_group")
        self.assertTrue(
            row["biomarker"][0]["path"].endswith("groups[0].description")
        )
        self.assertEqual(
            row["unverified_criteria"], ["stage", "line", "biomarker"]
        )

    def test_russian_criteria_and_empty_data(self):
        result = extract_criteria(
            [
                self.source(
                    "Критерии включения:\nIII стадия, вторая линия терапии\n"
                    "Критерии исключения:\nБез EGFR-positive опухоли"
                )
            ]
        )
        self.assertEqual(result["stage"][0]["value"], "III стадия")
        self.assertEqual(result["line"][0]["section"], "inclusion")
        self.assertEqual(result["biomarker"][0]["section"], "exclusion")
        self.assertTrue(result["biomarker"][0]["negation_detected"])
        self.assertEqual(
            extract_criteria([]),
            {"stage": None, "line": None, "biomarker": None},
        )
