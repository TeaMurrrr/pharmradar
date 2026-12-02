"""Группы и применение результата связываются без переноса чужой схемы."""

import copy
import unittest

from pharmradar.blocks.evidence.applicability import (
    result_context,
    selected_application,
)


class ApplicabilityTests(unittest.TestCase):
    def protocol(self):
        return {
            "armsInterventionsModule": {
                "armGroups": [
                    {"label": "Treatment", "type": "EXPERIMENTAL"},
                    {"label": "Control", "type": "ACTIVE_COMPARATOR"},
                ],
                "interventions": [
                    {"name": "A", "armGroupLabels": ["Treatment"]},
                    {"name": "B", "armGroupLabels": ["Treatment"]},
                    {"name": "C", "armGroupLabels": ["Control"]},
                ],
            }
        }

    def test_exact_title_maps_combination_without_using_group_id(self):
        protocol = self.protocol()
        row = result_context(
            protocol,
            {"title": " treatment "},
            "Intent-to-treat population",
            None,
            None,
        )
        self.assertEqual(row["regimen_link_status"], "exact_title")
        self.assertEqual(
            [d["name"] for d in row["regimen"]["interventions"]], ["A", "B"]
        )
        self.assertEqual(row["analysis_scope"], "main_population")
        unknown = result_context(
            protocol, {"id": "Treatment", "title": "Other"}, None, None, None
        )
        self.assertIsNone(unknown["regimen"])
        protocol["armsInterventionsModule"]["armGroups"].append(
            {"label": "Treatment", "type": "EXPERIMENTAL"}
        )
        ambiguous = result_context(
            protocol, {"title": "Treatment"}, None, None, None
        )
        self.assertEqual(ambiguous["regimen_link_status"], "ambiguous")
        self.assertIsNone(ambiguous["regimen"])

    def test_subgroup_exploratory_and_unknown_are_not_main_population(self):
        for text, expected in [
            ("Subgroup analysis in ITT", "subgroup"),
            ("Exploratory subgroup", "exploratory"),
            ("Biomarker positive patients", "unknown"),
        ]:
            row = result_context(
                self.protocol(), {"title": "Treatment"}, text, None, None
            )
            self.assertEqual(row["analysis_scope"], expected)

    def test_other_condition_or_control_requires_review(self):
        row = result_context(
            self.protocol(),
            {"title": "Treatment"},
            "All randomized patients",
            None,
            None,
        )
        row["conditions"] = ["Disease A"]
        indication = {"name": "Disease A"}
        candidate = {"name": "A"}
        self.assertTrue(
            selected_application(row, candidate, indication)[
                "summary_eligible"
            ]
        )
        for changed in [
            {**row, "conditions": ["Disease A", "Disease B"]},
            {**row, "conditions": ["Disease B"]},
            {**row, "analysis_scope": "subgroup"},
        ]:
            self.assertFalse(
                selected_application(changed, candidate, indication)[
                    "summary_eligible"
                ]
            )
        control = copy.deepcopy(row)
        control["regimen"]["interventions"] = [{"name": "C"}]
        self.assertFalse(
            selected_application(control, candidate, indication)[
                "summary_eligible"
            ]
        )
        self.assertEqual(selected_application(row, candidate, None), {})
