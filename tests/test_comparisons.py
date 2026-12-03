"""Соседние группы не смешивают версии, категории и знаменатели."""

import unittest

from pharmradar.blocks.evidence.comparisons import within_study_comparisons
from pharmradar.blocks.workbench.dossier_template import dossier_template


class ComparisonTests(unittest.TestCase):
    def row(self, group, value, denominator):
        return {
            "study_id": "NCT00000001",
            "version_date": "2025-01-01",
            "path": "resultsSection.outcomeMeasuresModule.outcomeMeasures[0]"
            ".classes[0].categories[0].measurements[" + str(group) + "]",
            "group_id": str(group),
            "group_title": "Group " + str(group),
            "outcome": "Response",
            "outcome_type": "PRIMARY",
            "population": "Patients",
            "time_frame": "12 weeks",
            "category": "Response",
            "unit": "percent",
            "parameter_type": "NUMBER",
            "value": value,
            "source_url": "https://clinicaltrials.gov/study/NCT00000001",
            "denominators": [
                {
                    "value": denominator,
                    "units": "Participants",
                    "path": "source.denominator." + str(group),
                }
            ],
            "regimen_link_status": "exact_title",
            "regimen": {
                "type": "EXPERIMENTAL" if group == 0 else "ACTIVE_COMPARATOR",
                "interventions": [
                    {"name": "Target" if group == 0 else "Other"}
                ],
            },
        }

    def test_own_denominators_zero_and_duplicate_results(self):
        target, other = self.row(0, "0", 10), self.row(1, "20", 15)
        results = within_study_comparisons(
            [target, other, target], {"name": "Target"}
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["target"]["value"], "0")
        self.assertEqual(
            results[0]["others"][0]["denominators"][0]["value"], 15
        )
        report = dossier_template(
            {
                "card": {"name": "Target"},
                "since": "2024-01-01",
                "through": "2024-05-30",
                "note": "Период событий",
                "clinical_results": [target, other],
            }
        )
        row = next(
            r
            for r in report["cases"][2]["rows"]
            if r[0].startswith("Группы одного измерения")
        )
        self.assertIn("0 percent", row[1])
        self.assertIn("10 Participants", row[1])
        self.assertIn("15 Participants", row[1])
        self.assertIn("source.denominator.1", row[2])
        self.assertIn("преимущество не установлено", row[2])

    def test_different_contexts_cannot_form_comparison(self):
        target = self.row(0, "0", 10)
        for field, value in (
            ("study_id", "NCT00000002"),
            ("version_date", "2025-02-01"),
            ("category", "Other"),
            ("unit", "months"),
            ("time_frame", "24 weeks"),
            ("parameter_type", "MEDIAN"),
            (
                "path",
                self.row(1, "20", 15)["path"].replace(
                    "classes[0]", "classes[1]"
                ),
            ),
        ):
            with self.subTest(field=field):
                other = {**self.row(1, "20", 15), field: value}
                self.assertEqual(
                    within_study_comparisons(
                        [target, other], {"name": "Target"}
                    ),
                    [],
                )

    def test_conflicting_group_and_unstructured_publication_are_skipped(self):
        target, other = self.row(0, "0", 10), self.row(1, "20", 15)
        self.assertEqual(
            within_study_comparisons(
                [target, other, {**other, "value": "25"}], {"name": "Target"}
            ),
            [],
        )
        target["path"] = "reviewed-publication"
        self.assertEqual(
            within_study_comparisons([target, other], {"name": "Target"}), []
        )
