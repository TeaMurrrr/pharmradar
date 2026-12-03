"""В основной таблице остаются только результаты для целевой группы."""

import unittest

from pharmradar.blocks.workbench.cohort_display import cohort_display


class CohortDisplayTests(unittest.TestCase):
    def dossier(self, **cohort):
        return {
            "indication": {"name": "Рак предстательной железы"},
            "through": "2025-01-01",
            "summary": {
                "scheme": {"population": "После прогрессирования на АГТ"},
                "russian_cohort": cohort,
            },
        }

    def test_missing_data_is_one_gap_with_background_separate(self):
        rows, materials = cohort_display(self.dossier())
        self.assertEqual(len(rows), 2)
        self.assertIn("не установлена", rows[1][1])
        self.assertNotIn("341", str(rows))
        self.assertIn("341", str(materials))
        self.assertIn("article/view/986", str(materials))
        self.assertNotIn("CAGR", str(rows))

    def test_zero_target_estimate_is_preserved_and_unverified(self):
        rows, _ = cohort_display(
            self.dossier(
                count=0,
                year=2024,
                measure="eligible_patients",
                population_match="target",
                source="Qwen",
            )
        )
        self.assertEqual(rows[1][1], "0")
        self.assertIn("не подтверждена", rows[1][0])
        self.assertIn("2024", rows[1][2])

    def test_broader_or_undated_estimate_is_background_only(self):
        for match, year in [("broader", 2024), ("target", None)]:
            with self.subTest(match=match, year=year):
                rows, materials = cohort_display(
                    self.dossier(
                        count=98765,
                        year=year,
                        measure="incidence",
                        population_match=match,
                        source="Qwen",
                    )
                )
                self.assertNotIn("98765", str(rows))
                self.assertIn("98765", str(materials))
