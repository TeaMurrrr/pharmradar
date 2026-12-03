"""Сводка эффективности сохраняет отрицательные исходы и границы связи."""

import unittest

from pharmradar.blocks.evidence.observations import selected_observations
from pharmradar.blocks.workbench.dossier_template import dossier_template


class ObservationTests(unittest.TestCase):
    def row(self, name="Target", status="exact_title", value="0"):
        return {
            "study_id": "NCT00000001",
            "path": "results.measurements[0]",
            "source_url": "https://clinicaltrials.gov/study/NCT00000001",
            "regimen_link_status": status,
            "regimen": {"interventions": [{"name": name}]},
            "group_title": "Treatment",
            "population": "Subgroup",
            "outcome": "Response",
            "outcome_type": "PRIMARY",
            "value": value,
            "unit": "percent",
            "class": "Subgroup A",
            "category": "No response",
            "version_date": "2025-01-01",
            "denominators": [
                {
                    "value": "12",
                    "units": "Participants",
                    "path": "results.denoms[0]",
                }
            ],
        }

    def test_control_unknown_and_partial_names_do_not_leak(self):
        rows = [
            self.row(),
            self.row("Placebo matching Target"),
            self.row("Target", "unknown"),
            self.row("TargetX"),
        ]
        result = selected_observations(rows, {"name": "Target"})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["value"], "0")
        candidate = selected_observations(
            [self.row("CODE / Target (alias)", "component_candidate")],
            {"name": "Target"},
        )
        self.assertIn(
            "Предварительная связь", candidate[0]["observation_basis"]
        )

    def test_primary_first_not_largest_effect_and_full_set_remains(self):
        secondary = {**self.row(value="99"), "outcome_type": "SECONDARY"}
        rows = [secondary, *[self.row(value=str(i)) for i in range(7)]]
        report = dossier_template(
            {
                "card": {"name": "Target"},
                "since": "2024-01-01",
                "through": "2024-05-30",
                "note": "Период событий",
                "clinical_results": rows,
            }
        )
        card = report["product_card"]["rows"]
        observations = [r for r in card if r[1].startswith("Наблюдавшийся")]
        self.assertEqual(len(observations), 6)
        self.assertIn("Значение: 0 percent", observations[0][2])
        self.assertIn("Subgroup A", observations[0][1])
        self.assertIn("results.denoms[0]", observations[0][3])
        self.assertIn("2025-01-01", observations[0][3])
        self.assertEqual(len(report["clinical_table"]["rows"]), 8)
        effectiveness = next(
            r for r in card if r[1] == "2. Преимущество эффективности"
        )
        self.assertIn("преимущество не установлено", effectiveness[3])
        self.assertIn("Связанных измерений: 8", effectiveness[3])
