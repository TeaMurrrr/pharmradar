"""Запрет смешения исследовательских долей и национальных когорт."""

import copy
import unittest

from pharmradar.blocks.cohorts.estimation import estimate_cohort


class CohortEstimationTests(unittest.TestCase):
    def scenario(self):
        common = dict(
            year=2023,
            measure="annual_flow",
            territory="RU",
            status="reviewed",
            source="fixture: reviewed input",
        )
        return {
            "base": dict(
                common,
                count=1000,
                population="A",
                unit="patients",
                coverage="national",
            ),
            "steps": [
                dict(common, parent="A", population="B", fraction=0.2),
                dict(common, parent="B", population="C", fraction=0.5),
            ],
        }

    def test_conditional_chain_and_zero(self):
        scenario = self.scenario()
        original = copy.deepcopy(scenario)
        self.assertEqual(estimate_cohort(scenario)["count"], 100)
        self.assertEqual(scenario, original)
        scenario["steps"][0]["fraction"] = 0
        self.assertEqual(estimate_cohort(scenario)["count"], 0)

    def test_incompatible_inputs_never_yield_number(self):
        for field, value in [
            ("fraction", None),
            ("fraction", float("nan")),
            ("fraction", True),
            ("parent", "other"),
            ("year", 2022),
            ("territory", "US"),
            ("measure", "point_prevalence"),
            ("status", "unverified"),
            ("source", ""),
        ]:
            with self.subTest(field=field, value=value):
                scenario = self.scenario()
                scenario["steps"][0][field] = value
                self.assertIsNone(estimate_cohort(scenario)["count"])
        scenario = self.scenario()
        scenario["base"]["coverage"] = "study_sample"
        self.assertIsNone(estimate_cohort(scenario)["count"])

    def test_invalid_request_and_report_provenance(self):
        from pharmradar.blocks.cohorts.estimation import estimation_rows

        for invalid in ([], {"base": []}, {"steps": [None]}):
            with self.assertRaises(ValueError):
                estimate_cohort(invalid)
        rows = estimation_rows(self.scenario())
        self.assertIn("1000", rows[1][1])
        self.assertIn("fixture:", rows[1][2])
        self.assertEqual(rows[0][1], "100.0")
