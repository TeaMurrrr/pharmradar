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
