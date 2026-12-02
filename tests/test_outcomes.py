"""Проверки интерпретации таблиц результатов в карточке исследования."""

import unittest

from pharmradar.blocks.evidence.outcomes import outcome_sections


class OutcomeTests(unittest.TestCase):
    def test_planned_outcome_is_not_a_published_result(self):
        study = {
            "protocolSection": {"outcomesModule": {"primaryOutcomes": []}}
        }
        self.assertIn("нет таблицы", outcome_sections(study)[0][1])

    def test_group_scope_and_units(self):
        measure = {
            "title": "Response",
            "groups": [{"id": "G1", "title": "Arm A"}],
            "denoms": [
                {"units": "Eyes", "counts": [{"groupId": "G1", "value": "28"}]}
            ],
            "unitOfMeasure": "%",
            "classes": [
                {
                    "title": "Subset",
                    "categories": [
                        {
                            "title": "Complete",
                            "measurements": [{"groupId": "G1", "value": "0"}],
                        }
                    ],
                }
            ],
        }
        study = {
            "resultsSection": {
                "outcomeMeasuresModule": {
                    "outcomeMeasures": [measure, {"title": "Survival"}]
                }
            }
        }
        first, second = outcome_sections(study)
        self.assertIn("Arm A (G1): 28 Eyes", first[1])
        self.assertIn("Subset · Complete · Arm A · G1: 0 %", first[1])
        self.assertIn("outcomeMeasures[1]", second[1])
        self.assertNotIn("28 Eyes", second[1])

    def test_structured_rows_preserve_group_counts_units_and_zero(self):
        from pharmradar.blocks.evidence.outcomes import outcome_rows

        measure = {
            "title": "Response",
            "type": "PRIMARY",
            "timeFrame": "24 weeks",
            "groups": [
                {"id": "A", "title": "Treatment"},
                {"id": "B", "title": "Control"},
            ],
            "denoms": [
                {
                    "units": "Participants",
                    "counts": [
                        {"groupId": "A", "value": "28"},
                        {"groupId": "B", "value": "30"},
                    ],
                }
            ],
            "unitOfMeasure": "%",
            "paramType": "Number",
            "classes": [
                {
                    "categories": [
                        {
                            "measurements": [
                                {"groupId": "A", "value": 0},
                                {"groupId": "B", "value": "50"},
                            ]
                        }
                    ]
                }
            ],
        }
        study = {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT00000001"},
                "designModule": {"enrollmentInfo": {"count": 103}},
                "statusModule": {
                    "resultsFirstPostDateStruct": {"date": "2024-05-30"}
                },
            },
            "resultsSection": {
                "outcomeMeasuresModule": {"outcomeMeasures": [measure]}
            },
        }
        rows = outcome_rows(study)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["value"], 0)
        self.assertEqual(rows[0]["value_state"], "reported")
        self.assertEqual(rows[0]["denominators"][0]["value"], "28")
        self.assertEqual(rows[1]["denominators"][0]["value"], "30")
        self.assertIsNone(rows[1]["numerator"])
        self.assertIsNone(rows[0]["analysis_date"])
        self.assertEqual(rows[0]["results_published"], "2024-05-30")
        self.assertTrue(rows[1]["path"].endswith("measurements[1]"))
        measure["classes"][0]["denoms"] = [
            {"units": "Eyes", "counts": [{"groupId": "A", "value": "12"}]}
        ]
        subset = outcome_rows(study)
        self.assertEqual(subset[0]["denominators"][0]["units"], "Eyes")
        self.assertEqual(subset[0]["denominators"][0]["value"], "12")
        self.assertEqual(subset[1]["denominators"], [])
        self.assertTrue(subset[1]["limitations"])

    def test_missing_and_not_reached_remain_distinct(self):
        from pharmradar.blocks.evidence.outcomes import outcome_rows

        study = {
            "resultsSection": {
                "outcomeMeasuresModule": {
                    "outcomeMeasures": [
                        {
                            "title": "Survival",
                            "classes": [
                                {
                                    "categories": [
                                        {
                                            "measurements": [
                                                {
                                                    "groupId": "Unknown",
                                                    "value": "Not Reached",
                                                },
                                                {"groupId": "Unknown"},
                                            ]
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                }
            }
        }
        rows = outcome_rows(study)
        self.assertEqual(rows[0]["value_state"], "not_reached")
        self.assertEqual(rows[1]["value_state"], "missing")
        self.assertEqual(rows[0]["group_link_status"], "unknown")
        self.assertEqual(rows[0]["denominators"], [])
        self.assertIsNone(rows[0]["regimen"])
        self.assertEqual(outcome_rows({"protocolSection": {}}), [])

    def test_dossier_merges_regional_proofs_for_one_current_result(self):
        from pharmradar.blocks.workbench.dossier import build_dossier

        inputs = {
            "card": {"name": "Drug"},
            "since": "2024-01-01",
            "through": "2024-01-31",
            "events": [],
            "records": [{"proof": {"id": i}, "locator": {}} for i in [1, 2]],
        }
        row = {
            "study_id": "NCT00000001",
            "path": "result[0]",
            "version_date": "2024-01-01",
            "value": "0",
        }
        dossier = build_dossier(
            inputs,
            lambda _: {"sections": [], "links": [], "clinical_results": [row]},
        )
        self.assertEqual(len(dossier["clinical_results"]), 1)
        self.assertEqual(dossier["clinical_results"][0]["source_ids"], [1, 2])
        self.assertEqual(row["value"], "0")
        self.assertNotIn("source_ids", row)
